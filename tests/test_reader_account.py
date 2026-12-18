"""Pure decoding and caching in reader.account: dates, inline floats, saves, medals, knowledge."""

import datetime
import struct

from btd6_bot.game import reader
from btd6_bot.game.reader import account

# 2026-12-18 16:00 UTC as the profile stores it, with the UTC Kind bit set.
DAILY_TICKS = 0x08DF5D1FF83CC000 | (1 << 62)


def bare_game():
    """Return a Game that is not attached to anything."""
    game = object.__new__(reader.Game)
    game._knowledge = None
    return game


def test_ticks_decode_to_utc_and_ignore_the_kind_bits():
    when = account.ticks_to_datetime(DAILY_TICKS)
    assert when == datetime.datetime(2026, 12, 18, 16, 0, tzinfo=datetime.UTC)


def test_ticks_at_the_unix_epoch():
    ticks = 621_355_968_000_000_000
    assert account.ticks_to_datetime(ticks).timestamp() == 0


def test_unset_or_missing_ticks_are_none():
    assert account.ticks_to_datetime(0) is None
    assert account.ticks_to_datetime(None) is None
    assert account.ticks_to_datetime(3 << 62) is None  # Kind bits alone


def test_inline_float_reads_the_low_four_bytes():
    raw = struct.unpack("<Q", struct.pack("<f", 0.25) + b"\xde\xad\xbe\xef")[0]
    assert account.inline_float(raw) == 0.25


def test_readable_turns_bad_reads_into_none():
    def broken():
        raise KeyError("no such field")

    assert account.readable(broken) is None
    assert account.readable(int, "7") == 7
    assert account.whole(None) is None and account.whole(3.9) == 3


def test_has_save_matches_the_map_not_the_slot(monkeypatch):
    game = bare_game()
    saves = [{"key": "DC", "map": "FourCircles", "difficulty": "Medium", "mode": "Standard"}]
    monkeypatch.setattr(game, "saved_games", lambda: saves)
    assert game.has_save("FourCircles") is True
    assert game.has_save("DC") is False


def test_has_save_is_none_when_saves_do_not_read(monkeypatch):
    game = bare_game()
    monkeypatch.setattr(game, "saved_games", lambda: None)
    assert game.has_save("Tutorial") is None


def test_medals_leave_out_counts_that_do_not_read(monkeypatch):
    game = bare_game()
    details = {
        "Tutorial": {
            "Easy": {
                "Standard": {"times": 3, "best_round": 62, "no_save": True},
                "Deflation": {"times": None, "best_round": None, "no_save": None},
            }
        }
    }
    monkeypatch.setattr(game, "medal_details", lambda: details)
    assert game.medals() == {"Tutorial": {"Easy": {"Standard": 3}}}


def test_medals_are_none_when_the_profile_does_not_read(monkeypatch):
    game = bare_game()
    monkeypatch.setattr(game, "medal_details", lambda: None)
    assert game.medals() is None


def test_knowledge_is_read_again_after_it_expires(monkeypatch):
    game = bare_game()
    clock = [100.0]
    reads = []
    monkeypatch.setattr(account.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(game, "_read_knowledge", lambda: reads.append(1) or {"owned": []})
    game.knowledge()
    clock[0] += account.KNOWLEDGE_TTL - 1
    game.knowledge()
    assert len(reads) == 1
    clock[0] += 1
    game.knowledge()
    assert len(reads) == 2
