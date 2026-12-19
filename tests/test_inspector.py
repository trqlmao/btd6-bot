"""The inspector, the model reader and the bench, on fake memory."""

import struct

import pytest
from test_process import Memory, make_list

from btd6_bot.game import bench, inspector
from btd6_bot.game.process import KIND_STRING
from btd6_bot.game.reader.models import ModelReader

INT, FLOAT, OBJECT, BOOL = 0x08, 0x0C, 0x12, 0x02


def number(value):
    """Return a float's bits as the integer Memory.obj stores."""
    return struct.unpack("<I", struct.pack("<f", value))[0]


class FakeGame(ModelReader):
    """Fake memory holding one tower: an attack with a weapon, and a sound."""

    def __init__(self):
        """Lay the tower out."""
        self.process = memory = Memory()
        self._tower_index = (None, {})
        weapon = memory.obj(memory.klass("WeaponModel", "", {"rate": (0x10, FLOAT)}), {0x10: number(0.95)})
        weapons = self.array("WeaponModel[]", [weapon])
        attack = memory.obj(
            memory.klass("AttackModel", "", {"range": (0x10, FLOAT), "weapons": (0x18, 0x1D), "fixed": (0x20, BOOL)}),
            {0x10: number(32.0), 0x18: weapons},
        )
        sound = memory.obj(memory.klass("CreateSoundOnSellModel", "", {"volume": (0x10, INT)}), {0x10: 1})
        tower = memory.klass(
            "TowerModel",
            "",
            {"<baseId>k__BackingField": (0x10, KIND_STRING), "behaviors": (0x18, 0x1D), "skin": (0x20, KIND_STRING)},
        )
        behaviors = self.array("Model[]", [attack, sound])
        self.tower = memory.obj(tower, {0x10: memory.managed_string("DartMonkey"), 0x18: behaviors})

    def array(self, name, items):
        """Store an object array of class `name`."""
        klass = self.process.klass(name, "", {"unused": 0x10})
        header = struct.pack("<QQQi4x", klass, 0, 0, len(items))
        return self.process.put(header + struct.pack(f"<{len(items)}Q", *items))

    def _match_model(self):
        """Outside a match."""

    def _model(self):
        """Stand in for the game's model; only its address is used."""
        return 1

    def _towers_and_upgrades(self, model):
        """Return the one tower."""
        return {"DartMonkey": self.tower}, {}


@pytest.fixture
def game(monkeypatch):
    """A FakeGame reachable through the root `tower`."""
    monkeypatch.setitem(inspector.ROOTS, "tower", lambda game: game.tower)
    monkeypatch.setitem(inspector.ROOTS, "gone", lambda game: None)
    return FakeGame()


def test_a_path_goes_through_fields_and_indexes(game):
    is_object, rate = inspector.resolve(game, "tower.behaviors[0].weapons[0].rate")
    assert not is_object and rate == pytest.approx(0.95)
    assert inspector.resolve(game, f"0x{game.tower:X}.baseId") == (False, "DartMonkey")


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("nowhere.x", "no root"),
        ("gone", "not there"),
        ("tower.wings", "no field wings"),
        ("tower.behaviors[9]", "2 items"),
        ("tower[0]", "not a collection"),
        ("tower.baseId.length", "plain value"),
        ("tower..baseId", "cannot read"),
        ("", "starts with a root"),
    ],
)
def test_a_wrong_path_says_which_step_failed(game, path, reason):
    with pytest.raises(inspector.BadPath, match=reason):
        inspector.resolve(game, path)


def test_look_shows_values_classes_and_nulls(game):
    lines = "\n".join(inspector.look(game, "tower"))
    assert "baseId: 'DartMonkey'" in lines
    assert "Model[] (2)" in lines
    assert "skin: null" in lines
    assert "AttackModel" in inspector.look(game, "tower.behaviors")[1]


def test_elements_reads_lists(game):
    lst = make_list(game.process, struct.pack("<2Q", 0xA0, 0xB0), 2, 2)
    assert inspector.elements(game.process, lst) == [0xA0, 0xB0]


def test_changes_returns_only_what_differs(game):
    first, changed = inspector.changes(game, "tower.behaviors[0]", {})
    assert len(changed) == len(first)
    assert inspector.changes(game, "tower.behaviors[0]", first)[1] == []


def test_tower_model_is_a_plain_tree_without_looks_or_empty_values(game):
    assert game.tower_names() == ["DartMonkey"]
    weapon = {"class": "WeaponModel", "values": {"rate": 0.95}, "children": {}}
    attack = {"class": "AttackModel", "values": {"range": 32.0}, "children": {"weapons": [weapon]}}
    assert game.tower_model("DartMonkey")["children"] == {"behaviors": [attack]}
    assert game.tower_model("Nobody") is None


def test_bench_counts_reads_and_leaves_the_process_as_it_was(game):
    cost = bench.measure(game, "tower_names", repeats=3)
    assert cost.answered and cost.reads == 0  # the index is kept after the first call
    game.read_tower = lambda: game.process.u64(game.tower)
    assert bench.measure(game, "read_tower", repeats=3).reads == 1
    assert "read" not in vars(game.process)
    assert len(bench.report([cost])) == 2
