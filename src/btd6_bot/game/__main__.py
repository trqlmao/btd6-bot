"""Debug commands for reading the game's memory; nothing is ever written.

python -m btd6_bot.game look PATH          show what is at a path, such as sim.bloonManager
python -m btd6_bot.game watch PATH         print the fields at a path as they change
python -m btd6_bot.game tower NAME         show what a tower is built from, such as DartMonkey-204
python -m btd6_bot.game bench              time every live reader and count its memory reads
python -m btd6_bot.game snapshot NAME      record what the readers see now, to replay without the game
python -m btd6_bot.game replay FILE        run today's readers on a recording and show what changed
python -m btd6_bot.game class InGame [ns]  list matching classes and their fields
python -m btd6_bot.game state              print the live match state once per second
python -m btd6_bot.game profile            print tower XP and the settings the bot reads

Paths are explained in inspector.py.
"""

import sys
import time
from pathlib import Path

from ..core import settings
from . import bench, inspector, snapshot
from .process import UNREADABLE, Process
from .reader import Game

WATCH_SECONDS = 0.25  # between two reads of a watched path


def look(path):
    """Show what is at `path`."""
    print("\n".join(inspector.look(Game(), path)))


def watch(path):
    """Print the fields at `path` whenever they change."""
    game, last = Game(), {}
    while True:
        try:
            last, changed = inspector.changes(game, path, last)
            print("\n".join(changed), end="\n" if changed else "", flush=True)
        except UNREADABLE as problem:
            print(problem)
            last = {}
            time.sleep(1)
        time.sleep(WATCH_SECONDS)


def tower(name):
    """Show the model tree of tower `name`."""
    node = Game().tower_model(name)
    if not node:
        sys.exit(f"No tower model called {name}")
    print_node(node, 0, "")


def print_node(node, depth, field):
    """Print a model tree, one node per line."""
    values = ", ".join(f"{key}={value}" for key, value in node["values"].items())
    print(f"{'  ' * depth}{field}{node['class']}  {values}")
    for key, nodes in node["children"].items():
        for child in nodes:
            print_node(child, depth + 1, f"{key}: ")


def show_class(name, namespace=None):
    """List the classes called `name` and their fields."""
    process = Process()
    for klass, space in process.find_classes(name, namespace):
        print(f"\n{space}.{name} @ 0x{klass:X}")
        print("\n".join(inspector.describe_class(process, klass)))


def run_bench():
    """Print what each live reader costs."""
    game = Game()
    print("\n".join(bench.report([bench.measure(game, name) for name in bench.LIVE_READERS])))


def take_snapshot(name):
    """Record what the readers see now, and check that it replays."""
    path = settings.home() / "snapshots" / f"{name}.json.gz"
    if path.exists():
        sys.exit(f"{path} exists already")
    taken, failures = snapshot.save(Game(), path)
    print(f"{path}: {len(taken.memory) // 1024} KB read, {path.stat().st_size // 1024} KB on disk")
    for reader, why in failures.items():
        print(f"  {reader} did not read: {why}")
    replay(path)


def replay(path):
    """Run today's readers on the recording in `path` and show what changed."""
    try:
        changed = snapshot.differences(snapshot.load(Path(path)))
    except (OSError, ValueError) as problem:
        sys.exit(str(problem))
    for call, (recorded, now, why) in changed.items():
        print(f"{call}\n  recorded: {recorded}\n  now:      {now}{f'  ({why})' if why else ''}")
    print(f"{len(changed)} readers differ" if changed else "every reader gives what was recorded")


def state():
    """Print the match state once per second."""
    game = Game()
    while True:
        print(game.state() or "not in a match")
        time.sleep(1)


def profile():
    """Print tower XP and the settings the bot reads."""
    game = Game()
    print(f"auto start: {game.auto_start()}   fast forward: {game.fast_forward()}")
    for name, xp in sorted(game.all_tower_xp().items(), key=lambda item: -item[1]):
        if xp:
            print(f"  {name:<20} {xp:>12,}")


# Command -> (function, how many arguments it takes at least and at most).
COMMANDS = {
    "look": (look, 1, 1),
    "watch": (watch, 1, 1),
    "tower": (tower, 1, 1),
    "bench": (run_bench, 0, 0),
    "snapshot": (take_snapshot, 1, 1),
    "replay": (replay, 1, 1),
    "class": (show_class, 1, 2),
    "state": (state, 0, 0),
    "profile": (profile, 0, 0),
}


def main(argv):
    """Run the debug command in `argv`, as described in the module docstring."""
    command, fewest, most = COMMANDS.get(argv[0] if argv else "", (None, 0, 0))
    if command is None or not fewest <= len(argv) - 1 <= most:
        sys.exit(__doc__)
    try:
        command(*argv[1:])
    except inspector.BadPath as problem:
        sys.exit(str(problem))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main(sys.argv[1:])
