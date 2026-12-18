"""Read-only access to BTD6's memory, resolving IL2CPP classes and fields by name.

Nothing is written to the game and nothing is injected. Field offsets are
looked up by name in the live IL2CPP runtime, so game updates that only move
fields around do not break it.

Debug CLI:
    python -m btd6_farm.mem class InGame            list matching classes and their fields
    python -m btd6_farm.mem obj 0x1234ABCD          show an object's class and field values
    python -m btd6_farm.mem state                   print the live game state once per second
"""

import ctypes
import json
import struct
import sys
import time
from ctypes import wintypes

from . import settings, ui, window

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
FIELD_INFO_SIZE = 0x20
STATIC_FIELDS_AFTER_FIELDS = 7 * 8

INGAME_NAMESPACE = "Assets.Scripts.Unity.UI_New.InGame"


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
        klass = self._ingame_class()
        self.instance_address = self.process.static_base(klass) + self.process.fields(klass)["instance"][0]
        self.offsets = None

    def _ingame_class(self):
        """Find the InGame class; the slow scan runs once per game launch."""
        process = self.process
        try:
            cached = json.loads(settings.cache_path().read_text())
        except (OSError, ValueError):
            cached = {}
        klass = cached.get("InGame")
        if (
            cached.get("pid") == process.pid
            and klass
            and process.cstr(process.u64(klass + CLASS_NAME) or 0) == "InGame"
        ):
            return klass
        ui.info("Scanning game memory for InGame (about 2 minutes, once per game launch)...")
        klass = process.find_class("InGame", INGAME_NAMESPACE)
        settings.cache_path().write_text(json.dumps({"pid": process.pid, "InGame": klass}))
        return klass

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
