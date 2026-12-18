"""Buying logic, driven by a fake game instead of real input."""

from conftest import SAFE, UPGRADE_COST, is_near, spot

from btd6_farm import inputs
from btd6_farm.actions import Actions


def test_place_reports_the_cost(make_game):
    game = make_game(1000)
    actions = Actions(game, SAFE)
    target, cost = actions.place("druid", spot(0))
    assert cost == 400
    assert is_near(target, spot(0))
    assert game.cash == 600
    assert actions.spent == {"druid": 400}


def test_place_gives_up_on_a_blocked_spot_after_three_tries(make_game):
    game = make_game(1000, blocked=[spot(0)])
    assert Actions(game, SAFE).place("druid", spot(0)) == (None, 0)
    assert game.cash == 1000


def test_place_does_not_retry_when_the_tower_is_unaffordable(make_game, monkeypatch):
    game = make_game(100)
    pressed = []
    monkeypatch.setattr(inputs, "press", pressed.append)
    assert Actions(game, SAFE).place("druid", spot(0), price=400) == (None, 0)
    assert pressed == []


def test_upgrade_buys_exactly_what_is_wanted(make_game):
    game = make_game(10_000)
    assert Actions(game, SAFE).upgrade("druid", [2, 0, 3]) == [2, 0, 3]
    assert sorted(game.upgrades) == sorted([","] * 2 + ["/"] * 3)


def test_upgrade_skips_a_locked_path_and_finishes_the_other(make_game):
    game = make_game(10_000)
    game.locked = {"/"}
    assert Actions(game, SAFE).upgrade("druid", [2, 0, 5]) == [2, 0, 0]


def test_upgrade_stops_when_the_cash_runs_out(make_game):
    game = make_game(600)
    actions = Actions(game, SAFE)
    assert sum(actions.upgrade("druid", [2, 0, 5])) == 2
    assert game.cash == 100
    assert actions.spent == {"druid": 500}


def test_spend_goes_on_until_nothing_is_affordable(make_game):
    game = make_game(2000)
    Actions(game, SAFE).spend("druid", "2-0-5", [spot(i) for i in range(6)])
    assert game.cash < UPGRADE_COST
    assert all(key == "g" for key, _ in game.placed)


def test_spend_skips_a_blocked_spot_and_keeps_unused_ones(make_game):
    game = make_game(1300, blocked=[spot(0)])
    queue = [spot(i) for i in range(6)]
    Actions(game, SAFE).spend("druid", "0-0-0", queue)
    assert len(game.placed) == 3
    assert not any(is_near(point, spot(0)) for _, point in game.placed)
    assert len(queue) == 2  # one blocked, three used


def test_leftover_cash_buys_a_cheaper_upgrade_on_another_path(make_game):
    """An ace at 2-0-5 prices: nothing asked for is affordable, but one middle tier is."""
    game = make_game(400 + 150)
    game.costs = {",": 600, ".": 100, "/": 600}
    Actions(game, SAFE).spend("druid", "2-0-5", [spot(0), spot(1)])
    assert game.upgrades == ["."]
    assert game.cash == 50


def test_leftover_cash_is_only_offered_to_the_last_towers(make_game, monkeypatch):
    game = make_game(6 * 400)
    offered = []
    actions = Actions(game, SAFE)
    monkeypatch.setattr(actions, "upgrade_at", lambda kind, target, wanted: offered.append(wanted))
    actions.spend("druid", "0-0-0", [spot(i) for i in range(6)])
    assert offered.count([5, 5, 5]) == 3


def test_sell_and_retarget_use_the_bound_keys(make_game):
    game = make_game(0)
    actions = Actions(game, SAFE)
    actions.sell(spot(0))
    actions.retarget(spot(1), 3)
    assert game.keys == ["backspace", "tab", "tab", "tab"]
