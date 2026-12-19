"""Buying logic, driven by a fake game instead of real input."""

import pytest
from conftest import SAFE, UPGRADE_COST, FakeGame, is_near, spot

from btd6_bot.game import window
from btd6_bot.game.reader.match import STATUS_BUYABLE, STATUS_CLOSED, STATUS_TOO_EXPENSIVE
from btd6_bot.human import inputs
from btd6_bot.play.actions import Actions, point_key
from btd6_bot.rules import towers


def test_place_reports_the_cost(make_game):
    game = make_game(1000)
    actions = Actions(game, SAFE)
    target, cost = actions.place("druid", spot(0))
    assert cost == 400
    assert is_near(target, spot(0))
    assert game.cash == 600
    assert actions.spent == {"druid": 400}


def test_an_exact_placement_lands_on_the_spot_itself(make_game):
    game = make_game(1000)
    target, _ = Actions(game, SAFE).place("druid", spot(0), exact=True)
    assert target == spot(0)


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


def listed(top, middle, bottom):
    return {"tower": 400, "paths": [[top] * 5, [middle] * 5, [bottom] * 5]}


def test_with_prices_only_upgrades_within_reach_are_pressed(make_game):
    game = make_game(400 + 250)
    game.costs = {",": 600, ".": 100, "/": 600}
    game.listed = listed(600, 100, 600)
    Actions(game, SAFE).spend("druid", "2-0-5", [spot(0), spot(1)])
    assert game.upgrades == [".", "."]
    assert "," not in game.keys and "/" not in game.keys
    assert game.cash == 50


def test_with_prices_leftover_cash_reaches_every_tower(make_game):
    """Six towers, and the cash that remains fits the first one placed as well."""
    game = make_game(6 * 400 + 6 * 100)
    game.costs = {",": 5000, ".": 100, "/": 5000}
    game.listed = listed(5000, 100, 5000)
    Actions(game, SAFE).spend("druid", "0-0-0", [spot(i) for i in range(6)])
    assert game.upgrades == ["."] * 6 and game.cash == 0


def test_a_discount_the_price_list_does_not_know_is_still_used(make_game):
    game = make_game(400 + 90)
    game.costs = {",": 5000, ".": 90, "/": 5000}
    game.listed = listed(5000, 100, 5000)
    Actions(game, SAFE).spend("druid", "0-0-0", [spot(0)])
    assert game.upgrades == ["."] and game.cash == 0


def test_an_upgrade_refused_with_the_cash_there_is_not_tried_again(make_game):
    game = make_game(2 * 400 + 1000)
    game.locked = {"."}
    game.listed = listed(5000, 100, 5000)
    Actions(game, SAFE).spend("druid", "0-0-0", [spot(0), spot(1)])
    assert game.keys.count(".") == 1 and game.upgrades == []


def test_a_wrong_price_list_cannot_stall_the_buying(make_game):
    game = make_game(400 + 150)
    game.costs = {".": 400}
    game.listed = listed(5000, 100, 5000)
    Actions(game, SAFE).spend("druid", "0-0-0", [spot(0)])
    assert game.upgrades == [] and game.keys.count(".") == 1


def test_upgrades_stay_within_what_the_game_allows(make_game):
    game = make_game(400)
    game.listed = listed(10, 10, 10)
    actions = Actions(game, SAFE)
    assert actions.options("druid", [2, 0, 5]) == {}
    assert actions.options("druid", [1, 0, 5]) == {0: 10}
    assert set(actions.options("druid", [2, 0, 0])) == {0, 1, 2}
    assert set(actions.options("druid", [3, 2, 0])) == {0}
    assert actions.options("druid", [5, 2, 0]) == {}


def test_leftover_cash_is_only_offered_to_the_last_towers(make_game, monkeypatch):
    game = make_game(6 * 400)
    offered = []
    actions = Actions(game, SAFE)
    monkeypatch.setattr(actions, "upgrade_at", lambda kind, target, wanted, tiers=None: offered.append(wanted))
    actions.spend("druid", "0-0-0", [spot(i) for i in range(6)])
    assert offered.count([5, 5, 5]) == 3


