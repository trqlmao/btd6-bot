"""BTD6 tower names, hotkeys and upgrade notation.

The tables hold BTD6's default key bindings. `configure` lays the user's own
bindings over them, so the rest of the bot only ever asks for a key by name.
"""

import contextlib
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
# What the game calls each tower, for reading its XP from the profile.
GAME_IDS = {
    "dart": "DartMonkey",
    "boomerang": "BoomerangMonkey",
    "bomb": "BombShooter",
    "tack": "TackShooter",
    "ice": "IceMonkey",
    "glue": "GlueGunner",
    "sniper": "SniperMonkey",
    "sub": "MonkeySub",
    "buccaneer": "MonkeyBuccaneer",
    "ace": "MonkeyAce",
    "heli": "HeliPilot",
    "mortar": "MortarMonkey",
    "dartling": "DartlingGunner",
    "wizard": "WizardMonkey",
    "super": "SuperMonkey",
    "ninja": "NinjaMonkey",
    "alchemist": "Alchemist",
    "druid": "Druid",
    "mermonkey": "Mermonkey",
    "farm": "BananaFarm",
    "spike": "SpikeFactory",
    "village": "MonkeyVillage",
    "engineer": "EngineerMonkey",
    "beast": "BeastHandler",
}
GAME_NAMES = {game: name for name, game in GAME_IDS.items()}  # game id -> catalogue name
ALIASES = {"boat": "buccaneer", "monkey-ace": "ace", "glue-gunner": "glue", "engi": "engineer", "wiz": "wizard"}
# Default keys for everything that is not picking up a tower.
ACTIONS = {
    "upgrade_top": ",",
    "upgrade_middle": ".",
    "upgrade_bottom": "/",
    "sell": "backspace",
    "target": "tab",
    "start": "space",
}
UPGRADE_KEYS = [",", ".", "/"]  # top, middle, bottom path; kept in step with `keys`
keys = {**HOTKEYS, **ACTIONS}  # the bindings in use


# Input System key names that differ from the `keyboard` package's.
KEY_NAMES = {
    "comma": ",", "period": ".", "slash": "/", "backslash": "\\", "semicolon": ";", "quote": "'",
    "backquote": "`", "minus": "-", "equals": "=", "leftbracket": "[", "rightbracket": "]",
    "pagedown": "page down", "pageup": "page up", "enter": "enter", "space": "space",
    "tab": "tab", "backspace": "backspace", "escape": "esc",
}  # fmt: skip
# Game binding names for the actions the bot presses.
GAME_ACTIONS = {
    "upgrade_top": "Upgrade Path 1",
    "upgrade_middle": "Upgrade Path 2",
    "upgrade_bottom": "Upgrade Path 3",
    "sell": "Sell",
    "target": "ChangeTargeting",
    "start": "PlayFastForward",
    "hero": "Heroes",
}


def key_name(path):
    """Turn an Input System path like "<Keyboard>/Comma" into a key name, or None."""
    if not path or not path.startswith("<Keyboard>/"):
        return None
    name = path.removeprefix("<Keyboard>/").lower()
    if name.startswith("numpad"):
        return None  # the keyboard package cannot tell numpad keys apart reliably
    return KEY_NAMES.get(name, name)


def from_game(bindings):
    """Return ({name: key} read from the game's bindings, {name: why unusable}).

    Only plain key presses are used; a binding that needs a modifier, or a
    key the bot cannot press, is reported instead.
    """
    keys_found, unusable = {}, {}
    wanted = {name: ("monkeys", game_id) for name, game_id in GAME_IDS.items()}
    wanted.update({name: ("monkeys" if game in ("Upgrade Path 1", "Upgrade Path 2", "Upgrade Path 3", "Heroes",
                                                "ChangeTargeting") else "gameplay", game)
                   for name, game in GAME_ACTIONS.items()})  # fmt: skip
    for name, (part, game_name) in wanted.items():
        binding = bindings.get(part, {}).get(game_name)
        if binding is None:
            continue  # a tower this game version does not have
        modifier, path = binding
        key_found = key_name(path)
        if path is None:
            unusable[name] = "no hotkey bound in the game"
        elif modifier or key_found is None:
            unusable[name] = f"bound to {path.removeprefix('<Keyboard>/')} with a modifier or an unusual key"
        else:
            keys_found[name] = key_found
    return keys_found, unusable


def configure(overrides):
    """Apply the user's key bindings, given as {tower or action name: key}."""
    keys.clear()
    keys.update({**HOTKEYS, **ACTIONS, **{name.lower(): key for name, key in overrides.items()}})
    UPGRADE_KEYS[:] = [keys["upgrade_top"], keys["upgrade_middle"], keys["upgrade_bottom"]]


def normalize(name):
    """Return the catalogue name for `name`.

    A single character is taken as a raw hotkey, for towers or key rebinds
    the catalogue does not know.
    """
    name = name.strip().lower()
    name = ALIASES.get(name, name)
    if (name in keys and name not in ACTIONS) or len(name) == 1:
        return name
    raise ValueError(f"unknown tower '{name}'. Known: {', '.join(HOTKEYS)}. Or give its hotkey.")


def key(name):
    """Return the key bound to the tower or action called `name`."""
    return keys.get(name, name)


def name_for_key(hotkey):
    """Return the catalogue name bound to `hotkey` now (rebinds included), or the hotkey itself."""
    return next((name for name, value in keys.items() if value == hotkey), hotkey)


def game_id(name):
    """Return the game's id for tower `name` ("druid" -> "Druid"), or `name` itself if unknown.

    Accepts catalogue names, aliases and game ids alike.
    """
    with contextlib.suppress(ValueError):
        name = normalize(name)
    return GAME_IDS.get(name, name)


def name_for_game_id(tower_id):
    """Return the catalogue name of game tower id `tower_id`, or None if the catalogue has none."""
    return GAME_NAMES.get(tower_id)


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
