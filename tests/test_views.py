"""The shared views behind the menu pages and the MCP tools."""

import pytest

from btd6_bot.app import views
from btd6_bot.app.control import ControlError


class Reads:
    """A game whose readers return fixed data, or None when told to."""

    def __init__(self, **found):
        self.found = found

    def __getattr__(self, name):
        return lambda *args: self.found.get(name)


def test_unreadable_data_raises_a_message_for_the_user():
    game = Reads()
    for call in (views.paragon_rows, views.round_income, views.hero_names):
        with pytest.raises(ControlError):
            call(game)


def test_round_income_uses_the_chosen_set_and_half_cash():
    game = Reads(
        round_sets={"DefaultRoundSet": [[("Red", 10)]] * 3, "AlternateRoundSet": [[("Red", 20)]] * 3},
        income_sets={"DefaultIncomeSet": ([], 1.0)},
        bloon_cash={"Red": 1},
    )
    normal = views.round_income(game, "default", 1, 2)
    alternate = views.round_income(game, "abr", 1, 2, half_cash=True)
    assert [r["pops"] for r in normal] == [10, 10]
    assert alternate[0]["pops"] == 10 and alternate[0]["bonus"] == 50
    with pytest.raises(ControlError, match="Round set"):
        views.round_income(game, "weird")


def test_heroes_match_by_game_name_or_shown_name():
    game = Reads(hero_levels={"ObynGreenfoot": [100, 200], "Quincy": [100]})
    assert views.hero_levels(game, "obyn greenfoot")["hero"] == "ObynGreenfoot"
    assert views.hero_levels(game, "Quincy", difficulty="easy")["last_round"] == 40
    with pytest.raises(ControlError, match="Unknown hero"):
        views.hero_levels(game, "nobody")
    with pytest.raises(ControlError, match="Difficulty"):
        views.hero_levels(game, "quincy", difficulty="nightmare")


def test_paragon_degree_works_from_an_unread_price_given_by_hand():
    game = Reads()
    result = views.paragon_degree(game, "druid", "medium", spent=100_000, medium=400_000)
    assert result["price"] == 400_000 and result["degree"] >= 1
    assert "version" in result["rules"]
    with pytest.raises(ControlError):
        views.paragon_degree(game, "druid", "medium")


def test_paragon_rows_keep_only_catalogue_towers():
    game = Reads(
        paragons={"Druid": {"xp": 100, "owned": False, "cost": 1}, "Mystery": {"xp": 1, "owned": False, "cost": 1}},
        all_tower_xp={"Druid": 40},
    )
    rows = views.paragon_rows(game)
    assert [row["tower"] for row in rows] == ["Druid"] and rows[0]["missing"] == 60
