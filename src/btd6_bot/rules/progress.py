"""Account progress: heroes still to buy, medals, and the monkey money goal.

Inputs come from reader.Game.heroes() and reader.Game.medals() as plain data, so
everything here is pure and tested without the game:

    heroes = {"owned": {"Quincy", ...}, "prices": {"Adora": 5000, ...}, "selected": "Psi"}
    medals = {"Tutorial": {"Easy": {"Deflation": 88, "Standard": 3}, ...}, ...}

A medal is a single-player mode completed at least once. Co-op medals are
not counted.
"""

import math
import re

from . import maps, towers

# Single-player modes that give a medal, by the game's own names. CHIMPS is "Clicks".
MEDAL_MODES = {
    "Easy": ["Standard", "PrimaryOnly", "Deflation"],
    "Medium": ["Standard", "MilitaryOnly", "Apopalypse", "Reverse"],
    "Hard": ["Standard", "MagicOnly", "DoubleMoabHealth", "HalfCash", "AlternateBloonsRounds", "Impoppable", "Clicks"],
}
MEDALS_PER_MAP = sum(len(modes) for modes in MEDAL_MODES.values())

# Names the game uses that differ from the ones on screen.
SHOWN_NAMES = {"Tutorial": "Monkey Meadow", "Clicks": "CHIMPS", "DoubleMoabHealth": "Double HP MOABs"}
# Short mode names, for listing many missing medals on one line.
SHORT_MODES = {
    "Standard": "Std", "Primary Only": "Primary", "Deflation": "Deflation", "Military Only": "Military",
    "Apopalypse": "Apop", "Reverse": "Reverse", "Magic Only": "Magic", "Double HP MOABs": "DHP",
    "Half Cash": "Half", "Alternate Bloons Rounds": "ABR", "Impoppable": "Imp", "CHIMPS": "CHIMPS",
}  # fmt: skip


def shown(name):
    """Return a game name as the screen shows it: 'InTheLoop' -> 'In The Loop'."""
    return SHOWN_NAMES.get(name) or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)


# -- heroes -----------------------------------------------------------------------


def missing_heroes(heroes):
    """Return [(hero, price)] of the heroes not owned, cheapest first."""
    if not heroes:
        return []
    owned = heroes.get("owned") or set()
    found = [(hero, price) for hero, price in (heroes.get("prices") or {}).items() if hero not in owned]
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
    try:
        return int(setting) or None
    except (TypeError, ValueError):
        return None  # a hand-edited value that is not a number: no goal


def parse_goal(text):
    """Parse a typed goal: '0', a number, or 'heroes'. Raise ValueError otherwise."""
    text = text.strip().lower().replace(",", "").replace("_", "")
    if text == "heroes":
        return "heroes"
    if text.isdigit():
        return int(text)
    raise ValueError("write a number, 'heroes', or 0 for none")


def matches_left(balance, goal, per_match):
    """Return how many matches reach `goal` from `balance`, or None if unknown (or not gaining)."""
    if goal is None or balance is None:
        return None
    left = max(goal - balance, 0)
    if not left:
        return 0
    return math.ceil(left / per_match) if per_match and per_match > 0 else None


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


def medal_queue(medals, plays):
    """Return the strategy keys whose medal the profile does not have yet, in the order given.

    `plays` is [(strategy key, map name, difficulty, mode)] in the bot's
    names; `medals` is the profile's record in the game's names. One
    strategy per missing medal: the first listed wins.
    """
    queue, taken = [], set()
    by_key = {maps.key_for(game_id): record for game_id, record in medals.items()}
    for key, map_name, difficulty, mode in plays:
        medal = (map_name, difficulty, mode)
        if medal in taken or mode not in maps.MEDAL_IDS:
            continue
        record = by_key.get(map_name, {})
        levels = {maps.plain(name): modes for name, modes in record.items()}  # "Easy" in the game, "easy" here
        done = levels.get(maps.plain(difficulty), {}).get(maps.MEDAL_IDS[mode], 0)
        if not done:
            queue.append(key)
            taken.add(medal)
    return queue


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


