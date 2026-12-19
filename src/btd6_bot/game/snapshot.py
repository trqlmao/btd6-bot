"""Record the memory the readers touch, and replay it later without the game.

A snapshot holds the raw bytes behind every reader in READERS, with what
each reader made of them. Replaying runs today's readers on those bytes, so
a test can check them against a real match. Only bytes a reader asked for
are kept. The player's account is never read.

    save(Game(), path)      record the running game
    differences(load(path)) what the readers say now against what they said then
"""

import base64
import gzip
import json
from typing import NamedTuple

from .process import UNREADABLE, Process
from .reader import Game

FORMAT = 1  # raise when old files can no longer be read
# The readers recorded: the live match and the menus, nothing of the account.
READERS = (
    "state", "match_info", "fast_forward", "towers", "selected_tower", "bloon_panel", "placement",
    "abilities", "ability_keys",
    "target_modes", "bloons", "bananas", "tower_stats", "discount_zones", "terrain",
    "menu", "popups", "selection", "map_page",
)  # fmt: skip
# Called before recording, so that the classes they start from are known.
MENU_READERS = ("menu", "popups", "selection", "map_page")


class NotRecorded(LookupError):
    """A replayed reader asked for memory the snapshot does not have: it reads something new."""


class Snapshot(NamedTuple):
    """A recording: where the readers start, the memory, and what the readers returned."""

    build: str | None
    roots: dict  # Game.over's arguments, and the menu classes
    memory: dict  # address -> byte
    unreadable: set  # (address, size) that did not read
    results: dict  # reader call, such as "placed_model 527" -> result, as JSON has it


class Recording(Process):
    """Reads through another Process and keeps every byte.

    A byte is read from the game once and stays as it was then, so readers
    that look at the same object agree even while the match runs on.
    """

    def __init__(self, source):
        """Record reads of `source`, starting with nothing cached."""
        self.handle = None  # the source's to close
        self.forget()
        self.source = source
        self.memory, self.unreadable = {}, set()

    def read(self, address, size):
        """Return `size` bytes at `address`, or None if unreadable."""
        span = range(address, address + size)
        if not all(at in self.memory for at in span):
            data = self.source.read(address, size)
            if data is None:
                self.unreadable.add((address, size))
                return None
            for at, byte in zip(span, data, strict=True):
                self.memory.setdefault(at, byte)
        return bytes(self.memory[at] for at in span)


class Replay(Process):
    """Reads from a snapshot instead of the game."""

    def __init__(self, snapshot):
        """Serve the memory of `snapshot`."""
        self.handle = None
        self.forget()
        self.snapshot = snapshot

    def read(self, address, size):
        """Return recorded bytes, None where the game had none, or raise NotRecorded."""
        if (address, size) in self.snapshot.unreadable:
            return None
        try:
            return bytes(self.snapshot.memory[at] for at in range(address, address + size))
        except KeyError:
            raise NotRecorded(f"0x{address:X} ({size} bytes) is not in the snapshot") from None


def _game(process, roots):
    """Return a Game that reads from `process`."""
    game = Game.over(process, roots["classes"], roots["instance_address"])
    game._menu_classes = dict(roots["menu_classes"])
    return game


def _plain(result):
    """Return `result` the way it comes back from JSON: tuples as lists, keys as text."""
    return json.loads(json.dumps(result))


def _call(game, call):
    """Return what reader call `call` gives: a name, or a name and a number.

    A reader that raises instead of returning None counts as None too, with
    the reason in game.failures.
    """
    name, *numbers = call.split()
    try:
        return _plain(getattr(game, name)(*map(int, numbers)))
    except UNREADABLE as problem:
        game.failures[name] = f"{type(problem).__name__}: {problem}"
        return None


def record(game):
    """Return (Snapshot, {reader: why it failed}) of the running game."""
    for name in MENU_READERS:
        getattr(game, name)()
    roots = {
        "classes": game.classes,
        "instance_address": game.instance_address,
        "menu_classes": game.__dict__.get("_menu_classes", {}),
    }
    recording = Recording(game.process)
    recorded = _game(recording, roots)
    results = {call: _call(recorded, call) for call in READERS}
    for tower, stats in (results["tower_stats"] or {}).items():
        if stats["buffs"]:
            call = f"placed_model {tower}"
            results[call] = _call(recorded, call)
    return Snapshot(game.build, roots, recording.memory, recording.unreadable, results), recorded.failures


def differences(snapshot):
    """Return {reader call: (recorded, now, why it failed)} for every result that changed."""
    game, found = _game(Replay(snapshot), snapshot.roots), {}
    for call, recorded in snapshot.results.items():
        now = _call(game, call)
        if now != recorded:
            found[call] = (recorded, now, game.failures.get(call.split()[0]))
    return found


def _spans(memory):
    """Return [[address, base64]] of `memory`, with neighbouring bytes joined."""
    spans = []
    for address in sorted(memory):
        if not spans or address != spans[-1][0] + len(spans[-1][1]):
            spans.append((address, bytearray()))
        spans[-1][1].append(memory[address])
    return [[address, base64.b64encode(data).decode()] for address, data in spans]


def save(game, path):
    """Record the running game to `path`. Return what `record` returns."""
    snapshot, failures = record(game)
    content = {
        **snapshot._asdict(),
        "format": FORMAT,
        "memory": _spans(snapshot.memory),
        "unreadable": sorted(snapshot.unreadable),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    # No time in the header, so the same recording is always the same file.
    path.write_bytes(gzip.compress(json.dumps(content).encode(), mtime=0))
    return snapshot, failures


def load(path):
    """Return the Snapshot in `path`, or raise ValueError if it is not one this version reads."""
    try:
        content = json.loads(gzip.decompress(path.read_bytes()))
        if content["format"] != FORMAT:
            raise ValueError(f"snapshot format {content['format']}, expected {FORMAT}")
        memory = {}
        for address, data in content["memory"]:
            memory.update(enumerate(base64.b64decode(data), address))
        unreadable = {tuple(span) for span in content["unreadable"]}
        return Snapshot(content["build"], content["roots"], memory, unreadable, content["results"])
    except (EOFError, KeyError, TypeError, gzip.BadGzipFile) as problem:
        raise ValueError(f"{path.name} is not a snapshot: {problem!r}") from None
