"""BTD6 tower names, default hotkeys and upgrade notation."""

import re

# Default BTD6 key bindings. A rebound key can be given directly instead of a name.
HOTKEYS = {
    "dart": "q",
    "boomerang": "w",
    "bomb": "e",
    "tack": "r",
    "ice": "t",
    "glue": "y",
    "sniper": "z",
    "sub": "x",
    "buccaneer": "c",
    "ace": "v",
    "heli": "b",
    "mortar": "n",
    "dartling": "m",
    "wizard": "a",
    "super": "s",
    "ninja": "d",
    "alchemist": "f",
    "druid": "g",
    "mermonkey": "o",
    "farm": "h",
    "spike": "j",
    "village": "k",
    "engineer": "l",
    "beast": "i",
    "hero": "u",
}
ALIASES = {"boat": "buccaneer", "monkey-ace": "ace", "glue-gunner": "glue", "engi": "engineer", "wiz": "wizard"}
UPGRADE_KEYS = [",", ".", "/"]  # top, middle, bottom path


def normalize(name):
    """Return the catalogue name for `name`.

    A single character is taken as a raw hotkey, for towers or key rebinds
    the catalogue does not know.
    """
    name = name.strip().lower()
    name = ALIASES.get(name, name)
    if name in HOTKEYS or len(name) == 1:
        return name
    raise ValueError(f"unknown tower '{name}'. Known: {', '.join(HOTKEYS)}. Or give its hotkey.")


def key(name):
    """Return the hotkey that picks up the tower called `name`."""
    return HOTKEYS.get(name, name)


def name_for_key(hotkey):
    """Return the catalogue name bound to `hotkey`, or the hotkey itself."""
    return next((name for name, value in HOTKEYS.items() if value == hotkey), hotkey)


def upgrade_problem(text):
    """Return what is wrong with an upgrade string like 2-0-5, or None."""
    if not re.fullmatch(r"[0-5]-[0-5]-[0-5]", text):
        return "use top-mid-bottom, e.g. 2-0-5"
    levels = sorted(int(n) for n in text.split("-"))
    if levels[0] != 0 or levels[1] > 2:
        return "BTD6 allows two paths, and only one of them above tier 2"
    return None


def parse_plan(text):
    """Parse 'druid:2-0-5 ace:2-0-5' into [{"tower", "upgrades"}]."""
    plan = []
    for entry in text.replace(",", " ").split():
        name, _, upgrades = entry.partition(":")
        upgrades = upgrades or "0-0-0"
        problem = upgrade_problem(upgrades)
        if problem:
            raise ValueError(f"{entry}: {problem}")
        plan.append({"tower": normalize(name), "upgrades": upgrades})
    if not plan:
        raise ValueError("no towers given")
    return plan


def format_plan(plan):
    """Format a plan the way parse_plan reads it."""
    return " ".join(f"{item['tower']}:{item['upgrades']}" for item in plan)
