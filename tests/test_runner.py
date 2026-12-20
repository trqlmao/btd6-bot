"""Running strategy steps against a fake game."""

from pathlib import Path

import pytest
from conftest import SAFE, FakeGame, spot

from btd6_bot.game import snapshot, window
from btd6_bot.human import inputs
from btd6_bot.play import actions, runner, strategy
from btd6_bot.play.actions import Actions
from btd6_bot.rules import bananas, camera

BASE = {"map": "monkey_meadow", "difficulty": "easy", "mode": "deflation"}
TOWERS = {
    "wizard": {"type": "wizard", "spot": "wizard", "upgrades": "0-2-0"},
    "ninja": {"type": "ninja", "spot": "ninja", "upgrades": "1-0-0"},
}
SPOTS = {"wizard": {"fx": 0.5, "fy": 0.8}, "ninja": {"fx": 0.7, "fy": 0.8}, "safe": SAFE}


@pytest.fixture
def play(make_game, monkeypatch):
    monkeypatch.setattr(inputs, "tab_out", lambda: None)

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


@pytest.mark.parametrize("wanted", [False, True])
def test_start_tabs_out_only_when_asked(play, monkeypatch, wanted):
    run, _ = play(0, [{"do": "start"}])
    assert run.tab_out is False  # the game stays focused unless the user says otherwise
    calls = []
    monkeypatch.setattr(inputs, "tab_out", lambda: calls.append(True))
    run.tab_out = wanted
    run.do(run.strategy.steps[0])
    assert bool(calls) is wanted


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


@pytest.mark.parametrize("works", [True, False])
def test_the_target_step_sets_a_mode_by_name(play, monkeypatch, works):
    run, game = play(5000, [{"do": "buy", "tower": "wizard"}, {"do": "target", "tower": "wizard", "mode": "Strong"}])
    asked = []
    monkeypatch.setattr(run.actions, "set_target", lambda where, mode: asked.append(mode) or works)
    for step in run.strategy.steps:
        run.do(step)
    assert asked == ["Strong"] and "tab" not in game.keys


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


@pytest.fixture
def car_play(play, monkeypatch):
    """Like `play`, with a $250 car on the map whose button answers at the `works`-th place tried."""

    def build(cash, works=0):
        run, game = play(cash, [])
        car = {"name": "Car", "cost": 250, "position": (0.0, 0.0), "active": True}
        game.terrain = lambda: {"removables": [car]}
        # As in a real match: there is always a panel to read, even with no tower selected.
        game.selected_tower = lambda: {"id": None, "panel": {"showing": False, "paths": []}}
        right, down = actions.REMOVE_BUTTON[works]
        click = inputs.click

        def pay(point, *args, **kwargs):
            click(point, *args, **kwargs)
            if point == camera.to_point(right, down) and car["active"] and game.cash >= 250:
                car["active"], game.cash = False, game.cash - 250

        monkeypatch.setattr(inputs, "click", pay)
        return run, game, car

    return build


@pytest.mark.parametrize("works", range(len(actions.REMOVE_BUTTON)))
def test_remove_by_name_tries_the_button_until_the_obstacle_is_gone(car_play, works):
    run, game, car = car_play(300, works)
    assert run.do({"do": "remove", "obstacle": "Car"}) is None
    assert not car["active"] and game.cash == 50
    clicks = len(game.clicks)
    assert clicks == 2 + 3 * works  # a miss costs the two clicks and the one that closes it
    run.do({"do": "remove", "obstacle": "Car"})  # gone already
    assert len(game.clicks) == clicks


def test_every_obstacle_of_the_real_quiet_street_has_a_place_to_try(play):
    recording = Path(__file__).parent / "snapshots" / "terrain.json.gz"
    ground = snapshot.load(recording).results["terrain"]
    for obstacle in ground["removables"]:
        run, game = play(9999, [])
        game.terrain = lambda one=obstacle: {"removables": [{**one, "active": True}]}
        assert not run.actions.remove_named(obstacle["name"])  # nothing here ever takes the money
        assert camera.to_point(*obstacle["position"]) in game.clicks, obstacle["name"]


