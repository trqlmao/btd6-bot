"""Walking a strategy with the cash its rounds bring."""

import pytest

from btd6_bot.rules import budget, modes

NAMES = [[f"{path}{tier}" for tier in range(1, 6)] for path in "abc"]
TABLES = {name: {"tower": 200, "paths": [[100, 200, 300, 4000, 50000]] * 3, "names": NAMES}
          for name in ("DartMonkey", "NinjaMonkey", "BananaFarm", "MonkeyVillage")}  # fmt: skip
DECLARED = {
    "dart": {"type": "dart", "upgrades": "0-2-0"},
    "ninja": {"type": "ninja", "upgrades": "0-0-0"},
    "farm": {"type": "farm", "upgrades": "0-0-0"},
    "village": {"type": "village", "upgrades": "0-0-1"},
}
INCOME = dict.fromkeys(range(1, 11), 100)
# As the game had them in December 2026, cut down to a few modes.
MODES = {
    "Easy": [
        {"kind": "StartingCashModModel", "changeBase": 650.0, "addition": 0.0, "multiplier": 0.0},
        {"kind": "SellMultiplierModModel", "multiplier": 0.0, "addition": 0.699999988079071},
        {"kind": "GlobalCostModModel", "multiplier": 0.8500000238418579},
        {"kind": "EndRoundModModel", "round": 40},
    ],
    "Hard": [
        {"kind": "StartingCashModModel", "changeBase": 650.0, "addition": 0.0, "multiplier": 0.0},
        {"kind": "SellMultiplierModModel", "multiplier": 0.0, "addition": 0.699999988079071},
        {"kind": "GlobalCostModModel", "multiplier": 1.0800000429153442},
        {"kind": "GlobalSpeedModModel", "multiplier": 1.25, "addition": 0.0},
        {"kind": "StartingRoundModModel", "round": 3},
        {"kind": "EndRoundModModel", "round": 80},
    ],
    "Deflation": [
        {"kind": "LockTowerModModel", "towerToLock": "BananaFarm"},
        {"kind": "ModifyAllCashModModel", "multiplier": 0.0},
        {"kind": "StartingCashModModel", "changeBase": 20000.0, "addition": 0.0, "multiplier": 0.0},
        {"kind": "StartingRoundModModel", "round": 31},
        {"kind": "EndRoundModModel", "round": 60},
    ],
    "HalfCash": [
        {"kind": "StartingCashModModel", "changeBase": 0.0, "addition": 0.0, "multiplier": 0.5},
        {"kind": "ModifyAllCashModModel", "multiplier": 0.5},
    ],
    "Impoppable": [
        {"kind": "StartingRoundModModel", "round": 6},
        {"kind": "GlobalCostModModel", "multiplier": 1.1200000047683716},
        {"kind": "EndRoundModModel", "round": 100},
    ],
    "Clicks": [
        {"kind": "LockTowerModModel", "towerToLock": "BananaFarm"},
        {"kind": "StartingRoundModModel", "round": 6},
        {"kind": "SellMultiplierModModel", "multiplier": 0.0, "addition": 0.0},
        {"kind": "DisableMonkeyKnowledgeModModel"},
        {"kind": "EndRoundModModel", "round": 100},
    ],
}


def node(kind, **values):
    return {"class": kind, "values": values, "children": {}}


def tree(*nodes, **values):
    return {"class": "TowerModel", "values": values, "children": {"behaviors": list(nodes)}}


FARM = tree(node("CashModel", minimum=20.0, bonusMultiplier=0.0), node("EmissionsPerRoundFilterModel", count=4))
BANK = tree(
    node("CashModel", minimum=45.0), node("EmissionsPerRoundFilterModel", count=4), node("BankModel", capacity=9500.0)
)
VILLAGE = tree(
    node("DiscountZoneModel", discountMultiplier=0.1, stackName="major", stackLimit=1, tierCap=3), range=40.0
)
MODELS = {"BananaFarm": FARM, "BananaFarm-030": BANK, "MonkeyVillage": tree(range=40.0), "MonkeyVillage-001": VILLAGE}


def check(steps, cash=650, effects=(), **more):
    setup = {**modes.START, "cash": cash, "sell": 0.7, **more.pop("setup", {})}
    return budget.check(steps, budget.Walk(DECLARED, TABLES, effects, setup, INCOME, MODELS.get, **more))


def test_what_is_bought_in_time_is_listed_with_the_cash_left():
    found = check([{"do": "buy", "tower": "dart"}, {"do": "wait", "round": 3}, {"do": "place", "tower": "ninja"}])
    assert found["problems"] == []
    assert [(row["what"], row["round"], row["left"]) for row in found["bought"]] == [
        ("dart", 1, 450), ("dart 0-2-0", 1, 150), ("ninja", 3, 150),
    ]  # fmt: skip


