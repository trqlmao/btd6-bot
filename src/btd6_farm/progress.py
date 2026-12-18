"""Account progress: heroes still to buy, medals, and the monkey money goal.

Inputs come from mem.Game.heroes() and mem.Game.medals() as plain data, so
everything here is pure and tested without the game:

    heroes = {"owned": {"Quincy", ...}, "prices": {"Adora": 5000, ...}, "selected": "Psi"}
    medals = {"Tutorial": {"Easy": {"Deflation": 88, "Standard": 3}, ...}, ...}

A medal is a single-player mode completed at least once. Co-op medals are
not counted.
"""

import re

# Single-player modes that give a medal, by the game's own names. CHIMPS is "Clicks".
MEDAL_MODES = {
    "Easy": ["Standard", "PrimaryOnly", "Deflation"],
    "Medium": ["Standard", "MilitaryOnly", "Apopalypse", "Reverse"],
    "Hard": ["Standard", "MagicOnly", "DoubleMoabHealth", "HalfCash", "AlternateBloonsRounds", "Impoppable", "Clicks"],
}
MEDALS_PER_MAP = sum(len(modes) for modes in MEDAL_MODES.values())

# Names the game uses that differ from the ones on screen.
SHOWN_NAMES = {"Tutorial": "Monkey Meadow", "Clicks": "CHIMPS", "DoubleMoabHealth": "Double HP MOABs"}


def shown(name):
    """Return a game name as the screen shows it: 'InTheLoop' -> 'In The Loop'."""
    return SHOWN_NAMES.get(name) or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)


# -- heroes -----------------------------------------------------------------------


def missing_heroes(heroes):
    """Return [(hero, price)] of the heroes not owned, cheapest first."""
    if not heroes:
        return []
    found = [(hero, price) for hero, price in heroes["prices"].items() if hero not in heroes["owned"]]
    return sorted(found, key=lambda item: (item[1], item[0]))


def heroes_cost(heroes):
    """Return the monkey money needed to buy every hero not owned."""
    return sum(price for _, price in missing_heroes(heroes))


# -- monkey money goal ------------------------------------------------------------


def money_goal(setting, heroes):
    """Return the monkey money balance to reach, or None for no goal.

    `setting` is the config's `money_goal`: 0 for none, a number, or
    "heroes" for the price of every hero not owned yet.
    """
    if setting == "heroes":
        cost = heroes_cost(heroes)
        return cost or None
    return int(setting) if setting else None


def parse_goal(text):
    """Parse a typed goal: '0', a number, or 'heroes'. Raise ValueError otherwise."""
    text = text.strip().lower().replace(",", "").replace("_", "")
    if text == "heroes":
        return "heroes"
    if text.isdigit():
        return int(text)
    raise ValueError("write a number, 'heroes', or 0 for none")


def matches_left(balance, goal, per_match):
    """Return how many matches reach `goal` from `balance`, or None if unknown."""
    if goal is None or balance is None:
        return None
    left = max(goal - balance, 0)
    if not left:
        return 0
    return -(-left // per_match) if per_match else None


# -- medals -----------------------------------------------------------------------


def map_medals(record):
    """Return (earned, missing) for one map's record; missing as 'Difficulty Mode'."""
    earned, missing = 0, []
    for difficulty, modes in MEDAL_MODES.items():
        done = record.get(difficulty, {})
        for mode in modes:
            if done.get(mode, 0) > 0:
                earned += 1
            else:
                missing.append(f"{difficulty} {shown(mode)}")
    return earned, missing


def medal_summary(medals):
    """Return totals over every map the profile knows, and the maps closest to done.

    The answer is {"maps", "complete", "earned", "possible", "closest"}:
    closest lists (map, earned, missing) of unfinished maps, fewest missing
    first.
    """
    rows = [(name, *map_medals(record)) for name, record in (medals or {}).items()]
    unfinished = sorted((row for row in rows if row[2]), key=lambda row: (len(row[2]), row[0]))
    return {
        "maps": len(rows),
        "complete": sum(1 for row in rows if not row[2]),
        "earned": sum(row[1] for row in rows),
        "possible": len(rows) * MEDALS_PER_MAP,
        "closest": unfinished,
    }