def test_remove_by_name_waits_for_the_price(car_play):
    run, game, car = car_play(100)
    game.end_after = 5
    assert run.do({"do": "remove", "obstacle": "Car"}) == "victory"
    assert car["active"] and camera.to_point(0.0, 0.0) not in game.clicks


def test_remove_leaves_an_unknown_obstacle_alone(car_play):
    run, game, _ = car_play(900)
    assert run.do({"do": "remove", "obstacle": "Tree"}) is None
    assert game.clicks == []


@pytest.fixture
def ability_play(play, monkeypatch):
    """Like `play`, with two wizards (ids 7 and 8) that share ability "Phoenix" on key 2, as the game stacks them."""

    def build(steps=()):
        run, game = play(0, list(steps))
        run.placed["wizard"] = SPOTS["wizard"]
        run.actions.ids[actions.point_key(SPOTS["wizard"])] = 7
        game.cooldowns = {7: 0, 8: 0}
        copies = [{"tower": tower, "name": "Phoenix"} for tower in game.cooldowns]
        slot = {"modifier": 0, "path": "<Keyboard>/2", "abilities": copies}
        game.slot = slot
        game.ability_keys = lambda: [{"modifier": 0, "path": "<Keyboard>/1", "abilities": []}, slot]
        game.abilities = lambda: [
            {"tower": tower, "name": "Phoenix", "cooldown": left, "ready": left <= 0}
            for tower, left in game.cooldowns.items()
        ]
        press = inputs.press

        def use(key, *args, **kwargs):
            press(key, *args, **kwargs)
            ready = [tower for tower, left in game.cooldowns.items() if left <= 0]
            if key == "2" and ready:
                game.cooldowns[ready[0]] = 60

        monkeypatch.setattr(inputs, "press", use)
        return run, game

    return build


PHOENIX = {"do": "ability", "tower": "wizard", "name": "phoenix"}


def test_an_ability_is_used_by_name_one_copy_at_a_time(ability_play):
    run, game = ability_play()
    assert run.do(PHOENIX) is None
    assert game.keys == ["2"] and game.cooldowns == {7: 60, 8: 0}
    assert run.do(PHOENIX) is None
    assert game.keys == ["2", "2"] and game.cooldowns == {7: 60, 8: 60}


def test_an_ability_on_cooldown_is_waited_for(ability_play):
    run, game = ability_play()
    game.cooldowns = {7: 2, 8: 9}
    state = game.state

    def passing():
        game.cooldowns = {tower: left - 1 for tower, left in game.cooldowns.items()}
        return state()

    game.state = passing
    assert run.do(PHOENIX) is None
    assert game.keys == ["2"] and game.cooldowns[7] == 60


def test_an_ability_is_not_used_between_rounds(ability_play):
    run, game = ability_play()
    state, looks = game.state, []

    def resting():
        looks.append(game.keys[:])
        return {**state(), "between_rounds": len(looks) < 4}

    game.state = resting
    assert run.do(PHOENIX) is None
    assert game.keys == ["2"] and looks[3] == []


@pytest.mark.parametrize("change", [{"name": "Other"}, {"modifier": 1}])
def test_an_ability_without_a_plain_key_is_left_alone(ability_play, change):
    run, game = ability_play()
    game.slot["modifier"] = change.get("modifier", 0)
    assert run.do({**PHOENIX, "name": change.get("name", "Phoenix")}) is None
    assert game.keys == []


@pytest.mark.parametrize("focused", [True, False])
def test_a_repeated_ability_is_only_used_while_the_game_has_focus(ability_play, monkeypatch, focused):
    run, game = ability_play([{**PHOENIX, "repeat": True}])
    monkeypatch.setattr(window, "is_focused", lambda: focused)
    game.end_after = 6
    assert run.run() == "victory"
    assert game.keys == (["2", "2"] if focused else [])