def test_what_comes_too_early_names_the_round_it_could_be_bought_in():
    found = check([{"do": "buy", "tower": "dart"}, {"do": "place", "tower": "ninja"}])
    assert found["problems"] == [{"what": "ninja", "round": 1, "cost": 200, "cash": 150, "affordable_at": 2}]
    never = check([{"do": "place", "tower": "dart"}, {"do": "upgrade", "tower": "dart", "to": "0-0-5"}])
    assert never["problems"][0]["affordable_at"] is None


def test_a_tower_that_was_not_bought_is_not_upgraded():
    found = check([{"do": "buy", "tower": "dart"}], cash=100)
    assert [row["what"] for row in found["problems"]] == ["dart"]


def test_waiting_for_cash_passes_rounds_and_may_never_end():
    found = check([{"do": "wait", "cash": 800}, {"do": "wait", "cash": 99_999}])
    assert found["round"] == 11 and found["cash_left"] == 1650
    assert found["problems"][0]["what"] == "waiting for $99,999"


def test_a_limited_discount_is_used_once():
    effects = [{"kind": "TowerDiscount", "knowledge": "first", "towers": ["DartMonkey", "NinjaMonkey"], "charges": 1,
                "subtraction": 50, "multiplier": None}]  # fmt: skip
    found = check([{"do": "place", "tower": "dart"}, {"do": "place", "tower": "ninja"}], effects=effects)
    assert [row["cost"] for row in found["bought"]] == [150, 200]


def test_what_is_locked_cannot_be_bought_at_any_price():
    found = check([{"do": "buy", "tower": "dart"}], locked={"b2"})
    assert found["problems"][0]["cost"] is None
    found = check([{"do": "place", "tower": "farm"}], setup={"locked": ["BananaFarm"]})
    assert found["problems"][0]["cost"] is None and found["bought"] == []


def test_farms_pay_every_round_after_they_are_bought():
    steps = [{"do": "place", "tower": "farm"}, {"do": "wait", "round": 3}]
    assert check(steps)["cash_left"] == 650 - 200 + 2 * (100 + 4 * 20)
    assert check(steps, setup={"income": 0.5})["cash_left"] == 650 - 200 + 2 * (100 + 2 * 20)


def test_a_bank_is_not_counted_and_named():
    found = check([{"do": "place", "tower": "farm"}, {"do": "upgrade", "tower": "farm", "to": "0-3-0"},
                   {"do": "wait", "round": 2}], cash=800)  # fmt: skip
    assert found["cash_left"] == 800 - 200 - 600 + 100 and "banks" in found["notes"][0]


def test_a_village_makes_its_neighbours_cheaper_but_not_itself():
    steps = [{"do": "buy", "tower": "village"}, {"do": "buy", "tower": "dart"}]
    near = check(steps, cash=2000, places={"village": (0, 0), "dart": (30, 0)})
    assert [row["cost"] for row in near["bought"]] == [200, 100, 180, 270]
    far = check(steps, cash=2000, places={"village": (0, 0), "dart": (50, 0)})
    assert [row["cost"] for row in far["bought"]] == [200, 100, 200, 300]


def test_a_sold_tower_brings_back_its_share_and_stops_earning():
    steps = [{"do": "place", "tower": "farm"}, {"do": "sell", "tower": "farm"}, {"do": "wait", "round": 2}]
    assert check(steps)["cash_left"] == 450 + 140 + 100


def test_obstacles_get_dearer_one_after_the_other():
    steps = [{"do": "remove", "obstacle": "A"}, {"do": "remove", "obstacle": "B"}, {"do": "remove", "obstacle": "C"}]
    found = check(steps, obstacles={name: {"cost": 100, "cost_step": 50} for name in "AB"})
    assert [row["cost"] for row in found["bought"]] == [100, 150]
    assert "no known price" in found["notes"][0]


@pytest.mark.parametrize(
    ("difficulty", "mode", "expected"),
    [
        ("easy", "standard", {"cash": 650, "first": 1, "last": 40, "price": 0.85, "sell": 0.7, "income": 1}),
        ("easy", "deflation", {"cash": 20_000, "first": 31, "last": 60, "income": 0, "locked": ["BananaFarm"]}),
        ("hard", "half_cash", {"cash": 325, "first": 3, "last": 80, "income": 0.5, "speed": 1.25}),
        ("hard", "impoppable", {"first": 6, "last": 100, "price": 1.2, "knowledge": True}),
        ("hard", "chimps", {"first": 6, "last": 100, "price": 1.08, "sell": 0, "knowledge": False}),
    ],
)
def test_a_mode_changes_what_its_difficulty_sets(difficulty, mode, expected):
    setup = modes.setup_of(MODES, difficulty, mode)
    assert {key: setup[key] for key in expected} == expected
