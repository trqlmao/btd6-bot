"""Process collection readers and the type-table class index, on fake memory."""

import struct

import pytest

from btd6_bot.game import process as proc
from btd6_bot.game.process import Process

HEAP = 0x10_0000


class Memory(Process):
    """A Process over a dict of bytes instead of a real game; nothing is opened."""

    def __init__(self):
        """Start with empty memory and the caches a real Process sets up."""
        self.handle = None
        self.pid = 1
        self.memory = {}
        self._members = {}
        self._object_members = {}
        self._object_fields = {}
        self._index = None
        self._image = None
        self.type_table_rva = None
        self.next = HEAP

    def read(self, address, size):
        """Return bytes written with `put`, or None past them."""
        for base, data in self.memory.items():
            if base <= address and address + size <= base + len(data):
                return data[address - base : address - base + size]
        return None

    def put(self, data, address=None):
        """Store `data` at `address` (or a fresh one) and return the address."""
        if address is None:
            address, self.next = self.next, self.next + (len(data) + 0xFF) // 0x100 * 0x100
        self.memory[address] = bytes(data)
        return address

    def cstring(self, text):
        """Store a C string and return its address."""
        return self.put(text.encode().ljust(proc.MAX_NAME + 1, b"\0"))

    def managed_string(self, text):
        """Store a System.String and return its address."""
        return self.put(bytes(proc.STRING_LENGTH) + struct.pack("<i", len(text)) + text.encode("utf-16-le"))

    def klass(self, name, namespace, fields):
        """Store an Il2CppClass with instance fields {name: offset or (offset, kind)}; return its address."""
        klass = self.next
        self.next += 0x200
        table = self.next
        self.next += 0x100
        entries = b""
        for field, declared in fields.items():
            offset, kind = declared if isinstance(declared, tuple) else (declared, 0)
            type_info = self.put(bytes(proc.TYPE_KIND) + bytes([kind, 0]))
            entries += struct.pack("<QQQi4x", self.cstring(field), type_info, klass, offset)
        self.put(entries + bytes(proc.FIELD_INFO_SIZE), table)
        header = bytearray(proc.CLASS_HEADER)
        struct.pack_into("<QQ", header, proc.CLASS_NAME, self.cstring(name), self.cstring(namespace))
        struct.pack_into("<Q", header, 0x80, table)
        self.put(header, klass)
        return klass

    def managed_array(self, payload, count):
        """Store a managed array of `count` items with raw `payload`; return its address."""
        return self.put(bytes(proc.ARRAY_LENGTH) + struct.pack("<i4x", count) + payload)

    def obj(self, klass, values):
        """Store an object of `klass` with 8-byte field values {offset: value}."""
        body = bytearray(0x40)
        struct.pack_into("<Q", body, 0, klass)
        for offset, value in values.items():
            struct.pack_into("<q" if value < 0 else "<Q", body, offset, value)
        return self.put(body)


def make_list(memory, payload, count, size):
    """Store a List<T> whose array holds `payload` and whose _size is `size`."""
    klass = memory.klass("List`1", "System.Collections.Generic", {"_items": 0x10, "_size": 0x18})
    items = memory.managed_array(payload, count)
    return memory.obj(klass, {0x10: items, 0x18: size})


def test_items_clamps_to_the_array_length():
    memory = Memory()
    lst = make_list(memory, struct.pack("<2Q", 0xA0, 0xB0), 2, 5)
    assert memory.items(lst) == [0xA0, 0xB0]


def test_items_of_a_list_without_an_array_is_empty():
    memory = Memory()
    klass = memory.klass("List`1", "System.Collections.Generic", {"_items": 0x10, "_size": 0x18})
    assert memory.items(memory.obj(klass, {0x18: 3})) == []
    assert memory.items(0) == []


def test_tuple_items_reads_string_object_pairs():
    memory = Memory()
    first, second = memory.managed_string("MainMenuUi"), memory.managed_string("DifficultySelectUI")
    lst = make_list(memory, struct.pack("<4Q", first, 0, second, 0x1234), 2, 2)
    assert memory.tuple_items(lst) == [("MainMenuUi", 0), ("DifficultySelectUI", 0x1234)]


def dictionary(memory, entries, count):
    """Store a Dictionary whose entries are (next, key, value) tuples."""
    klass = memory.klass("Dictionary`2", "System.Collections.Generic", {"_entries": 0x10, "_count": 0x18})
    payload = b"".join(struct.pack("<iiQQ", 0, following, key, value) for following, key, value in entries)
    return memory.obj(klass, {0x10: memory.managed_array(payload, len(entries)), 0x18: count})


def test_first_value_skips_removed_entries():
    memory = Memory()
    table = dictionary(memory, [(-3, 0, 0xDEAD), (-1, 0, 0xBEEF)], 2)
    assert memory.first_value(table) == 0xBEEF


def test_dictionary_reads_live_entries_within_the_array():
    memory = Memory()
    key = memory.managed_string("DartMonkey")
    removed = memory.managed_string("Gone")
    table = dictionary(memory, [(-1, key, 0x10), (-2, removed, 0x20)], 9)
    assert memory.dictionary(table) == [("DartMonkey", 0x10)]


def test_string_reads_long_text():
    memory = Memory()
    text = "MonkeyMoney:250#" * 40
    assert memory.string(memory.managed_string(text)) == text


