r"""User settings and run history, kept outside the repository.

Everything lives in one folder: %APPDATA%\btd6-farm by default, or the path
in the BTD6_FARM_HOME environment variable.

    config.json     what to buy, where, and the session limits
    history.jsonl   one line per finished match
    mem_cache.json  where the game's InGame class is, per game launch
"""

import copy
import json
import os
import time
from pathlib import Path

from . import towers

DEFAULTS = {
    # Towers bought every match, each at its own recorded spot.
    "support": [
        {"tower": "wizard", "upgrades": "0-3-2", "spot": None},
        {"tower": "ninja", "upgrades": "3-0-1", "spot": None},
    ],
    # The towers being farmed. One is used per match, in turn.
    "rotation": [
        {"tower": "druid", "upgrades": "2-0-5"},
        {"tower": "engineer", "upgrades": "2-0-5"},
        {"tower": "ace", "upgrades": "2-0-5"},
    ],
    # Free towers put down on some matches; chance is 0..1.
    "extras": [{"tower": "glue", "chance": 0.5}],
    "farm_spots": [],
    "safe": None,
    # Hours; 0 means no limit.
    "session": {"hours": 2.0, "daily_hours": 6.0},
    # Multiplies every wait. Raise it if the game is slower than the bot.
    "delay_scale": 1.0,
}


def home():
    """Return the settings folder, creating it if needed."""
    root = os.environ.get("BTD6_FARM_HOME") or Path(os.environ.get("APPDATA", Path.home())) / "btd6-farm"
    path = Path(root)
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path():
    """Return the path of config.json."""
    return home() / "config.json"


def history_path():
    """Return the path of history.jsonl."""
    return home() / "history.jsonl"


def cache_path():
    """Return the path of mem_cache.json."""
    return home() / "mem_cache.json"


def migrate(stored):
    """Convert the first config layout (hotkeys, one farm block) to the current one."""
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


def load():
    """Return the saved config, with defaults for anything not saved yet."""
    cfg = copy.deepcopy(DEFAULTS)
    if config_path().exists():
        cfg.update(migrate(json.loads(config_path().read_text())))
    return cfg


def save(cfg):
    """Write the config to disk."""
    config_path().write_text(json.dumps(cfg, indent=2))


def missing(cfg):
    """Return what still has to be recorded before the bot can run."""
    gaps = [f"spot for {tower['tower']}" for tower in cfg["support"] if not tower.get("spot")]
    if not cfg["farm_spots"]:
        gaps.append("farm spots")
    if not cfg["safe"]:
        gaps.append("safe spot")
    return gaps


def record_run(tower, result, seconds):
    """Append one finished match to the history."""
    entry = {"day": time.strftime("%Y-%m-%d"), "tower": tower, "result": result, "seconds": round(seconds)}
    with history_path().open("a") as history:
        history.write(json.dumps(entry) + "\n")


def seconds_today():
    """Return how long the bot has spent in matches today."""
    if not history_path().exists():
        return 0
    today = time.strftime("%Y-%m-%d")
    entries = (json.loads(line) for line in history_path().read_text().splitlines() if line.strip())
    return sum(entry["seconds"] for entry in entries if entry["day"] == today)