class MenuGame(FakeGame):
    """A FakeGame that also names the menu on screen and the end screen's summary."""

    def __init__(self, cash, **kwargs):
        super().__init__(cash, **kwargs)
        self.menu_name = None  # what menu() names: None in play
        self.paused = False
        self.screen_after = None  # state() calls after which the victory screen shows
        self.summary = {"screen": "VictoryUI", "final_round": 39, "monkey_money": 120, "freeplay": False}

    def state(self):
        if self.screen_after is not None:
            self.screen_after -= 1
            if self.screen_after <= 0:
                self.menu_name = "VictoryUI"
        return {**super().state(), "lives": 100, "round_running": True, "paused": self.paused}

    def menu(self):
        return {"name": self.menu_name, "stack": [], "transitioning": False, "lock": 0, "in_game": True, "scene": None}

    def end_summary(self):
        return self.summary if self.menu_name in runner.END_SCREENS else None


@pytest.fixture
def menu_play(play, monkeypatch):
    """Like `play`, on a MenuGame wired to `inputs`."""

    def build(steps):
        run, fake = play(0, steps)
        game = MenuGame(0)
        for name in ("press", "click", "tap"):
            monkeypatch.setattr(inputs, name, getattr(game, name))
        run.game = run.actions.game = game
        return run, game

    return build


def test_won_alone_does_not_end_the_match_but_the_victory_screen_does(menu_play):
    run, game = menu_play([])
    game.won = True  # stays set through freeplay
    game.screen_after = 5
    assert run.run() == "victory"
    assert game.screen_after <= 0
    assert run.summary["monkey_money"] == 120


def test_the_defeat_screen_ends_the_match(menu_play):
    run, game = menu_play([{"do": "wait", "round": 99}])
    game.menu_name = "DefeatUI"
    assert run.run() == "defeat"


def test_the_pause_menu_is_not_a_stall(menu_play, monkeypatch):
    monkeypatch.setattr(runner, "STALL_SECONDS", -1)
    run, game = menu_play([])
    game.paused, game.menu_name = True, runner.PAUSE_SCREEN
    game.screen_after = 6  # then the victory screen replaces the pause menu
    assert run.run() == "victory"
    assert run.stalls == 0 and game.clicks == []


def test_a_pause_menu_left_open_is_closed_once_then_the_match_is_stuck(menu_play, monkeypatch):
    monkeypatch.setattr(runner, "PAUSE_LIMIT", -1)
    run, game = menu_play([])
    game.paused, game.menu_name = True, runner.PAUSE_SCREEN
    assert run.run() == "stuck"
    assert game.keys == [runner.RESUME_KEY] and game.clicks == []


def test_a_level_up_is_clicked_away_at_once_and_counted_once(menu_play, monkeypatch):
    run, game = menu_play([])
    game.paused, game.menu_name = True, "LevelUpUI"
    click = inputs.click

    def click_twice_to_close(*args, **kwargs):
        click(*args, **kwargs)
        if len(game.clicks) == 3:  # the first look's two clicks came too early
            game.paused, game.menu_name, game.screen_after = False, None, 2

    monkeypatch.setattr(inputs, "click", click_twice_to_close)
    assert run.run() == "victory"
    assert len(game.clicks) == 4 and run.level_ups == 1 and run.stalls == 0


def test_the_knowledge_screen_after_a_level_up_is_cleared_and_not_counted_again(menu_play, monkeypatch):
    run, game = menu_play([])
    shown = ["LevelUpUI", "LevelUpKnowledgeUnlockUI", "LevelUpMonkeyMoneyUI", None]
    game.paused, game.menu_name = True, shown.pop(0)
    click = inputs.click

    def next_screen(*args, **kwargs):
        click(*args, **kwargs)
        if len(game.clicks) % 2 == 0 and shown:
            game.menu_name = shown.pop(0)
            if not shown:
                game.paused, game.screen_after = False, 2

    monkeypatch.setattr(inputs, "click", next_screen)
    assert run.run() == "victory"
    assert len(game.clicks) == 6 and run.level_ups == 1


