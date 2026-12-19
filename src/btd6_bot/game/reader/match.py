"""Readers of the loaded match: its state, towers, selection, placement and abilities.

Every walk starts at the InGame singleton and goes by field name. A match
being torn down leaves pointers to objects that are being reused, so the
readers check the class of the objects they rely on and return None rather
than numbers that may belong to something else.
"""

from ..process import ARRAY_ITEMS, or_none

SIMULATION_CLASS = "Simulation"
CASH_MANAGER_CLASS = "CashManager"
TIERS = 3  # upgrade paths of a tower
INT_SIZE = 4
FLOAT_FORMAT = "<f"
TARGET_TYPE_SIZE = 24  # bytes of one TargetType in an array; its name comes first
ABILITY_ENTRY = 16  # bytes of one AbilityHotkeyInfo in a list: the key, then the button
# UpgradeButton.upgradeStatus values seen in the game; others are returned raw.
STATUS_BUYABLE = 5
STATUS_TOO_EXPENSIVE = 7
STATUS_CLOSED = 0


class MatchReader:
    """Reads the match the InGame singleton holds."""

    # -- helpers ------------------------------------------------------------------

    def _ingame(self):
        """Return the InGame instance, or None outside a match."""
        return self.process.u64(self.instance_address) or None

    def _simulation(self):
        """Return the live Simulation, or None if there is none or it is not one any more."""
        simulation = self.process.follow(self._ingame() or 0, "bridge", "simulation")
        return simulation if self.process.class_name(simulation) == SIMULATION_CLASS else None

    def _flag(self, obj, name):
        """Return boolean field `name` of `obj`."""
        return self.process.boolean(self.process.field(obj, name))

    def _float(self, obj, name):
        """Return single-precision float field `name` of `obj`."""
        return self.process.unpack(self.process.field(obj, name), FLOAT_FORMAT)

    def _int(self, obj, name):
        """Return 32-bit integer field `name` of `obj`."""
        return self.process.i32(self.process.field(obj, name))

    def _position(self, obj):
        """Return the (x, y) of a tower, bloon or projectile, in world units."""
        boxed = self.process.follow(obj, "<Transform>k__BackingField", "position")
        data = self.process.field(boxed, "data")
        return self.process.unpack(data, FLOAT_FORMAT), self.process.unpack(data + INT_SIZE, FLOAT_FORMAT)

    def _time_flag(self, name):
        """Return boolean static `name` of TimeManager, or None if unreadable."""
        address = self._static("TimeManager", name)
        return self.process.boolean(address) if address else None

    def _context(self):
        """Return the UI Context of the local player, or None."""
        process = self.process
        contexts = process.items(process.follow(self._ingame() or 0, "playerContexts") or 0)
        return process.follow(contexts[0], "context") if contexts else None

    def _tower_entries(self):
        """Return the TowerToSimulation pointers of placed towers not destroyed, in placement order."""
        process = self.process
        if self._simulation() is None:
            return None
        entries = process.items(process.follow(self._ingame(), "bridge", "ttss") or 0)
        return [tts for tts in entries if tts and not self._flag(tts, "destroyed")]

    # -- readers ------------------------------------------------------------------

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
        return self._time_flag("<FastForwardActive>k__BackingField")

    @or_none
    def state(self):
        """Return a dict of match values, or None when no match is loaded or any value is unsure.

        Keys: cash, health and lives (the same number), round (1-based, the
        round shown while it runs), won, lost, popup, round_running,
        started, between_rounds, paused, end_round (0-based last round of
        the mode). The class checks run on every call, so a match being
        torn down reads as None rather than stale numbers.
        """
        process = self.process
        instance = self._ingame()
        simulation = self._simulation()
        if not instance or not simulation:
            return None
        manager = process.first_value(process.follow(simulation, "cashManagers") or 0)
        if process.class_name(manager) != CASH_MANAGER_CLASS:
            return None
        spawner = process.follow(simulation, "map", "spawner")
        health = int(process.konfuze(simulation, "health"))
        state = {
            "cash": int(process.konfuze(manager, "cash")),
            "health": health,
            "lives": health,
            "round": self._int(spawner, "spawnedRound") + 1,
            "won": self._flag(simulation, "<gameWon>k__BackingField"),
            "lost": self._flag(simulation, "gameLost"),
            "popup": self._flag(instance, "popupShowing"),
            "round_running": self._flag(spawner, "roundsActive"),
            "started": self._flag(simulation, "gameStarted"),
            "between_rounds": self._time_flag("inBetweenRounds"),
            "paused": self._time_flag("gamePaused"),
            "end_round": self._int(spawner, "endRound"),
        }
        # A half-read state is worse than none: callers act on won and lost.
        return None if any(value is None for value in state.values()) else state

    @or_none
    def towers(self):
        """Return the placed towers, in placement order, or None outside a match.

        Each is {id, name, base, tiers [a, b, c], worth, target,
        position (x, y) in world units, is_hero, hero_level}. A hero's
        level is its model's tier.
        """
        entries = self._tower_entries()
        return None if entries is None else [self._tower(tts) for tts in entries]

    def _tower(self, tts):
        """Return the description of one TowerToSimulation, as towers() lists them."""
        process = self.process
        tower = process.follow(tts, "tower")
        model = process.follow(tower, "towerModel")
        tiers = process.follow(model, "tiers")
        if process.array_count(tiers) != TIERS:
            raise ValueError("tower tiers unreadable")
        is_hero = bool(process.follow(tts, "hero"))
        return {
            "id": self._int(tts, "Id"),
            "name": process.string_field(model, "_name"),
            "base": process.string_field(model, "baseId"),
            "tiers": [process.i32(tiers + ARRAY_ITEMS + index * INT_SIZE) for index in range(TIERS)],
            "worth": self._float(tower, "worth"),
            "target": process.string_field(tower, "<TargetType>k__BackingField"),
            "position": self._position(tower),
            "is_hero": is_hero,
            "hero_level": self._int(model, "tier") if is_hero else None,
        }

    @or_none
    def target_modes(self):
        """Return {tower id: [targeting modes, in menu order]} of the placed towers, or None outside a match.

        The names are those towers() gives as `target`, such as "First". A
        tower whose modes do not read has an empty list.
        """
        entries = self._tower_entries()
        if entries is None:
            return None
        return {self._int(tts, "Id"): self._modes(self.process.follow(tts, "tower", "towerModel")) for tts in entries}

    def _modes(self, model):
        """Return the names of the targeting modes of tower model `model`."""
        process = self.process
        modes = process.follow(model, "targetTypes")
        first = (modes or 0) + ARRAY_ITEMS
        names = [process.string(process.u64(first + i * TARGET_TYPE_SIZE)) for i in range(process.array_count(modes))]
        return names if all(names) else []

    @or_none
    def bloon_panel(self):
        """Return whether the bloon panel of a Sandbox match is open, or None outside a match."""
        if self._simulation() is None:
            return None
        return self._flag(self.process.follow(self._context(), "bloonMenu"), "showing")

    @or_none
    def selected_tower(self):
        """Return {id, panel} for the tower selection, or None outside a match.

        id is the selected tower's id, or None when nothing is selected.
        panel is {showing, paths: [{title, cost, status}], sell_text}: cost
        is the price after discounts and status the raw upgradeStatus
        (STATUS_BUYABLE, STATUS_TOO_EXPENSIVE, STATUS_CLOSED, others raw).
        """
        process = self.process
        if self._simulation() is None:
            return None
        menu = process.follow(self._context(), "towerSelectionMenu")
        if not menu:
            return None
        selected = process.follow(menu, "selectedTower")
        paths = []
        for upgrade in process.pointers(process.follow(menu, "upgradeButtons") or 0):
            button = process.follow(upgrade, "upgradeButton")
            paths.append(
                {
                    "title": process.string_field(button, "title"),
                    "cost": self._float(button, "upgradeCost"),
                    "status": self._int(button, "upgradeStatus"),
                }
            )
        sell = process.follow(menu, "sellText")
        return {
            "id": self._int(selected, "Id") if selected else None,
            "panel": {
                "showing": self._flag(menu, "showing"),
                "paths": paths,
                "sell_text": process.string_field(sell, "m_text") if sell else None,
            },
        }

    @or_none
    def placement(self):
        """Return {holding, tower, valid} for a tower held for placement, or None outside a match.

        valid is whether the ghost may be dropped where it is now, or None
        when no tower is held or the game has no placement mesh yet.
        """
        process = self.process
        if self._simulation() is None:
            return None
        manager = process.follow(self._context(), "inputManager")
        if not manager:
            return None
        if not self._flag(manager, "inTowerMode"):
            return {"holding": False, "tower": None, "valid": None}
        model = process.follow(manager, "towerModel")
        meshes = process.items(process.follow(manager, "placementMeshes") or 0)
        return {
            "holding": True,
            "tower": process.string_field(model, "_name") if model else None,
            "valid": self._flag(meshes[0], "isValid") if meshes and meshes[0] else None,
        }

    @or_none
    def abilities(self):
        """Return the abilities of placed towers, or None outside a match (best effort).

        Each is {tower (id), name (display name), cooldown (frames left),
        ready}. Cooldowns stand still until the first round starts. A tower
        whose abilities do not read is left out.
        """
        entries = self._tower_entries()
        if entries is None:
            return None
        found = []
        for tts in entries:
            found.extend(self._tower_abilities(tts) or [])
        return found

    @or_none
    def ability_keys(self):
        """Return the slots of the ability bar in order, or None outside a match.

        Each is {modifier, path, abilities: [{tower (id), name}]}: the key
        bound to it, as hotkeys() has it, and the copies it uses. Towers with
        the same ability share a slot; a press uses the next copy that is
        ready.
        """
        process = self.process
        if self._simulation() is None:
            return None
        infos = process.follow(self._ingame(), "hotkeys", "abilityHotkeys")
        found = []
        # Each entry is inline: a pointer to the key, then one to the button.
        array, count = process.backing(infos, "_items", "_size")
        for index in range(count):
            entry = array + ARRAY_ITEMS + index * ABILITY_ENTRY
            hotkey, button = process.follow(process.u64(entry), "hotkey"), process.u64(entry + 8)
            found.append(
                {
                    "modifier": self._int(hotkey, "modifierKey"),
                    "path": process.string_field(hotkey, "path"),
                    "abilities": [
                        {
                            "tower": self._int(copy, "tower"),
                            "name": process.string_field(
                                process.follow(copy, "ability", "abilityModel"), "displayName"
                            ),
                        }
                        for copy in process.items(process.follow(button, "abilities"))
                    ],
                }
            )
        return found

    @or_none
    def _tower_abilities(self, tts):
        """Return the abilities of one tower, as abilities() lists them, or None."""
        process = self.process
        tower = process.follow(tts, "tower")
        behaviors = process.items(process.follow(tower, "abilityBehaviorsInDependants", "list") or 0)
        seen, found = set(), []
        for behavior in behaviors:
            ability = process.follow(behavior, "ability")
            if not ability or ability in seen:
                continue  # several behaviors share one ability
            seen.add(ability)
            remaining = self._float(ability, "cooldownTimeRemaining")
            found.append(
                {
                    "tower": self._int(tts, "Id"),
                    "name": process.string_field(process.follow(ability, "abilityModel"), "displayName"),
                    "cooldown": remaining,
                    "ready": remaining <= 0,
                }
            )
        return found
