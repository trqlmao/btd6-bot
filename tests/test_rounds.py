"""Round income and hero levels."""

import pytest

from btd6_bot.rules import rounds

INCOME = ([(50, 1.0), (60, 0.5), (85, 0.2)], 0.1)
CASH = {"Red": 1, "Blue": 2, "Ceramic": 95}


def test_income_steps_follow_the_income_set():
    assert rounds.income_multiplier(1, INCOME) == 1.0
    assert rounds.income_multiplier(50, INCOME) == 1.0
    assert rounds.income_multiplier(51, INCOME) == 0.5
    assert rounds.income_multiplier(85, INCOME) == 0.2
    assert rounds.income_multiplier(200, INCOME) == 0.1


def test_a_round_pays_its_pops_and_a_bonus():
    assert rounds.round_income(1, [("Red", 20)], CASH, INCOME) == {"pops": 20, "bonus": 101, "total": 121}
    assert rounds.round_income(55, [("Ceramic", 2)], CASH, INCOME)["pops"] == 95


def test_the_income_table_runs_a_total_and_can_halve():
    round_set = [[("Red", 20)], [("Blue", 10)]]
    rows = rounds.income_table(round_set, CASH, INCOME)
    assert [row["running"] for row in rows] == [121, 243]
    assert rounds.income_table(round_set, CASH, INCOME, cash_factor=0.5)[0]["total"] == 60


def test_round_xp_formula():
    assert rounds.round_xp(1) == 40
    assert rounds.round_xp(20) == 420
    assert rounds.round_xp(21) == 460
    assert rounds.round_xp(50) == 1620
    assert rounds.round_xp(51) == 1710


def test_xp_multipliers_and_freeplay():
    assert rounds.xp_for_round(1, 40, "expert") == pytest.approx(52)
    assert rounds.xp_for_round(1, 40, "beginner", 0.1) == pytest.approx(44)
    assert rounds.xp_for_round(41, 40) == pytest.approx(rounds.round_xp(41) * 0.3)
    assert rounds.xp_for_round(101, 40) == pytest.approx(rounds.round_xp(101) * 0.1)


def test_hero_levels_come_from_the_running_total():
    progress = rounds.hero_progress([40, 60], 1, 3, 40)
    assert progress[0] == (1, 2, 40)
    assert rounds.level_rounds(progress) == {2: 1, 3: 2}
