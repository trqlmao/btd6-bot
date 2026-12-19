"""Readers of the game's static data: maps, rounds, income, bloons, heroes, paragons, prices.

Round sets, income sets and maps are read from the GameData singleton and
kept in game_data.json per game build.
"""

import array
import struct

from ..process import ARRAY_ITEMS, or_none

HERO_MAX_LEVEL = 20
TICKS = 60  # of the simulation in a second
PARAGON_DEGREES = 100
ANCESTRY_DEPTH = 20  # a bloon's children nest far less deep than this

# GameModel.paragonDegreeDataModel field -> paragon.DEFAULT_RULES key, and its type.
PARAGON_RULES = {
    "maxPowerFromPops": ("max_pops", "<i"),
    "maxPowerFromMoneySpent": ("max_money", "<i"),
    "maxPowerFromTier5Count": ("max_tier5", "<i"),
    "popsOverX": ("pops_per_power", "<f"),
    "moneySpentOverX": ("money_divisor", "<f"),
    "tier5TowersMultByX": ("tier5_power", "<f"),
    "cashEarnedContributionModifier": ("cash_earned_factor", "<f"),
    "paidContributionPenalty": ("paid_penalty", "<f"),
}


class DataReader:
    """Reads the game model and GameData, which are the same for every player."""

    def round_sets(self):
        """Return {round set name: [[(bloon id, count), ...] per round]}, or None.

        Read from GameData's roundSets and kept in game_data.json until the
        game is updated.
        """
        return self._cached("round_sets", self._read_round_sets)

    @or_none
    def _read_round_sets(self):
        """Read every round set in GameData."""
        process = self.process
        sets = {}
        for name, address in self._named_models("roundSets").items():
            rounds = [
                [(process.string_field(group, "bloon"), process.i32(process.field(group, "count")))
                 for group in process.pointers(process.follow(round_model, "groups") or 0)]
                for round_model in process.pointers(process.follow(address, "rounds"))
            ]  # fmt: skip
            if rounds:
                sets[name] = rounds
        return sets or None

    def round_spawns(self):
        """Return {round set name: [[(bloon id, count, start, end), ...] per round]}, or None.

        Like round_sets() with the seconds between which each group appears,
        counted from the start of its round at normal speed.
        """
        return self._cached("round_spawns", self._read_round_spawns)

    @or_none
    def _read_round_spawns(self):
        """Read when the bloons of every round set in GameData appear."""
        process, sets = self.process, {}
        for name, address in self._named_models("roundSets").items():
            rounds = []
            for round_model in process.pointers(process.follow(address, "rounds")):
                groups = map(process.values, process.pointers(process.follow(round_model, "groups") or 0))
                rounds.append([(group["bloon"], group["count"], round(group["start"] / TICKS, 2),
                                round(group["end"] / TICKS, 2)) for group in groups])  # fmt: skip
            if rounds:
                sets[name] = rounds
        return sets or None

    def _named_models(self, field):
        """Return {_name: model} of the models in GameData array `field`."""
        process = self.process
        found = {}
        for model in process.pointers(process.follow(self._game_data(), field)):
            name = process.string_field(model, "_name")
            if name:
                found[name] = model
        return found

    def income_sets(self):
        """Return {income set name: ([(last round, multiplier), ...], final multiplier)}, or None."""
        return self._cached("income_sets", self._read_income_sets)

    @or_none
    def _read_income_sets(self):
        """Read every income set in GameData."""
        process = self.process
        sets = {}
        for name, address in self._named_models("incomeSets").items():
            table = process.follow(address, "thresholds")
            count = process.array_count(table)
            raw = process.read(table + ARRAY_ITEMS, 8 * count)  # inline structs: int threshold, float multiplier
            steps = [struct.unpack_from("<if", raw, 8 * index) for index in range(count)]
            sets[name] = (
                [(last, round(mult, 4)) for last, mult in steps],
                round(process.unpack(process.field(address, "finalMultiplier"), "<f"), 4),
            )
        return sets or None

    @or_none
    def bloon_cash(self):
        """Return {bloon id: cash for popping it and everything inside it}, or None.

        Each layer pops for $1, so a bloon is worth 1 plus its children.
        """
        process = self.process
        children = {}
        for bloon in process.pointers(process.follow(self._model(), "bloons")):
            spawned = []
            for behavior in process.pointers(process.follow(bloon, "behaviors") or 0):
                if process.class_name(behavior) == "SpawnChildrenModel":
                    spawned += [process.string(c) for c in process.pointers(process.follow(behavior, "children") or 0)]
            children[process.string_field(bloon, "id")] = spawned
        cash = {}

        def worth(name, depth=0):
            """Return the cash for `name` and its children, memoised in `cash`."""
            if name not in cash:
                inside = children.get(name, []) if depth < ANCESTRY_DEPTH else []
                cash[name] = 1 + sum(worth(child, depth + 1) for child in inside)
            return cash[name]

        for name in children:
            worth(name)
        return cash or None

    def map_list(self):
        """Return [[game map id, category index 0-3, has water]] in menu order, or None.

        Read from GameData's map set; debug and browser-only maps are left out.
        Kept in game_data.json, where settings.game_maps finds it.
        """
        return self._cached("maps", self._read_map_list)

    @or_none
    def _read_map_list(self):
        """Read the map set."""
        process = self.process
        found = []
        for details in process.pointers(process.follow(self._game_data(), "mapSet", "Maps", "items")):
            if any(process.boolean(process.field(details, name)) for name in ("isDebug", "isBrowserOnly")):
                continue
            found.append([process.string_field(details, "id"),
                          process.i32(process.field(details, "difficulty")),
                          process.boolean(process.field(details, "hasWater"))])  # fmt: skip
        return found or None

    def _towers_and_upgrades(self, model):
        """Return ({tower name: model}, {upgrade name: model}) from a game or match model."""
        process = self.process
        tower_models = process.pointers(process.follow(model, "towers"))
        upgrade_models = process.pointers(process.follow(model, "upgrades"))
        tower_name = process.object_fields(tower_models[0])["_name"]
        upgrade_name = process.object_fields(upgrade_models[0])["_name"]
        return (
            {process.string(process.u64(t + tower_name)): t for t in tower_models},
            {process.string(process.u64(u + upgrade_name)): u for u in upgrade_models},
        )

    def _next_tower(self, tower_model, wanted=None):
        """Return (upgrade name, tower name) of an upgrade option of `tower_model`.

        With `wanted`, the option leading to the tower of that name; without,
        the first option. None when there is no such option.
        """
        process = self.process
        for option in process.pointers(process.follow(tower_model, "upgrades") or 0):
            target = process.string_field(option, "tower")
            if wanted is None or target == wanted:
                return process.string_field(option, "upgrade"), target
        return None

    @or_none
    def hero_levels(self):
        """Return {hero id: [XP to reach level 2, 3, ... 20]}, or None.

        A hero's levels are tower upgrades like any other ("Quincy" becomes
        "Quincy 2" by an upgrade), and each upgrade's xpCost is the XP that
        level needs. The hero's XP ratio is already in those numbers.
        """
        process = self.process
        model = self._model()
        by_name, upgrades = self._towers_and_upgrades(model)
        levels = {}
        for hero_model in process.pointers(process.follow(model, "heroSet")):
            hero = process.string_field(hero_model, "towerId")
            steps, current = [], by_name.get(hero)
            for level in range(2, HERO_MAX_LEVEL + 1):
                option = self._next_tower(current) if current else None
                if option is None:
                    break
                upgrade = upgrades.get(option[0])
                steps.append(process.i32(process.field(upgrade, "xpCost")) if upgrade else 0)
                current = by_name.get(f"{hero} {level}")
            if steps:
                levels[hero] = steps
        return levels

    @or_none
    def paragon_rules(self):
        """Return the game's paragon degree rules in paragon.DEFAULT_RULES form, or None."""
        process = self.process
        model = process.follow(self._model(), "paragonDegreeDataModel")
        rules = {key: process.unpack(process.field(model, name), kind) for name, (key, kind) in PARAGON_RULES.items()}
        table = process.follow(model, "powerDegreeRequirements")
        count = process.array_count(table)
        rules["degrees"] = list(array.array("i", process.read(table + ARRAY_ITEMS, 4 * count)))
        return rules if count == PARAGON_DEGREES else None

    @or_none
    def paragons(self):
        """Return {game tower id: {"cost", "xp", "owned"}} for every paragon, or None.

        `cost` is the Medium price, `xp` the tower XP that unlocks it, and
        `owned` whether this account has unlocked it.
        """
        process = self.process
        _, upgrades = self._towers_and_upgrades(self._model())
        # Unlocks are upgrades like any other. The profile also has a
        # paragonUpgradesPurchased set, but it misses paragons unlocked later.
        owned = self.unlocked_upgrades() or set()
        return {
            name.removesuffix(" Paragon"): {
                "cost": process.i32(process.field(upgrade, "cost")),
                "xp": process.i32(process.field(upgrade, "xpCost")),
                "owned": name in owned,
            }
            for name, upgrade in upgrades.items()
            if name and name.endswith(" Paragon")
        }

    @or_none
    def prices(self, tower_id):
        """Return what `tower_id` and its upgrades cost in the loaded match, or None.

        The answer is {"tower": cost, "paths": [top, middle, bottom],
        "names": [top, middle, bottom]}, each path a list of five tier
        prices (or upgrade names), with None where a tier was not found.
        The prices are the match's own, so the difficulty is already in
        them; monkey knowledge is not (see knowledge.py). Anything that does
        not read cleanly gives None: callers must be able to buy without a
        price table.
        """
        model = self._match_model()
        return self._price_table(model).get(tower_id) if model else None

    @or_none
    def price_list(self):
        """Return {tower id: prices as in prices()} for every tower, at Medium prices outside a match, or None."""
        return self._price_table(self._current_model()) or None

    @or_none
    def base_prices(self):
        """Return price_list() at Medium prices with no knowledge in it, in a match as well, or None."""
        return self._price_table(self._model()) or None

    def modes(self):
        """Return {difficulty or mode: [{"kind": class name, its fields}]}, what each changes in a match, or None."""
        return self._cached("modes", self._read_modes)

    @or_none
    def _read_modes(self):
        """Read every difficulty and mode in GameData."""
        process = self.process
        found = {}
        for name, mode in self._named_models("mods").items():
            changes = process.pointers(process.follow(mode, "mutatorMods") or 0)
            found[name] = [{"kind": process.class_name(one), **self._own_values(one)} for one in changes]
        return found or None

    def _own_values(self, model):
        """Return the numbers and strings of `model` that its own class declares."""
        own = self.process.members(self.process.u64(model))
        return {name: value for name, value in self.process.values(model).items()
                if name in own and (isinstance(value, str) or not own[name].is_pointer)}  # fmt: skip

    def _price_table(self, model):
        """Read every tower's prices from a match model, once per match.

        Kept by model address and the match's map, difficulty and mode: a
        new match's model can land where the last one was.

        A tower lists the towers it can become (`MonkeyAce` -> `MonkeyAce-100`
        by `Rapid Fire`), and each upgrade carries its cost, so a path's
        prices come from walking that chain.
        """
        info = self.match_info() or {}
        key = (model, info.get("map"), info.get("difficulty"), info.get("mode"))
        if key == self._price_key:
            return self._prices
        process = self.process
        by_name, upgrades = self._towers_and_upgrades(model)
        table = {}
        for base, address in by_name.items():
            if not base or "-" in base:
                continue  # an upgraded form, reached from its base tower
            paths = [[None] * 5 for _ in range(3)]
            names = [[None] * 5 for _ in range(3)]
            for path in range(3):
                source = address
                for tier in range(1, 6):
                    tiers = [0, 0, 0]
                    tiers[path] = tier
                    target = f"{base}-{tiers[0]}{tiers[1]}{tiers[2]}"
                    option = self._next_tower(source, target)
                    if option is None or target not in by_name:
                        break
                    upgrade = upgrades.get(option[0])
                    paths[path][tier - 1] = process.i32(process.field(upgrade, "cost")) if upgrade else None
                    names[path][tier - 1] = option[0]
                    source = by_name[target]
            if any(paths[path][0] is not None for path in range(3)):
                cost = process.unpack(process.field(address, "cost"), "<f")
                table[base] = {"tower": round(cost), "paths": paths, "names": names}
        self._price_key, self._prices = key, table
        return table
