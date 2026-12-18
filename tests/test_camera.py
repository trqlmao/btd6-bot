"""rules.camera: world units against window fractions."""

import pytest

from btd6_bot.rules import camera

# (pixel x, pixel y) of a 2560x1440 client -> world point, measured in the game.
MEASURED = [((1280, 720), (23.16, 0.16)), ((1800, 300), (95.72, -67.51)), ((900, 470), (-29.86, -40.12))]
WIDTH, HEIGHT = 2560, 1440


@pytest.mark.parametrize(("pixel", "world"), MEASURED)
def test_fractions_map_to_the_measured_world_points(pixel, world):
    wx, wy = camera.fraction_to_world(pixel[0] / WIDTH, pixel[1] / HEIGHT)
    assert wx == pytest.approx(world[0], abs=0.5) and wy == pytest.approx(world[1], abs=0.5)


def test_the_two_directions_are_inverse():
    fx, fy = camera.world_to_fraction(*camera.fraction_to_world(0.3, 0.7))
    assert (fx, fy) == pytest.approx((0.3, 0.7))


def test_to_point_gives_a_position_dict():
    point = camera.to_point(23.16, 0.16)
    assert point["fx"] == pytest.approx(0.5, abs=0.002) and point["fy"] == pytest.approx(0.5, abs=0.002)
