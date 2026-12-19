"""What the simulator in `sim/` reads and prints: a map, its rounds and many defences as lines of numbers.

The format is described at the top of sim/src/main.rs. Pure: app.simulate
starts the program.
"""

import math
from itertools import pairwise

from . import damage, maker, terrain

SPAN = 10.0  # world units of track around its target that one shot can spread over
BLIMPS, CERAMICS = "Moabs", "Ceramic"  # tags of damage bonuses
FAR = 1e9


def world_lines(tracks, rounds, bloons, speed, first, last):
    """Return the lines for a map and its rounds `first` to `last`.

    `tracks` is terrain()["tracks"], `rounds` one set of round_spawns(),
    `bloons` is bloon_models(base=True), `speed` what the difficulty makes of theirs.
    """
    index = {bloon_id: number for number, bloon_id in enumerate(bloons)}
    lines = [f"span {SPAN}"]
    for bloon_id, bloon in bloons.items():
        children = " ".join(str(index[child]) for child in bloon["children"] if child in index)
        lines.append(f"bloon {bloon['health']} {bloon['speed'] * speed} {int(bloon['camo'])} {bloon['properties']} "
                     f"{int(bloon['moab'])} {int('Ceramic' in bloon_id)} {children}")  # fmt: skip
    lines += [f"path {sum(math.dist(a, b) for a, b in pairwise(track))}" for track in tracks]
    lines += [f"group {number} {index[bloon_id]} {count} {start} {end}"
              for number in range(first, last + 1)
              for bloon_id, count, start, end in rounds[number - 1] if bloon_id in index]  # fmt: skip
    return lines


def sight(now, position, reach, through_walls):
    """Return the stretches of track seen from `position` as [(path, from, to)] in distance along it."""
    found = []
    for path, track in enumerate(now["tracks"]):
        at, begun = 0.0, None
        for a, b in pairwise(track):
            length, middle = math.dist(a, b), ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            seen = math.dist(middle, position) <= reach and (through_walls or terrain.sees(now, position, middle))
            if seen and begun is None:
                begun = at
            elif not seen and begun is not None:
                found.append((path, begun, at))
                begun = None
            at += length
        if begun is not None:
            found.append((path, begun, at))
    return found


def weapon_lines(entry, aid):
    """Return the lines of one weapon (see damage.weapon) with what villages add (see Maker.aid)."""
    speed, sees, pops_all = aid
    lines = [f"weapon {1 / (entry['shots_per_second'] * speed)} {int(entry['sees_camo'] or sees)}"]
    for hit in entry["hits"]:
        if hit["damage"] < damage.INSTANT:
            targets = min(max(round(hit["pierce"] * hit["count"] * hit["times"]), 1), 10_000)
            lines.append(f"hit {hit['damage']} {hit['bonus'].get(BLIMPS, 0)} {hit['bonus'].get(CERAMICS, 0)} {targets} "
                         f"{0 if pops_all else hit['immune']} {hit['every'] or 0}")  # fmt: skip
    return lines


def plan_lines(now, teams, seen):
    """Return the lines of one defence, given as {round: team} with teams as Maker.team.

    `seen` keeps what sight() found between calls.
    """
    spans = {}  # (tower, what it is then) -> [first round, last round, lines]
    for number, team in sorted(teams.items()):
        for tower in team:
            build = maker.Maker.at_round(tower, number)
            if "support" in build or not build["weapons"]:
                continue
            aid = maker.Maker.aid(team, tower["position"])
            key = (tower["id"], id(build), aid)
            if key in spans and spans[key][1] == number - 1:
                spans[key][1] = number
                continue
            where = (tower["position"], min(build["reach"], FAR), build["through_walls"] or build["reach"] > 1000)
            if where not in seen:
                seen[where] = [f"sees {path} {a} {b}" for path, a, b in sight(now, *where)]
            lines = [line for entry in build["weapons"] for line in weapon_lines(entry, aid)]
            spans[(*key, number) if key in spans else key] = [number, number, [*seen[where], *lines]]
    return ["plan", *(line for first, last, lines in spans.values() for line in (f"unit {first} {last}", *lines))]


def results(text):
    """Return what the simulator printed: per plan {round: lives lost}."""
    return [
        {int(number): float(lost) for number, lost in (pair.split(":") for pair in line.split())}
        for line in text.splitlines()
    ]
