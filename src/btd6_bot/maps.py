"""Where BTD6's menu buttons are, and how to reach a map through the menus.

Button positions are for a 16:9 window and are given in 2560x1440 pixels,
then stored as fractions of the window. A map is found by its category tab,
the page inside that category and its slot on the page; maps the bot does
not know are added to the config with those three values.
"""

import random

# Click scatter per button size, as a share of window height.
SMALL = 0.018
MEDIUM = 0.03
LARGE = 0.05


def at(x, y, spread):
    """Return a button centre given in 2560x1440 pixels as window fractions.

    `spread` is how far from the centre a click may land, so that clicks do
    not hit the exact middle of a button every time.
    """
    return {"fx": x / 2560, "fy": y / 1440, "spread": spread}


PLAY = at(1280, 1260, MEDIUM)
TABS = {
    "beginner": at(780, 1325, SMALL),
    "intermediate": at(1110, 1325, SMALL),
    "advanced": at(1460, 1325, SMALL),
    "expert": at(1790, 1325, SMALL),
}
TILES = [at(x, y, LARGE) for y in (300, 720) for x in (490, 1055, 1620)]  # slots 0-5 of a page
DIFFICULTIES = {"easy": at(840, 550, LARGE), "medium": at(1280, 550, LARGE), "hard": at(1720, 550, LARGE)}
MODE_SLOTS = {
    "standard": at(850, 780, MEDIUM),
    "top_left": at(1280, 600, MEDIUM),
    "top_middle": at(1700, 600, MEDIUM),
    "top_right": at(2120, 600, MEDIUM),
    "bottom_left": at(1280, 1000, MEDIUM),
    "bottom_middle": at(1700, 1000, MEDIUM),
    "bottom_right": at(2120, 1000, MEDIUM),
}
# Which slot each mode sits in, per difficulty.
MODES = {
    "easy": {"standard": "standard", "primary_only": "top_left", "deflation": "top_middle", "sandbox": "bottom_left"},
    "medium": {
        "standard": "standard",
        "military_only": "top_left",
        "apopalypse": "top_middle",
        "reverse": "bottom_left",
    },
    "hard": {
        "standard": "standard",
        "magic_only": "top_left",
        "double_hp_moabs": "top_middle",
        "half_cash": "top_right",
        "alternate_rounds": "bottom_left",
        "impoppable": "bottom_middle",
        "chimps": "bottom_right",
    },
}
# What the game itself calls a mode, where that differs from the name here
# with the underscores taken out. Only Deflation and Impoppable have been
# seen in the game; a mode that is not listed is not checked after loading.
MODE_IDS = {"deflation": "Deflation", "impoppable": "Impoppable", "standard": "Standard"}
# The game's names for every mode, as its medal records use them.
MEDAL_IDS = {
    "standard": "Standard",
    "primary_only": "PrimaryOnly",
    "deflation": "Deflation",
    "military_only": "MilitaryOnly",
    "apopalypse": "Apopalypse",
    "reverse": "Reverse",
    "magic_only": "MagicOnly",
    "double_hp_moabs": "DoubleMoabHealth",
    "half_cash": "HalfCash",
    "alternate_rounds": "AlternateBloonsRounds",
    "impoppable": "Impoppable",
    "chimps": "Clicks",
}


def plain(name):
    """Reduce a map, difficulty or mode name to lowercase letters and digits."""
    return "".join(character for character in name.lower() if character.isalnum())


# Maps the game knows under another name than the one on screen. Monkey
# Meadow was the tutorial map; which of the two the game reports is not
# confirmed, so both are accepted.
MAP_IDS = {"monkey_meadow": ["MonkeyMeadow", "Tutorial"]}


def mismatch(wanted, loaded, game_name=None):
    """Return what differs between the match asked for and the one loaded, or None.

    Both are dicts with map, difficulty and mode; `loaded` uses the game's
    own names, such as Easy and Deflation. `game_name` is the game's name
    for the wanted map where the user has set one.
    """
    accepted = {plain(name) for name in [wanted["map"], game_name or "", *MAP_IDS.get(wanted["map"], [])]}
    wrong = []
    if plain(loaded["map"]) not in accepted:
        wrong.append(f"map is {loaded['map']}, not {wanted['map']}")
    if plain(wanted["difficulty"]) != plain(loaded["difficulty"]):
        wrong.append(f"difficulty is {loaded['difficulty']}, not {wanted['difficulty']}")
    mode_id = MODE_IDS.get(wanted["mode"])
    if mode_id and plain(mode_id) != plain(loaded["mode"]):
        wrong.append(f"mode is {loaded['mode']}, not {wanted['mode']}")
    return ", ".join(wrong) or None


