"""Read-only access to the BTD6 process: raw memory, IL2CPP classes and managed collections.

Nothing is written to the game and nothing is injected: the process is
opened with query and read rights only. Classes and fields are found by
name in the live IL2CPP runtime, so game updates that only move fields
around do not break anything.

`Process` knows memory and the IL2CPP runtime, but nothing about BTD6;
`reader.Game` uses it to read the game itself.
"""

import array
import ctypes
import functools
import struct
from ctypes import wintypes

from . import window

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.windll.user32

# -- Win32 --------------------------------------------------------------------

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
MEM_PRIVATE = 0x20000
PAGE_NOACCESS = 0x01
PAGE_GUARD = 0x100
WRITABLE = 0x04 | 0x08 | 0x40 | 0x80  # PAGE_READWRITE, WRITECOPY and their EXECUTE forms
CHUNK = 32 * 1024 * 1024  # bytes read at a time while scanning

# -- IL2CPP layout ------------------------------------------------------------
# Name and namespace have sat at these offsets for years; the fields pointer
# is located per class by `Process.fields_slot`.

CLASS_NAME = 0x10
CLASS_NAMESPACE = 0x18
CLASS_PARENT = 0x58
CLASS_HEADER = 0x140  # bytes of Il2CppClass searched for the fields pointer
FIELD_INFO_SIZE = 0x20  # FieldInfo: name, type, parent, offset
FIELD_ATTRIBUTE_STATIC = 0x10
STATIC_FIELDS_AFTER_FIELDS = 7 * 8
MAX_FIELDS = 1024
MAX_CLASS_DEPTH = 32  # deeper than any real inheritance chain

# -- managed objects ----------------------------------------------------------

STRING_LENGTH = 0x10  # System.String: length, then UTF-16 characters
STRING_CHARS = 0x14
MAX_STRING = 256
ARRAY_LENGTH = 0x18  # managed array: header, length, then the items
ARRAY_ITEMS = 0x20
DICT_ENTRY = 24  # Dictionary<K, V> entry: hash, next, key, value
DICT_KEY = 8
DICT_VALUE = 16
SET_SLOT = 16  # HashSet<T> slot: hash, next, value
SET_VALUE = 8
MAX_ITEMS = 20000  # a larger count means the read went astray

# What a failed read raises somewhere along a chain of pointers: a None
# where an address was due, a field name the class does not have, a short
# read. All of them mean "not readable right now".
UNREADABLE = (TypeError, ValueError, LookupError, OSError, struct.error)


