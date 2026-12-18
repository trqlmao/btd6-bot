"""Read-only access to BTD6's memory, resolving IL2CPP classes and fields by name.

Nothing is written to the game and nothing is injected. Field offsets are
looked up by name in the live IL2CPP runtime, so game updates that only move
fields around do not break it.

Debug CLI:
    python -m btd6_bot.game.mem class InGame            list matching classes and their fields
    python -m btd6_bot.game.mem obj 0x1234ABCD          show an object's class and field values
    python -m btd6_bot.game.mem state                   print the live game state once per second
    python -m btd6_bot.game.mem profile                 print tower XP and the settings the bot reads
"""

import array
import ctypes
import json
import struct
import sys
import time
from ctypes import wintypes

from ..core import settings, ui
from ..game import window
from ..rules import towers

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.windll.user32

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
MEM_PRIVATE = 0x20000
PAGE_NOACCESS = 0x01
PAGE_GUARD = 0x100
WRITABLE = 0x04 | 0x08 | 0x40 | 0x80
CHUNK = 32 * 1024 * 1024
FIELD_ATTRIBUTE_STATIC = 0x10

# Il2CppClass / FieldInfo layout. Name and namespace have sat at these offsets
# for years; the fields pointer is located heuristically per class.
CLASS_NAME = 0x10
CLASS_NAMESPACE = 0x18
CLASS_PARENT = 0x58
FIELD_INFO_SIZE = 0x20
STATIC_FIELDS_AFTER_FIELDS = 7 * 8
STRING_LENGTH = 0x10  # System.String: length, then UTF-16 characters
STRING_CHARS = 0x14
ARRAY_ITEMS = 0x20  # managed array: header, then the items

# The classes the bot reads, with their namespaces. Only InGame is required.
CLASSES = {
    "InGame": "Assets.Scripts.Unity.UI_New.InGame",
    "Game": "Assets.Scripts.Unity",
    "TimeManager": "Assets.Scripts.Simulation",
}


class MemoryBasicInformation(ctypes.Structure):
    """The Win32 MEMORY_BASIC_INFORMATION structure, as VirtualQueryEx fills it."""

    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wintypes.DWORD),
        ("PartitionId", wintypes.WORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


k32.OpenProcess.restype = wintypes.HANDLE
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.ReadProcessMemory.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]