# Modes that open with a notice to confirm once the match has loaded.
MODE_NOTICES = {"deflation": at(1260, 1010, SMALL), "apopalypse": at(1280, 1000, SMALL)}
OVERWRITE_OK = at(1520, 980, SMALL)  # "overwrite save?" prompt after picking the mode
VICTORY_NEXT = at(1270, 1210, SMALL)
VICTORY_HOME = at(930, 1130, SMALL)
DEFEAT_HOME = at(755, 1100, SMALL)

# Menu location of the maps the bot knows without being told.
KNOWN = {"monkey_meadow": {"category": "beginner", "page": 0, "slot": 0}}
CATEGORIES = ["beginner", "intermediate", "advanced", "expert"]  # the game's map difficulty, by index
# Bot names for game map ids that do not read well as snake case.
GAME_KEYS = {"Tutorial": "monkey_meadow"}


def key_for(game_id):
    """Return the bot's name for a game map id ("ThreeMinesAround" -> "three_mines_around")."""
    if game_id in GAME_KEYS:
        return GAME_KEYS[game_id]
    return "".join(f"_{c.lower()}" if c.isupper() and i else c.lower() for i, c in enumerate(game_id))


def from_game(map_list):
    """Return {bot map name: location} for every map, from the game's map list in menu order.

    A category's maps fill its pages six at a time, in the order the game
    lists them. This is a best guess at the menu: the loaded match is still
    checked by name before it is played.
    """
    seen = {name: 0 for name in CATEGORIES}
    found = {}
    for game_id, category, _water in map_list:
        if not 0 <= category < len(CATEGORIES):
            continue
        name = CATEGORIES[category]
        index = seen[name]
        seen[name] += 1
        found[key_for(game_id)] = {"category": name, "page": index // len(TILES), "slot": index % len(TILES),
                                   "game_name": game_id}  # fmt: skip
    return found


def location_problem(location):
    """Return what is wrong with a map's menu location, or None."""
    if location.get("category") not in TABS:
        return f"category must be one of {', '.join(TABS)}"
    if not isinstance(location.get("page"), int) or location["page"] < 0:
        return "page counts from 0"
    if location.get("slot") not in range(len(TILES)):
        return f"slot is 0 to {len(TILES) - 1}, left to right, top row first"
    return None


def mode_button(difficulty, mode):
    """Return the button for `mode` on `difficulty`, or raise ValueError."""
    if difficulty not in MODES:
        raise ValueError(f"unknown difficulty '{difficulty}'. Known: {', '.join(MODES)}")
    if mode not in MODES[difficulty]:
        raise ValueError(f"no mode '{mode}' on {difficulty}. Known: {', '.join(MODES[difficulty])}")
    return MODE_SLOTS[MODES[difficulty][mode]]


def menu_path(location, difficulty, mode):
    """Clicks from the home screen to the start of a match.

    A category only shows its first page when entered from another one, so
    the route always passes through at least one other tab. Which tabs, and
    how many pages get flipped on the way, varies per call. Clicking the
    open category's tab again flips to its next page.
    """
    others = [tab for name, tab in TABS.items() if name != location["category"]]
    browse = [random.choice(others)]
    while len(browse) < 4 and random.random() < 0.35:
        # Same tab again flips its page; another tab is a look elsewhere.
        browse.append(browse[-1] if random.random() < 0.5 else random.choice(others))
    target = TABS[location["category"]]
    return [
        PLAY,
        *browse,
        *[target] * (1 + location["page"]),
        TILES[location["slot"]],
        DIFFICULTIES[difficulty],
        mode_button(difficulty, mode),
    ]


def end_buttons(result):
    """Buttons that lead from the end screen back to the home screen."""
    return [VICTORY_NEXT, VICTORY_HOME] if result == "victory" else [DEFEAT_HOME]