def test_sell_and_retarget_use_the_bound_keys(make_game):
    game = make_game(0)
    actions = Actions(game, SAFE)
    actions.sell(spot(0))
    actions.retarget(spot(1), 3)
    assert game.keys == ["backspace", "tab", "tab", "tab"]


def targeting_game(make_game, presses_work=True):
    """Return (game, actions, where) with a druid whose targeting follows the target key."""
    game = make_game(0)
    modes = ["First", "Last", "Close", "Strong"]

    def towers_now():
        turns = game.keys.count("tab") if presses_work else 0
        return [{"id": 7, "target": modes[turns % 4], "position": (0.0, 0.0), "tiers": [0, 0, 0]}]

    game.towers, game.target_modes = towers_now, lambda: {7: modes}
    actions = Actions(game, SAFE)
    actions.ids[point_key(spot(0))] = 7
    return game, actions, spot(0)


def test_targeting_is_set_by_name(make_game):
    game, actions, where = targeting_game(make_game)
    assert actions.set_target(where, "Strong") and game.keys.count("tab") == 3
    assert actions.set_target(where, "Strong") and game.keys.count("tab") == 3  # already there
    assert actions.set_target(where, "First") and game.keys.count("tab") == 4
    assert not actions.set_target(where, "Elite") and game.keys.count("tab") == 4


def test_targeting_that_does_not_change_is_reported(make_game):
    _, actions, where = targeting_game(make_game, presses_work=False)
    assert not actions.set_target(where, "Close")


def named(top, middle, bottom):
    """A price table with upgrade names: path letter and tier, like "M1"."""
    table = listed(top, middle, bottom)
    table["names"] = [[f"{letter}{tier}" for tier in range(1, 6)] for letter in "TMB"]
    return table


def test_upgrade_discounts_are_in_the_match_prices_already(make_game):
    game = make_game(400)
    game.listed = named(5000, 200, 5000)
    game.knowledge_info = {
        "enabled": True,
        "effects": [{"knowledge": "Cheap", "kind": "UpgradeCost", "upgrade": "M1", "amount": 110, "percent": 0.0}],
    }
    assert Actions(game, SAFE).upgrade_price("druid", 1, 0) == 200


def test_upgrades_the_player_has_not_unlocked_are_never_pressed(make_game):
    game = make_game(400 + 1000)
    game.listed = named(100, 100, 100)
    game.unlocked = {"T1", "T2", "B1"}
    Actions(game, SAFE).spend("druid", "5-0-0", [spot(0)])
    assert "." not in game.keys
    assert game.upgrades.count(",") == 2


# -- with memory readers ------------------------------------------------------

KINDS = {"g": "druid", "a": "wizard", "d": "ninja"}  # FakeGame's tower hotkeys


class MemoryGame(FakeGame):
    """A FakeGame that also answers the in-match readers: towers, placement, selection and panel."""

    def __init__(self, cash, **kwargs):
        super().__init__(cash, **kwargs)
        self.towers_list = []  # what towers() returns
        self.hovers = []  # points the held tower was moved over
        self.invalid = 0  # how many hovers the game shows as invalid
        self.free = False  # placed towers cost nothing
        self.selected = None  # id of the selected tower
        self.wrong_selection = False  # the panel shows another tower
        self.statuses = None  # forced panel status per path, else from cash and cost

    def towers(self):
        return [dict(tower, tiers=list(tower["tiers"]), position=(0.0, 0.0)) for tower in self.towers_list]

    def placement(self):
        if not self.held:
            return {"holding": False, "tower": None, "valid": None}
        return {"holding": True, "tower": KINDS[self.held], "valid": len(self.hovers) > self.invalid}

    def selected_tower(self):
        tower_id = self.selected + 100 if self.wrong_selection and self.selected is not None else self.selected
        paths = []
        for path, key in enumerate(towers.UPGRADE_KEYS):
            cost = self.costs.get(key, UPGRADE_COST)
            status = STATUS_BUYABLE if self.cash >= cost and key not in self.locked else STATUS_TOO_EXPENSIVE
            paths.append({"title": key, "cost": cost, "status": self.statuses[path] if self.statuses else status})
        return {"id": tower_id, "panel": {"showing": tower_id is not None, "paths": paths, "sell_text": None}}

    def hover(self, x, y):
        self.hovers.append((x, y))

    def press(self, key):
        if key in KINDS and self.held:
            self.held = None  # pressing the hotkey again puts the held tower back
            return
        before = len(self.upgrades)
        super().press(key)
        if len(self.upgrades) > before and self.selected is not None:
            path = towers.UPGRADE_KEYS.index(key)
            self.towers_list[self.selected]["tiers"][path] += 1

    def click(self, point, delay=0.0, spread=None):
        held, cash, count = self.held, self.cash, len(self.placed)
        super().click(point, delay, spread)
        if len(self.placed) > count:
            if self.free:
                self.cash = cash
            self.towers_list.append(
                {"id": len(self.towers_list), "base": towers.game_id(KINDS[held]), "tiers": [0, 0, 0]}
            )
            self.selected = None
            return
        found = [
            tower["id"] for tower, (_, where) in zip(self.towers_list, self.placed, strict=False) if where is point
        ]
        self.selected = found[0] if found else None


