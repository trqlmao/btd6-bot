"""The core of `Game`: the process, class lookup, the game_data.json cache and the roots.

Readers that take a heap scan keep their answer in game_data.json until
the game restarts.
"""

import struct

from ...core import settings, ui
from ..process import Process

# The classes found by scan at start, with their namespaces. Only InGame is required.
CLASSES = {
    "InGame": "Assets.Scripts.Unity.UI_New.InGame",
    "Game": "Assets.Scripts.Unity",
    "TimeManager": "Assets.Scripts.Simulation",
}


class GameBase:
    """The process, the classes in CLASSES and the roots every reader starts from."""

    def __init__(self):
        """Attach to the game and locate the InGame singleton."""
        self.process = Process()
        self.classes = self._find_classes()
        if "InGame" not in self.classes:
            raise LookupError("the game's InGame class was not found")
        self.instance_address = self._static("InGame", "instance")
        self.offsets = None  # field offsets of the match walk, resolved on first use
        self._knowledge = None
        self._priced_model = None
        self._prices = None

    def _stored(self):
        """Return game_data.json for this game launch, or a fresh record for it."""
        stored = settings.read_json(settings.game_data_path(), {})
        return stored if stored.get("pid") == self.process.pid else {"pid": self.process.pid}

    def _cached(self, key, read):
        """Return `read()`, kept in game_data.json until the game restarts.

        For data that takes a heap scan and only changes with a game update.
        """
        stored = self._stored()
        if key not in stored:
            ui.info(f"Reading {key.replace('_', ' ')} from the game (up to a minute, once per game launch)...")
            value = read()
            if value is None:
                return None
            stored = {**self._stored(), key: value}
            settings.write_json(settings.game_data_path(), stored)
        return stored[key]

    def _find_classes(self):
        """Locate the classes in CLASSES; the scan runs once per game launch."""
        process = self.process
        stored = self._stored()
        classes = stored.get("classes", {})
        current = set(classes) == set(CLASSES) and all(
            process.class_at(klass) == name for name, klass in classes.items()
        )
        if current:
            return classes
        ui.info("Scanning game memory (under a minute, once per game launch)...")
        classes = process.find_named(CLASSES)
        settings.write_json(settings.game_data_path(), {**self._stored(), "classes": classes})
        return classes

    def _static(self, klass, field):
        """Return the address of a static field, or None if the class is unknown."""
        address = self.classes.get(klass)
        return self.process.static_field(address, field) if address else None

    def _game(self):
        """Return the Game singleton, the root of the profile and the model."""
        return self.process.u64(self._static("Game", "instance") or 0)

    def _model(self):
        """Return the game's GameModel: every tower, upgrade, hero and bloon there is."""
        return self.process.follow(self._game(), "model")

    def _match_model(self):
        """Return the loaded match's own model, or None outside a match."""
        return self.process.follow(self.process.u64(self.instance_address), "bridge", "simulation", "model")

    def _instances(self, class_name):
        """Return every live object of `class_name` that has a readable _name, by name.

        Scans the heap for the class pointer, which takes about half a
        minute; callers cache the result.
        """
        process = self.process
        found = {}
        classes = [klass for klass, _ in process.find_classes(class_name)]
        if not classes:
            return found
        hits = process.scan([struct.pack("<Q", klass) for klass in classes], writable_private=True, align=8)
        for address in sorted(set().union(*hits.values())):
            try:
                name = process.string_field(address, "_name")
            except (TypeError, KeyError, OSError, struct.error):
                continue
            if name:
                found[name] = address  # later objects of the same name are the live copies
        return found

    def _resolve(self, instance):
        """Walk a live match once, recording the offset of every field used."""
        process = self.process
        offsets = {}

        def follow(obj, name, key=None):
            """Record the offset of field `name` of `obj` and return what it points at."""
            offsets[key or name] = process.fields(process.u64(obj))[name][0]
            return process.u64(obj + offsets[key or name])

        follow(instance, "popupShowing")
        simulation = follow(follow(instance, "bridge"), "simulation")
        follow(simulation, "<gameWon>k__BackingField", "gameWon")
        follow(simulation, "gameLost")
        follow(follow(simulation, "health"), "honey")
        manager = process.first_value(follow(simulation, "cashManagers"))
        if process.class_name(manager) != "CashManager":
            raise LookupError("cash manager not found")
        follow(manager, "cash")
        follow(follow(follow(simulation, "map"), "spawner"), "spawnedRound")
        return offsets
