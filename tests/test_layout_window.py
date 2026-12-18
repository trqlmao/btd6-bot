import math

from btd6_farm import layout, window


def test_menu_path_always_enters_beginner_from_another_tab():
    for _ in range(200):
        path = layout.menu_path()
        assert path[0] is layout.PLAY
        assert path[-4:] == [layout.BEGINNER_TAB, layout.MONKEY_MEADOW, layout.EASY, layout.DEFLATION]
        browsed = path[1:-4]
        assert 1 <= len(browsed) <= 4
        assert all(tab in layout.OTHER_TABS for tab in browsed)


def test_end_buttons():
    assert layout.end_buttons("victory") == [layout.VICTORY_NEXT, layout.VICTORY_HOME]
    assert layout.end_buttons("defeat") == [layout.DEFEAT_HOME]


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


def test_buttons_carry_their_own_click_scatter():
    assert layout.PLAY["spread"] > 0
    assert layout.MONKEY_MEADOW["spread"] > layout.BEGINNER_TAB["spread"]
