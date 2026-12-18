"""Readers of the player's account: profile, tower XP, heroes, medals, knowledge, keys.

Also saves, progression, lifetime stats, event info and audio settings.
Everything here only reads; nothing claims a reward or changes a setting.
"""

import array
import datetime
import struct
import time

from ...rules import towers
from ..process import ARRAY_ITEMS, UNREADABLE, or_none

# Knowledge is read again after this long, so points spent mid-session show up.
KNOWLEDGE_TTL = 600.0  # seconds

# .NET DateTime: ticks of 100 ns since 0001-01-01; the top 2 bits hold the Kind.
TICKS_PER_SECOND = 10_000_000
TICKS_MASK = (1 << 62) - 1
DOTNET_EPOCH = datetime.datetime(1, 1, 1, tzinfo=datetime.UTC)

# Profile progression held in KonFuze numbers, by the name the bot uses.
PROGRESS_NUMBERS = {
    "veteran_xp": "veteranXp",
    "veteran_rank": "veteranRank",
    "knowledge_points": "knowledgePoints",
    "trophies": "trophies",
    "lifetime_trophies": "lifetimeTrophies",
}

# Profile HashSet<string> fields of unlocks, by the name the bot uses.
PROGRESS_SETS = {
    "unlocked_towers": "unlockedTowers",
    "paragons_purchased": "paragonUpgradesPurchased",
    "tower_skins": "unlockedTowerSkins",
}

# Lifetime counters in profile.analyticsKonFuze, all KonFuze.
STAT_COUNTERS = (
    "gamesPlayed",
    "bloonsPopped",
    "moabsPopped",
    "bfbsPopped",
    "zomgsPopped",
    "ddtsPopped",
    "badsPopped",
    "camosPopped",
    "ceramicsPopped",
    "leadPopped",
    "totalTowersPlaced",
    "totalTowersSold",
    "totalUpgradesPurchased",
    "totalAbilitiesActivated",
    "totalPowersActivated",
    "monkeyMoneyEarned",
    "cashEarned",
    "instaMonkeysUsed",
    "bloonsLeaked",
)

# Plain int32 counters on the profile itself.
PROFILE_COUNTERS = ("completedGame", "highestSeenRound")

# Collection event amounts, all KonFuze, by the name the bot uses.
COLLECTION_AMOUNTS = {
    "collected": "amountCollected",
    "rewarded_for": "amountRewardedFor",
    "last_seen": "amountLastSeen",
}

# Audio channels: audioSettings.bools holds "<channel>Muted" for each muted one,
# and audioSettings.floats maps "<channel>Modifier" to its volume.
AUDIO_CHANNELS = ("fx", "music", "heroVO", "petSounds")
MUTED_SUFFIX = "Muted"
VOLUME_SUFFIX = "Modifier"