class Process:
    """A read-only handle on the BTD6 process."""

    def __init__(self):
        """Open the process that owns the BTD6 window, for reading only."""
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window.handle(), ctypes.byref(pid))
        self.pid = pid.value
        self.handle = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid.value)
        if not self.handle:
            raise OSError(f"OpenProcess failed (error {ctypes.get_last_error()})")

    def read(self, address, size):
        """Return `size` bytes at `address`, or None if unreadable."""
        buffer = ctypes.create_string_buffer(size)
        done = ctypes.c_size_t()
        if not k32.ReadProcessMemory(self.handle, address, buffer, size, ctypes.byref(done)) or done.value != size:
            return None
        return buffer.raw

    def unpack(self, address, fmt):
        """Read one value in struct format `fmt`, or None if unreadable."""
        data = self.read(address, struct.calcsize(fmt))
        return struct.unpack(fmt, data)[0] if data else None

    def u64(self, address):
        """Read an unsigned 64-bit integer, the size of a pointer."""
        return self.unpack(address, "<Q")

    def i32(self, address):
        """Read a signed 32-bit integer."""
        return self.unpack(address, "<i")

    def f64(self, address):
        """Read a double."""
        return self.unpack(address, "<d")

    def cstr(self, address, limit=128):
        """Return a printable ASCII C string at `address`, or None."""
        data = self.read(address, limit) if address else None
        if not data:
            return None
        text = data.split(b"\0", 1)[0]
        if not text or not all(32 <= c < 127 for c in text):
            return None
        return text.decode()

    def regions(self, writable_private=False):
        """Yield (base, size) for each readable memory region."""
        address = 0
        info = MemoryBasicInformation()
        while k32.VirtualQueryEx(self.handle, address, ctypes.byref(info), ctypes.sizeof(info)):
            base, size = info.BaseAddress or 0, info.RegionSize
            readable = info.State == MEM_COMMIT and not info.Protect & (PAGE_NOACCESS | PAGE_GUARD)
            wanted = not writable_private or (info.Type == MEM_PRIVATE and info.Protect & WRITABLE)
            if readable and wanted:
                yield base, size
            address = base + size

    def scan(self, needles, writable_private=False, align=1):
        """Return {needle: [addresses]} for every needle found in memory."""
        found = {needle: [] for needle in needles}
        overlap = max(len(needle) for needle in needles) - 1
        for base, size in self.regions(writable_private):
            offset = 0
            while offset < size:
                length = min(CHUNK + overlap, size - offset)
                data = self.read(base + offset, length)
                if data:
                    for needle in needles:
                        at = data.find(needle)
                        while at != -1:
                            if (base + offset + at) % align == 0:
                                found[needle].append(base + offset + at)
                            at = data.find(needle, at + 1)
                offset += CHUNK
        for needle in found:
            found[needle] = sorted(set(found[needle]))
        return found

    # -- IL2CPP ------------------------------------------------------------

    def find_classes(self, name, namespace=None):
        """Return [(class_address, namespace)] for classes called `name`."""
        strings = self.scan([b"\0" + name.encode() + b"\0"])
        needles = [struct.pack("<Q", address + 1) for hits in strings.values() for address in hits]
        if not needles:
            return []
        classes = []
        for hits in self.scan(needles, writable_private=True, align=8).values():
            for location in hits:
                klass = location - CLASS_NAME
                space_ptr = self.u64(klass + CLASS_NAMESPACE)
                space = self.cstr(space_ptr or 0)
                # A real class has a namespace string, which may be empty.
                is_class = space_ptr and (space or self.read(space_ptr, 1) == b"\0")
                if is_class and (namespace is None or space == namespace):
                    classes.append((klass, space or ""))
        return sorted(set(classes))

    def find_named(self, wanted):
        """Return {name: class_address} for `wanted`, given as {name: namespace}.

        All names are searched in two passes over memory: one for the name
        strings, one for the classes pointing at them. A class that is not
        found, or found more than once, is left out.
        """
        strings = self.scan([b"\0" + name.encode() + b"\0" for name in wanted])
        names = {address + 1: needle[1:-1].decode() for needle, hits in strings.items() for address in hits}
        targets = set(names)
        found = {}
        for base, size in self.regions(writable_private=True):
            for offset in range(0, size, CHUNK):
                data = self.read(base + offset, min(CHUNK, size - offset))
                if not data:
                    continue
                words = array.array("Q")
                words.frombytes(data[: len(data) - len(data) % 8])
                hits = targets.intersection(words)
                if not hits:
                    continue
                for index, word in enumerate(words):
                    if word in hits:
                        klass = base + offset + index * 8 - CLASS_NAME
                        name = names[word]
                        space = self.cstr(self.u64(klass + CLASS_NAMESPACE) or 0)
                        if space == wanted[name] and self._fields_slot(klass):
                            found.setdefault(name, set()).add(klass)
        return {name: classes.pop() for name, classes in found.items() if len(classes) == 1}

    def find_class(self, name, namespace=None):
        """Return the single class with fields called `name`, or raise."""
        matches = [k for k, _ in self.find_classes(name, namespace) if self._fields_slot(k)]
        if len(matches) != 1:
            raise LookupError(f"{len(matches)} classes named {name} (namespace {namespace})")
        return matches[0]

    def _fields_slot(self, klass):
        """Return the offset inside Il2CppClass of the `fields` pointer."""
        header = self.read(klass, 0x140)
        if not header:
            return None
        for slot in range(0x20, 0x140, 8):
            pointer = struct.unpack_from("<Q", header, slot)[0]
            if pointer and pointer != klass and self.u64(pointer + 0x10) == klass and self.cstr(self.u64(pointer) or 0):
                return slot
        return None

    def fields(self, klass):
        """Return {name: (offset, is_static)} for the fields a class declares."""
        slot = self._fields_slot(klass)
        if slot is None:
            return {}
        array = self.u64(klass + slot)
        result = {}
        for index in range(1024):
            entry = self.read(array + index * FIELD_INFO_SIZE, FIELD_INFO_SIZE)
            if not entry:
                break
            name_ptr, type_ptr, parent, offset = struct.unpack_from("<QQQi", entry)
            name = self.cstr(name_ptr)
            if parent != klass or name is None:
                break
            attrs = self.unpack(type_ptr + 8, "<H") or 0
            result[name] = (offset, bool(attrs & FIELD_ATTRIBUTE_STATIC))
        return result

    def object_fields(self, obj):
        """Return {name: offset} of an object's instance fields, inherited ones included."""
        result = {}
        klass = self.u64(obj) if obj else None
        for _ in range(32):  # deeper than any real class chain
            if not klass or self.cstr(self.u64(klass + CLASS_NAME) or 0) is None:
                break
            for name, (offset, is_static) in self.fields(klass).items():
                if not is_static:
                    result.setdefault(name, offset)
            klass = self.u64(klass + CLASS_PARENT)
        return result

    def follow(self, obj, *names):
        """Follow a chain of object fields by name. Return the last object, or None."""
        for name in names:
            offset = self.object_fields(obj).get(name)
            obj = self.u64(obj + offset) if offset is not None else None
            if not obj:
                return None
        return obj

    def string(self, obj):
        """Return a managed string, or None."""
        length = self.i32(obj + STRING_LENGTH) if obj else None
        if length is None or not 0 <= length < 256:
            return None
        data = self.read(obj + STRING_CHARS, length * 2)
        return data.decode("utf-16-le", "replace") if data is not None else None

    def static_base(self, klass):
        """Return the address of a class's static fields."""
        slot = self._fields_slot(klass)
        return self.u64(klass + slot + STATIC_FIELDS_AFTER_FIELDS) if slot else None

    def class_name(self, obj):
        """Return the class name of a managed object, or None."""
        if not obj or obj % 8:
            return None
        klass = self.u64(obj)
        if not klass or klass % 8:
            return None
        return self.cstr(self.u64(klass + CLASS_NAME) or 0)

    def describe(self, base, klass, static):
        """Print the fields of `klass` with values read relative to `base`."""
        for name, (offset, is_static) in sorted(self.fields(klass).items(), key=lambda item: item[1]):
            if is_static != static or base is None:
                print(f"  +0x{offset:03X} {'static ' if is_static else ''}{name}")
                continue
            raw = self.read(base + offset, 8)
            if raw is None:
                print(f"  +0x{offset:03X} {name}: <unreadable>")
                continue
            value = struct.unpack("<Q", raw)[0]
            target = self.class_name(value)
            hint = (
                f" -> {target}"
                if target
                else f"  i32={struct.unpack_from('<i', raw)[0]} f64={struct.unpack('<d', raw)[0]:.6g}"
            )
            print(f"  +0x{offset:03X} {name}: 0x{value:X}{hint}")


