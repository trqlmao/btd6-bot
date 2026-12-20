"""Where BTD6's menu buttons are, and how to reach a map through the menus.

Button positions are for a 16:9 window and are given in 2560x1440 pixels,
then stored as fractions of the window. A map is found by its category tab,
the page inside that category and its slot on the page; maps the bot does
not know are added to the config with those three values.
"""

import random
from collections import deque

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


# Measured on a 2560x1440 window unless a comment says otherwise.
PLAY = at(1280, 1260, MEDIUM)
TABS = {
    "beginner": at(780, 1325, SMALL),
    "intermediate": at(1110, 1325, SMALL),
    "advanced": at(1460, 1325, SMALL),
    "expert": at(1790, 1325, SMALL),
}
# Map select page arrows. They move one page and cross into the next or
# previous tab at either end of one.
LEFT_ARROW = at(360, 560, MEDIUM)
RIGHT_ARROW = at(2195, 560, MEDIUM)
ARROWS = {"left": LEFT_ARROW, "right": RIGHT_ARROW}
TILES = [at(x, y, LARGE) for y in (350, 760) for x in (714, 1280, 1845)]  # slots 0-5 of a page
# The button on the home screen that opens the hero screen. None until it is
# measured: the bot then asks the user to pick the hero.
HEROES = None
# The hero screen before any scrolling: its tiles, the heroes they show, and
# the button that picks the hero shown. For a hero not owned that same button
# is UNLOCK and spends monkey money.
HERO_TILES = [at(x, y, SMALL) for y in (296, 552, 808, 1064) for x in (138, 339, 541)]
HERO_ORDER = ("Quincy", "Gwendolin", "StrikerJones", "ObynGreenfoot", "Rosalia", "Benjamin",
              "PatFusty", "CaptainChurchill", "Ezili", "Silas", "Etienne", "Sauda")  # fmt: skip
HERO_SELECT = at(1486, 822, SMALL)
# The round controls of a Sandbox match: the button that swaps shop and bloon
# panel, and on the panel the round field and the button that sends the round.
SANDBOX_PANEL = at(2323, 1365, SMALL)
SANDBOX_ROUND = at(2301, 88, 0.004)
SANDBOX_SEND = at(2440, 70, 0.006)
DIFFICULTIES = {"easy": at(840, 550, LARGE), "medium": at(1280, 550, LARGE), "hard": at(1720, 550, LARGE)}
# Measured on the hard layout (and Deflation on easy). The easy and medium
# bottom rows are assumed to share the hard positions: not measured.
MODE_SLOTS = {
    "standard": at(850, 780, MEDIUM),
    "far_left": at(416, 580, MEDIUM),
    "top_left": at(1280, 600, MEDIUM),
    "top_middle": at(1710, 600, MEDIUM),
    "top_right": at(2140, 600, MEDIUM),
    "bottom_left": at(1280, 980, MEDIUM),
    "bottom_middle": at(1710, 980, MEDIUM),
    "bottom_right": at(2140, 980, MEDIUM),
}
# Which slot each mode sits in, per difficulty. Where Medium has Sandbox is
# not known.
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
        "sandbox": "far_left",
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


def map_ids(name, game_name=None):
    """Return the plain() forms of every game id that names the bot's map `name`."""
    return {plain(each) for each in [name, game_name or "", *MAP_IDS.get(name, [])] if each}


def is_map(name, game_id, game_name=None):
    """Return whether the game's map id `game_id` is the bot's map `name`."""
    return game_id is not None and plain(game_id) in map_ids(name, game_name)


def is_named(wanted, game_id):
    """Return whether a difficulty or mode the bot names matches the game's id for it.

    Modes are compared through MEDAL_IDS, the game's names for all of them
    ("chimps" is "Clicks"); difficulties match by letters ("easy", "Easy").
    """
    return game_id is not None and plain(MEDAL_IDS.get(wanted, wanted)) == plain(game_id)


def mismatch(wanted, loaded, game_name=None):
    """Return what differs between the match asked for and the one loaded, or None.

    Both are dicts with map, difficulty and mode; `loaded` uses the game's
    own names, such as Easy and Deflation. `game_name` is the game's name
    for the wanted map where the user has set one.
    """
    wrong = []
    if not is_map(wanted["map"], loaded["map"], game_name):
        wrong.append(f"map is {loaded['map']}, not {wanted['map']}")
    if plain(wanted["difficulty"]) != plain(loaded["difficulty"]):
        wrong.append(f"difficulty is {loaded['difficulty']}, not {wanted['difficulty']}")
    mode_id = MODE_IDS.get(wanted["mode"])
    if mode_id and plain(mode_id) != plain(loaded["mode"]):
        wrong.append(f"mode is {loaded['mode']}, not {wanted['mode']}")
    return ", ".join(wrong) or None


