"""reader.Game's cache keys: game_data.json by build, prices by match."""

from types import SimpleNamespace

from btd6_bot.core import settings
from btd6_bot.game import reader


def bare_game(build="b1", pid=1):
    """Return a Game that is not attached to anything, with the given build and pid."""
    game = object.__new__(reader.Game)
    game.process = SimpleNamespace(pid=pid)
    game.build = build
    game._price_key = game._prices = None
    return game


def test_model_data_survives_a_restart_of_the_same_build():
    bare_game(pid=1)._cached("maps", lambda: [["Tutorial", 0, False]])
    restarted = bare_game(pid=2)
    assert restarted._cached("maps", lambda: None) == [["Tutorial", 0, False]]


def test_model_data_is_read_again_after_an_update():
    bare_game(build="b1")._cached("maps", lambda: [["Tutorial", 0, False]])
    updated = bare_game(build="b2")
    assert updated._cached("maps", lambda: [["Cubism", 0, False]]) == [["Cubism", 0, False]]
    assert settings.read_json(settings.game_data_path())["build"] == "b2"


def test_updates_keep_what_is_already_stored():
    game = bare_game()
    game._update({"maps": [1]})
    game._update({"round_sets": {"Default": []}})
    stored = settings.read_json(settings.game_data_path())
    assert stored["maps"] == [1] and stored["round_sets"] == {"Default": []}


def test_prices_are_read_again_for_a_new_match_at_the_same_address(monkeypatch):
    game = bare_game()
    reads = []
    info = {"map": "Tutorial", "difficulty": "Easy", "mode": "Standard"}
    monkeypatch.setattr(game, "match_info", lambda: dict(info))
    monkeypatch.setattr(game, "_towers_and_upgrades", lambda model: reads.append(model) or ({}, {}))
    game._price_table(0x1000)
    game._price_table(0x1000)
    assert len(reads) == 1
    info["difficulty"] = "Hard"
    game._price_table(0x1000)
    assert len(reads) == 2


class Classes:
    """A process stand-in for _find_classes: classes it knows, and how often it indexed."""

    def __init__(self, pid, real):
        """Take the pid and the {address: (name, namespace)} that really are classes."""
        self.pid = pid
        self.real = real
        self.type_table_rva = 0x10
        self.indexed = 0

    def is_class(self, klass, name, namespace):
        """Return whether `klass` is `name` in `namespace`."""
        return self.real.get(klass) == (name, namespace)

    def class_index(self):
        """Count an index build."""
        self.indexed += 1
        return {"Game": []}

    def find_named(self, wanted):
        """Return the classes, as the index would."""
        return {name: klass for klass, (name, _) in self.real.items() if name in wanted}


def real_classes():
    """Return every class in CLASSES at a made-up address."""
    return {0x100 * (index + 1): (name, space) for index, (name, space) in enumerate(reader.CLASSES.items())}


def test_class_addresses_of_this_launch_are_reused():
    real = real_classes()
    game = bare_game(pid=1)
    game._update({"pid": 1, "classes": {name: klass for klass, (name, _) in real.items()}})
    game.process = Classes(1, real)
    assert set(game._find_classes()) == set(reader.CLASSES)
    assert game.process.indexed == 0


def test_class_addresses_of_another_launch_are_looked_up_again():
    real = real_classes()
    game = bare_game(pid=1)
    game._update({"pid": 1, "classes": {name: klass for klass, (name, _) in real.items()}})
    game.process = Classes(2, real)
    game._find_classes()
    assert game.process.indexed == 1
    assert settings.read_json(settings.game_data_path())["pid"] == 2


def test_a_class_in_the_wrong_namespace_is_not_trusted():
    real = real_classes()
    stored = {name: klass for klass, (name, _) in real.items()}
    wrong = {**real, stored["Game"]: ("Game", "")}  # the other, unrelated Game
    game = bare_game(pid=1)
    game._update({"pid": 1, "classes": stored})
    game.process = Classes(1, wrong)
    game._find_classes()
    assert game.process.indexed == 1
