"""Where towers fit, what blocks their sight, and where a farm grid goes."""

from pathlib import Path

import pytest

from btd6_bot.game import snapshot
from btd6_bot.rules import terrain

FARM = {"width": 30.0, "height": 30.0}
DART = {"radius": 6.0}
RECORDING = Path(__file__).parent / "snapshots" / "terrain.json.gz"


def box(left, top, right, bottom):
    return [(left, top), (right, top), (right, bottom), (left, bottom)]


def area(number, kind, corners, holes=(), disabled=False):
    return {"id": number, "type": kind, "points": corners, "holes": list(holes), "blocks_sight": False,
            "disabled": disabled}  # fmt: skip


def ground(*areas, blockers=(), removables=(), track=((-140, -100), (140, -100))):
    """A map of land with `areas` on top and a straight track."""
    return {"map": "Test", "areas": [area(1, "land", box(-150, -116, 150, 116)), *areas],
            "sight_blockers": list(blockers), "removables": list(removables), "tracks": [list(track)]}  # fmt: skip


def test_the_topmost_area_decides_and_holes_show_what_is_below():
    lake = area(2, "water", box(0, 0, 50, 50), holes=[box(20, 20, 30, 30)])
    found = ground(lake, area(3, "track", box(40, 40, 60, 60)), area(4, "ice", box(-50, 0, -10, 50), disabled=True))
    at = {point: terrain.ground_at(found["areas"], point) for point in [(5, 5), (25, 25), (45, 45), (-20, 20)]}
    assert list(at.values()) == ["water", "land", "track", "land"]
    assert terrain.ground_at(found["areas"], (500, 0)) is None


def test_a_tower_needs_the_right_ground_under_all_of_it():
    found = ground(area(2, "water", box(0, 0, 50, 50)))
    assert terrain.fits(found, (-7, 25), DART) and not terrain.fits(found, (-3, 25), DART)
    assert terrain.fits(found, (25, 25), DART, on=("water",)) and not terrain.fits(found, (25, 25), DART)


@pytest.mark.parametrize(
    ("size", "other", "distance", "overlaps"),
    [(DART, DART, 11, True), (DART, DART, 13, False), (DART, FARM, 20, True), (FARM, DART, 22, False),
     (FARM, FARM, 29, True), (FARM, FARM, 31, False)],
)  # fmt: skip
def test_footprints_overlap_by_shape(size, other, distance, overlaps):
    assert terrain.overlap((0, 0), size, (distance, 0), other) is overlaps
    assert terrain.fits(ground(), (0, 0), size, taken=[((distance, 0), other)]) is not overlaps


def test_an_obstacle_hides_track_until_it_is_removed():
    tree = {"area": 2, "position": (0, -70), "radius": 10}
    stump = {"name": "Tree", "cost": 500, "cost_step": 0, "position": (0, -70), "active": True,
             "clears_area": True, "areas": [2]}  # fmt: skip
    found = ground(area(2, "removable", box(-10, -80, 10, -60)), blockers=[tree], removables=[stump],
                   track=[(x, -100) for x in range(-60, 61, 5)])  # fmt: skip
    hidden = terrain.track_in_range(found, (0, -40), 80)
    assert 0 < hidden["blocked"] < hidden["reached"]
    assert terrain.track_in_range(found, (0, -40), 80, ignores_blockers=True)["blocked"] == 0
    cleared = terrain.without(found, [stump])
    assert terrain.track_in_range(cleared, (0, -40), 80) == {"reached": hidden["reached"], "blocked": 0}
    assert not terrain.fits(found, (0, -70), DART) and terrain.fits(cleared, (0, -70), DART)
    assert terrain.removal_cost(found["removables"]) == 500 and terrain.removal_cost(cleared["removables"]) == 0


def test_a_full_grid_is_found_away_from_the_track():
    found = terrain.farm_grid(ground(), FARM)
    spots = [found["centre"], *found["around"]]
    assert len(spots) == 9 and found["centre"][1] > 30
    assert all(terrain.on_window(spot) for spot in spots)
    for index, spot in enumerate(spots):
        assert terrain.fits(ground(), spot, FARM, taken=[(other, FARM) for other in spots[index + 1 :]])


def test_a_map_without_room_has_no_grid():
    assert terrain.farm_grid(ground(area(2, "unplaceable", box(-200, -200, 200, 200))), FARM) is None


def test_what_lies_under_an_obstacle_takes_its_place():
    pond = box(-10, -80, 10, -60)
    ice = {"name": "Ice", "cost": 500, "cost_step": 0, "position": (0, -70), "active": True,
           "clears_area": False, "areas": [3]}  # fmt: skip
    found = ground(area(3, "unplaceable", pond), removables=[ice])
    found["areas"].insert(0, area(2, "water", pond, disabled=True))
    assert terrain.ground_at(found["areas"], (0, -70)) == "unplaceable"
    assert terrain.ground_at(terrain.without(found, [ice])["areas"], (0, -70)) == "water"


def test_the_real_quiet_street_with_an_ice_patch_and_two_cars_removed():
    results = snapshot.load(RECORDING).results
    found = results["terrain"]
    standing = {tower["base"]: terrain.ground_at(found["areas"], tower["position"]) for tower in results["towers"]}
    # The player put a submarine where the upper ice was.
    assert standing == {"Psi": "land", "DartMonkey": "land", "MonkeySub": "water", "BombShooter": "land"}
    left = {one["name"]: one for one in found["removables"] if one["active"]}
    assert "RemovableIceTop" not in left and terrain.removal_cost(found["removables"]) == 500 + 3 * 250
    for name, below in [("RemovableIceBottom", "water"), ("RemovableCarC", "land")]:
        spot = left[name]["position"]
        assert terrain.ground_at(found["areas"], spot) == "unplaceable"
        assert terrain.ground_at(terrain.without(found, [left[name]])["areas"], spot) == below


def test_a_parked_car_hides_what_lies_left_of_the_real_bomb_shooter():
    results = snapshot.load(RECORDING).results
    found = results["terrain"]
    x, y = next(tower["position"] for tower in results["towers"] if tower["base"] == "BombShooter")
    behind = (x - 34, y)
    assert not terrain.sees(found, (x, y), behind)
    car = [one for one in found["removables"] if one["name"] == "RemovableCarA"]
    assert terrain.sees(terrain.without(found, car), (x, y), behind)