def or_none(method):
    """Make a reader return None instead of raising when memory does not read cleanly."""

    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except UNREADABLE:
            return None

    return wrapper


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
k32.CloseHandle.argtypes = [wintypes.HANDLE]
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
        self._fields = {}  # class address -> its declared fields, which never change

    def close(self):
        """Release the process handle."""
        if self.handle:
            k32.CloseHandle(self.handle)
            self.handle = None

    def __del__(self):
        """Release the process handle when the object goes away."""
        self.close()

    # -- raw memory -----------------------------------------------------------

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

    def boolean(self, address):
        """Read a one-byte boolean."""
        return self.unpack(address, "<?")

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
            for offset in range(0, size, CHUNK):
                data = self.read(base + offset, min(CHUNK + overlap, size - offset))
                if not data:
                    continue
                for needle in needles:
                    at = data.find(needle)
                    while at != -1:
                        if (base + offset + at) % align == 0:
                            found[needle].append(base + offset + at)
                        at = data.find(needle, at + 1)
        return {needle: sorted(set(hits)) for needle, hits in found.items()}

    # -- IL2CPP classes -------------------------------------------------------

    def class_at(self, klass):
        """Return the name of the class at address `klass`, or None if it is not one."""
        return self.cstr(self.u64(klass + CLASS_NAME) or 0)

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
                        if space == wanted[name] and self.fields_slot(klass):
                            found.setdefault(name, set()).add(klass)
        return {name: classes.pop() for name, classes in found.items() if len(classes) == 1}

    def find_class(self, name, namespace=None):
        """Return the single class with fields called `name`, or raise LookupError."""
        matches = [k for k, _ in self.find_classes(name, namespace) if self.fields_slot(k)]
        if len(matches) != 1:
            raise LookupError(f"{len(matches)} classes named {name} (namespace {namespace})")
        return matches[0]

    def fields_slot(self, klass):
        """Return the offset inside Il2CppClass of the `fields` pointer, or None.

        It is the first pointer in the header to an array of FieldInfo
        whose first entry has a name and points back at the class.
        """
        header = self.read(klass, CLASS_HEADER)
        if not header:
            return None
        for slot in range(0x20, CLASS_HEADER, 8):
            pointer = struct.unpack_from("<Q", header, slot)[0]
            if pointer and pointer != klass and self.u64(pointer + 0x10) == klass and self.cstr(self.u64(pointer) or 0):
                return slot
        return None

    def fields(self, klass):
        """Return {name: (offset, is_static)} for the fields a class declares.

        Cached per class: a class's layout cannot change while the game runs.
        """
        if klass in self._fields:
            return self._fields[klass]
        slot = self.fields_slot(klass)
        if slot is None:
            return {}
        table = self.u64(klass + slot)
        result = {}
        for index in range(MAX_FIELDS):
            entry = self.read(table + index * FIELD_INFO_SIZE, FIELD_INFO_SIZE)
            if not entry:
                break
            name_ptr, type_ptr, parent, offset = struct.unpack_from("<QQQi", entry)
            name = self.cstr(name_ptr)
            if parent != klass or name is None:
                break
            attrs = self.unpack(type_ptr + 8, "<H") or 0
            result[name] = (offset, bool(attrs & FIELD_ATTRIBUTE_STATIC))
        if result:
            self._fields[klass] = result
        return result

    def object_fields(self, obj):
        """Return {name: offset} of an object's instance fields, inherited ones included."""
        result = {}
        klass = self.u64(obj) if obj else None
        for _ in range(MAX_CLASS_DEPTH):
            if not klass or self.class_at(klass) is None:
                break
            for name, (offset, is_static) in self.fields(klass).items():
                if not is_static:
                    result.setdefault(name, offset)
            klass = self.u64(klass + CLASS_PARENT)
        return result

    def static_base(self, klass):
        """Return the address of a class's static fields."""
        slot = self.fields_slot(klass)
        return self.u64(klass + slot + STATIC_FIELDS_AFTER_FIELDS) if slot else None

    def static_field(self, klass, name):
        """Return the address of static field `name` of class `klass`, or None."""
        fields = self.fields(klass)
        base = self.static_base(klass)
        return base + fields[name][0] if base and name in fields else None

    def class_name(self, obj):
        """Return the class name of a managed object, or None."""
        if not obj or obj % 8:
            return None
        klass = self.u64(obj)
        if not klass or klass % 8:
            return None
        return self.class_at(klass)

    # -- managed objects ------------------------------------------------------

    def field(self, obj, name):
        """Return the address of field `name` inside `obj`; raises KeyError if it has none."""
        return obj + self.object_fields(obj)[name]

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
        if length is None or not 0 <= length < MAX_STRING:
            return None
        data = self.read(obj + STRING_CHARS, length * 2)
        return data.decode("utf-16-le", "replace") if data is not None else None

    def string_field(self, obj, name):
        """Return the managed string held in field `name` of `obj`, or None."""
        return self.string(self.u64(self.field(obj, name)))

    def konfuze(self, obj, name):
        """Return the value of KonFuze field `name` of `obj`.

        The game keeps money, XP and counts in KonFuze objects, whose
        current value is the double `honey`.
        """
        value = self.follow(obj, name)
        return self.f64(self.field(value, "honey"))

    def array_count(self, managed_array):
        """Return the length of a managed array, or 0 if it looks wrong."""
        count = self.i32(managed_array + ARRAY_LENGTH) if managed_array else None
        return count if count and 0 < count < MAX_ITEMS else 0

    def pointers(self, managed_array):
        """Return the object pointers held by a managed array."""
        count = self.array_count(managed_array)
        if not count:
            return []
        return list(struct.unpack(f"<{count}Q", self.read(managed_array + ARRAY_ITEMS, count * 8)))

    def dictionary(self, obj):
        """Return [(key, value pointer)] of a managed Dictionary<string, object>."""
        fields = self.object_fields(obj) if obj else {}
        if "_entries" not in fields:
            return []  # a null or empty dictionary
        entries = self.u64(obj + fields["_entries"])
        found = []
        for index in range(min(self.i32(obj + fields["_count"]) or 0, MAX_ITEMS)):
            entry = entries + ARRAY_ITEMS + index * DICT_ENTRY
            key = self.string(self.u64(entry + DICT_KEY))
            if key:
                found.append((key, self.u64(entry + DICT_VALUE)))
        return found

    def first_value(self, obj):
        """Return the value pointer of the first entry of a managed Dictionary<int, object>."""
        entries = self.follow(obj, "_entries")
        return self.u64(entries + ARRAY_ITEMS + DICT_VALUE) if entries else None

    def items(self, obj):
        """Return the object pointers in a managed List<T>."""
        fields = self.object_fields(obj) if obj else {}
        if "_items" not in fields:
            return []
        items = self.u64(obj + fields["_items"])
        count = min(self.i32(obj + fields["_size"]) or 0, MAX_ITEMS)
        return [self.u64(items + ARRAY_ITEMS + index * 8) for index in range(count)]

    def hashset(self, obj):
        """Return the strings in a managed HashSet<string>."""
        fields = self.object_fields(obj)
        slots = self.u64(obj + fields["_slots"])
        found = set()
        for index in range(min(self.i32(obj + fields["_lastIndex"]) or 0, MAX_ITEMS)):
            value = self.u64(slots + ARRAY_ITEMS + index * SET_SLOT + SET_VALUE)
            text = self.string(value) if value else None
            if text:
                found.add(text)
        return found

    def describe(self, base, klass, static):
        """Return lines describing the fields of `klass`, with values read relative to `base`."""
        lines = []
        for name, (offset, is_static) in sorted(self.fields(klass).items(), key=lambda item: item[1]):
            if is_static != static or base is None:
                lines.append(f"  +0x{offset:03X} {'static ' if is_static else ''}{name}")
                continue
            raw = self.read(base + offset, 8)
            if raw is None:
                lines.append(f"  +0x{offset:03X} {name}: <unreadable>")
                continue
            value = struct.unpack("<Q", raw)[0]
            target = self.class_name(value)
            hint = (
                f" -> {target}"
                if target
                else f"  i32={struct.unpack_from('<i', raw)[0]} f64={struct.unpack('<d', raw)[0]:.6g}"
            )
            lines.append(f"  +0x{offset:03X} {name}: 0x{value:X}{hint}")
        return lines