def ticks_to_datetime(ticks):
    """Return a .NET DateTime's raw 64-bit value as an aware UTC datetime, or None.

    The low 62 bits count 100 ns ticks from 0001-01-01; the top 2 hold the
    Kind (unspecified, UTC or local), which is ignored. 0 means unset.
    """
    if ticks is None:
        return None
    ticks &= TICKS_MASK
    if not ticks:
        return None
    try:
        return DOTNET_EPOCH + datetime.timedelta(microseconds=ticks // 10)
    except OverflowError:
        return None  # past year 9999: not a real date


def inline_float(raw):
    """Return the float kept inline in a dictionary value slot read as a u64."""
    return struct.unpack("<f", struct.pack("<Q", raw)[:4])[0]


def readable(read, *args):
    """Return `read(*args)`, or None if memory does not read cleanly."""
    try:
        return read(*args)
    except UNREADABLE:
        return None


def whole(number):
    """Return `number` as an int, or None if it is None."""
    return None if number is None else int(number)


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

    def medals(self):
        """Return {map: {difficulty: {mode: times completed}}} from the profile, or None.

        Only maps the player has opened are in the profile. A mode whose
        count does not read is left out, never counted as 0.
        """
        details = self.medal_details()
        if details is None:
            return None
        return {
            name: {
                difficulty: {mode: info["times"] for mode, info in modes.items() if info["times"] is not None}
                for difficulty, modes in record.items()
            }
            for name, record in details.items()
        }

    @or_none
    def medal_details(self):
        """Return {map: {difficulty: {mode: {"times", "best_round", "no_save"}}}}, or None.

        `times` is how often the mode was won, `best_round` the best round
        reached, `no_save` whether it was won without loading a save. A
        field that does not read is None.
        """
        process = self.process
        result = {}
        for name, info in process.dictionary(process.follow(self.profile(), "mapInfo", "maps")):
            record = result.setdefault(name, {})
            for difficulty, detail in process.dictionary(process.follow(info, "difficult")):
                modes = record.setdefault(difficulty, {})
                for mode, mode_info in process.dictionary(process.follow(detail, "modes")):
                    if mode_info:
                        modes[mode] = {
                            "times": process.i32(process.field(mode_info, "timesCompleted")),
                            "best_round": process.i32(process.field(mode_info, "bestRound")),
                            "no_save": process.boolean(process.field(mode_info, "completedWithoutLoadingSave")),
                        }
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
        "MonkeyMoney:250#InstaMonkey:BombShooter,000". A field that does not
        read is None, not 0 or False.
        """
        process = self.process
        manager = process.follow(self._game(), "achievementManager")
        found = []
        for item in process.items(process.follow(manager, "activeAchievements")):
            model = process.u64(process.field(item, "achievementModel"))
            found.append({
                "name": (process.string_field(model, "type") or "").removeprefix("Achievement"),
                "progress": process.unpack(process.field(item, "currentProgress"), "<f"),
                "goal": process.i32(process.field(model, "achievementGoal")),
                "claimed": process.boolean(process.field(item, "claimed")),
                "coop": process.boolean(process.field(model, "isCoop")),
                "hidden": process.boolean(process.field(model, "hidden")),
                "loot": process.string_field(model, "loot"),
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
        Kept for KNOWLEDGE_TTL seconds, so points spent mid-session are seen
        by the next match.
        """
        now = time.monotonic()
        if self._knowledge is None or now - getattr(self, "_knowledge_at", now) >= KNOWLEDGE_TTL:
            self._knowledge = self._read_knowledge()
            self._knowledge_at = now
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

    # -- saves, progress, stats, events, audio --------------------------------

    @or_none
    def saved_games(self):
        """Return the unfinished games kept in the profile, or None if unreadable.

        Each is {"key", "map", "difficulty", "mode", "round", "won",
        "health", "version"}. `key` is the profile's save slot; it is
        usually the map id but not always ("DC" holds FourCircles), so use
        `map`. `won` means the save was kept after a win, into freeplay.
        """
        process = self.process
        found = []
        for key, save in process.dictionary(process.follow(self.profile(), "savedMaps")):
            if not save:
                continue
            found.append({
                "key": key,
                "map": process.string_field(save, "mapName"),
                "difficulty": process.string_field(save, "mapDifficulty"),
                "mode": process.string_field(save, "modeName"),
                "round": process.i32(process.field(save, "round")),
                "won": process.boolean(process.field(save, "matchWon")),
                "health": process.unpack(process.field(save, "health"), "<f"),
                "version": process.string_field(save, "gameVersion"),
            })  # fmt: skip
        return found

    def has_save(self, map_id):
        """Return whether the profile holds a save on map `map_id`, or None if unreadable.

        Picking a map that has one brings up the "Overwrite save?" popup,
        whatever its difficulty and mode.
        """
        saves = self.saved_games()
        if saves is None:
            return None
        return any(save["map"] == map_id for save in saves)

    @or_none
    def progress(self):
        """Return account progression beyond rank and monkey money, or None.

        {"veteran_xp", "veteran_rank", "knowledge_points", "trophies",
        "lifetime_trophies"} are numbers, None where unreadable;
        "unlock_progress" maps a tower still being unlocked to its XP;
        "unlocked_towers", "paragons_purchased" and "tower_skins" are sets
        (None if unreadable); "primary_hero" and "secondary_hero" are hero
        ids or None.
        """
        process, profile = self.process, self.profile()
        found = {key: whole(readable(process.konfuze, profile, field)) for key, field in PROGRESS_NUMBERS.items()}
        found["unlock_progress"] = {
            name: int(process.f64(process.field(value, "honey")))
            for name, value in process.dictionary(process.follow(profile, "towerUnlockProgresses"))
            if value
        }
        for key, field in PROGRESS_SETS.items():
            found[key] = readable(process.hashset, process.follow(profile, field))
        for key, field in (("primary_hero", "primaryHero"), ("secondary_hero", "secondaryHero")):
            found[key] = process.string(process.follow(profile, field))
        return found

    @or_none
    def stats(self):
        """Return lifetime counters, by the game's field names, or None if unreadable.

        Holds the analytics counters in STAT_COUNTERS (gamesPlayed,
        bloonsPopped, cashEarned...) and the profile's completedGame and
        highestSeenRound. A counter that does not read is None.
        """
        process, profile = self.process, self.profile()
        analytics = process.follow(profile, "analyticsKonFuze")
        found = {name: whole(readable(process.konfuze, analytics, name)) for name in STAT_COUNTERS}
        for name in PROFILE_COUNTERS:
            found[name] = readable(lambda field: process.i32(process.field(profile, field)), name)
        return found

    @or_none
    def events(self):
        """Return event info from the profile, read only, or None if unreadable.

        {"collection": {event id: {"collected", "rewarded_for",
        "last_seen"}}, "daily_reward": {"index", "next"}, "bosses",
        "quests"}. `next` is when the next daily reward is due, as a UTC
        datetime, or None. `bosses` and `quests` are only the number of
        entries kept, or None.
        """
        process, profile = self.process, self.profile()
        collection = {}
        for event, data in process.dictionary(process.follow(profile, "collectionEventData")):
            if data:
                collection[event] = {
                    key: whole(readable(process.konfuze, data, field)) for key, field in COLLECTION_AMOUNTS.items()
                }
        ticks = process.unpack(process.field(profile, "nextDailyRewardDateTime"), "<Q")
        bosses, quests = (process.follow(profile, field) for field in ("bossesEventData", "questsSaveData"))
        return {
            "collection": collection,
            "daily_reward": {
                "index": process.i32(process.field(profile, "dailyRewardIndex")),
                "next": ticks_to_datetime(ticks),
            },
            "bosses": len(process.items(bosses)) if bosses else None,
            "quests": len(process.items(quests)) if quests else None,
        }

    @or_none
    def audio(self):
        """Return {"muted": {channel: bool}, "volume": {channel: float}}, or None.

        Channels are those in AUDIO_CHANNELS. A volume missing from the
        profile is None.
        """
        process = self.process
        settings = process.follow(self.profile(), "audioSettings")
        flags = process.hashset(process.follow(settings, "bools"))
        volumes = {
            name.removesuffix(VOLUME_SUFFIX): inline_float(raw)
            for name, raw in process.dictionary(process.follow(settings, "floats"))
        }
        return {
            "muted": {channel: channel + MUTED_SUFFIX in flags for channel in AUDIO_CHANNELS},
            "volume": {channel: volumes.get(channel) for channel in AUDIO_CHANNELS},
        }