@pytest.fixture
def memory_game(make_game, monkeypatch):
    """Build a MemoryGame wired to `inputs`, with hovering recorded instead of moving the mouse."""

    def build(cash, **kwargs):
        make_game(cash)  # patches the rest of inputs and the settle time
        game = MemoryGame(cash, **kwargs)
        for name in ("press", "click", "tap"):
            monkeypatch.setattr(inputs, name, getattr(game, name))
        monkeypatch.setattr(inputs, "move", game.hover)
        monkeypatch.setattr(window, "to_screen", lambda point: (point["fx"], point["fy"]))
        return game

    return build


def test_an_invalid_spot_is_skipped_without_a_click(memory_game):
    game = memory_game(1000)
    game.invalid = 1
    target, cost = Actions(game, SAFE).place("druid", spot(0))
    assert target and cost == 400
    assert len(game.hovers) == 2 and len(game.clicks) == 1
    assert game.keys.count("g") == 1  # the tower stayed held between tries


def test_a_free_tower_is_confirmed_by_the_tower_list(memory_game):
    game = memory_game(1000)
    game.free = True
    actions = Actions(game, SAFE)
    target, cost = actions.place("druid", spot(0))
    assert target and cost == 0
    assert game.cash == 1000 and len(game.towers_list) == 1
    assert actions.spent == {}
    assert len(game.clicks) == 1


def test_no_upgrade_is_pressed_on_the_wrong_selection(memory_game):
    game = memory_game(5000)
    actions = Actions(game, SAFE)
    target, _ = actions.place("druid", spot(0))
    game.wrong_selection = True
    assert actions.upgrade_at("druid", target, [2, 0, 0]) == [0, 0, 0]
    assert game.upgrades == []


def test_the_panel_decides_which_path_is_pressed(memory_game):
    game = memory_game(5000)
    actions = Actions(game, SAFE)
    target, _ = actions.place("druid", spot(0))
    game.statuses = [STATUS_TOO_EXPENSIVE, STATUS_BUYABLE, STATUS_CLOSED]
    tiers = [0, 0, 0]
    assert actions.upgrade_at("druid", target, [1, 1, 1], tiers) == [0, 1, 0]
    assert game.upgrades == ["."] and tiers == [0, 1, 0]
    assert game.towers_list[0]["tiers"] == [0, 1, 0]


def test_leftover_cash_follows_the_panel(memory_game):
    game = memory_game(400 + 3 * UPGRADE_COST + 10)
    Actions(game, SAFE).spend("druid", "0-0-0", [spot(0)])
    assert len(game.upgrades) == 3
    assert game.cash == 10


ZONE = {"tower": 99, "position": (0.0, 0.0), "range": 40, "discount": 0.1, "stack": "shop", "stack_limit": 1,
        "highest_tier": 3}  # fmt: skip


def priced_game(memory_game, cash):
    """Return a game whose price list matches what it charges: 300, 170 and 90 per upgrade."""
    game = memory_game(cash)
    game.costs = {",": 300, ".": 170, "/": 90}
    game.listed = named(300, 170, 90)
    return game


def test_leftover_cash_buys_the_upgrades_that_leave_the_least(memory_game):
    game = priced_game(memory_game, 400 + 520)
    Actions(game, SAFE).spend("druid", "0-0-0", [spot(0)])
    assert sorted(game.upgrades) == [".", ".", "/", "/"] and game.cash == 0  # dearest first would leave 50