def test_object_fields_are_cached_per_class():
    memory = Memory()
    klass = memory.klass("Thing", "", {"value": 0x10})
    obj = memory.obj(klass, {})
    assert memory.object_fields(obj) == {"value": 0x10}
    memory.fields = None  # the cache answers without walking the class again
    assert memory.object_fields(obj) == {"value": 0x10}


def type_table(memory, classes):
    """Store a runtime image whose .data points at a type table of `classes`."""
    # A whole page, as the index reads the table a page at a time.
    table = memory.put(b"".join(struct.pack("<Q", klass) for klass in classes).ljust(proc.PAGE, b"\0"))
    data = memory.put(struct.pack("<3Q", 0, 0x55, table))
    memory._image = (data - 0x1000, "build", {proc.DATA_SECTION: (data, 24)})
    return table


def test_class_index_finds_classes_by_name_and_namespace():
    memory = Memory()
    module = memory.klass("<Module>", "", {})
    ours = memory.klass("Game", "Assets.Scripts.Unity", {"instance": 0})
    other = memory.klass("Game", "", {})
    type_table(memory, [module, ours, 0, other])
    assert memory.find_classes("Game", "Assets.Scripts.Unity") == [(ours, "Assets.Scripts.Unity")]
    assert {klass for klass, _ in memory.find_classes("Game")} == {ours, other}
    assert memory.type_table_rva == 0x1000 + 16
    assert memory.is_class(ours, "Game", "Assets.Scripts.Unity")
    assert not memory.is_class(other, "Game", "Assets.Scripts.Unity")


def test_find_named_uses_the_index():
    memory = Memory()
    module = memory.klass("<Module>", "", {})
    game = memory.klass("Game", "Assets.Scripts.Unity", {"instance": 0})
    type_table(memory, [module, game])
    assert memory.find_named({"Game": "Assets.Scripts.Unity"}) == {"Game": game}


def test_a_cached_root_is_checked_before_use():
    memory = Memory()
    module = memory.klass("<Module>", "", {})
    table = type_table(memory, [module, module])
    assert memory.type_table(rva=0x1000 + 16) == table
    assert memory.type_table(rva=0x1000) == table  # wrong hint: walks .data instead


def test_a_null_hashset_is_unreadable_not_empty():
    memory = Memory()
    try:
        memory.hashset(0)
    except ValueError:
        return
    raise AssertionError("a null HashSet read as empty")


def test_a_name_missing_from_the_index_falls_back_to_the_scan(monkeypatch):
    memory = Memory()
    module = memory.klass("<Module>", "", {})
    game = memory.klass("Game", "Assets.Scripts.Unity", {"instance": 0})
    type_table(memory, [module, game])
    scanned = []
    monkeypatch.setattr(memory, "_scan_named", lambda wanted: scanned.append(wanted) or {"InGame": 0x42})
    monkeypatch.setattr(memory, "scan_classes", lambda name, namespace=None: [(0x43, namespace)])
    found = memory.find_named({"Game": "Assets.Scripts.Unity", "InGame": "Assets.Scripts.Unity.UI_New.InGame"})
    assert found == {"Game": game, "InGame": 0x42}
    assert scanned == [{"InGame": "Assets.Scripts.Unity.UI_New.InGame"}]
    assert memory.find_classes("TimeManager", "Assets.Scripts.Simulation") == [(0x43, "Assets.Scripts.Simulation")]


def test_values_reads_each_field_as_its_own_type():
    memory = Memory()
    kinds = {"count": (0x10, 0x08), "rate": (0x18, 0x0C), "name": (0x20, proc.KIND_STRING), "child": (0x28, 0x12)}
    klass = memory.klass("Thing", "", {**kinds, "on": (0x30, 0x02)})
    rate = struct.unpack("<I", struct.pack("<f", 0.5))[0]
    obj = memory.obj(klass, {0x10: -3, 0x18: rate, 0x20: memory.managed_string("dart"), 0x28: 0x500, 0x30: 1})
    assert memory.values(obj) == {"count": -3, "rate": 0.5, "name": "dart", "child": 0x500, "on": True}


def test_values_of_something_unreadable_raises():
    with pytest.raises(ValueError):
        Memory().values(0xDEAD)


def test_values_of_named_fields_only():
    memory = Memory()
    obj = memory.obj(memory.klass("Buff", "", {"id": 0x10, "extra": 0x18}), {0x10: 7, 0x18: 9})
    assert memory.values(obj, "id") == {"id": 7}
    assert memory.values(obj, "id", "multiplier", optional=True) == {"id": 7}
    with pytest.raises(KeyError):
        memory.values(obj, "multiplier")


def test_or_none_keeps_the_reason_until_the_reader_works_again():
    class Reader:
        failures = {}

        @proc.or_none
        def cash(self, names):
            return names["cash"]

    reader = Reader()
    assert reader.cash({}) is None
    assert reader.failures == {"cash": "KeyError: 'cash'"}
    assert reader.cash({"cash": 5}) == 5
    assert reader.failures == {}


def test_a_field_with_a_nonsense_offset_is_left_out():
    memory = Memory()
    klass = memory.klass("Map", "", {"areas": 0x10, "OnSold": -2084909480, "gizmos": 0x18})
    obj = memory.obj(klass, {0x10: 1, 0x18: 2})
    assert memory.values(obj) == {"areas": 1, "gizmos": 2}
    with pytest.raises(KeyError):
        memory.field(obj, "OnSold")
