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
from typing import NamedTuple

from . import window

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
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
PAGE = 0x1000  # a big read that fails is retried page by page
LIST_MODULES_ALL = 3  # EnumProcessModulesEx: 32- and 64-bit modules
MAX_MODULES = 2048
MODULE_NAME_CHARS = 260

# -- PE headers (GameAssembly.dll, read from the loaded image) ----------------

RUNTIME_MODULE = "gameassembly.dll"  # the IL2CPP runtime and its type tables
PE_OFFSET = 0x3C  # DOS header: offset of the "PE" signature
PE_SECTIONS = 6  # COFF header after the signature: number of sections
PE_TIMESTAMP = 8  # COFF header: TimeDateStamp, changes with every build
PE_OPTIONAL_SIZE = 20  # COFF header: size of the optional header
PE_OPTIONAL = 24  # the optional header starts here
PE_IMAGE_SIZE = 56  # optional header: SizeOfImage
SECTION_SIZE = 40  # one section header: name, virtual size, virtual address, ...
SECTION_NAME = 8  # bytes of the section name, then virtual size and address
DATA_SECTION = ".data"

# -- IL2CPP layout ------------------------------------------------------------
# Name and namespace have sat at these offsets for years; the fields pointer
# is located per class by `Process.fields_slot`.

POINTER = 8
CLASS_NAME = 0x10
CLASS_NAMESPACE = 0x18
CLASS_PARENT = 0x58
FIRST_CLASS = "<Module>"  # type definition 0 of every IL2CPP image
MAX_TYPES = 400_000  # upper bound on the type-definition table
MAX_BAD_TYPES = 1000  # entries that are not classes before the table is taken to end
USER_SPACE_END = 0x7FF000000000  # module images start here; heap tables sit below
MAX_NAME = 256  # longest class name or namespace read
CLASS_HEADER = 0x140  # bytes of Il2CppClass searched for the fields pointer
FIELD_INFO_SIZE = 0x20  # FieldInfo: name, type, parent, offset
FIELD_ATTRIBUTE_STATIC = 0x10
STATIC_FIELDS_AFTER_FIELDS = 7 * 8
MAX_FIELDS = 1024
MAX_OBJECT_SIZE = 0x10000  # larger than any class; a field past it has no usable offset
MAX_CLASS_DEPTH = 32  # deeper than any real inheritance chain

# -- managed objects ----------------------------------------------------------

STRING_LENGTH = 0x10  # System.String: length, then UTF-16 characters
STRING_CHARS = 0x14
MAX_STRING = 4096  # longer strings are taken as a read gone astray
ARRAY_LENGTH = 0x18  # managed array: header, length, then the items
ARRAY_ITEMS = 0x20
DICT_ENTRY = 24  # Dictionary<K, V> entry: int hash, int next, key, value
DICT_REMOVED = -1  # entry.next below this marks a removed entry (free list)
TUPLE_ENTRY = 16  # ValueTuple<string, object>: two pointers
SET_SLOT = 16  # HashSet<T> slot: hash, next, value
SET_VALUE = 8
MAX_ITEMS = 20000  # a larger count means the read went astray

# -- field types --------------------------------------------------------------
# Il2CppTypeEnum, the byte at TYPE_KIND of an Il2CppType, for the kinds whose
# value is stored in the object itself. A value type is nearly always an enum
# here, so it reads as its first 32 bits. Every other kind is a pointer.

TYPE_ATTRIBUTES = 8
TYPE_KIND = 10
KIND_STRING = 0x0E
KIND_VALUE_TYPE = 0x11
SCALAR_FORMATS = {
    0x02: "<?",
    0x03: "<H",
    0x04: "<b",
    0x05: "<B",
    0x06: "<h",
    0x07: "<H",
    0x08: "<i",
    0x09: "<I",
    0x0A: "<q",
    0x0B: "<Q",
    0x0C: "<f",
    0x0D: "<d",
    KIND_VALUE_TYPE: "<i",
}
POINTER_FORMAT = "<Q"

# What a failed read raises somewhere along a chain of pointers: a None
# where an address was due, a field name the class does not have, a short
# read. All of them mean "not readable right now".
UNREADABLE = (TypeError, ValueError, LookupError, OSError, struct.error)


def or_none(method):
    """Make a reader return None instead of raising when memory does not read cleanly.

    Why it failed is kept in the object's `failures`, {reader name: reason},
    until that reader works again, so a None can be explained.
    """

    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        failures = getattr(args[0], "failures", None) if args else None
        try:
            result = method(*args, **kwargs)
        except UNREADABLE as problem:
            if failures is not None:
                failures[method.__name__] = f"{type(problem).__name__}: {problem}"
            return None
        if failures:
            failures.pop(method.__name__, None)
        return result

    return wrapper