# OK on the first-time panel a match opens with (Deflation, also Free Play).
FIRST_TIME_OK = at(1280, 1010, SMALL)
# Modes that open with a notice to confirm once the match has loaded.
# Apopalypse's position is not measured.
MODE_NOTICES = {"deflation": FIRST_TIME_OK, "apopalypse": at(1280, 1000, SMALL)}
# "Overwrite save?" prompt after picking the mode on a map that has a save.
OVERWRITE_OK = at(1512, 972, SMALL)
OVERWRITE_CANCEL = at(1040, 972, SMALL)
PAUSE_HOME = at(1128, 1110, SMALL)
VICTORY_NEXT = at(1280, 1204, SMALL)  # the stats card comes first; Next shows the buttons
VICTORY_HOME = at(956, 1120, SMALL)
DEFEAT_HOME = at(980, 1070, SMALL)  # measured on Deflation, which has no Continue button
# Home on a defeat screen that offers Continue: not measured, kept from
# before the Deflation measurement.
DEFEAT_HOME_CONTINUE = at(755, 1100, SMALL)

# Menu location of the maps the bot knows without being told.
KNOWN = {"monkey_meadow": {"category": "beginner", "page": 0, "slot": 0}}
CATEGORIES = ["beginner", "intermediate", "advanced", "expert"]  # the game's map difficulty, by index
# The game's ids for the difficulties, as selection() and saves give them.
DIFFICULTY_IDS = {"easy": "Easy", "medium": "Medium", "hard": "Hard"}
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


def page_counts(map_list):
    """Return {tab index: number of pages} from the game's map list, six maps a page."""
    counts = [0] * len(CATEGORIES)
    for _game_id, category, _water in map_list:
        if 0 <= category < len(CATEGORIES):
            counts[category] += 1
    return {tab: -(-count // len(TILES)) for tab, count in enumerate(counts) if count}


def page_after(button, tab, page, pages):
    """Return (tab, page) of the map select screen after a click, or None if unknown.

    ("tab", i) opens tab i at its first page, or flips the open tab to its
    next page, wrapping. ("arrow", "left"/"right") moves one page and
    crosses tabs at either end. `pages` is {tab: page count}; a tab not in
    it has an unknown count, so moves that wrap on it are unknown.
    """
    kind, value = button
    if kind == "tab":
        if value != tab:
            return value, 0
        if tab in pages:
            return tab, (page + 1) % pages[tab]
        return tab, page + 1  # no wrap known: the target page is never past the end
    tabs = sorted(pages)
    if tab not in pages or len(tabs) != len(CATEGORIES):
        return None
    step = 1 if value == "right" else -1
    page += step
    if 0 <= page < pages[tab]:
        return tab, page
    tab = tabs[(tabs.index(tab) + step) % len(tabs)]
    return tab, 0 if step > 0 else pages[tab] - 1


def page_route(start, target, pages):
    """Return the fewest clicks from map page `start` to `target`, both (tab, page).

    Each click is (("tab", i) or ("arrow", side), (tab, page) it leads to).
    A breadth-first search over pages, with tabs only when the page counts
    are unknown (`pages` empty).
    """
    moves = [("tab", tab) for tab in range(len(CATEGORIES))] + [("arrow", "left"), ("arrow", "right")]
    limit = max(pages.values(), default=target[1] + 1) + target[1] + len(CATEGORIES)
    came = {start: None}
    queue = deque([start])
    while queue:
        here = queue.popleft()
        if here == target:
            route = []
            while came[here]:
                here, move, there = came[here]
                route.append((move, there))
            return route[::-1]
        for move in moves:
            there = page_after(move, *here, pages)
            if there is None or there in came or there[1] > limit:
                continue
            came[there] = (here, move, there)
            queue.append(there)
    return None


def page_button(move):
    """Return the button for a page move from page_route."""
    kind, value = move
    return TABS[CATEGORIES[value]] if kind == "tab" else ARROWS[value]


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