class Game:
    """Live BTD6 match state, read from the InGame singleton and its simulation.

    Cash and health are KonFuze objects; their current value is the `honey`
    double. Every offset is resolved by field name on first use in a match.
    """

    FIRST_VALUE = 0x30  # Dictionary<int, T> entries: array header, then key

    def __init__(self):
        """Attach to the game and locate the InGame singleton."""
        self.process = Process()
        self.classes = self._find_classes()
        if "InGame" not in self.classes:
            raise LookupError("the game's InGame class was not found")
        self.instance_address = self._static("InGame", "instance")
        self.offsets = None

    def _find_classes(self):
        """Locate the classes in CLASSES; the scan runs once per game launch."""
        process = self.process
        try:
            cached = json.loads(settings.cache_path().read_text())
        except (OSError, ValueError):
            cached = {}
        classes = cached.get("classes", {})
        current = cached.get("pid") == process.pid and all(
            process.cstr(process.u64(klass + CLASS_NAME) or 0) == name for name, klass in classes.items()
        )
        if current and set(classes) == set(CLASSES):
            return classes
        ui.info("Scanning game memory (under a minute, once per game launch)...")
        classes = process.find_named(CLASSES)
        settings.cache_path().write_text(json.dumps({"pid": process.pid, "classes": classes}))
        return classes

    def _static(self, klass, field):
        """Return the address of a static field, or None if the class is unknown."""
        address = self.classes.get(klass)
        if not address:
            return None
        fields = self.process.fields(address)
        base = self.process.static_base(address)
        return base + fields[field][0] if base and field in fields else None

    # -- outside a match ------------------------------------------------------

    def profile(self):
        """Return the address of the player's profile, or None."""
        process = self.process
        game = process.u64(self._static("Game", "instance") or 0)
        return process.follow(game, "_playerService", "<Player>k__BackingField", "dataFile", "file", "content")

    def all_tower_xp(self):
        """Return {game tower id: unspent XP} from the profile, or {} if unreadable."""
        process = self.process
        try:
            table = process.follow(self.profile(), "towerXp")
            fields = process.object_fields(table)
            entries = process.u64(table + fields["_entries"])
            result = {}
            honey = None  # the same offset for every value, so it is looked up once
            for index in range(process.i32(table + fields["_count"])):
                entry = entries + ARRAY_ITEMS + index * 24  # hash, next, key, value
                key = process.string(process.u64(entry + 8))
                value = process.u64(entry + 16)
                if key and value:
                    honey = honey or process.object_fields(value)["honey"]
                    result[key] = int(process.f64(value + honey))
            return result
        except (TypeError, KeyError, struct.error):
            return {}

    def tower_xp(self, tower):
        """Return the unspent XP of the tower with catalogue name `tower`, or None."""
        table = {name.lower(): xp for name, xp in self.all_tower_xp().items()}
        return table.get(towers.GAME_IDS.get(tower, tower).lower())

    def auto_start(self):
        """Return the game's auto start setting, or None if unreadable."""
        process = self.process
        try:
            options = process.follow(self.profile(), "inGameSettings")
            return process.unpack(options + process.object_fields(options)["autoPlay"], "<?")
        except (TypeError, KeyError, struct.error):
            return None

    def fast_forward(self):
        """Return whether fast-forward is on, or None if unreadable."""
        address = self._static("TimeManager", "<FastForwardActive>k__BackingField")
        return self.process.unpack(address, "<?") if address else None

    def _hashset(self, obj):
        """Return the strings in a managed HashSet<string>."""
        process = self.process
        fields = process.object_fields(obj)
        slots = process.u64(obj + fields["_slots"])
        found = set()
        for index in range(min(process.i32(obj + fields["_lastIndex"]) or 0, 20000)):
            value = process.u64(slots + ARRAY_ITEMS + index * 16 + 8)  # hash, next, value
            text = process.string(value) if value else None
            if text:
                found.add(text)
        return found

    def _konfuze(self, obj, name):
        """Return the value of the KonFuze field `name` of `obj`."""
        process = self.process
        value = process.follow(obj, name)
        return process.f64(value + process.object_fields(value)["honey"])

    def account(self):
        """Return {monkey_money, rank, xp} from the profile, or None if unreadable."""
        try:
            profile = self.profile()
            return {
                "monkey_money": int(self._konfuze(profile, "monkeyMoney")),
                "rank": int(self._konfuze(profile, "rank")),
                "xp": int(self._konfuze(profile, "xp")),
            }
        except (TypeError, KeyError, struct.error):
            return None

    def unlocked_upgrades(self):
        """Return the names of the upgrades the player has unlocked, or None."""
        try:
            return self._hashset(self.process.follow(self.profile(), "acquiredUpgrades")) or None
        except (TypeError, KeyError, struct.error):
            return None

    def _dictionary(self, obj):
        """Return [(key, value pointer)] of a managed Dictionary<string, object>."""
        process = self.process
        fields = process.object_fields(obj) if obj else {}
        if "_entries" not in fields:
            return []  # a null or empty dictionary
        entries = process.u64(obj + fields["_entries"])
        found = []
        for index in range(min(process.i32(obj + fields["_count"]) or 0, 5000)):
            entry = entries + ARRAY_ITEMS + index * 24  # hash, next, key, value
            key = process.string(process.u64(entry + 8))
            if key:
                found.append((key, process.u64(entry + 16)))
        return found

    def heroes(self):
        """Return {"owned", "prices", "selected"} for heroes, or None if unreadable.

        `owned` is a set of hero ids, `prices` maps every hero id to its
        monkey money price, and `selected` is the primary hero's id.
        """
        process = self.process
        try:
            profile = self.profile()
            owned = self._hashset(process.follow(profile, "unlockedHeroes"))
            model = process.follow(process.u64(self._static("Game", "instance") or 0), "model")
            prices = {}
            for hero in self._pointers(process.follow(model, "heroSet")):
                fields = process.object_fields(hero)
                name = process.string(process.u64(hero + fields["towerId"]))
                if name:
                    prices[name] = process.i32(hero + fields["monkeyMoneyCost"])
            selected = process.string(process.follow(profile, "primaryHero"))
        except (TypeError, KeyError, struct.error):
            return None
        return {"owned": owned, "prices": prices, "selected": selected} if prices else None

    def medals(self):
        """Return {map: {difficulty: {mode: times completed}}} from the profile, or None.

        Only maps the player has opened are in the profile.
        """
        process = self.process
        try:
            maps = process.follow(self.profile(), "mapInfo", "maps")
            result = {}
            times = None  # MapModeInfo.timesCompleted, the same offset for every mode
            for name, info in self._dictionary(maps):
                record = result.setdefault(name, {})
                for difficulty, detail in self._dictionary(process.follow(info, "difficult")):
                    modes = record.setdefault(difficulty, {})
                    for mode, mode_info in self._dictionary(process.follow(detail, "modes")):
                        if not mode_info:
                            continue
                        times = times or process.object_fields(mode_info)["timesCompleted"]
                        modes[mode] = process.i32(mode_info + times) or 0
            return result or None
        except (TypeError, KeyError, struct.error):
            return None

    def _list(self, obj):
        """Return the object pointers in a managed List<T>."""
        process = self.process
        fields = process.object_fields(obj) if obj else {}
        if "_items" not in fields:
            return []
        items = process.u64(obj + fields["_items"])
        count = min(process.i32(obj + fields["_size"]) or 0, 5000)
        return [process.u64(items + ARRAY_ITEMS + index * 8) for index in range(count)]

    def insta_monkeys(self):
        """Return {tower id: {"t-m-b": count}} of the insta monkeys owned, or None.

        Entries with a count of 0 (used up) are left out.
        """
        process = self.process
        try:
            result = {}
            for tower, entries in self._dictionary(process.follow(self.profile(), "instaTowers")):
                owned = {}
                for insta in self._list(entries):
                    tiers = process.follow(insta, "tiers")
                    path = [process.i32(tiers + ARRAY_ITEMS + 4 * index) for index in range(3)]
                    count = int(self._konfuze(insta, "quantity"))
                    if count > 0:
                        key = "-".join(str(tier) for tier in path)
                        owned[key] = owned.get(key, 0) + count
                if owned:
                    result[tower] = owned
            return result
        except (TypeError, KeyError, struct.error):
            return None

    def powers(self):
        """Return {power id: count} of the powers owned, or None."""
        try:
            items = self._dictionary(self.process.follow(self.profile(), "powersData"))
            return {name: int(self._konfuze(data, "quantity")) for name, data in items if data}
        except (TypeError, KeyError, struct.error):
            return None

    def achievements(self):
        """Return every achievement with its progress, or None if unreadable.

        Each is {"name", "progress", "goal", "claimed", "coop", "hidden",
        "loot"}; `loot` is the game's reward text, such as
        "MonkeyMoney:250#InstaMonkey:BombShooter,000".
        """
        process = self.process
        try:
            manager = process.follow(process.u64(self._static("Game", "instance") or 0), "achievementManager")
            found = []
            for item in self._list(process.follow(manager, "activeAchievements")):
                fields = process.object_fields(item)
                model = process.u64(item + fields["achievementModel"])
                about = process.object_fields(model)

                def text(name, model=model, about=about):
                    return process.string(process.u64(model + about[name])) or ""

                found.append({
                    "name": text("type").removeprefix("Achievement"),
                    "progress": process.unpack(item + fields["currentProgress"], "<f") or 0.0,
                    "goal": process.i32(model + about["achievementGoal"]) or 0,
                    "claimed": bool(process.unpack(item + fields["claimed"], "<?")),
                    "coop": bool(process.unpack(model + about["isCoop"], "<?")),
                    "hidden": bool(process.unpack(model + about["hidden"], "<?")),
                    "loot": text("loot"),
                })  # fmt: skip
            return found or None
        except (TypeError, KeyError, struct.error):
            return None

    def game_settings(self):
        """Return the in-game settings the bot cares about, as booleans, or None."""
        process = self.process
        names = {"auto_start": "autoPlay", "double_cash": "doubleCash", "drop_and_lock": "dropAndLock",
                 "hints": "gameHints"}  # fmt: skip
        try:
            options = process.follow(self.profile(), "inGameSettings")
            fields = process.object_fields(options)
            return {key: process.unpack(options + fields[field], "<?") for key, field in names.items()}
        except (TypeError, KeyError, struct.error):
            return None

    def is_flagged(self):
        """Return whether the game marks this account as flagged, or None if unreadable.

        A flagged account plays in a separate pool and is shut out of
        competitive events; the home screen shows two leaves on the
        settings button. The bot refuses to play on one.
        """
        process = self.process
        try:
            game = process.u64(self._static("Game", "instance") or 0)
            player = process.follow(game, "_playerService", "<Player>k__BackingField")
            return process.unpack(player + process.object_fields(player)["<IsFlagged>k__BackingField"], "<?")
        except (TypeError, KeyError, struct.error):
            return None

    def hotkeys(self):
        """Return the game's key bindings, or None if unreadable.

        The answer is {"monkeys": {...}, "gameplay": {...}}, each mapping the
        game's binding name (a tower id, "Upgrade Path 1", "PlayFastForward")
        to (modifier, Input System path), e.g. (0, "<Keyboard>/q"). An
        unbound action has path None. Modifier 0 means a plain key press.
        """
        process = self.process
        try:
            saved = process.follow(self.profile(), "hotkeysData2")
            found = {}
            for part in ("monkeys", "gameplay"):
                bindings = {}
                for name, hotkey in self._dictionary(process.follow(saved, part)):
                    fields = process.object_fields(hotkey)
                    path = process.string(process.u64(hotkey + fields["path"]))
                    bindings[name] = (process.i32(hotkey + fields["modifierKey"]), path or None)
                found[part] = bindings
            return found
        except (TypeError, KeyError, struct.error):
            return None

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
                name = process.string(process.u64(address + process.object_fields(address)["_name"]))
            except (TypeError, KeyError, OSError, struct.error):
                continue
            if name:
                found[name] = address  # later objects of the same name are the live copies
        return found

    def _cached(self, key, read):
        """Return `read()`, kept in game_data.json until the game restarts.

        For data that takes a heap scan and only changes with a game update.
        """
        path = settings.home() / "game_data.json"
        try:
            stored = json.loads(path.read_text())
        except (OSError, ValueError):
            stored = {}
        if stored.get("pid") != self.process.pid:
            stored = {"pid": self.process.pid}
        if key not in stored:
            ui.info(f"Reading {key.replace('_', ' ')} from the game (up to a minute, once per game launch)...")
            value = read()
            if value is None:
                return None
            stored[key] = value
            path.write_text(json.dumps(stored))
        return stored[key]

    def round_sets(self):
        """Return {round set name: [[(bloon id, count), ...] per round]}, or None.

        Every round set the game knows is loaded at all times. Finding them
        takes a heap scan, so the answer is cached until the game restarts.
        """
        return self._cached("round_sets", self._read_round_sets)

    def _read_round_sets(self):
        """Scan for every round set and read its rounds."""
        process = self.process
        try:
            sets = {}
            for name, address in self._instances("RoundSetModel").items():
                rounds = []
                for round_model in self._pointers(process.u64(address + process.object_fields(address)["rounds"])):
                    groups = []
                    for group in self._pointers(process.follow(round_model, "groups") or 0):
                        fields = process.object_fields(group)
                        groups.append(
                            (process.string(process.u64(group + fields["bloon"])), process.i32(group + fields["count"]))
                        )
                    rounds.append(groups)
                if rounds:
                    sets[name] = rounds
            return sets or None
        except (TypeError, KeyError, OSError, struct.error):
            return None

    def income_sets(self):
        """Return {income set name: ([(last round, multiplier), ...], final multiplier)}, or None."""
        return self._cached("income_sets", self._read_income_sets)

    def _read_income_sets(self):
        """Scan for every income set and read its steps."""
        process = self.process
        try:
            sets = {}
            for name, address in self._instances("IncomeSetModel").items():
                fields = process.object_fields(address)
                table = process.u64(address + fields["thresholds"])
                count = process.i32(table + 0x18)
                raw = process.read(table + ARRAY_ITEMS, 8 * count)  # inline structs: int threshold, float multiplier
                steps = [struct.unpack_from("<if", raw, 8 * index) for index in range(count)]
                sets[name] = (
                    [(last, round(mult, 4)) for last, mult in steps],
                    round(process.unpack(address + fields["finalMultiplier"], "<f"), 4),
                )
            return sets or None
        except (TypeError, KeyError, OSError, struct.error):
            return None

    def bloon_cash(self):
        """Return {bloon id: cash for popping it and everything inside it}, or None.

        Each layer pops for $1, so a bloon is worth 1 plus its children.
        """
        process = self.process
        try:
            game = process.u64(self._static("Game", "instance") or 0)
            model = process.follow(game, "model")
            bloons = self._pointers(process.u64(model + process.object_fields(model)["bloons"]))
            fields = process.object_fields(bloons[0])
            children = {}
            for bloon in bloons:
                spawned = []
                for behavior in self._pointers(process.u64(bloon + fields["behaviors"]) or 0):
                    if process.class_name(behavior) == "SpawnChildrenModel":
                        spawned += [
                            process.string(c) for c in self._pointers(process.follow(behavior, "children") or 0)
                        ]
                children[process.string(process.u64(bloon + fields["id"]))] = spawned
            cash = {}

            def worth(name, depth=0):
                if name not in cash:
                    cash[name] = 1 + (
                        sum(worth(child, depth + 1) for child in children.get(name, [])) if depth < 20 else 0
                    )
                return cash[name]

            for name in children:
                worth(name)
            return cash
        except (TypeError, KeyError, IndexError, struct.error):
            return None

    def map_list(self):
        """Return [[game map id, category index 0-3, has water]] in menu order, or None.

        Read from GameData's map set; debug and browser-only maps are left out.
        Kept in game_data.json, where settings.map_entry finds it.
        """
        return self._cached("maps", self._read_map_list)

    def _read_map_list(self):
        """Read the map set."""
        process = self.process
        try:
            klass = process.find_classes("GameData")[0][0]
            data = process.u64(process.static_base(klass) + process.fields(klass)["_instance"][0])
            found = []
            for details in self._pointers(process.follow(data, "mapSet", "Maps", "items")):
                fields = process.object_fields(details)
                if any(process.unpack(details + fields[name], "<?") for name in ("isDebug", "isBrowserOnly")):
                    continue
                found.append([process.string(process.u64(details + fields["id"])),
                              process.i32(details + fields["difficulty"]),
                              process.unpack(details + fields["hasWater"], "<?")])  # fmt: skip
            return found or None
        except (TypeError, KeyError, IndexError, struct.error):
            return None

    def hero_levels(self):
        """Return {hero id: [XP to reach level 2, 3, ... 20]}, or None.

        A hero's levels are tower upgrades like any other ("Quincy" becomes
        "Quincy 2" by an upgrade), and each upgrade's xpCost is the XP that
        level needs. The hero's XP ratio is already in those numbers.
        """
        process = self.process
        try:
            game = process.u64(self._static("Game", "instance") or 0)
            model = process.follow(game, "model")
            fields = process.object_fields(model)
            towers_found = self._pointers(process.u64(model + fields["towers"]))
            upgrades = self._pointers(process.u64(model + fields["upgrades"]))
            tower = process.object_fields(towers_found[0])
            upgrade = process.object_fields(upgrades[0])
            xp = {
                process.string(process.u64(u + upgrade["_name"])): process.i32(u + upgrade["xpCost"]) for u in upgrades
            }
            by_name = {process.string(process.u64(t + tower["_name"])): t for t in towers_found}
            heroes = [process.string(process.u64(h + process.object_fields(h)["towerId"]))
                      for h in self._pointers(process.u64(model + fields["heroSet"]))]  # fmt: skip
            levels = {}
            for hero in heroes:
                steps, current = [], by_name.get(hero)
                for level in range(2, 21):
                    option = (
                        next(iter(self._pointers(process.u64(current + tower["upgrades"]) or 0)), None)
                        if current
                        else None
                    )
                    if option is None:
                        break
                    step = process.object_fields(option)
                    steps.append(xp.get(process.string(process.u64(option + step["upgrade"])), 0))
                    current = by_name.get(f"{hero} {level}")
                if steps:
                    levels[hero] = steps
            return levels
        except (TypeError, KeyError, IndexError, struct.error):
            return None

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

    def paragon_rules(self):
        """Return the game's paragon degree rules in paragon.DEFAULT_RULES form, or None."""
        process = self.process
        try:
            game = process.u64(self._static("Game", "instance") or 0)
            model = process.follow(game, "model", "paragonDegreeDataModel")
            fields = process.object_fields(model)
            rules = {
                key: process.unpack(model + fields[name], kind) for name, (key, kind) in self.PARAGON_RULES.items()
            }
            table = process.u64(model + fields["powerDegreeRequirements"])
            count = process.i32(table + 0x18)
            rules["degrees"] = list(array.array("i", process.read(table + ARRAY_ITEMS, 4 * count)))
            return rules if count == 100 else None
        except (TypeError, KeyError, ValueError, struct.error):
            return None

    def paragons(self):
        """Return {game tower id: {"cost", "xp", "owned"}} for every paragon, or None.

        `cost` is the Medium price, `xp` the tower XP that unlocks it, and
        `owned` whether this account has unlocked it.
        """
        process = self.process
        try:
            game = process.u64(self._static("Game", "instance") or 0)
            model = process.follow(game, "model")
            upgrades = self._pointers(process.u64(model + process.object_fields(model)["upgrades"]))
            fields = process.object_fields(upgrades[0])
            # Unlocks are upgrades like any other. The profile also has a
            # paragonUpgradesPurchased set, but it misses paragons unlocked later.
            owned = self.unlocked_upgrades()
            found = {}
            for upgrade in upgrades:
                name = process.string(process.u64(upgrade + fields["_name"])) or ""
                if name.endswith(" Paragon"):
                    found[name.removesuffix(" Paragon")] = {
                        "cost": process.i32(upgrade + fields["cost"]),
                        "xp": process.i32(upgrade + fields["xpCost"]),
                        "owned": name in owned,
                    }
            return found
        except (TypeError, KeyError, IndexError, struct.error):
            return None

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

    def knowledge(self):
        """Return the player's monkey knowledge, or None if unreadable.

        The answer is {"enabled", "owned", "disabled", "effects"}: effects
        are dicts as knowledge.py describes, for owned and enabled
        knowledge only. Effects of other kinds are listed by kind alone.
        Read once per game launch; knowledge does not change mid-session.
        """
        if getattr(self, "_knowledge", None):
            return self._knowledge
        process = self.process
        try:
            profile = self.profile()
            fields = process.object_fields(profile)
            owned = self._hashset(process.u64(profile + fields["acquiredKnowledge"]))
            disabled = self._hashset(process.u64(profile + fields["disabledKnowledge"]))
            switched_off = process.unpack(profile + fields["knowledgeDisabled"], "<?")
            model = process.follow(process.u64(self._static("Game", "instance") or 0), "model")
            effects = []
            for item in self._pointers(process.follow(model, "allKnowledge")):
                name = process.string(process.follow(item, "_name"))
                if name not in owned or name in disabled:
                    continue
                for mutator in self._pointers(process.follow(item, "mod", "mutatorMods") or 0):
                    effects.append(self._effect(name, mutator))
        except (TypeError, KeyError, struct.error):
            return None
        self._knowledge = {
            "enabled": not switched_off,
            "owned": sorted(owned),
            "disabled": sorted(disabled),
            "effects": effects,
        }
        return self._knowledge

    def _effect(self, name, mutator):
        """Read one knowledge effect into a plain dict."""
        process = self.process
        klass = process.class_name(mutator)
        kind, wanted = self.EFFECTS.get(klass, (klass.removesuffix("ModModel"), []))
        effect = {"knowledge": name, "kind": kind}
        fields = process.object_fields(mutator)
        for key, field, kind_of in wanted:
            address = mutator + fields[field]
            if kind_of in ("str", "list"):
                text = process.string(process.u64(address)) or ""
                effect[key] = [t for t in text.split(",") if t] if kind_of == "list" else text
            else:
                value = process.unpack(address, kind_of)
                effect[key] = value[0] if isinstance(value, tuple) else value
        return effect

    # -- inside a match -------------------------------------------------------

    def match_info(self):
        """Return the loaded match's map, difficulty and mode as the game names them, or None."""
        process = self.process
        model = process.follow(process.u64(self.instance_address), "bridge", "simulation", "model")
        info = {
            "map": process.string(process.follow(model, "map", "mapName")),
            "difficulty": process.string(process.follow(model, "difficultyId")),
            "mode": process.string(process.follow(model, "gameMode")),
        }
        return info if all(info.values()) else None

    def prices(self, tower_id):
        """Return what `tower_id` and its upgrades cost in the loaded match, or None.

        The answer is {"tower": cost, "paths": [top, middle, bottom],
        "names": [top, middle, bottom]}, each path a list of five tier
        prices (or upgrade names), with None where a tier was not found.
        The prices are the match's own, so the difficulty is already in
        them; monkey knowledge is not (see knowledge.py). Anything that does not read cleanly gives None: callers
        must be able to buy without a price table.
        """
        try:
            process = self.process
            model = process.follow(process.u64(self.instance_address), "bridge", "simulation", "model")
            return self._price_table(model).get(tower_id) if model else None
        except (OSError, KeyError, IndexError, TypeError, ValueError, struct.error):
            return None

    def _pointers(self, array):
        """Return the object pointers held by a managed array."""
        count = self.process.i32(array + 0x18)
        if not count or not 0 < count < 20000:
            return []
        return list(struct.unpack(f"<{count}Q", self.process.read(array + 0x20, count * 8)))

    def _price_table(self, model):
        """Read every tower's prices from a game model, once per model.

        Fields are found by name. A tower lists the towers it can become
        (`MonkeyAce` -> `MonkeyAce-100` by `Rapid Fire`), and each upgrade
        carries its cost, so a path's prices come from walking that chain.
        """
        process = self.process
        if model == getattr(self, "_priced_model", None):
            return self._prices
        fields = process.object_fields(model)
        tower_models = self._pointers(process.u64(model + fields["towers"]))
        upgrade_models = self._pointers(process.u64(model + fields["upgrades"]))
        tower = process.object_fields(tower_models[0])
        upgrade = process.object_fields(upgrade_models[0])

        def name(address, offset):
            return process.string(process.u64(address + offset))

        upgrade_cost = {name(u, upgrade["_name"]): process.i32(u + upgrade["cost"]) for u in upgrade_models}
        by_name = {name(t, tower["_name"]): t for t in tower_models}
        step = None  # field offsets of an UpgradePathModel
        table = {}
        for base, address in by_name.items():
            if not base or "-" in base:
                continue
            paths = [[None] * 5 for _ in range(3)]
            names = [[None] * 5 for _ in range(3)]
            for path in range(3):
                source = address
                for tier in range(1, 6):
                    tiers = [0, 0, 0]
                    tiers[path] = tier
                    target = f"{base}-{tiers[0]}{tiers[1]}{tiers[2]}"
                    bought = None
                    for option in self._pointers(process.u64(source + tower["upgrades"]) or 0):
                        step = step or process.object_fields(option)
                        if name(option, step["tower"]) == target:
                            bought = name(option, step["upgrade"])
                            break
                    if bought is None or target not in by_name:
                        break
                    paths[path][tier - 1] = upgrade_cost.get(bought)
                    names[path][tier - 1] = bought
                    source = by_name[target]
            if any(paths[path][0] is not None for path in range(3)):
                cost = process.unpack(address + tower["cost"], "<f")
                table[base] = {
                    "tower": round(cost[0] if isinstance(cost, tuple) else cost),
                    "paths": paths,
                    "names": names,
                }
        self._priced_model, self._prices = model, table
        return table

    def _resolve(self, instance):
        """Walk a live match once, recording the offset of every field used."""
        process = self.process
        offsets = {}

        def follow(obj, name, key=None):
            offsets[key or name] = process.fields(process.u64(obj))[name][0]
            return process.u64(obj + offsets[key or name])

        follow(instance, "popupShowing")
        simulation = follow(follow(instance, "bridge"), "simulation")
        follow(simulation, "<gameWon>k__BackingField", "gameWon")
        follow(simulation, "gameLost")
        follow(follow(simulation, "health"), "honey")
        manager = process.u64(follow(follow(simulation, "cashManagers"), "_entries") + self.FIRST_VALUE)
        if process.class_name(manager) != "CashManager":
            raise LookupError("cash manager not found")
        follow(manager, "cash")
        follow(follow(follow(simulation, "map"), "spawner"), "spawnedRound")
        return offsets

    def state(self):
        """Return a dict of match values, or None when no match is loaded."""
        process = self.process
        try:
            instance = process.u64(self.instance_address)
            if not instance:
                return None
            if self.offsets is None:
                self.offsets = self._resolve(instance)
            o = self.offsets

            def pointer(obj, key):
                return process.u64(obj + o[key])

            def konfuze(obj, key):
                return int(process.f64(pointer(obj, key) + o["honey"]))

            simulation = pointer(pointer(instance, "bridge"), "simulation")
            manager = process.u64(pointer(pointer(simulation, "cashManagers"), "_entries") + self.FIRST_VALUE)
            spawner = pointer(pointer(simulation, "map"), "spawner")
            return {
                "cash": konfuze(manager, "cash"),
                "health": konfuze(simulation, "health"),
                "round": process.i32(spawner + o["spawnedRound"]) + 1,
                "won": process.unpack(simulation + o["gameWon"], "<?"),
                "lost": process.unpack(simulation + o["gameLost"], "<?"),
                "popup": process.unpack(instance + o["popupShowing"], "<?"),
            }
        except (TypeError, KeyError, LookupError, struct.error):
            return None  # a link in the chain is missing: still loading


def main():
    """Run the debug command line described in the module docstring."""
    if sys.argv[1:] == ["state"]:
        game = Game()
        while True:
            print(game.state() or "not in a match")
            time.sleep(1)
    if sys.argv[1:] == ["profile"]:
        game = Game()
        print(f"auto start: {game.auto_start()}   fast forward: {game.fast_forward()}")
        for tower, xp in sorted(game.all_tower_xp().items(), key=lambda item: -item[1]):
            if xp:
                print(f"  {tower:<20} {xp:>12,}")
        return
    if len(sys.argv) != 3 or sys.argv[1] not in ("class", "obj"):
        sys.exit(__doc__)
    process = Process()
    if sys.argv[1] == "class":
        for klass, namespace in process.find_classes(sys.argv[2]):
            static = process.static_base(klass)
            print(f"\n{namespace}.{sys.argv[2]} @ 0x{klass:X}  static_fields=0x{static or 0:X}")
            process.describe(static, klass, static=True)
    else:
        obj = int(sys.argv[2], 16)
        print(f"{process.class_name(obj)} @ 0x{obj:X} (fields of its own class only)")
        process.describe(obj, process.u64(obj), static=False)


if __name__ == "__main__":
    main()