def test_a_level_up_over_the_end_of_a_won_match_is_clicked_away(menu_play, monkeypatch):
    run, game = menu_play([])
    game.won, game.menu_name = True, "LevelUpUI"
    click = inputs.click

    def close(*args, **kwargs):
        click(*args, **kwargs)
        game.menu_name = "VictoryUI"

    monkeypatch.setattr(inputs, "click", close)
    assert run.run() == "victory" and run.level_ups == 1


def test_a_running_round_whose_cash_moves_is_not_stalled(menu_play, monkeypatch):
    monkeypatch.setattr(runner, "STALL_SECONDS", 0.5)
    run, game = menu_play([])
    ticks = iter(range(1000))
    monkeypatch.setattr(runner.time, "perf_counter", lambda: next(ticks) * 0.3)
    original = game.state

    def earning():
        game.cash += 5
        return original()

    game.state = earning
    game.screen_after = 8
    assert run.run() == "victory"
    assert game.clicks == []


def test_a_menu_reader_that_stays_unreadable_falls_back_to_the_flags(menu_play, monkeypatch):
    monkeypatch.setattr(runner, "ENDING_GRACE", -1)
    run, game = menu_play([{"do": "wait", "round": 99}])
    game.menu = lambda: None
    game.lost = True
    assert run.run() == "defeat"
    assert run.summary is None


@pytest.mark.parametrize(("wanted", "ours", "moves"), [(True, True, True), (True, False, False), (False, True, False)])
def test_the_cursor_only_idles_in_a_match_when_nobody_uses_it(play, monkeypatch, wanted, ours, moves):
    run, _ = play(0, [{"do": "start"}])
    run.idle_moves = wanted
    waits = []
    monkeypatch.setattr(runner.rand, "chance", lambda share: True)
    monkeypatch.setattr(inputs, "mouse_is_ours", lambda: ours)
    monkeypatch.setattr(inputs, "idle", lambda seconds: waits.append("idle"))
    monkeypatch.setattr(inputs, "sleep", lambda seconds: waits.append("sleep"))
    run.rest()
    assert waits == ["idle" if moves else "sleep"]


# -- bananas ------------------------------------------------------------------


def banana(number, x=0.0, left=20.0):
    """A banana worth $20 at world position (x, 0)."""
    return {"id": number, "tower": 1, "cash": 20.0, "seconds_left": left, "position": (x, 0.0)}


@pytest.fixture
def farm(play, monkeypatch):
    """Build (run, ground, visited): moving over a banana in `ground` picks up all within `reach`."""

    def build(*found, reach=10):
        run, game = play(0, [{"do": "start"}])
        run.collect = True
        ground, visited = list(found), []

        def move(fx, fy):
            x = camera.fraction_to_world(fx, fy)[0]
            visited.append(round(x))
            ground[:] = [one for one in ground if abs(one["position"][0] - x) > reach]

        game.bananas = lambda: list(ground)
        monkeypatch.setattr(window, "to_screen", lambda point: (point["fx"], point["fy"]))
        monkeypatch.setattr(window, "near", lambda point, spread: point)
        monkeypatch.setattr(inputs, "mouse_is_ours", lambda: True)
        monkeypatch.setattr(inputs, "move", move)
        return run, ground, visited

    return build


def test_bananas_are_collected_nearest_next_starting_with_the_most_urgent(farm):
    run, ground, visited = farm(banana(1, 100), banana(2, 0, left=3), banana(3, 5), banana(4, 40))
    run.rest()
    assert visited == [0, 40, 100]  # the third went with the second
    assert ground == [] and run.collected == 80


def test_a_few_fresh_bananas_can_wait(farm):
    run, ground, visited = farm(banana(1), banana(2, 50))
    run.rest()
    assert visited == [] and len(ground) == 2


