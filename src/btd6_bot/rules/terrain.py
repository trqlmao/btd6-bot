"""Where a tower fits on a map, what it sees of the track from there, and where a farm grid goes.

The ground comes from reader.Game.terrain(): areas lie on top of each
other in list order, so the last one that holds a point decides. Positions
are (x, y) in world units. A footprint is {"radius"} for a round tower or
{"width", "height"} for a square one such as a banana farm.
"""

import math
from itertools import pairwise

from . import camera

LAND = ("land",)
TOUCH = 0.3  # gap kept between footprints, in world units: about two pixels at 1440p
SAMPLE = 3.0  # distance between the points of a footprint that are checked
SEARCH_STEP = 3.0  # distance between the grid positions that are tried
GRID = 3  # farms per side, with the village or the xx5 farm in the middle
# Window fractions a tower may be placed in: clear of the shop and the bars at the edges.
PLACE_X = (0.03, 0.84)
PLACE_Y = (0.07, 0.95)


def inside(point, corners):
    """Tell whether `point` lies inside the polygon `corners`."""
    x, y = point
    odd = False
    for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1], strict=True):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            odd = not odd
    return odd


def touches_box(corners, position, reach):
    """Tell whether the box around the polygon `corners` comes within `reach` of `position`."""
    xs, ys = zip(*corners, strict=True)
    x, y = position
    return min(xs) - reach <= x <= max(xs) + reach and min(ys) - reach <= y <= max(ys) + reach


def ground_at(areas, point):
    """Return the type of the topmost area at `point`, or None off the map."""
    for area in reversed(areas):
        if area["disabled"] or not inside(point, area["points"]):
            continue
        if not any(inside(point, hole) for hole in area["holes"]):
            return area["type"]
    return None


def without(terrain, removed):
    """Return `terrain` as it is once the removables in `removed` (from terrain["removables"]) are gone.

    What lies under an obstacle, such as water under ice, is a disabled area
    of the same outline; the game switches it on.
    """
    gone = {area for one in removed for area in one["areas"]}
    obstacles = {area for one in terrain["removables"] for area in one["areas"]}
    hidden = [area for area in terrain["areas"] if area["disabled"] and area["id"] not in obstacles]
    areas = []
    for area in terrain["areas"]:
        if area["id"] not in gone:
            areas.append(area)
            continue
        for below in hidden:  # it takes the obstacle's place in the stack
            if below["points"] == area["points"]:
                areas.append({**below, "disabled": False})
    shown = {area["id"] for area in areas if not area["disabled"]}
    return {
        **terrain,
        "areas": [area for area in areas if not area["disabled"] or area["id"] not in shown],
        "sight_blockers": [one for one in terrain["sight_blockers"] if one["area"] not in gone],
        "removables": [one for one in terrain["removables"] if one not in removed],
    }


def footprint_points(position, footprint):
    """Return points all over a footprint at `position`, its edge included."""
    x, y = position
    if "radius" in footprint:
        radius = footprint["radius"]
        rings = max(1, math.ceil(radius / SAMPLE))
        points = [position]
        for ring in range(1, rings + 1):
            size = radius * ring / rings
            count = max(8, math.ceil(math.tau * size / SAMPLE))
            points += [
                (x + math.cos(math.tau * i / count) * size, y + math.sin(math.tau * i / count) * size)
                for i in range(count)
            ]
        return points
    across, down = (max(1, math.ceil(footprint[side] / SAMPLE)) for side in ("width", "height"))
    return [
        (x + footprint["width"] * (i / across - 0.5), y + footprint["height"] * (j / down - 0.5))
        for i in range(across + 1)
        for j in range(down + 1)
    ]


def overlap(position, footprint, other, other_footprint):
    """Tell whether two footprints overlap."""
    dx, dy = abs(position[0] - other[0]), abs(position[1] - other[1])
    if "radius" in footprint and "radius" in other_footprint:
        return math.hypot(dx, dy) < footprint["radius"] + other_footprint["radius"]
    if "radius" in other_footprint:
        footprint, other_footprint = other_footprint, footprint
    if "radius" in footprint:
        past_x = max(dx - other_footprint["width"] / 2, 0)
        past_y = max(dy - other_footprint["height"] / 2, 0)
        return math.hypot(past_x, past_y) < footprint["radius"]
    return (
        dx < (footprint["width"] + other_footprint["width"]) / 2
        and dy < (footprint["height"] + other_footprint["height"]) / 2
    )


