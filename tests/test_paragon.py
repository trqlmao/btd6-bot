"""Paragon degree rules and account paragon progress."""

from btd6_bot.rules import paragon

RULES = paragon.DEFAULT_RULES


def test_the_degree_table_matches_the_games_known_values():
    degrees = RULES["degrees"]
    assert len(degrees) == 100
    assert degrees[:3] == [0, 2000, 2324]
    assert degrees[5] == 3408  # the game rounds where the wiki floors
    assert degrees[-1] == 200_000


def test_each_part_of_power_is_capped():
    parts = paragon.power(RULES, 600_000, tier5s=20, spent=10**9, pops=10**9, totems=3)
    assert parts["tier5"] == 50_000
    assert parts["money"] == 80_000
    assert parts["pops"] == 125_000
    assert parts["totems"] == 6000
    assert parts["total"] == 261_000


def test_cash_power_scales_with_the_paragon_price():
    cheap = paragon.power(RULES, 150_000, spent=150_000)
    dear = paragon.power(RULES, 600_000, spent=150_000)
    assert cheap["money"] == 20_000
    assert dear["money"] == 5000


def test_cash_earned_counts_like_pops():
    assert paragon.power(RULES, 500_000, cash_earned=4500)["pops"] == 100


def test_degree_from_power():
    assert paragon.degree(RULES, 0) == 1
    assert paragon.degree(RULES, 2000) == 2
    assert paragon.degree(RULES, 1999) == 1
    assert paragon.degree(RULES, 200_000) == 100


def test_price_follows_the_difficulty():
    assert paragon.price(150_000, "easy") == 127_500
    assert paragon.price(600_000, "hard") == 648_000
    assert paragon.price(900_000, "impoppable") == 1_080_000


def test_plan_fills_cash_then_totems():
    need = paragon.plan(RULES, 600_000, 100)
    assert need["needed"] == 200_000
    assert need["cash"] == 80_000 * 30
    assert need["totems"] == 60


def test_account_status_sorts_the_closest_first():
    rows = paragon.account_status(
        {
            "Druid": {"cost": 475_000, "xp": 750_000, "owned": False},
            "DartMonkey": {"cost": 150_000, "xp": 500_000, "owned": True},
            "MonkeyAce": {"cost": 900_000, "xp": 1_000_000, "owned": False},
        },
        {"Druid": 700_000, "MonkeyAce": 100_000},
    )
    assert [row["tower"] for row in rows] == ["Druid", "MonkeyAce", "DartMonkey"]
    assert rows[0]["missing"] == 50_000