# -- achievements -----------------------------------------------------------------


def parse_loot(text):
    """Turn the game's reward text into short readable parts.

    "MonkeyMoney:250#InstaMonkey:BombShooter,000#Power:MoabMine,3" becomes
    ["250 MM", "Bomb Shooter 0-0-0 insta", "3 Moab Mine"].
    """
    parts = []
    for item in filter(None, (text or "").split("#")):
        kind, _, value = item.partition(":")
        name, _, extra = value.strip().partition(",")
        if kind == "MonkeyMoney":
            parts.append(f"{int(name):,} MM" if name.isdigit() else item)
        elif kind == "InstaMonkey":
            tiers = "-".join(extra.strip()) if extra.strip().isdigit() else extra.strip()
            parts.append(f"{shown(name.strip())} {tiers} insta")
        elif kind == "Power":
            parts.append(f"{extra.strip() or 1} {shown(name.strip())}")
        elif kind == "KnowledgePoints":
            parts.append(f"{name} knowledge point" + ("s" if name != "1" else ""))
        else:
            parts.append(shown(kind or item))
    return parts


def achievement_summary(achievements):
    """Return solo achievement progress: totals, ready to claim, and closest to done.

    `achievements` is reader.Game.achievements(): dicts with "name",
    "progress", "goal", "claimed", "coop", "hidden" and "loot". Co-op
    achievements are left out. The answer is {"solo", "claimed", "ready",
    "closest"}: ready lists achievements done but not claimed, and closest
    lists unfinished ones, nearest to their goal first, those without a
    goal last.
    """
    # A field the reader could not read is None: unknown progress counts as none.
    solo = [{**a, "progress": a["progress"] or 0} for a in achievements or [] if not a["coop"]]
    open_ = [a for a in solo if not a["claimed"]]
    ready = [a for a in open_ if a["goal"] and a["progress"] >= a["goal"]]
    unfinished = [a for a in open_ if a not in ready]
    closest = sorted(unfinished, key=lambda a: (not a["goal"], -(a["progress"] / a["goal"]) if a["goal"] else 0))
    return {"solo": len(solo), "claimed": len(solo) - len(open_), "ready": ready, "closest": closest}


# -- insta monkeys and powers ------------------------------------------------------


def insta_total(instas, tower=None):
    """Return how many insta monkeys are owned, of one tower id or of all.

    `instas` is {tower id: {"t-m-b": count}}, as reader.Game.insta_monkeys gives it.
    """
    if not instas:
        return 0
    chosen = [instas.get(tower, {})] if tower else instas.values()
    return sum(sum(owned.values()) for owned in chosen)


def parse_insta_goals(text, game_id):
    """Parse 'total:200 druid:10' into {"total": 200, "druid": 10}; '-' is none.

    `game_id` turns a typed tower name into its catalogue name, raising
    ValueError for an unknown one.
    """
    goals = {}
    for entry in text.replace(",", " ").split():
        if entry == "-":
            continue
        name, _, count = entry.partition(":")
        if not count.isdigit():
            raise ValueError(f"{entry}: write total:count or tower:count, e.g. total:200 druid:10")
        goals["total" if name.lower() == "total" else game_id(name)] = int(count)
    return goals


def insta_goals_left(goals, instas):
    """Return {goal: missing count} of insta goals not reached yet.

    `goals` maps "total" or a tower id to a count, e.g. {"total": 200,
    "Druid": 10}.
    """
    left = {}
    for key, wanted in (goals or {}).items():
        have = insta_total(instas, None if key == "total" else towers.game_id(key))
        if have < wanted:
            left[key] = wanted - have
    return left


def compact_missing(missing):
    """Shorten ['Hard Magic Only', 'Hard CHIMPS'] to 'Hard: Magic, CHIMPS'."""
    groups = {}
    for medal in missing:
        difficulty, _, mode = medal.partition(" ")
        groups.setdefault(difficulty, []).append(SHORT_MODES.get(mode, mode))
    return "  ".join(f"{difficulty}: {', '.join(modes)}" for difficulty, modes in groups.items())
