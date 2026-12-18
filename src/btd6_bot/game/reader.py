"""What the bot reads from BTD6: match state, the player's profile and the game's model.

Every reader resolves fields by name through `process.Process`, and
returns None (or an empty answer) when memory does not read cleanly, so a
game update that renames a field degrades a feature instead of crashing
the bot. Readers that take a heap scan keep their answer in
game_data.json until the game restarts.
"""

import array
import struct

from ..core import settings, ui
from ..rules import towers
from .process import CLASS_NAME, Process, or_none

# The classes found by scan at start, with their namespaces. Only InGame is required.
CLASSES = {
    "InGame": "Assets.Scripts.Unity.UI_New.InGame",
    "Game": "Assets.Scripts.Unity",
    "TimeManager": "Assets.Scripts.Simulation",
}

HERO_MAX_LEVEL = 20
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

# Fields of each knowledge effect, by the class that holds them: (key, field, type).
EFFECTS = {
    "SimTowerDiscountModModel": (
        "TowerDiscount",
        [
            ("towers", "tower", "list"),
            ("heroes", "useAllHeroes", "<?"),
            ("multiplier", "multiplier", "<f"),
            ("subtraction", "subtraction", "<f"),
            ("charges", "charges", "<i"),
        ],
    ),
    "UpgradeCostModModel": (
        "UpgradeCost",
        [
            ("upgrade", "upgradeName", "str"),
            ("amount", "amountReduced", "<i"),
            ("percent", "percentageReduced", "<f"),
        ],
    ),
    "FreeTowerModModel": ("FreeTower", [("tower", "baseTowerID", "str"), ("charges", "charges", "<i")]),
    "StartingCashModModel": ("StartingCash", [("addition", "addition", "<f"), ("multiplier", "multiplier", "<f")]),
    "TowerXpModModel": ("TowerXp", [("multiplier", "multiplier", "<f")]),
    "MonkeyMoneyModModel": ("MonkeyMoney", [("multiplier", "multiplier", "<f")]),
}

# Profile.inGameSettings fields the bot reports, by the name it uses.
GAME_SETTINGS = {
    "auto_start": "autoPlay",
    "double_cash": "doubleCash",
    "drop_and_lock": "dropAndLock",
    "hints": "gameHints",
}