def test_a_banana_out_of_reach_is_tried_once(farm):
    run, _, visited = farm(banana(1, left=2), reach=-1)
    run.rest()
    run.rest()
    assert visited == [0] and run.collected == 0


def test_bananas_are_left_alone_when_switched_off_or_a_hand_has_the_mouse(farm, monkeypatch):
    run, _, visited = farm(banana(1, left=2))
    run.collect = False
    run.rest()
    run.collect = True
    monkeypatch.setattr(inputs, "mouse_is_ours", lambda: False)
    run.rest()
    assert visited == []


def test_tabbing_out_ends_the_trip_and_the_banana_is_tried_again(farm, monkeypatch):
    run, _, _ = farm(banana(1, left=2))

    def move(*_):
        raise inputs.HandsOff

    monkeypatch.setattr(inputs, "move", move)
    run.rest()
    assert run.tried == set()


def test_a_banana_in_the_corner_does_not_send_the_cursor_into_it():
    corner = {**banana(1), "position": camera.fraction_to_world(0.0, 0.0)}
    assert min(bananas.spot(corner).values()) == bananas.MARGIN


def test_a_match_is_measured_while_it_is_watched(menu_play):
    run, game = menu_play([])
    game.screen_after = 6
    state, lives = game.state, iter([100, 100, 93])
    game.state = lambda: {**state(), "lives": next(lives, 93)}
    game.towers = lambda: [{"id": 1, "base": "Druid"}]
    game.tower_stats = lambda: {1: {"damage": 50.0}}
    assert run.run() == "victory"
    found = run.trial.report()
    assert found["leaks"] == [[1, 7]] and found["damage"] == {"Druid": 50}


def test_the_cursor_rests_in_the_middle_of_the_farms(farm, monkeypatch):
    run, _, _ = farm()
    run.strategy.towers.update({name: {"type": "farm"} for name in "abc"})
    moves, cursor = [], [{"fx": 0.9, "fy": 0.9}]
    monkeypatch.setattr(inputs, "move", lambda *at: moves.append(at))
    monkeypatch.setattr(window, "cursor_point", lambda: cursor[0])
    run.placed = {"a": {"fx": 0.2, "fy": 0.6}, "b": {"fx": 0.4, "fy": 0.8}}
    assert run.farm_centre() is None
    run.placed["c"] = {"fx": 0.4, "fy": 0.6}
    assert run.farm_centre() == pytest.approx({"fx": 0.3, "fy": 0.7})
    run.park(run.farm_centre())
    cursor[0] = {"fx": 0.31, "fy": 0.7}
    run.park(run.farm_centre())
    assert len(moves) == 1


def test_a_wait_for_bloons_ends_when_enough_are_on_the_track_or_the_round_is_over(play):
    run, game = play(0, [])
    shown = iter([[], [{"name": "LeadCamo"}], [{"name": "LeadCamo"}, {"name": "Red"}, {"name": "LeadCamo"}]])
    game.bloons = lambda: next(shown)
    assert run.step_wait({"do": "wait", "bloon": "LeadCamo", "count": 2}) is None
    assert next(shown, "all read") == "all read"

    def nothing():
        game.round = 2
        return []

    game.bloons = nothing
    assert run.step_wait({"do": "wait", "bloon": "LeadCamo"}) is None


def test_the_match_is_looked_at_more_often_while_an_ability_repeats(ability_play, monkeypatch):
    run, game = ability_play([{**PHOENIX, "repeat": True}])
    waits = []
    monkeypatch.setattr(run, "rest", waits.append)
    game.end_after = 6
    assert run.run() == "victory"
    assert waits and set(waits) == {runner.CLOSE_DELAY}


def test_a_repeated_ability_can_be_stopped(ability_play):
    run, game = ability_play([{**PHOENIX, "repeat": True}, {**PHOENIX, "stop": True}])
    game.end_after = 6
    assert run.run() == "victory"
    assert game.keys == []
