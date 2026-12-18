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


def test_new_account_views_raise_when_unreadable():
    game = Reads()
    for call in (views.account_progress, views.lifetime_stats, views.events, views.screen, views.match_view,
                 views.medal_details):  # fmt: skip
        with pytest.raises(ControlError):
            call(game)
    with pytest.raises(ControlError):
        views.saved_games(game, {"strategy": "none"})


def test_saves_on_the_bot_map_are_marked_overwritten(monkeypatch):
    class Plan:
        map = "monkey_meadow"

    monkeypatch.setattr(views.strategy, "load", lambda key: Plan)
    game = Reads(saved_games=[
        {"map": "Tutorial", "difficulty": "Easy", "mode": "Standard", "round": 5, "won": False},
        {"map": "MonkeyMeadow", "difficulty": "Hard", "mode": "Chimps", "round": 9, "won": True},
        {"map": "InTheLoop", "difficulty": "Easy", "mode": "Standard", "round": 1, "won": False},
        {"map": None, "difficulty": None, "mode": None, "round": None, "won": None},
    ])  # fmt: skip
    marked = [save["overwritten"] for save in views.saved_games(game, {"strategy": "x", "maps": {}})]
    assert marked == [True, True, False, False]


def test_progress_and_events_become_plain_data():
    import datetime

    due = datetime.datetime(2026, 1, 2, 3, 4, tzinfo=datetime.UTC)
    game = Reads(
        progress={"trophies": 3, "paragons_purchased": {"Druid", "Ace"}, "tower_skins": None},
        events={"collection": {}, "daily_reward": {"index": 2, "next": due}, "bosses": None, "quests": 1},
    )
    assert views.account_progress(game)["paragons_purchased"] == ["Ace", "Druid"]
    assert views.events(game)["daily_reward"] == {"index": 2, "next": "2026-01-02T03:04:00+00:00"}


def test_screen_names_the_menu_or_the_match():
    menu = {"name": "MainMenuUi", "in_game": False, "transitioning": False}
    assert views.screen_name(Reads(menu=menu)) == "MainMenuUi"
    assert views.screen_name(Reads(menu={**menu, "name": None, "in_game": True})) == "in a match"
    assert views.screen_name(Reads()) is None
    assert views.screen(Reads(menu=menu, selection={"map": "Tutorial"}))["selection"] == {"map": "Tutorial"}


def test_medal_details_follow_the_names_given():
    detail = {"times": 1, "best_round": 40, "no_save": True}
    game = Reads(medal_details={"A": {"Easy": {"Standard": detail}}, "B": {"Hard": {"Chimps": detail}}})
    rows = views.medal_details(game, ["B", "Missing"])
    assert rows == [{"map": "B", "difficulty": "Hard", "mode": "Chimps", **detail}]
    assert len(views.medal_details(game)) == 2


def test_account_pages_paint_the_new_views(monkeypatch):
    from btd6_bot.app import pages

    monkeypatch.setattr(views.strategy, "load", lambda key: (_ for _ in ()).throw(views.strategy.Invalid("none")))
    game = Reads(
        saved_games=[{"map": "InTheLoop", "difficulty": "Easy", "mode": "Standard", "round": None, "won": True}],
        progress={"veteran_rank": 2, "veteran_xp": None, "knowledge_points": 5, "trophies": 10,
                  "lifetime_trophies": None, "paragons_purchased": {"Druid"}, "unlock_progress": {"Mermonkey": 9}},
        stats={"bloonsPopped": 1_000, "gamesPlayed": None},
        events={"collection": {"Totem": {"collected": 4, "rewarded_for": None}},
                "daily_reward": {"index": None, "next": None}},
        medals={"InTheLoop": {"Easy": {"Standard": 1}}},
        medal_details={"InTheLoop": {"Easy": {"Standard": {"times": 1, "best_round": None, "no_save": False}}}},
    )  # fmt: skip
    pages.saves_page(game, {"strategy": "x"})
    pages.progress_page(game)
    pages.stats_page(game)
    pages.events_page(game)
    pages.medals_page(game)
    with pytest.raises(ControlError):
        pages.stats_page(Reads())
