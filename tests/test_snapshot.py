"""Snapshots: every recording in tests/snapshots replayed, and the recorder itself."""

from pathlib import Path

import pytest

from btd6_bot.game import snapshot

RECORDED = sorted((Path(__file__).parent / "snapshots").glob("*.json.gz"))
MENU = Path(__file__).parent / "snapshots" / "main-menu.json.gz"


class Moving:
    """Memory that reads differently each time, as a running match does. 0x900 does not read."""

    def __init__(self):
        self.reads = 0

    def read(self, address, size):
        self.reads += 1
        return None if address == 0x900 else bytes([self.reads]) * size


@pytest.mark.parametrize("path", RECORDED, ids=lambda path: path.name.split(".")[0])
def test_readers_still_give_what_was_recorded(path):
    assert snapshot.differences(snapshot.load(path)) == {}


def test_a_recorded_byte_keeps_its_first_value():
    recording = snapshot.Recording(Moving())
    assert recording.read(0x100, 4) == b"\1\1\1\1"
    assert recording.read(0x102, 4) == b"\1\1\2\2"
    assert recording.read(0x100, 6) == b"\1\1\1\1\2\2"


def test_replay_tells_unreadable_memory_from_unrecorded():
    recording = snapshot.Recording(Moving())
    recording.read(0x100, 4)
    recording.read(0x900, 8)
    replay = snapshot.Replay(snapshot.Snapshot(None, {}, recording.memory, recording.unreadable, {}))
    assert replay.read(0x101, 2) == b"\1\1"
    assert replay.read(0x900, 8) is None
    with pytest.raises(snapshot.NotRecorded):
        replay.read(0x103, 2)


def test_a_reader_that_breaks_is_reported_with_the_reason(monkeypatch):
    taken = snapshot.load(MENU)
    string_field = snapshot.Replay.string_field
    monkeypatch.setattr(
        snapshot.Replay,
        "string_field",
        lambda self, obj, name: string_field(self, obj, "renamed" if name == "currMenu" else name),
    )
    recorded, now, why = snapshot.differences(taken)["menu"]
    assert recorded["name"] == "MainMenuUi" and now is None and "renamed" in why


def test_memory_the_snapshot_lacks_is_reported():
    taken = snapshot.load(MENU)
    taken.memory.clear()
    assert "not in the snapshot" in snapshot.differences(taken)["menu"][2]


def test_a_file_that_is_no_snapshot_is_refused(tmp_path):
    path = tmp_path / "x.json.gz"
    path.write_bytes(b"not gzip")
    with pytest.raises(ValueError, match="not a snapshot"):
        snapshot.load(path)
