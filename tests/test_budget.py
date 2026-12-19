"""Walking a strategy with the cash its rounds bring."""

import pytest

from btd6_bot.rules import budget

NAMES = [[f"{path}{tier}" for tier in range(1, 6)] for path in "abc"]
TABLES = {name: {"tower": 200, "paths": [[100, 200, 300, 4000, 50000]] * 3, "names": NAMES}
          for name in ("DartMonkey", "NinjaMonkey", "BananaFarm")}  # fmt: skip
DECLARED = {
    "dart": {"type": "dart", "upgrades": "0-2-0"},
    "ninja": {"type": "ninja", "upgrades": "0-0-0"},
    "farm": {"type": "farm", "upgrades": "0-0-0"},
}
INCOME = dict.fromkeys(range(1, 11), 100)


def check(steps, cash=650, effects=(), locked=()):
    return budget.check(steps, DECLARED, TABLES, effects, cash, INCOME, 1, locked)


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


def test_locked_upgrades_and_uncounted_cash_are_named():
    found = check([{"do": "buy", "tower": "dart"}, {"do": "wait", "round": 5}, {"do": "place", "tower": "farm"},
                   {"do": "spend"}], locked={"b2"})  # fmt: skip
    assert found["problems"][0]["cost"] is None
    assert found["cash_left"] == 0 and len(found["notes"]) == 2


@pytest.mark.parametrize(
    ("mode", "cash", "rounds"),
    [("standard", 850, (1, 40)), ("deflation", 20_200, (31, 60)), ("half_cash", 525, (1, 40))],
)
def test_what_a_match_starts_with(mode, cash, rounds):
    more_cash = [{"kind": "StartingCash", "addition": 200.0}]
    assert budget.starting_cash(mode, more_cash) == cash  # 850 and 20,200 were seen in the game
    assert budget.rounds_of("easy", mode) == rounds