def test_cash_that_comes_in_while_buying_does_not_start_another_plan(memory_game, monkeypatch):
    game = priced_game(memory_game, 400 + 520)
    press = inputs.press

    def press_and_earn(key):
        press(key)
        if key in towers.UPGRADE_KEYS:
            game.cash += 100  # a farm pays out

    monkeypatch.setattr(inputs, "press", press_and_earn)
    Actions(game, SAFE).spend("druid", "0-0-0", [spot(0)])
    assert len(game.upgrades) == 4 and game.cash == 400


def test_the_panels_take_over_when_the_plan_does_not_hold(memory_game):
    game = priced_game(memory_game, 400 + 520)
    game.costs["/"] = 150  # dearer than listed
    Actions(game, SAFE).spend("druid", "0-0-0", [spot(0)])
    assert game.cash < 150 and game.upgrades


def test_village_discounts_count_for_the_towers_in_reach(memory_game):
    game = priced_game(memory_game, 1000)
    actions = Actions(game, SAFE)
    actions.place("druid", spot(0))
    assert actions.village_share(0, 1) == 0.0  # the zones cannot be read
    game.discount_zones = lambda: [ZONE]
    assert actions.village_share(0, 3) == 0.1 and actions.village_share(0, 4) == 0.0
    assert actions.village_share(None, 1) == 0.0
    assert actions.upgrade_price("druid", 0, 0, 0.1) == 270 and actions.upgrade_price("druid", 0, 0) == 300


def test_a_discounted_price_is_not_taken_for_a_tower_without_the_discount(memory_game):
    game = priced_game(memory_game, 1000)
    game.discount_zones = lambda: [ZONE]
    game.costs[","] = 270
    actions = Actions(game, SAFE)
    target, _ = actions.place("druid", spot(0))
    assert actions.upgrade_at("druid", target, [1, 0, 0], [0, 0, 0]) == [1, 0, 0]
    assert actions.upgrade_price("druid", 0, 0, 0.1) == 270 and actions.upgrade_price("druid", 0, 0) == 300


def test_the_safe_click_varies_but_keeps_off_towers_and_buttons(make_game):
    from btd6_bot.rules import camera

    safe = {"fx": 0.5, "fy": 0.5}
    game = make_game(0)
    tower = (0.52, 0.5)
    game.towers = lambda: [{"position": camera.fraction_to_world(*tower)}]
    spots = [Actions(game, safe).empty_spot() for _ in range(200)]
    assert len({found["fx"] for found in spots}) > 50
    for found in spots:
        assert abs(found["fx"] - safe["fx"]) * 1600 <= 0.05 * 900 + 1 and abs(found["fy"] - safe["fy"]) <= 0.051
        away = ((found["fx"] - tower[0]) ** 2 * (16 / 9) ** 2 + (found["fy"] - tower[1]) ** 2) ** 0.5
        assert found == safe or away >= 0.07 - 1e-6


def test_the_recorded_safe_spot_is_used_when_nothing_better_is_known(make_game):
    game = make_game(0)
    assert Actions(game, SAFE).empty_spot() == SAFE  # the towers cannot be read
    game.towers = list
    assert Actions(game, {"fx": 0.95, "fy": 0.5}).empty_spot() == {"fx": 0.95, "fy": 0.5}  # off the map


@pytest.mark.parametrize(("cursor", "moves"), [({"fx": 0.9, "fy": 0.95}, 1), (None, 1), ({"fx": 0.4, "fy": 0.5}, 0)])
def test_the_cursor_leaves_the_shop_before_a_tower_is_picked_up(make_game, monkeypatch, cursor, moves):
    game, order = make_game(1000), []
    monkeypatch.setattr(window, "cursor_point", lambda: cursor)
    monkeypatch.setattr(inputs, "move", lambda *_: order.append("move"))
    press = inputs.press
    monkeypatch.setattr(inputs, "press", lambda key: (order.append("press"), press(key)))
    Actions(game, SAFE).place("druid", spot(0))
    assert order[: moves + 1] == ["move"] * moves + ["press"]
