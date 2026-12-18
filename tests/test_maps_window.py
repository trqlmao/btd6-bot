"""Menu routes and window point conversion."""

import math

import pytest

from btd6_farm import maps, window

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
