"""Readers of what is on the map: bloons, bananas, and what each tower has done.

Kept apart from match.py on purpose. Buying and menus rely on the readers
there, so a game update that renames a field used here cannot break them.

Positions are (x, y) in world units; rules/camera.py turns them into window
points. Times are in seconds of game time, which passes faster on
fast-forward.
"""

from ..process import UNREADABLE, or_none

FRAMES_PER_SECOND = 60  # the simulation's own clock
CASH_MODEL = "CashModel"
CASH_BEHAVIOR = "Cash"
AGE_BEHAVIOR = "Age"
PERMANENT = -1  # TimedMutator.removeAt of a buff that does not run out
TOWER_CLASS = "Tower"
BANK_BEHAVIOR = "Bank"
DISCOUNT_BEHAVIOR = "DiscountZone"
# tower_stats() key -> field of the simulation's Tower.
TOWER_STATS = {
    "damage": "damageDealt",
    "pops": "pops",
    "cash_earned": "cashEarned",
    "sees_camo": "canTargetCamo",
    "stunned": "<IsStunned>k__BackingField",
}


class FieldReader:
    """Reads the bloons and bananas on the map and the towers' running totals."""

    def _locked(self, holder, name):
        """Return the pointers in the LockList in field `name` of `holder`."""
        return self.process.items(self.process.follow(holder, name, "list") or 0)

    def _behaviors(self, tower, wanted):
        """Return the behaviours of class `wanted` on a tower.

        A tower has some fifteen, mostly of classes seen on the last tower,
        so each class is named once: its address is kept for as long as
        this game process is attached.
        """
        known = self.__dict__.setdefault("_behavior_classes", {})
        found = []
        for behavior in self._locked(tower, "towerBehaviors"):
            klass = self.process.u64(behavior)
            if klass not in known:
                name = self.process.class_name(behavior)
                if not klass or name is None:
                    continue
                known[klass] = name
            if known[klass] == wanted:
                found.append(behavior)
        return found

    @staticmethod
    def _each(read, objects):
        """Return read(object) for every object, leaving out those that vanish meanwhile.

        Bloons pop and bananas expire while the bot reads. But when not one
        object reads, the game has changed: that raises the last error
        rather than passing for an empty map. Nones are left out too.
        """
        found, problem = [], None
        for obj in objects:
            try:
                found.append(read(obj))
            except UNREADABLE as error:
                problem = error
        if problem and not found:
            raise problem
        return [item for item in found if item is not None]

    def _now(self):
        """Return the simulation's frame count."""
        return self._int(self.process.follow(self._simulation(), "time"), "elapsed")

    @or_none
    def match_seconds(self):
        """Return how long the match has run in its own time, which fast-forward speeds up and a pause stops."""
        return None if self._simulation() is None else self._now() / FRAMES_PER_SECOND

    @or_none
    def bloons(self):
        """Return the bloons on the track, or None when they cannot be read.

        Each is {id, name, health, camo, regrow, fortified, moab, boss,
        properties, distance, to_leak, targetable, round, position}.
        `name` and `properties` are as in bloon_models(); distance and
        to_leak are in world units along the track; round is 1-based.
        """
        process = self.process
        simulation = self._simulation()
        if simulation is None:
            return None
        found = []
        for path in process.items(process.follow(simulation, "map", "pathManager", "paths") or 0):
            leak = self._float(path, "leakDist")
            found.extend((bloon, leak) for bloon in self._locked(path, "bloonsList"))
        return self._each(lambda pair: self._bloon(*pair), found)

    def _bloon(self, bloon, leak):
        """Return one bloon as bloons() lists it."""
        wanted = ("<Id>k__BackingField", "health", "bloonModel", "distanceTraveled", "nonTargetable", "spawnRound")
        values = self.process.values(bloon, *wanted)
        traits = ("id", "isCamo", "isGrow", "isFortified", "isMoab", "isBoss", "bloonProperties")
        model = self.process.values(values["bloonModel"], *traits)
        return {
            "id": values["<Id>k__BackingField"],
            "name": model["id"],
            "health": values["health"],
            "camo": model["isCamo"],
            "regrow": model["isGrow"],
            "fortified": model["isFortified"],
            "moab": model["isMoab"],
            "boss": model["isBoss"],
            "properties": model["bloonProperties"],
            "distance": values["distanceTraveled"],
            "to_leak": leak - values["distanceTraveled"],
            "targetable": not values["nonTargetable"],
            "round": values["spawnRound"] + 1,
            "position": self._position(bloon),
        }

    @or_none
    def bananas(self):
        """Return the bananas and crates waiting to be collected, or None when they cannot be read.

        Each is {id, tower, cash, seconds_left, position}: `tower` is the id
        of the farm it came from, as towers() has it, or None. The seconds
        left only run during rounds.
        """
        process = self.process
        simulation = self._simulation()
        if simulation is None:
            return None
        found, holds_cash = [], {}
        for projectile in self._locked(process.follow(simulation, "collisionChecker"), "projectiles"):
            # Decided once per kind, as a busy map has hundreds of darts, and
            # from the model: an expiring banana loses its own behaviours.
            model = process.follow(projectile, "projectileModel")
            if model not in holds_cash:
                parts = process.pointers(process.follow(model, "behaviors") or 0)
                holds_cash[model] = any(process.class_name(part) == CASH_MODEL for part in parts)
            if holds_cash[model]:
                found.append(projectile)
        if not found:
            return []
        # Bananas age on a clock of their own, which stands still between rounds.
        now = self._int(process.follow(simulation, "roundTime"), "elapsed")
        return self._each(lambda projectile: self._banana(projectile, now), found)

    def _banana(self, projectile, now):
        """Return one banana as bananas() lists it, or None when it is collected or expired."""
        process = self.process
        behaviors = {process.class_name(item): item for item in self._locked(projectile, "projectileBehaviors")}
        if not behaviors:
            return None  # expired: the game has taken it apart
        cash = process.values(behaviors[CASH_BEHAVIOR], "cashedIn", "cashMinimum")
        if cash["cashedIn"]:
            return None
        age = behaviors.get(AGE_BEHAVIOR)
        frames = process.values(age, "createdAt", "lifespanFrames") if age else None
        farm = process.follow(projectile, "emittedBy")
        return {
            "id": self._int(projectile, "<Id>k__BackingField"),
            "tower": self._int(farm, "<Id>k__BackingField") if process.class_name(farm) == TOWER_CLASS else None,
            "cash": cash["cashMinimum"],
            "seconds_left": (frames["createdAt"] + frames["lifespanFrames"] - now) / FRAMES_PER_SECOND
            if frames
            else None,
            "position": self._position(projectile),
        }

    @or_none
    def tower_stats(self):
        """Return {tower id: totals and buffs} of the placed towers, or None when they cannot be read.

        Each has damage, pops, cash_earned, sees_camo, stunned, range (in
        world units, buffs included), base_range (without them), buffs and
        bank: the {cash, capacity} of a banana farm's bank, else None.
        """
        entries = self._tower_entries()
        if entries is None:
            return None
        return dict(self._each(self._totals, entries))

    def _totals(self, entry):
        """Return (tower id, totals and buffs) of one TowerToSimulation."""
        tower = self.process.follow(entry, "tower")
        values = self.process.values(tower, "mutators", *TOWER_STATS.values())
        return self._int(entry, "Id"), {
            **{key: values[field] for key, field in TOWER_STATS.items()},
            "range": self._float(self.process.follow(tower, "towerModel"), "range"),
            "base_range": self._float(self.process.follow(tower, "rootModel"), "range"),
            "buffs": self._each(self._buff, self.process.items(values["mutators"])),
            "bank": self._bank(tower),
        }

    @or_none
    def placed_model(self, tower_id):
        """Return {now, base} model trees of a placed tower, as tower_model() has them, or None.

        The game applies buffs to a copy of the tower's model, so `now`
        has the damage, pierce, attack delay and range the tower really
        has, and what differs from `base` is what its buffs do. Takes up to
        about 50 ms, so call it when the buffs change, not in a loop.
        """
        for entry in self._tower_entries() or []:
            if self._int(entry, "Id") == tower_id:
                tower = self.process.follow(entry, "tower")
                models = {"now": "towerModel", "base": "rootModel"}
                return {key: self._node(self.process.follow(tower, field)) for key, field in models.items()}
        return None

    @or_none
    def discount_zones(self):
        """Return the discounts villages give around them, or None when they cannot be read.

        Each is {tower, position, range, discount (a share of the price),
        stack, stack_limit, highest_tier}. Zones with the same `stack` name
        add up to stack_limit of them, for upgrades up to highest_tier.
        """
        entries = self._tower_entries()
        if entries is None:
            return None
        found = []
        for zones in self._each(self._zones, entries):
            found.extend(zones)
        return found

    def _zones(self, entry):
        """Return the discounts of one TowerToSimulation, as discount_zones() lists them."""
        process, found = self.process, []
        tower = process.follow(entry, "tower")
        for behavior in self._behaviors(tower, DISCOUNT_BEHAVIOR):
            model = process.follow(behavior, "discountZoneModel")
            values = process.values(model, "discountMultiplier", "stackName", "stackLimit", "tierCap")
            found.append(
                {
                    "tower": self._int(entry, "Id"),
                    "position": self._position(tower),
                    "range": self._float(process.follow(tower, "towerModel"), "range"),
                    "discount": values["discountMultiplier"],
                    "stack": values["stackName"],
                    "stack_limit": values["stackLimit"],
                    "highest_tier": values["tierCap"],
                }
            )
        return found

    def _bank(self, tower):
        """Return {cash, capacity} of a tower's bank, or None if it has none."""
        for behavior in self._behaviors(tower, BANK_BEHAVIOR):
            capacity = self._float(self.process.follow(behavior, "bankModel"), "capacity")
            return {"cash": self._float(behavior, "cash"), "capacity": capacity}
        return None

    def _buff(self, timed):
        """Return {id, stacks, multiplier, additive, seconds_left} of a buff; None where it has no such number.

        A stacking buff such as Ultraboost is one buff with a stack count.
        """
        values = self.process.values(timed, "mutator", "removeAt")
        effect = self.process.values(
            values["mutator"], "id", "stacks", "stackCount", "multiplier", "additive", optional=True
        )
        # Despite its name, removeAt counts down the frames that are left.
        left = None if values["removeAt"] == PERMANENT else values["removeAt"] / FRAMES_PER_SECOND
        return {
            "id": effect["id"],
            "stacks": effect.get("stacks", effect.get("stackCount")),  # the name depends on the buff
            "multiplier": effect.get("multiplier"),
            "additive": effect.get("additive"),
            "seconds_left": left,
        }
