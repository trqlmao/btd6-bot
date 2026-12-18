"""Readers of the loaded match: its state, what it is, and fast-forward."""

from ..process import or_none


class MatchReader:
    """Reads the match the InGame singleton holds."""

    @or_none
    def match_info(self):
        """Return the loaded match's map, difficulty and mode as the game names them, or None."""
        process, model = self.process, self._match_model()
        info = {
            "map": process.string(process.follow(model, "map", "mapName")),
            "difficulty": process.string(process.follow(model, "difficultyId")),
            "mode": process.string(process.follow(model, "gameMode")),
        }
        return info if all(info.values()) else None

    def fast_forward(self):
        """Return whether fast-forward is on, or None if unreadable."""
        address = self._static("TimeManager", "<FastForwardActive>k__BackingField")
        return self.process.boolean(address) if address else None

    @or_none
    def state(self):
        """Return a dict of match values, or None when no match is loaded (or it is still loading)."""
        process = self.process
        instance = process.u64(self.instance_address)
        if not instance:
            return None
        if self.offsets is None:
            self.offsets = self._resolve(instance)
        o = self.offsets

        def pointer(obj, key):
            """Return the pointer held in the field recorded as `key`."""
            return process.u64(obj + o[key])

        def konfuze(obj, key):
            """Return the KonFuze value held in the field recorded as `key`."""
            return int(process.f64(pointer(obj, key) + o["honey"]))

        simulation = pointer(pointer(instance, "bridge"), "simulation")
        manager = process.first_value(pointer(simulation, "cashManagers"))
        spawner = pointer(pointer(simulation, "map"), "spawner")
        return {
            "cash": konfuze(manager, "cash"),
            "health": konfuze(simulation, "health"),
            "round": process.i32(spawner + o["spawnedRound"]) + 1,
            "won": process.boolean(simulation + o["gameWon"]),
            "lost": process.boolean(simulation + o["gameLost"]),
            "popup": process.boolean(instance + o["popupShowing"]),
        }
