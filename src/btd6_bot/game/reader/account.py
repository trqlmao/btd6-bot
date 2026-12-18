"""Readers of the player's account: profile, tower XP, heroes, medals, knowledge, keys."""

import array

from ...rules import towers
from ..process import ARRAY_ITEMS, or_none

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


class AccountReader:
    """Reads the player's profile and the account state kept in it."""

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
                path = array.array("i", process.read(tiers + ARRAY_ITEMS, 12))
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