class Member(NamedTuple):
    """One declared field: where it sits, whether it is static, and its Il2CppTypeEnum."""

    offset: int
    is_static: bool
    kind: int

    @property
    def format(self):
        """The struct format its value is stored in; a pointer for anything not a scalar."""
        return SCALAR_FORMATS.get(self.kind, POINTER_FORMAT)

    @property
    def is_pointer(self):
        """Whether the field holds a pointer to an object, strings aside."""
        return self.kind not in SCALAR_FORMATS and self.kind != KIND_STRING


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
psapi.EnumProcessModulesEx.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    wintypes.DWORD,
]
psapi.GetModuleBaseNameW.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.LPWSTR, wintypes.DWORD]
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
        self.forget()

    def forget(self):
        """Drop everything kept about the game's classes, as on a fresh start."""
        self._members = {}  # class address -> its declared fields, which never change
        self._object_members = {}  # class address -> instance fields, inherited ones included
        self._object_fields = {}  # the same, as {name: offset}
        self._index = None  # {class name: [(namespace, class address)]}, built on first use
        self._image = None  # runtime_image(), read on first use
        self.type_table_rva = None  # where the type table root sits in GameAssembly.dll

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

    def read_big(self, address, size):
        """Return `size` bytes at `address`, with pages that do not read as zeros."""
        data = self.read(address, size)
        if data:
            return data
        return b"".join(
            self.read(address + at, min(PAGE, size - at)) or bytes(min(PAGE, size - at)) for at in range(0, size, PAGE)
        )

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

    # -- the runtime module ---------------------------------------------------

    def module(self, wanted=RUNTIME_MODULE):
        """Return the base address of the loaded module named `wanted`, or None."""
        modules = (ctypes.c_void_p * MAX_MODULES)()
        needed = wintypes.DWORD()
        if not psapi.EnumProcessModulesEx(
            self.handle, modules, ctypes.sizeof(modules), ctypes.byref(needed), LIST_MODULES_ALL
        ):
            return None
        name = ctypes.create_unicode_buffer(MODULE_NAME_CHARS)
        for base in modules[: min(needed.value // ctypes.sizeof(ctypes.c_void_p), MAX_MODULES)]:
            named = base and psapi.GetModuleBaseNameW(self.handle, base, name, MODULE_NAME_CHARS)
            if named and name.value.lower() == wanted:
                return base
        return None

    def runtime_image(self):
        """Return (base, build, {section: (address, size)}) of GameAssembly.dll, or None.

        `build` is the PE TimeDateStamp and image size: it names the game
        build, so data that only changes with an update can be kept by it.
        """
        if self._image is None:
            self._image = self._read_image() or ()
        return self._image or None

    def _read_image(self):
        """Read GameAssembly.dll's PE headers; see `runtime_image`."""
        base = self.module()
        if not base:
            return None
        pe = self.unpack(base + PE_OFFSET, "<I")
        count = self.unpack(base + pe + PE_SECTIONS, "<H")
        stamp = self.unpack(base + pe + PE_TIMESTAMP, "<I")
        optional = self.unpack(base + pe + PE_OPTIONAL_SIZE, "<H")
        image_size = self.unpack(base + pe + PE_OPTIONAL + PE_IMAGE_SIZE, "<I")
        sections = {}
        for index in range(count):
            header = self.read(base + pe + PE_OPTIONAL + optional + index * SECTION_SIZE, SECTION_SIZE)
            size, rva = struct.unpack_from("<II", header, SECTION_NAME)
            sections[header[:SECTION_NAME].rstrip(b"\0").decode("ascii", "replace")] = (base + rva, size)
        return base, f"{stamp:08x}-{image_size:x}", sections

    def build(self):
        """Return a string naming the running game build, or None if it cannot be read."""
        try:
            image = self.runtime_image()
        except UNREADABLE:
            return None
        return image[1] if image else None

    # -- IL2CPP classes -------------------------------------------------------

    def _is_type_table(self, table):
        """Return whether `table` is the type-definition table: <Module> first, a class next."""
        first = self.u64(table)
        second = self.u64(table + POINTER)
        return bool(first and second and self.class_at(first) == FIRST_CLASS and self.class_at(second))

    def type_table(self, rva=None):
        """Return the address of IL2CPP's s_TypeInfoDefinitionTable, or None.

        A pointer in GameAssembly.dll's .data section holds it: the array of
        every Il2CppClass, by type-definition index. `rva` (default
        `type_table_rva`), a root found before on the same build, is
        checked first; otherwise .data is
        walked for a pointer to an array that starts with the <Module>
        class. The root found is kept in `type_table_rva`.
        """
        image = self.runtime_image()
        if not image:
            return None
        base, _, sections = image
        rva = self.type_table_rva if rva is None else rva
        if rva is not None:
            table = self.u64(base + rva)
            if table and self._is_type_table(table):
                self.type_table_rva = rva
                return table
        if DATA_SECTION not in sections:
            return None
        start, size = sections[DATA_SECTION]
        words = array.array("Q")
        words.frombytes(self.read_big(start, size)[: size - size % 8])
        for index, value in enumerate(words):
            # A heap pointer: aligned, above the null page, below the module images.
            if value < PAGE or value % 8 or value >= USER_SPACE_END:
                continue
            if self._is_type_table(value):
                self.type_table_rva = start + index * 8 - base
                return value
        return None

    def class_index(self, rva=None):
        """Return {class name: [(namespace, class address)]} for every class, or {}.

        Built once per Process from the type-definition table (about a
        second); {} when the table is not found, and callers fall back to
        scanning memory.
        """
        if self._index is not None:
            return self._index
        try:
            table = self.type_table(rva)
        except UNREADABLE:
            table = None
        index = {}
        if table:
            words = array.array("Q")
            words.frombytes(self.read_big(table, MAX_TYPES * 8))
            bad = 0
            for klass in words:
                header = self.read(klass + CLASS_NAME, 2 * POINTER) if klass else None
                name = self.cstr(struct.unpack_from("<Q", header)[0], MAX_NAME) if header else None
                if name is None:
                    # Nulls are allowed inside the table; a run of non-classes ends it.
                    bad += bool(klass)
                    if bad > MAX_BAD_TYPES:
                        break
                    continue
                space = self.cstr(struct.unpack_from("<Q", header, CLASS_NAMESPACE - CLASS_NAME)[0], MAX_NAME) or ""
                index.setdefault(name, []).append((space, klass))
        self._index = index
        return index

    def lookup(self, name, namespace=None):
        """Return [(class_address, namespace)] for classes called `name` from the index.

        With `namespace`, only classes in it. Empty when the index has none
        (or could not be built).
        """
        return sorted((klass, space) for space, klass in self.class_index().get(name, []) if namespace in (None, space))

    def class_at(self, klass):
        """Return the name of the class at address `klass`, or None if it is not one."""
        return self.cstr(self.u64(klass + CLASS_NAME) or 0)

    def is_class(self, klass, name, namespace):
        """Return whether `klass` is a class called `name` in `namespace`."""
        if not klass or self.class_at(klass) != name:
            return False
        return (self.cstr(self.u64(klass + CLASS_NAMESPACE) or 0, MAX_NAME) or "") == namespace

    def find_classes(self, name, namespace=None):
        """Return [(class_address, namespace)] for classes called `name`.

        From the type-definition index when it has the name; otherwise by
        scanning memory (minutes).
        """
        indexed = self.lookup(name, namespace)
        if indexed:
            return indexed
        return self.scan_classes(name, namespace)

    def scan_classes(self, name, namespace=None):
        """Return [(class_address, namespace)] for classes called `name`, by scanning memory."""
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

        Names are looked up in the type-definition index first; the rest
        are searched in two passes over memory: one for the name strings,
        one for the classes pointing at them. A class that is not found, or
        found more than once, is left out.
        """
        found = {}
        for name, namespace in wanted.items():
            classes = [klass for klass, _ in self.lookup(name, namespace) if self.fields_slot(klass)]
            if len(classes) == 1:
                found[name] = classes[0]
        missing = {name: namespace for name, namespace in wanted.items() if name not in found}
        return {**found, **self._scan_named(missing)} if missing else found

    def _scan_named(self, wanted):
        """Return {name: class_address} for `wanted` ({name: namespace}) by scanning memory."""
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
        """Return {name: (offset, is_static)} for the fields a class declares."""
        return {name: (member.offset, member.is_static) for name, member in self.members(klass).items()}

    def members(self, klass):
        """Return {name: Member} for the fields a class declares.

        A few fields carry an offset far outside any object. They are left
        out, so reading one fails like reading a field that is not there.
        Cached per class: a class's layout cannot change while the game runs.
        """
        if klass in self._members:
            return self._members[klass]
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
            if not 0 <= offset < MAX_OBJECT_SIZE:
                continue
            attrs = self.unpack(type_ptr + TYPE_ATTRIBUTES, "<H") or 0
            kind = self.unpack(type_ptr + TYPE_KIND, "<B") or 0
            result[name] = Member(offset, bool(attrs & FIELD_ATTRIBUTE_STATIC), kind)
        if result:
            self._members[klass] = result
        return result

    def object_fields(self, obj):
        """Return {name: offset} of an object's instance fields, inherited ones included.

        Cached per class, as most reads go through here.
        """
        klass = self.u64(obj) if obj else None
        if not klass:
            return {}
        if klass not in self._object_fields:
            result = {name: member.offset for name, member in self.object_members(obj).items()}
            if not result:
                return result  # perhaps not a class at all; do not remember it
            self._object_fields[klass] = result
        return self._object_fields[klass]

    def object_members(self, obj):
        """Return {name: Member} of an object's instance fields, inherited ones included."""
        klass = self.u64(obj) if obj else None
        if not klass:
            return {}
        if klass not in self._object_members:
            result = self._class_instance_members(klass)
            if not result:
                return result
            self._object_members[klass] = result
        return self._object_members[klass]

    def _class_instance_members(self, klass):
        """Walk `klass` and its parents for their instance fields."""
        result = {}
        for _ in range(MAX_CLASS_DEPTH):
            if not klass or self.class_at(klass) is None:
                break
            for name, member in self.members(klass).items():
                if not member.is_static:
                    result.setdefault(name, member)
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

    def values(self, obj, *names, optional=False):
        """Return {field name: value} of an object, read in one go.

        With `names`, only those fields; one the object does not have raises
        KeyError, or is left out if `optional`.

        Numbers, booleans and strings come as themselves, value types as
        their first 32 bits (right for an enum), and everything else as the
        pointer held. Raises ValueError when the object does not read.
        """
        members = self.object_members(obj)
        if names and members:
            members = {name: members[name] for name in names if not optional or name in members}
        size = max((m.offset + struct.calcsize(m.format) for m in members.values()), default=0)
        raw = self.read(obj, size) if size else None
        if raw is None:
            raise ValueError("object unreadable")
        found = {}
        for name, member in members.items():
            value = struct.unpack_from(member.format, raw, member.offset)[0]
            found[name] = self.string(value) if member.kind == KIND_STRING else value
        return found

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

    def backing(self, obj, array_field, count_field):
        """Return (array, count) behind a managed collection, or (None, 0).

        The count is clamped to the array's own length, so a collection
        read mid-resize cannot run past its array.
        """
        fields = self.object_fields(obj) if obj else {}
        if array_field not in fields or count_field not in fields:
            return None, 0  # a null collection, or not one at all
        items = self.u64(obj + fields[array_field])
        if not items:
            return None, 0
        count = min(self.i32(obj + fields[count_field]) or 0, self.array_count(items))
        return items, max(count, 0)

    def _entries(self, obj):
        """Yield (key pointer, value pointer) of the live entries of a managed Dictionary."""
        entries, count = self.backing(obj, "_entries", "_count")
        raw = self.read(entries + ARRAY_ITEMS, count * DICT_ENTRY) if count else None
        for index in range(count if raw else 0):
            _, following, key, value = struct.unpack_from("<iiQQ", raw, index * DICT_ENTRY)
            if following >= DICT_REMOVED:  # removed entries sit on the free list
                yield key, value

    def dictionary(self, obj):
        """Return [(key, value pointer)] of a managed Dictionary<string, object>."""
        found = []
        for key, value in self._entries(obj):
            text = self.string(key)
            if text:
                found.append((text, value))
        return found

    def first_value(self, obj):
        """Return the value pointer of the first live entry of a managed Dictionary<int, object>."""
        return next((value for _, value in self._entries(obj) if value), None)

    def items(self, obj):
        """Return the object pointers in a managed List<T>."""
        items, count = self.backing(obj, "_items", "_size")
        if not count:
            return []
        return list(struct.unpack(f"<{count}Q", self.read(items + ARRAY_ITEMS, count * 8)))

    def tuple_items(self, obj):
        """Return [(string or None, object pointer)] of a managed List<ValueTuple<string, object>>.

        Each entry is inline: a string pointer, then an object pointer.
        """
        items, count = self.backing(obj, "_items", "_size")
        raw = self.read(items + ARRAY_ITEMS, count * TUPLE_ENTRY) if count else None
        if not raw:
            return []
        pairs = (struct.unpack_from("<QQ", raw, index * TUPLE_ENTRY) for index in range(count))
        return [(self.string(text), value) for text, value in pairs]

    def hashset(self, obj):
        """Return the strings in a managed HashSet<string>; raises ValueError for a null set."""
        if not obj:
            raise ValueError("no HashSet")  # unreadable, which is not the same as empty
        slots, count = self.backing(obj, "_slots", "_lastIndex")
        found = set()
        for index in range(count):
            value = self.u64(slots + ARRAY_ITEMS + index * SET_SLOT + SET_VALUE)
            text = self.string(value) if value else None
            if text:
                found.add(text)
        return found
