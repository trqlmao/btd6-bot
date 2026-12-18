"""Menu routes and window point conversion."""

import math

import pytest

from btd6_bot.game import window
from btd6_bot.rules import maps

MEADOW = maps.KNOWN["monkey_meadow"]


def test_menu_path_always_enters_the_category_from_another_tab():
    for _ in range(200):
        path = maps.menu_path(MEADOW, "easy", "deflation")
        assert path[0] is maps.PLAY
        assert path[-4:] == [
            maps.TABS["beginner"],
            maps.TILES[0],
            maps.DIFFICULTIES["easy"],
            maps.MODE_SLOTS["top_middle"],
        ]
        browsed = path[1:-4]
        assert 1 <= len(browsed) <= 4
        assert maps.TABS["beginner"] not in browsed


def test_menu_path_flips_to_the_maps_page():
    path = maps.menu_path({"category": "expert", "page": 2, "slot": 4}, "hard", "chimps")
    assert path[-6:-3] == [maps.TABS["expert"]] * 3
    assert path[-3:] == [maps.TILES[4], maps.DIFFICULTIES["hard"], maps.MODE_SLOTS["bottom_right"]]


def test_modes_belong_to_a_difficulty():
    assert maps.mode_button("medium", "standard") is maps.MODE_SLOTS["standard"]
    with pytest.raises(ValueError, match="no mode"):
        maps.mode_button("easy", "chimps")
    with pytest.raises(ValueError, match="unknown difficulty"):
        maps.mode_button("brutal", "standard")


@pytest.mark.parametrize(
    "location",
    [
        {"category": "secret", "page": 0, "slot": 0},
        {"category": "expert", "page": -1, "slot": 0},
        {"category": "expert", "page": 0, "slot": 6},
    ],
)
def test_bad_map_locations_are_explained(location):
    assert maps.location_problem(location)
    assert maps.location_problem(MEADOW) is None


def test_end_buttons():
    assert maps.end_buttons("victory") == [maps.VICTORY_NEXT, maps.VICTORY_HOME]
    assert maps.end_buttons("defeat") == [maps.DEFEAT_HOME]


def test_buttons_carry_their_own_click_scatter():
    assert maps.PLAY["spread"] > 0
    assert maps.TILES[0]["spread"] > maps.TABS["beginner"]["spread"]


def test_points_convert_both_ways(game_window):
    assert window.to_screen({"fx": 0.5, "fy": 0.5}) == (900, 500)
    assert window.to_fraction(900, 500) == {"fx": 0.5, "fy": 0.5}


def test_near_stays_within_the_spread(game_window):
    point = {"fx": 0.5, "fy": 0.5}
    assert window.near(point, 0) is point
    for _ in range(500):
        x, y = window.to_screen(window.near(point, 0.05))
        assert math.hypot(x - 900, y - 500) <= 0.05 * 900 + 1


def test_near_never_leaves_the_window(game_window):
    for _ in range(500):
        scattered = window.near({"fx": 0.0, "fy": 1.0}, 0.2)
        assert window.EDGE <= scattered["fx"] <= 1 - window.EDGE
        assert window.EDGE <= scattered["fy"] <= 1 - window.EDGE


WANTED = {"map": "monkey_meadow", "difficulty": "easy", "mode": "deflation"}


def test_a_loaded_match_is_compared_by_the_games_own_names():
    assert maps.mismatch(WANTED, {"map": "MonkeyMeadow", "difficulty": "Easy", "mode": "Deflation"}) is None
    wrong = maps.mismatch(WANTED, {"map": "ThreeMinesAround", "difficulty": "Hard", "mode": "Impoppable"})
    assert wrong == (
        "map is ThreeMinesAround, not monkey_meadow, difficulty is Hard, not easy, mode is Impoppable, not deflation"
    )


def test_a_mode_whose_game_name_is_unknown_is_not_checked():
    wanted = {"map": "monkey_meadow", "difficulty": "hard", "mode": "half_cash"}
    assert maps.mismatch(wanted, {"map": "MonkeyMeadow", "difficulty": "Hard", "mode": "Whatever"}) is None


def test_a_map_may_go_by_another_name_in_the_game():
    loaded = {"map": "Tutorial", "difficulty": "Easy", "mode": "Deflation"}
    assert maps.mismatch(WANTED, loaded) is None
    castle = {"map": "dark_castle", "difficulty": "easy", "mode": "deflation"}
    assert maps.mismatch(castle, {**loaded, "map": "DarkCastle"}) is None
    assert maps.mismatch(castle, {**loaded, "map": "Castle2"}) == "map is Castle2, not dark_castle"
    assert maps.mismatch(castle, {**loaded, "map": "Castle2"}, game_name="Castle2") is None


def test_map_locations_come_from_the_games_list():
    listed = [["Tutorial", 0, False]] + [[f"Map{i}", 0, False] for i in range(6)] + [["Logs", 3, True]]
    found = maps.from_game(listed)
    assert found["monkey_meadow"] == {"category": "beginner", "page": 0, "slot": 0, "game_name": "Tutorial"}
    assert found["map5"]["page"] == 1 and found["map5"]["slot"] == 0
    assert found["logs"]["category"] == "expert"
    assert maps.key_for("EndOfTheRoad") == "end_of_the_road"


PAGES = {0: 5, 1: 5, 2: 4, 3: 3}


def test_measured_tile_centres():
    assert (maps.TILES[0]["fx"] * 2560, maps.TILES[0]["fy"] * 1440) == pytest.approx((714, 350))
    assert (maps.TILES[5]["fx"] * 2560, maps.TILES[5]["fy"] * 1440) == pytest.approx((1845, 760))
    assert maps.end_buttons("defeat") == [maps.DEFEAT_HOME]


def test_the_open_tab_flips_its_page_and_wraps():
    assert maps.page_after(("tab", 0), 0, 4, PAGES) == (0, 0)
    assert maps.page_after(("tab", 1), 0, 4, PAGES) == (1, 0)


def test_arrows_cross_tabs_both_ways():
    assert maps.page_after(("arrow", "left"), 0, 0, PAGES) == (3, 2)
    assert maps.page_after(("arrow", "right"), 3, 2, PAGES) == (0, 0)
    assert maps.page_after(("arrow", "left"), 0, 0, {}) is None


@pytest.mark.parametrize(
    ("start", "target", "clicks"),
    [((0, 0), (0, 0), 0), ((0, 0), (3, 2), 1), ((0, 3), (0, 1), 2), ((1, 2), (0, 2), 3), ((0, 4), (0, 0), 1)],
)
def test_page_route_takes_the_fewest_clicks(start, target, clicks):
    route = maps.page_route(start, target, PAGES)
    assert len(route) == clicks
    here = start
    for move, there in route:
        assert maps.page_after(move, *here, PAGES) == there
        here = there
    assert here == target


def test_page_route_without_counts_uses_tabs_only():
    route = maps.page_route((0, 3), (0, 1), {})
    assert all(move[0] == "tab" for move, _ in route)
    assert route[-1][1] == (0, 1)


def test_game_names_match_bot_names():
    assert maps.is_map("monkey_meadow", "Tutorial")
    assert not maps.is_map("monkey_meadow", None)
    assert maps.is_named("chimps", "Clicks") and maps.is_named("easy", "Easy")
    assert maps.page_counts([["A", 0, False]] * 7 + [["B", 3, False]]) == {0: 2, 3: 1}
