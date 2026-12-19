r"""User settings and run history, kept outside the repository.

Everything lives in one folder: %APPDATA%\btd6-bot by default, or the path
in the BTD6_BOT_HOME environment variable.

    config.json     strategy, rotation, positions per map, probes, limits
    history.jsonl   one line per finished match
    game_data.json  what was read from the game, per build (classes, maps, rounds)
    strategies\     the user's own strategy files
    screenshots\    pictures kept when the bot gave up on a screen
"""

import copy
import json
import os
import shutil
import threading
import time
from pathlib import Path

from ..rules import maps, towers

VERSION = 2
DEFAULTS = {
    "version": VERSION,
    # Which strategy file to play.
    "strategy": "meadow-deflation-xp",
    # The towers being farmed. One is used per match, in turn.
    "rotation": [
        {"tower": "druid", "upgrades": "2-0-5"},
        {"tower": "engineer", "upgrades": "2-0-5"},
        {"tower": "ace", "upgrades": "2-0-5"},
    ],
    # Tower XP at which a tower leaves the rotation, e.g. {"druid": 1500000}.
    "xp_targets": {},
    # Monkey money balance at which the session ends: 0 for none, a number,
    # or "heroes" for the price of every hero not owned yet.
    "money_goal": 0,
    # Insta monkey counts at which the session ends, by "total" or tower,
    # e.g. {"total": 200, "druid": 10}. Every goal must be reached.
    "insta_goals": {},
    # Per map: where it is in the menu, and the positions recorded on it.
    "maps": {"monkey_meadow": {**maps.KNOWN["monkey_meadow"], "spots": {}, "lists": {}}},  # see new_map_entry
    # Recorded screen probes, by screen name.
    "probes": {},
    # Key bindings that differ from BTD6's defaults, e.g. {"mermonkey": "o"}.
    "keys": {},
    # Hours; 0 means no limit. The daily cap varies a little each day
    # (see "safety").
    "session": {"hours": 2.0, "daily_hours": 6.0},
    # Account safety: flag check, weekly cap, quiet hours, rests, tempo.
    # Anything left out takes its value from safety.DEFAULTS.
    "safety": {},
    # Beep when the bot needs you. Off is silent; the taskbar still flashes.
    "sound": True,
    # Alt+tab back to the previous window once the round runs. Off, the game
    # stays focused, so matches follow on with nobody at the PC.
    "tab_out": False,
    # Let the cursor move now and then while the rounds run. It is left alone
    # while you are tabbed out or using it, until it has lain still for a bit.
    "idle_moves": True,
    "collect_bananas": True,
    # Replace a save on the strategy's map that is of another difficulty or
    # mode without asking. Off, the bot asks you first. A save of the very
    # run the bot plays is always replaced.
    "overwrite_saves": False,
    # Keep a picture of the game window when something goes wrong.
    "screenshots": False,
    # Multiplies every wait. Raise it if the game is slower than the bot.
    "delay_scale": 1.0,
    # Port of the local MCP server that lets an agent steer the bot; 0 is off.
    "mcp_port": 0,
    # Whether an MCP client may click and press keys in the game itself.
    # Off, it can only read the game and run sessions.
    "mcp_live_input": False,
}


config_lock = threading.RLock()  # held while copying or adding to the shared config
OLD_FOLDER = "btd6-farm"  # the project's earlier name; its folder is copied over once


