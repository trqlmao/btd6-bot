"""Edge cases of the pure rules: bad reads and odd input never reach the arithmetic."""

import pytest

from btd6_bot.rules import knowledge, paragon, progress, rounds

RULES = paragon.DEFAULT_RULES


def test_degree_lookup_matches_a_linear_scan():
    def linear(total):
        reached = 1
        for index, needed in enumerate(RULES["degrees"]):
            if total >= needed:
                reached = index + 1
        return reached

    for total in (0, 1, 1999, 2000, 2001, 50_000, 199_999, 200_000, 10**7):
        assert paragon.degree(RULES, total) == linear(total)


def test_rules_that_read_wrong_fall_back_to_the_defaults():
    assert paragon.usable_rules(None) is RULES
    assert paragon.usable_rules({**RULES, "pops_per_power": 0}) is RULES
    assert paragon.usable_rules({**RULES, "degrees": [0, 1]}) is RULES
    good = {**RULES, "max_pops": 1}
    assert paragon.usable_rules(good) is good


def test_a_zero_price_or_unknown_difficulty_is_refused():
    with pytest.raises(ValueError):
        paragon.power(RULES, 0)
    with pytest.raises(ValueError, match="difficulty"):
        paragon.price(1000, "nightmare")


def test_the_cash_a_plan_asks_for_is_enough():
    cost = paragon.price(450_000, "hard")
    wanted = 40
    plan = paragon.plan(RULES, cost, wanted)
    reached = paragon.power(RULES, cost, spent=plan["cash"])["total"] + plan["totems"] * paragon.TOTEM_POWER
    assert paragon.degree(RULES, reached) >= wanted


def test_an_unread_paragon_xp_counts_as_nothing():
    rows = paragon.account_status({"Druid": {"xp": None, "owned": False, "cost": 1}}, {"Druid": 5})
    assert rows[0]["missing"] == 0


def test_round_maths_at_the_edges():
    assert rounds.round_xp(0) == 0 and rounds.round_xp(-3) == 0
    table = [[("Red", 1)]] * 3
    rows = rounds.income_table(table, {"Red": 1}, ([], 1.0), first=0, last=0)
    assert rows == []
    assert len(rounds.income_table(table, {"Red": 1}, ([], 1.0), first=0)) == 3
    with pytest.raises(ValueError, match="map category"):
        rounds.xp_for_round(5, 40, "moon")


def test_a_discount_with_unread_charges_still_applies():
    effect = {"kind": "TowerDiscount", "knowledge": "K", "towers": ["Druid"], "multiplier": 0.1, "subtraction": 0}
    assert knowledge.tower_price(1000, "Druid", [effect], {"K": 3}) == 900
    assert knowledge.active({"enabled": True, "effects": None}) == []


def test_progress_tolerates_partial_reads_and_odd_settings():
    assert progress.missing_heroes({"prices": {"Adora": 5000}}) == [("Adora", 5000)]
    assert progress.money_goal("lots", None) is None
    assert progress.matches_left(0, 100, -5) is None
    assert progress.matches_left(0, 100, 30) == 4
    entries = [
        {"name": "a", "progress": 1, "goal": 0, "claimed": False, "coop": False},
        {"name": "b", "progress": 9, "goal": 10, "claimed": False, "coop": False},
        {"name": "c", "progress": 1, "goal": 10, "claimed": False, "coop": False},
    ]
    assert [a["name"] for a in progress.achievement_summary(entries)["closest"]] == ["b", "c", "a"]
