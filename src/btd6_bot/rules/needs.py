"""Which rounds need camo detection, lead popping and the like.

Rounds are [[(bloon id, count), ...] per round] as reader.Game.round_sets()
gives them, and bloons are reader.Game.bloon_models(). What comes out of a
bloon counts too: a DDT is a lead and a black at once.
"""

from .damage import IMMUNITIES


def inside(bloon_id, bloons, seen=None):
    """Return the ids of a bloon and everything that can come out of it."""
    seen = set() if seen is None else seen
    if bloon_id not in seen and bloon_id in bloons:
        seen.add(bloon_id)
        for child in bloons[bloon_id]["children"]:
            inside(child, bloons, seen)
    return seen


def traits(bloon):
    """Return the set of traits of one bloon that a defence has to answer."""
    found = {name for name, bits in IMMUNITIES.items() if bloon["properties"] & bits}
    found |= {name for name in ("camo", "regrow", "fortified", "moab") if bloon[name]}
    if {"camo", "lead"} <= found:
        found.add("camo_lead")  # needs one tower that answers both
    return found


def by_round(rounds, bloons, first=1, last=None):
    """Return [{"round", "traits", "unknown"}] for rounds `first` to `last`.

    "unknown" lists bloons that the game's bloon list does not have.
    """
    rows = []
    for number, groups in enumerate(rounds[:last], 1):
        if number < first:
            continue
        sent = {bloon for bloon, _ in groups}
        held = set().union(*(inside(bloon, bloons) for bloon in sent))
        found = set().union(*(traits(bloons[bloon]) for bloon in held))
        rows.append({"round": number, "traits": sorted(found), "unknown": sorted(sent - set(bloons))})
    return rows


def rounds_with(rows):
    """Return {trait: [rounds it comes in]}, the earliest trait first."""
    found = {}
    for row in rows:
        for trait in row["traits"]:
            found.setdefault(trait, []).append(row["round"])
    return found


def spans(numbers):
    """Shorten sorted round numbers: [1, 2, 3, 7] to "1-3, 7"."""
    runs = []
    for number in numbers:
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return ", ".join(str(low) if low == high else f"{low}-{high}" for low, high in runs)
