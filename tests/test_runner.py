"""Running strategy steps against a fake game."""

import pytest
from conftest import SAFE, spot

from btd6_bot.play import runner, strategy
from btd6_bot.play.actions import Actions

BASE = {"map": "monkey_meadow", "difficulty": "easy", "mode": "deflation"}
TOWERS = {
    "wizard": {"type": "wizard", "spot": "wizard", "upgrades": "0-2-0"},
    "ninja": {"type": "ninja", "spot": "ninja", "upgrades": "1-0-0"},
}
SPOTS = {"wizard": {"fx": 0.5, "fy": 0.8}, "ninja": {"fx": 0.7, "fy": 0.8}, "safe": SAFE}


@pytest.fixture
def play(make_game, monkeypatch):
    monkeypatch.setattr(runner.keyboard, "send", lambda keys: None)
    monkeypatch.setattr(runner.window, "is_focused", lambda: False)

    def build(cash, steps, farmed=None, lists=None, **kwargs):
        game = make_game(cash, **kwargs)
        plan = strategy.parse("test", {**BASE, "towers": TOWERS, "steps": steps})
        lists = lists or {"farm": [spot(i) for i in range(6)]}
        return runner.Runner(Actions(game, SAFE), game, plan, SPOTS, lists, farmed), game

    return build


def test_buy_places_and_upgrades_to_the_towers_target(play):
    run, game = play(5000, [{"do": "buy", "tower": "wizard"}])
    run.do(run.strategy.steps[0])
    assert [key for key, _ in game.placed] == ["a"]
    assert game.upgrades == [".", "."]
    assert run.levels["wizard"] == [0, 2, 0]


def test_a_later_upgrade_buys_only_the_difference(play):
    run, game = play(5000, [{"do": "buy", "tower": "wizard"}, {"do": "upgrade", "tower": "wizard", "to": "0-3-2"}])
    for step in run.strategy.steps:
        run.do(step)
    assert sorted(game.upgrades) == sorted(["."] * 3 + ["/"] * 2)


def test_steps_for_a_tower_that_could_not_be_placed_are_skipped(play):
    steps = [{"do": "buy", "tower": "wizard"}, {"do": "target", "tower": "wizard"}, {"do": "sell", "tower": "wizard"}]
    run, game = play(5000, steps, blocked=[SPOTS["wizard"]])
    for step in run.strategy.steps:
        run.do(step)
    assert game.placed == []
    assert "backspace" not in game.keys


def test_spend_uses_the_farmed_tower_and_free_takes_a_spare_spot(play):
    steps = [{"do": "spend", "type": "$farm", "spots": "farm"}, {"do": "free", "type": "glue", "spots": "farm"}]
    run, game = play(900, steps, farmed={"tower": "druid", "upgrades": "0-0-0"})
    for step in run.strategy.steps:
        run.do(step)
    assert [key for key, _ in game.placed] == ["g", "g"]
    assert game.keys.count("y") == 1
    assert len(run.queues["farm"]) == 3  # two bought, one given to the free tower


def test_free_never_takes_the_last_spot(play):
    run, game = play(0, [{"do": "free", "type": "glue", "spots": "farm"}], lists={"farm": [spot(0)]})
    run.do(run.strategy.steps[0])
    assert "y" not in game.keys


def test_shuffle_runs_every_step_once(play):
    steps = [{"do": "shuffle", "steps": [{"do": "buy", "tower": "wizard"}, {"do": "buy", "tower": "ninja"}]}]
    run, game = play(5000, steps)
    run.do(run.strategy.steps[0])
    assert sorted(key for key, _ in game.placed) == ["a", "d"]


def test_run_plays_to_the_end_of_the_match(play):
    steps = [{"do": "buy", "tower": "wizard"}, {"do": "start"}, {"do": "wait", "until": "end"}]
    run, game = play(5000, steps)
    game.end_after = 12
    assert run.run() == "victory"
    assert game.keys.count("space") == 2


def test_wait_for_a_round_returns_when_it_is_reached(play):
    run, game = play(0, [{"do": "wait", "round": 5}])
    game.round = 5
    assert run.do(run.strategy.steps[0]) is None


def test_a_lost_match_ends_the_run(play):
    run, game = play(0, [{"do": "wait", "round": 99}, {"do": "buy", "tower": "wizard"}])
    game.lost = True
    assert run.run() == "defeat"
    assert game.placed == []


def test_a_popup_is_clicked_away_twice(play):
    run, game = play(0, [])
    game.popup = True
    game.end_after = 2
    assert run.run() == "victory"
    assert game.clicks == [SAFE, SAFE]


def test_a_match_that_never_ends_times_out(play, monkeypatch):
    monkeypatch.setattr(runner, "GAME_TIMEOUT", -1)
    run, _ = play(0, [])
    assert run.run() == "timeout"


@pytest.mark.parametrize(("fast", "presses"), [(True, 1), (False, 2), (None, 2)])
def test_fast_forward_is_only_pressed_when_it_is_off(play, fast, presses):
    run, game = play(0, [{"do": "start"}])
    game.fast_forward = lambda: fast
    run.do(run.strategy.steps[0])
    assert game.keys.count("space") == presses


def test_a_match_whose_round_never_moves_is_stuck(play, monkeypatch):
    monkeypatch.setattr(runner, "STALL_SECONDS", -1)
    run, _ = play(0, [])
    assert run.run() == "stuck"


def test_remove_clicks_the_obstacle_then_confirms(play):
    run, game = play(500, [])
    run.spots = {**SPOTS, "rock": {"fx": 0.2, "fy": 0.2}, "ok": {"fx": 0.5, "fy": 0.6}}
    assert run.do({"do": "remove", "spot": "rock", "confirm": "ok"}) is None
    assert game.clicks[:2] == [run.spots["rock"], run.spots["ok"]]