def home():
    """Return the settings folder, creating it if needed.

    The first time, the folder of the project's earlier name is copied in,
    so recorded positions, probes and history carry over. The old folder
    is left as it was.
    """
    chosen = os.environ.get("BTD6_BOT_HOME")
    if chosen:
        path = Path(chosen)
    else:
        base = Path(os.environ.get("APPDATA", Path.home()))
        path = base / "btd6-bot"
        if not path.exists() and (base / OLD_FOLDER).is_dir():
            shutil.copytree(base / OLD_FOLDER, path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path():
    """Return the path of config.json."""
    return home() / "config.json"


def history_path():
    """Return the path of history.jsonl."""
    return home() / "history.jsonl"


def screenshots_dir():
    """Return the folder where pictures of failures are kept."""
    return home() / "screenshots"


def game_data_path():
    """Return the path of game_data.json, what the bot read from the game (per build)."""
    return home() / "game_data.json"


def read_json(path, default=None):
    """Return the JSON stored at `path`, or `default` if it is missing or unreadable."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data, indent=None):
    """Write `data` as JSON to `path` atomically.

    The text goes to a temporary file next to it, which then replaces the
    old file in one step, so a crash or a second writer never leaves half
    a file behind.
    """
    path = Path(path)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    temporary.write_text(json.dumps(data, indent=indent), encoding="utf-8")
    os.replace(temporary, path)


def migrate_first(stored):
    """Convert the first config layout (hotkeys, one farm block) to the second."""
    if "towers" not in stored or "farm" not in stored:
        return stored
    rotation = [entry.split(":") for entry in stored["farm"]["towers"].split()]
    return {
        "support": [
            {
                "tower": towers.name_for_key(tower["key"]),
                "upgrades": tower["upgrades"],
                "spot": {"fx": tower["fx"], "fy": tower["fy"]},
            }
            for tower in stored["towers"]
        ],
        "rotation": [{"tower": towers.name_for_key(key), "upgrades": upgrades} for key, upgrades in rotation],
        "farm_spots": stored["farm"]["spots"],
        "safe": stored["safe"],
    }


def migrate(stored):
    """Bring any earlier config layout up to the current one.

    Until version 2 there was one set of positions and no map. They were
    recorded on Monkey Meadow, so that is where they go.
    """
    stored = migrate_first(stored)
    if stored.get("version") == VERSION:
        return stored
    spots = {tower["tower"]: tower["spot"] for tower in stored.get("support", []) if tower.get("spot")}
    if stored.get("safe"):
        spots["safe"] = stored["safe"]
    lists = {"farm": stored["farm_spots"]} if stored.get("farm_spots") else {}
    kept = {name: stored[name] for name in ("rotation", "session", "delay_scale") if name in stored}
    return {
        **kept,
        "version": VERSION,
        "maps": {"monkey_meadow": {**maps.KNOWN["monkey_meadow"], "spots": spots, "lists": lists}},
    }


def load():
    """Return the saved config, with defaults for anything not saved yet."""
    cfg = copy.deepcopy(DEFAULTS)
    stored = read_json(config_path())
    if stored is not None:
        cfg.update(migrate(stored))
    return cfg


def save(cfg):
    """Write the config to disk.

    The menu, an MCP client and the session share one config dict, each on
    its own thread; the copy is taken under `config_lock` so the write never
    sees a dict another thread is growing.
    """
    with config_lock:
        snapshot = copy.deepcopy(cfg)
    write_json(config_path(), snapshot, indent=2)


def game_maps():
    """Return {map name: menu location} from the game's map list, as last read, or {}."""
    return maps.from_game((read_json(game_data_path()) or {}).get("maps") or [])


def new_map_entry(location):
    """Return a fresh config block for a map at menu `location`, with nothing recorded yet."""
    return {**location, "spots": {}, "lists": {}}


def map_entry(cfg, name):
    """Return the config block of map `name`, creating it for a map the bot or the game knows."""
    if name not in cfg["maps"]:
        location = maps.KNOWN.get(name) or game_maps().get(name)
        if location:
            with config_lock:
                cfg["maps"].setdefault(name, new_map_entry(location))
    return cfg["maps"].get(name)


def missing(cfg, plan):
    """Return what still has to be recorded before strategy `plan` can run."""
    entry = map_entry(cfg, plan.map)
    if entry is None:
        return [f"menu location of map '{plan.map}'"]
    gaps = [f"spot '{name}'" for name in [*plan.spots, "safe"] if not entry["spots"].get(name)]
    gaps += [f"spot list '{name}'" for name in plan.lists if not entry["lists"].get(name)]
    return gaps


# -- history ------------------------------------------------------------------
# Pure sums over the history are in rules/records.py.

_history_cache = {"key": None, "entries": []}
_history_lock = threading.Lock()


def record_run(run):
    """Append one finished match to the history; `run` needs result and seconds."""
    line = json.dumps({"day": time.strftime("%Y-%m-%d"), **run}) + "\n"
    with _history_lock, history_path().open("a+b") as history_file:
        if history_file.tell():  # after a torn last line, start a fresh one so this record survives
            history_file.seek(-1, 2)
            if history_file.read(1) != b"\n":
                line = "\n" + line
        history_file.write(line.encode("utf-8"))


def history():
    """Return every recorded match, oldest first.

    Read again only when the file changes. A line that does not parse (a
    crash mid-write) is skipped rather than losing the whole history.
    """
    path = history_path()
    try:
        stat = path.stat()
    except OSError:
        return []
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    with _history_lock:
        if _history_cache["key"] != key:
            entries = []
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    entries.append(json.loads(line))
                except ValueError:
                    continue
            _history_cache.update(key=key, entries=entries)
        return list(_history_cache["entries"])
