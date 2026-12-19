"""The engine: plays a map again and again, learns from every match, and keeps the best strategy it found.

Runs by itself for as long as it is given. Each attempt is a real match.
What it learns (rules.book) is saved after every one under `solves/`, so
it goes on where it stopped, days later as well. Until there is a win a
plan spends all it can; from then on plans get cheaper, and the cheapest
win is kept.
"""

import json
import time

from ..core import settings, ui
from ..play import session, strategy
from ..rules import book, maker, maps, records
from . import views
from .control import ControlError, driving

SPEND_ALL = 5.0  # how strong to make every round ahead while there is no win


def book_path(map_name, difficulty, mode):
    """Return where what was learned about a map, difficulty and mode is kept."""
    return settings.home() / "solves" / f"{map_name}-{difficulty}-{mode}.json"


def load_book(map_name, difficulty, mode):
    """Return the saved book, or an empty one."""
    path = book_path(map_name, difficulty, mode)
    return book.opened(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else book.new()


def save_book(found, map_name, difficulty, mode):
    """Save a book, whole or not at all."""
    path = book_path(map_name, difficulty, mode)
    path.parent.mkdir(exist_ok=True)
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(found, indent=1), encoding="utf-8")
    draft.replace(path)


def ground_of(controller, map_name, difficulty):
    """Return a map's ground: as saved, or read once from a Sandbox match that is opened and left for it."""
    saved = views.saved_ground(map_name)
    if saved:
        return saved
    ui.info(f"Looking at {map_name} once in Sandbox, to learn its ground.")
    controller.open_sandbox(map_name, difficulty, fresh=True)
    game = controller.attach()
    found = views.keep_ground(game)
    session.Session(controller.cfg, game).navigator.reach_home(leave_match=True)
    if not found:
        raise ControlError(f"The ground of {map_name} cannot be read.")
    return found


def run(controller, map_name, difficulty, mode, hours=0, attempts=0):
    """Play and learn until `hours` or `attempts` are used up (0: no limit), or a session limit or the user ends it.

    Returns the book. The best strategy is left saved as solve-MAP-DIFFICULTY-MODE.
    """
    if controller.running():
        raise ControlError("A session is running.")
    game, name = controller.attach(), f"solve-{map_name}-{difficulty}-{mode}"
    if game.state() is not None:
        raise ControlError("A match is loaded. Go to the BTD6 home screen first.")
    if settings.map_entry(controller.cfg, map_name) is None:
        raise ControlError(f"The menu location of {map_name} is not known.")
    learned, started, player = load_book(map_name, difficulty, mode), time.perf_counter(), None
    with driving():
        ground = ground_of(controller, map_name, difficulty)
        try:
            while not (attempts and player and player.count >= attempts):
                if hours and time.perf_counter() - started >= hours * records.SECONDS_PER_HOUR:
                    break
                won = bool(learned["best"] and learned["best"]["won"])
                made = views.make_strategy(game, controller.cfg, name, difficulty, mode, book.targets(learned), ground,
                                           maker.ENOUGH if won else SPEND_ALL)  # fmt: skip
                cost = sum(buy["cost"] for buy in made["buys"])
                ui.heading(f"Attempt {len(learned['attempts']) + 1}: {len(made['buys'])} buys for ${cost:,}")
                if player is None:
                    player = session.Session({**controller.cfg, "strategy": name}, game)
                player.strategy = strategy.load(name)
                entry = play(player)
                if entry is None:
                    break
                plan = views.copy_made(controller.cfg, name, map_name)
                victory = entry["result"] == records.VICTORY
                better = book.learn(learned, made["strengths"], entry["trial"], victory, cost, plan)
                save_book(learned, map_name, difficulty, mode)
                trial = entry["trial"]
                ui.info(f"{entry['result']} in round {trial['last_round']}, {trial['lives_lost']} lives lost"
                        + (": the best so far" if better else ""))  # fmt: skip
        finally:
            if learned["best"]:
                views.put_back(controller.cfg, name, map_name, learned["best"]["plan"])
    return learned


def play(player):
    """Play one match with a Session. Return its history entry, or None if none was finished."""
    finished = sum(player.results.values())
    player.farm(runs=player.count + 1, hours=0)
    entry = settings.history()[-1] if sum(player.results.values()) > finished else None
    return entry if entry and entry.get("trial") and entry["result"] not in records.ABORTED else None


def solves():
    """Return [{"map", "difficulty", "mode", "attempts", "won", "last_round", "cost"}] of every book, by name."""
    rows = []
    for path in sorted((settings.home() / "solves").glob("*.json")):
        map_name, difficulty, mode = path.stem.split("-", 2)
        found = load_book(map_name, difficulty, mode)
        best = found["best"] or {}
        rows.append({"map": map_name, "difficulty": difficulty, "mode": mode, "attempts": len(found["attempts"]),
                     "won": best.get("won", False), "last_round": best.get("last_round"),
                     "cost": best.get("cost")})  # fmt: skip
    return rows


def check(map_name, difficulty, mode):
    """Raise ControlError for a map, difficulty or mode that cannot be solved."""
    if not map_name:
        raise ControlError("Give --map MAP.")
    if mode not in maps.MODES[difficulty] or mode in maker.UNSUPPORTED:
        raise ControlError(f"'{mode}' on '{difficulty}' cannot be solved yet.")