def fits(terrain, position, footprint, taken=(), on=LAND):
    """Tell whether a tower fits at `position`, all of it on ground of the types `on`.

    `taken` is [(position, footprint)] of the towers already there. Stricter
    than the game, which lets a round tower hang over an edge by about a
    fifth of its radius: good for choosing a spot, not for judging one.
    """
    if any(overlap(position, footprint, other, size) for other, size in taken):
        return False
    reach = footprint.get("radius") or math.hypot(footprint["width"], footprint["height"]) / 2
    near = [area for area in terrain["areas"] if touches_box(area["points"], position, reach)]
    return all(ground_at(near, point) in on for point in footprint_points(position, footprint))


def over_map(fx, fy):
    """Tell whether a window point lies on the map, clear of the shop and the bars."""
    return PLACE_X[0] <= fx <= PLACE_X[1] and PLACE_Y[0] <= fy <= PLACE_Y[1]


def on_window(position):
    """Tell whether a tower at `position` can be clicked: in the window, clear of the shop and the bars."""
    return over_map(*camera.world_to_fraction(*position))


def sees(terrain, position, target):
    """Tell whether nothing on the map blocks the line from `position` to `target`.

    What the tower stands in, or the target, does not count.
    """
    (ax, ay), (bx, by) = position, target
    length = (bx - ax) ** 2 + (by - ay) ** 2
    for blocker in terrain["sight_blockers"]:
        centre, radius = blocker["position"], blocker["radius"]
        if math.dist(centre, position) <= radius or math.dist(centre, target) <= radius:
            continue
        share = ((centre[0] - ax) * (bx - ax) + (centre[1] - ay) * (by - ay)) / length if length else 0
        share = min(max(share, 0), 1)
        if math.dist(centre, (ax + share * (bx - ax), ay + share * (by - ay))) < radius:
            return False
    return True


def track_in_range(terrain, position, reach, ignores_blockers=False):
    """Return {"reached", "blocked"}: how much track lies within `reach` of `position`, and how much of it is hidden.

    Both are lengths in world units. `ignores_blockers` is for towers whose
    model says so, such as a mortar or a 5-0-0 wizard.
    """
    reached = blocked = 0.0
    for track in terrain["tracks"]:
        for start, end in pairwise(track):
            middle = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
            if math.dist(middle, position) > reach or ground_at(terrain["areas"], middle) is None:
                continue
            length = math.dist(start, end)
            reached += length
            if not ignores_blockers and not sees(terrain, position, middle):
                blocked += length
    return {"reached": reached, "blocked": blocked}


def removal_cost(removables):
    """Return what removing all of `removables` costs, one after the other, at listed prices."""
    return sum(one["cost"] for one in removables if one["active"])


def to_track(terrain, position):
    """Return the distance from `position` to the nearest track."""
    return min((math.dist(position, point) for track in terrain["tracks"] for point in track), default=math.inf)


def farm_grid(terrain, footprint, taken=(), on=LAND):
    """Return the best place for a grid of farms: {"centre", "around"}, or None if not even two fit together.

    A full grid is 3x3 with `centre` in the middle slot. Where the map has
    no room for one, the grid with the most slots around a centre that fits
    is taken. Of equal grids the one farthest from the track wins, which
    leaves the ground near it to towers that shoot.
    """
    (left, top), (right, bottom) = (camera.fraction_to_world(x, y) for x, y in zip(PLACE_X, PLACE_Y, strict=True))
    # Positions lie on a lattice with a whole number of steps per farm, so neighbouring grids share their checks.
    pitch = [footprint[side] + TOUCH for side in ("width", "height")]
    steps = [max(1, round(size / SEARCH_STEP)) for size in pitch]
    columns = int((right - left) * steps[0] / pitch[0]) + 1
    rows = int((bottom - top) * steps[1] / pitch[1]) + 1
    slots = [(i, j) for i in range(-(GRID // 2), GRID // 2 + 1) for j in range(-(GRID // 2), GRID // 2 + 1) if i or j]
    checked = {}

    def at(column, row):
        """Return the position of a lattice point."""
        return left + column * pitch[0] / steps[0], top + row * pitch[1] / steps[1]

    def free(column, row):
        """Return whether a farm fits at a lattice point, worked out once."""
        if (column, row) not in checked:
            position = at(column, row)
            checked[column, row] = on_window(position) and fits(terrain, position, footprint, taken, on)
        return checked[column, row]

    best, best_score = None, (0, 0.0)
    for column in range(columns):
        for row in range(rows):
            if not free(column, row):
                continue
            around = [(column + i * steps[0], row + j * steps[1]) for i, j in slots]
            around = [at(*spot) for spot in around if free(*spot)]
            if len(around) < max(best_score[0], 1):
                continue
            centre = at(column, row)
            score = (len(around), to_track(terrain, centre))
            if score > best_score:
                best, best_score = {"centre": centre, "around": around}, score
    return best
