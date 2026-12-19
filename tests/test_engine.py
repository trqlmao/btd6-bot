"""The engine's loop and what it learns, with the planning and the matches made up."""

import contextlib

import pytest

from btd6_bot.app import engine
from btd6_bot.app.control import ControlError
from btd6_bot.rules import book


def trial(last, leaks=()):
    return {"last_round": last, "leaks": [list(leak) for leak in leaks], "lives_lost": sum(n for _, n in leaks)}


def test_a_round_that_leaked_is_planned_stronger_and_one_not_reached_is_not_judged():
    found = book.new()
    book.learn(found, {1: 2.0, 2: 1.1, 3: 0.4}, trial(2, [(2, 50)]), False, 900, "plan")
    assert book.targets(found) == {1: book.FIRST_TARGET, 2: round(1.1 * book.STRONGER, 3)}


def test_the_round_it_died_in_counts_as_leaked():
    found = book.new()
    book.learn(found, {5: 1.0}, trial(5), False, 900, "plan")
    assert book.targets(found)[5] > 1.0


def test_after_a_win_plans_get_cheaper_but_stay_above_what_failed():
    found = book.new()
    book.learn(found, {1: 0.5, 2: 1.0}, trial(2, [(2, 100)]), False, 900, "a")
    book.learn(found, {1: 0.5, 2: 2.0}, trial(2), True, 1000, "b")
    aims = book.targets(found)
    assert aims[1] < 0.5 and 1.0 < aims[2] < 2.0


def test_a_win_beats_a_loss_and_a_cheap_win_a_dear_one():
    found = book.new()
    assert book.learn(found, {1: 1.0}, trial(1), False, 100, "lost")
    assert book.learn(found, {1: 1.0}, trial(1), True, 900, "dear")
    assert book.learn(found, {1: 1.0}, trial(1), True, 500, "cheap")
    assert not book.learn(found, {1: 1.0}, trial(1), True, 700, "middling")
    assert found["best"]["plan"] == "cheap" and len(found["attempts"]) == 4


def test_another_scale_drops_what_was_learned_but_keeps_the_best_plan():
    old = {"version": -1, "rounds": {"1": {"held": 1.0}}, "attempts": [1], "best": {"won": True}}
    assert book.opened(old) == {**book.new(), "attempts": [1], "best": {"won": True}}


class Player:
    """Loses until a plan is strong enough for round 3, then wins."""

    made = []

    def __init__(self, cfg, game):
        self.count, self.results, self.strategy = 0, {"all": 0}, None


@pytest.fixture
def world(monkeypatch):
    plans, put_back = [], []

    def make(game, cfg, name, difficulty, mode, targets, ground, enough):
        strength = targets.get(3, 1.0)
        plans.append((strength, enough))
        return {"buys": [{"cost": round(strength * 1000)}], "strengths": {1: 1.0, 3: strength}}

    def play(player):
        player.count += 1
        won = plans[-1][0] >= 2.0
        return {"result": "victory" if won else "defeat", "trial": trial(3, [] if won else [(3, 100)])}

    class Controller:
        cfg = {}
        running = staticmethod(lambda: False)
        attach = staticmethod(lambda: type("Game", (), {"state": lambda self: None})())

    monkeypatch.setattr(engine, "driving", contextlib.nullcontext)
    monkeypatch.setattr(engine, "play", play)
    monkeypatch.setattr(engine, "ground_of", lambda *_: {})
    monkeypatch.setattr(engine.session, "Session", Player)
    monkeypatch.setattr(engine.strategy, "load", lambda name: name)
    monkeypatch.setattr(engine.settings, "map_entry", lambda *_: {})
    monkeypatch.setattr(engine.views, "make_strategy", make)
    monkeypatch.setattr(engine.views, "copy_made", lambda *_: plans[-1][0])
    monkeypatch.setattr(engine.views, "put_back", lambda cfg, name, at, plan: put_back.append(plan))
    return Controller, plans, put_back


def test_it_learns_until_it_wins_then_makes_the_win_cheaper(world):
    controller, plans, put_back = world
    found = engine.run(controller, "a_map", "hard", "standard", attempts=4)
    strengths = [strength for strength, _ in plans]
    assert strengths[:3] == [1.0, 1.5, 2.25] and 1.5 < strengths[3] < 2.25
    assert plans[0][1] == engine.SPEND_ALL and plans[3][1] == engine.maker.ENOUGH
    assert found["best"]["won"] and put_back == [found["best"]["plan"]]


def test_it_goes_on_where_it_stopped(world):
    controller, plans, _ = world
    engine.run(controller, "a_map", "hard", "standard", attempts=1)
    engine.run(controller, "a_map", "hard", "standard", attempts=1)
    assert [strength for strength, _ in plans] == [1.0, 1.5]
    assert engine.solves()[0] == {"map": "a_map", "difficulty": "hard", "mode": "standard", "attempts": 2,
                                  "won": False, "last_round": 3, "cost": 1000}  # fmt: skip


def test_it_stops_when_no_match_was_finished(world, monkeypatch):
    controller, plans, _ = world
    monkeypatch.setattr(engine, "play", lambda player: None)
    assert engine.run(controller, "a_map", "hard", "standard")["attempts"] == [] and len(plans) == 1


def test_a_mode_that_cannot_be_planned_is_refused():
    with pytest.raises(ControlError):
        engine.check("a_map", "hard", "double_hp_moabs")
