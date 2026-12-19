"""The core of `Game`: the process, class lookup, the game_data.json cache and the roots.

Classes are found by name in the IL2CPP type-definition table (about a
second per launch, see `process.Process.class_index`). game_data.json
keeps what only changes with a game update (maps, round and income sets,
where the type table sits) by game build, and the class addresses of the
current launch.
"""

import struct

from ...core import settings, ui
from ..process import Process

# The classes looked up at start, with their namespaces (a second, unrelated
# `Game` exists, so the namespace always counts). Only InGame is required.
CLASSES = {
    "InGame": "Assets.Scripts.Unity.UI_New.InGame",
    "Game": "Assets.Scripts.Unity",
    "TimeManager": "Assets.Scripts.Simulation",
    "GameData": "Assets.Scripts.Data",
}


class GameBase:
    """The process, the classes in CLASSES and the roots every reader starts from."""

    def __init__(self):
        """Attach to the game and locate the InGame singleton."""
        self.process = Process()
        self._start_empty()
        self.build = self.process.build()
        # Where the type table sat on this build, checked before use.
        self.process.type_table_rva = self._stored().get("type_table_rva")
        self.classes = self._find_classes()
        if "InGame" not in self.classes:
            raise LookupError("the game's InGame class was not found")
        self.instance_address = self._static("InGame", "instance")

    @classmethod
    def over(cls, process, classes, instance_address):
        """Return a Game reading from `process`, whose classes and InGame static are known already."""
        game = object.__new__(cls)
        game.process, game.build = process, None
        game.classes, game.instance_address = classes, instance_address
        game._start_empty()
        return game

    def _start_empty(self):
        """Set up what readers keep between calls."""
        self.failures = {}  # reader -> why it last returned None; see process.or_none
        self.offsets = None  # field offsets of the match walk, resolved on first use
        self._knowledge = None
        self._price_key = None
        self._prices = None
        self._tower_index = (None, {})  # model address, {tower name: address} in it

    # -- game_data.json -------------------------------------------------------

    def _stored(self):
        """Return game_data.json for this game build, or a fresh record for it.

        Without a readable build the record is kept per launch, as before.
        """
        stored = settings.read_json(settings.game_data_path(), {})
        same = stored.get("build") == self.build if self.build else stored.get("pid") == self.process.pid
        return stored if same else {"build": self.build, "pid": self.process.pid}

    def _update(self, changes):
        """Merge `changes` into game_data.json and return the record written.

        Read, change and write happen under `settings.config_lock`, so two
        threads cannot lose each other's additions.
        """
        with settings.config_lock:
            stored = {**self._stored(), **changes}
            settings.write_json(settings.game_data_path(), stored)
        return stored

    def _cached(self, key, read):
        """Return `read()`, kept in game_data.json until the game is updated.

        For model data that only changes with a game build.
        """
        stored = self._stored()
        if key in stored:
            return stored[key]
        value = read()
        if value is None:
            return None
        return self._update({key: value})[key]

    # -- classes --------------------------------------------------------------

    def _find_classes(self):
        """Locate the classes in CLASSES.

        Addresses kept for this launch are used if each still is a class of
        that name and namespace; otherwise they come from the type table,
        whose place is kept per build, or from a memory scan if that fails.
        """
        process = self.process
        stored = self._stored()
        classes = stored.get("classes", {}) if stored.get("pid") == process.pid else {}
        if set(classes) == set(CLASSES) and all(
            process.is_class(klass, name, CLASSES[name]) for name, klass in classes.items()
        ):
            return classes
        if not process.class_index():
            ui.info("Scanning game memory (under a minute, once per game launch)...")
        classes = process.find_named(CLASSES)
        self._update({"pid": process.pid, "classes": classes, "type_table_rva": process.type_table_rva})
        return classes

    # -- roots ----------------------------------------------------------------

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

    def _instances(self, class_name, namespace=None):
        """Return every live object of `class_name` that has a readable _name, by name.

        Scans the heap for the class pointer, which takes about half a
        minute; callers cache the result. Pass the namespace when known.
        """
        process = self.process
        found = {}
        classes = [klass for klass, _ in process.find_classes(class_name, namespace)]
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

    def _game_data(self):
        """Return the GameData singleton: maps, modes, round and income sets."""
        return self.process.u64(self._static("GameData", "_instance") or 0)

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