class Game:
    """The running game: match state from the InGame singleton, the rest from the profile and model."""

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

    # -- set up ---------------------------------------------------------------

    def _stored(self):
        """Return game_data.json for this game launch, or a fresh record for it."""
        stored = settings.read_json(settings.game_data_path(), {})
        return stored if stored.get("pid") == self.process.pid else {"pid": self.process.pid}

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

    # -- the profile ----------------------------------------------------------

    def profile(self):
        """Return the address of the player's profile, or None."""
        return self.process.follow(
            self._game(), "_playerService", "<Player>k__BackingField", "dataFile", "file", "content"
        )

    def all_tower_xp(self):
        """Return {game tower id: unspent XP} from the profile, or {} if unreadable."""
        return self._read_tower_xp() or {}

    @or_none
    def _read_tower_xp(self):
        """Read the profile's towerXp dictionary."""
        process = self.process
        return {
            name: int(process.f64(process.field(value, "honey")))
            for name, value in process.dictionary(process.follow(self.profile(), "towerXp"))
            if value
        }

    def tower_xp(self, tower):
        """Return the unspent XP of the tower with catalogue name `tower`, or None."""
        table = {name.lower(): xp for name, xp in self.all_tower_xp().items()}
        return table.get(towers.game_id(tower).lower())

    @or_none
    def account(self):
        """Return {monkey_money, rank, xp} from the profile, or None if unreadable."""
        process, profile = self.process, self.profile()
        return {key: int(process.konfuze(profile, field)) for key, field in
                (("monkey_money", "monkeyMoney"), ("rank", "rank"), ("xp", "xp"))}  # fmt: skip

    @or_none
    def unlocked_upgrades(self):
        """Return the names of the upgrades the player has unlocked, or None."""
        return self.process.hashset(self.process.follow(self.profile(), "acquiredUpgrades")) or None

    @or_none
    def game_settings(self):
        """Return the in-game settings the bot cares about, as booleans, or None."""
        process = self.process
        options = process.follow(self.profile(), "inGameSettings")
        return {key: process.boolean(process.field(options, field)) for key, field in GAME_SETTINGS.items()}

    def auto_start(self):
        """Return the game's auto start setting, or None if unreadable."""
        return (self.game_settings() or {}).get("auto_start")

    def fast_forward(self):
        """Return whether fast-forward is on, or None if unreadable."""
        address = self._static("TimeManager", "<FastForwardActive>k__BackingField")
        return self.process.boolean(address) if address else None

    @or_none
    def heroes(self):
        """Return {"owned", "prices", "selected"} for heroes, or None if unreadable.

        `owned` is a set of hero ids, `prices` maps every hero id to its
        monkey money price, and `selected` is the primary hero's id.
        """
        process, profile = self.process, self.profile()
        owned = process.hashset(process.follow(profile, "unlockedHeroes"))
        prices = {}
        for hero in process.pointers(process.follow(self._model(), "heroSet")):
            name = process.string_field(hero, "towerId")
            if name:
                prices[name] = process.i32(process.field(hero, "monkeyMoneyCost"))
        selected = process.string(process.follow(profile, "primaryHero"))
        return {"owned": owned, "prices": prices, "selected": selected} if prices else None

    @or_none
    def medals(self):
        """Return {map: {difficulty: {mode: times completed}}} from the profile, or None.

        Only maps the player has opened are in the profile.
        """
        process = self.process
        result = {}
        for name, info in process.dictionary(process.follow(self.profile(), "mapInfo", "maps")):
            record = result.setdefault(name, {})
            for difficulty, detail in process.dictionary(process.follow(info, "difficult")):
                modes = record.setdefault(difficulty, {})
                for mode, mode_info in process.dictionary(process.follow(detail, "modes")):
                    if mode_info:
                        modes[mode] = process.i32(process.field(mode_info, "timesCompleted")) or 0
        return result or None

    @or_none
    def insta_monkeys(self):
        """Return {tower id: {"t-m-b": count}} of the insta monkeys owned, or None.

        Entries with a count of 0 (used up) are left out.
        """
        process = self.process
        result = {}
        for tower, entries in process.dictionary(process.follow(self.profile(), "instaTowers")):
            owned = {}
            for insta in process.items(entries):
                tiers = process.follow(insta, "tiers")
                path = array.array("i", process.read(tiers + 0x20, 12))
                count = int(process.konfuze(insta, "quantity"))
                if count > 0:
                    key = "-".join(str(tier) for tier in path)
                    owned[key] = owned.get(key, 0) + count
            if owned:
                result[tower] = owned
        return result

    @or_none
    def powers(self):
        """Return {power id: count} of the powers owned, or None."""
        process = self.process
        items = process.dictionary(process.follow(self.profile(), "powersData"))
        return {name: int(process.konfuze(data, "quantity")) for name, data in items if data}

    @or_none
    def achievements(self):
        """Return every achievement with its progress, or None if unreadable.

        Each is {"name", "progress", "goal", "claimed", "coop", "hidden",
        "loot"}; `loot` is the game's reward text, such as
        "MonkeyMoney:250#InstaMonkey:BombShooter,000".
        """
        process = self.process
        manager = process.follow(self._game(), "achievementManager")
        found = []
        for item in process.items(process.follow(manager, "activeAchievements")):
            model = process.u64(process.field(item, "achievementModel"))
            found.append({
                "name": (process.string_field(model, "type") or "").removeprefix("Achievement"),
                "progress": process.unpack(process.field(item, "currentProgress"), "<f") or 0.0,
                "goal": process.i32(process.field(model, "achievementGoal")) or 0,
                "claimed": bool(process.boolean(process.field(item, "claimed"))),
                "coop": bool(process.boolean(process.field(model, "isCoop"))),
                "hidden": bool(process.boolean(process.field(model, "hidden"))),
                "loot": process.string_field(model, "loot") or "",
            })  # fmt: skip
        return found or None

    @or_none
    def is_flagged(self):
        """Return whether the game marks this account as flagged, or None if unreadable.

        A flagged account plays in a separate pool and is shut out of
        competitive events; the home screen shows two leaves on the
        settings button. The bot refuses to play on one.
        """
        process = self.process
        player = process.follow(self._game(), "_playerService", "<Player>k__BackingField")
        return process.boolean(process.field(player, "<IsFlagged>k__BackingField"))

    @or_none
    def hotkeys(self):
        """Return the game's key bindings, or None if unreadable.

        The answer is {"monkeys": {...}, "gameplay": {...}}, each mapping the
        game's binding name (a tower id, "Upgrade Path 1", "PlayFastForward")
        to (modifier, Input System path), e.g. (0, "<Keyboard>/q"). An
        unbound action has path None. Modifier 0 means a plain key press.
        """
        process = self.process
        saved = process.follow(self.profile(), "hotkeysData2")
        found = {}
        for part in ("monkeys", "gameplay"):
            found[part] = {
                name: (process.i32(process.field(hotkey, "modifierKey")), process.string_field(hotkey, "path") or None)
                for name, hotkey in process.dictionary(process.follow(saved, part))
            }
        return found

    def knowledge(self):
        """Return the player's monkey knowledge, or None if unreadable.

        The answer is {"enabled", "owned", "disabled", "effects"}: effects
        are dicts as knowledge.py describes, for owned and enabled
        knowledge only. Effects of other kinds are listed by kind alone.
        Read once per game launch; knowledge does not change mid-session.
        """
        if self._knowledge is None:
            self._knowledge = self._read_knowledge()
        return self._knowledge

    @or_none
    def _read_knowledge(self):
        """Read owned and disabled knowledge, and the effects of what is on."""
        process, profile = self.process, self.profile()
        owned = process.hashset(process.follow(profile, "acquiredKnowledge"))
        disabled = process.hashset(process.follow(profile, "disabledKnowledge"))
        switched_off = process.boolean(process.field(profile, "knowledgeDisabled"))
        effects = []
        for item in process.pointers(process.follow(self._model(), "allKnowledge")):
            name = process.string(process.follow(item, "_name"))
            if name in owned and name not in disabled:
                for mutator in process.pointers(process.follow(item, "mod", "mutatorMods") or 0):
                    effects.append(self._effect(name, mutator))
        return {"enabled": not switched_off, "owned": sorted(owned), "disabled": sorted(disabled), "effects": effects}

    def _effect(self, name, mutator):
        """Read one knowledge effect into a plain dict."""
        process = self.process
        klass = process.class_name(mutator)
        kind, wanted = EFFECTS.get(klass, (klass.removesuffix("ModModel"), []))
        effect = {"knowledge": name, "kind": kind}
        for key, field, kind_of in wanted:
            address = process.field(mutator, field)
            if kind_of in ("str", "list"):
                text = process.string(process.u64(address)) or ""
                effect[key] = [t for t in text.split(",") if t] if kind_of == "list" else text
            else:
                effect[key] = process.unpack(address, kind_of)
        return effect

    # -- the game model (the same for every player) ---------------------------

    def round_sets(self):
        """Return {round set name: [[(bloon id, count), ...] per round]}, or None.

        Every round set the game knows is loaded at all times. Finding them
        takes a heap scan, so the answer is cached until the game restarts.
        """
        return self._cached("round_sets", self._read_round_sets)

    @or_none
    def _read_round_sets(self):
        """Scan for every round set and read its rounds."""
        process = self.process
        sets = {}
        for name, address in self._instances("RoundSetModel").items():
            rounds = [
                [(process.string_field(group, "bloon"), process.i32(process.field(group, "count")))
                 for group in process.pointers(process.follow(round_model, "groups") or 0)]
                for round_model in process.pointers(process.follow(address, "rounds"))
            ]  # fmt: skip
            if rounds:
                sets[name] = rounds
        return sets or None

    def income_sets(self):
        """Return {income set name: ([(last round, multiplier), ...], final multiplier)}, or None."""
        return self._cached("income_sets", self._read_income_sets)

    @or_none
    def _read_income_sets(self):
        """Scan for every income set and read its steps."""
        process = self.process
        sets = {}
        for name, address in self._instances("IncomeSetModel").items():
            table = process.follow(address, "thresholds")
            count = process.array_count(table)
            raw = process.read(table + 0x20, 8 * count)  # inline structs: int threshold, float multiplier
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
        klass = process.find_classes("GameData")[0][0]
        data = process.u64(process.static_field(klass, "_instance"))
        found = []
        for details in process.pointers(process.follow(data, "mapSet", "Maps", "items")):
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
        rules["degrees"] = list(array.array("i", process.read(table + 0x20, 4 * count)))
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

    # -- inside a match -------------------------------------------------------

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

    def _price_table(self, model):
        """Read every tower's prices from a match model, once per model.

        A tower lists the towers it can become (`MonkeyAce` -> `MonkeyAce-100`
        by `Rapid Fire`), and each upgrade carries its cost, so a path's
        prices come from walking that chain.
        """
        if model == self._priced_model:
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
        self._priced_model, self._prices = model, table
        return table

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


__all__ = ["CLASSES", "CLASS_NAME", "Game"]
