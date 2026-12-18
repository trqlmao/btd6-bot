"""Account safety: caps, quiet hours, rests and tempo."""

import time

import pytest

from btd6_bot.core import settings
from btd6_bot.play import safety


def config(**rules):
    cfg = settings.load()
    cfg["safety"] = rules
    return cfg


class Game:
    """Only the account flag."""

    def __init__(self, flagged=False):
        self.flagged = flagged

    def is_flagged(self):
        return self.flagged


def at(hour, day="2026-12-17"):
    """Return a clock fixed at `hour` on `day`."""
    return lambda: time.strptime(f"{day} {hour}", "%Y-%m-%d %H")


def test_the_daily_cap_moves_but_is_fixed_within_a_day():
    one = safety.day_cap(6, 0.2, "2026-12-17")
    assert one == safety.day_cap(6, 0.2, "2026-12-17")
    assert 4.8 <= one <= 7.2
    caps = {safety.day_cap(6, 0.2, f"2026-12-{day:02}") for day in range(1, 29)}
    assert len(caps) > 20


def test_quiet_hours_can_wrap_midnight():
    assert safety.in_quiet_hours([23, 7], 2)
    assert safety.in_quiet_hours([23, 7], 23)
    assert not safety.in_quiet_hours([23, 7], 12)
    assert safety.in_quiet_hours([2, 9], 2)
    assert not safety.in_quiet_hours([2, 9], 9)
    assert not safety.in_quiet_hours([], 3)


def test_a_flagged_account_blocks_play():
    assert "flagged" in safety.Guard(config(), Game(True), history=[]).blocked()
    assert safety.Guard(config(), Game(False), history=[], now=at(12)).blocked() is None


def test_quiet_hours_block_play():
    guard = safety.Guard(config(quiet_hours=[2, 9]), Game(), history=[], now=at(3))
    assert "quiet hours" in guard.blocked()


def test_the_weekly_cap_counts_the_last_seven_days():
    history = [{"day": f"2026-12-{day}", "seconds": 5 * 3600} for day in (11, 12, 13, 14, 15, 16)]
    cfg = config(weekly_hours=30)
    cfg["session"]["daily_hours"] = 0
    assert "weekly" in safety.Guard(cfg, Game(), history=history, now=at(12)).blocked()
    old = [{"day": "2026-12-01", "seconds": 100 * 3600}]
    assert safety.Guard(cfg, Game(), history=old, now=at(12)).blocked() is None


def test_the_daily_match_cap():
    history = [{"day": "2026-12-17", "seconds": 60}] * 3
    guard = safety.Guard(config(daily_matches=3), Game(), history=history, now=at(12))
    assert "3 matches" in guard.blocked()


def test_rest_comes_after_a_stretch_of_play():
    guard = safety.Guard(config(rest_after=[60, 60], rest_for=[10, 10]), Game(), history=[])
    guard.add_play(59 * 60)
    assert guard.rest_due() == 0
    guard.add_play(120)
    assert guard.rest_due() == pytest.approx(600)
    assert guard.rest_due() == 0


def test_tempo_and_fatigue():
    guard = safety.Guard(config(tempo=[1.1, 1.1], fatigue=0.1), Game(), history=[])
    assert guard.speed(0) == pytest.approx(1.1)
    assert guard.speed(3600) == pytest.approx(1.1 * 1.05)
    assert guard.speed(99999) == pytest.approx(1.1 * 1.1)


def test_hand_shake_stays_small():
    from btd6_bot.human import inputs

    shake = inputs.tremor()
    for step in range(200):
        dx, dy = shake(step / 50)
        assert abs(dx) <= inputs.TREMOR and abs(dy) <= inputs.TREMOR


def test_every_mood_has_idle_habits():
    from btd6_bot.human import inputs

    assert set(inputs.MOODS) - {"still"} <= set(inputs.IDLE_HABITS)


def test_screenshots_are_off_unless_asked_for(tmp_path):
    from btd6_bot.human import inputs

    inputs.screenshots = False
    assert inputs.snapshot(tmp_path, "x") is None
    assert not list(tmp_path.iterdir())


def test_a_cursor_moved_by_hand_is_off_target(monkeypatch):
    from btd6_bot.human import inputs

    monkeypatch.setattr(inputs.pyautogui, "position", lambda: (202, 199))
    assert inputs.on_target(200, 200)
    monkeypatch.setattr(inputs.pyautogui, "position", lambda: (260, 200))
    assert not inputs.on_target(200, 200)


def test_sound_off_and_do_not_disturb_silence_beeps(monkeypatch):
    from btd6_bot.human import inputs

    played = []
    monkeypatch.setattr(inputs.winsound, "Beep", lambda frequency, length: played.append(frequency))
    monkeypatch.setattr(inputs, "quiet", False)
    monkeypatch.setattr(inputs, "sound", False)
    inputs.beep((880, 10))
    monkeypatch.setattr(inputs, "sound", True)
    monkeypatch.setattr(inputs, "quiet", True)
    inputs.beep((880, 10))
    assert played == []
    monkeypatch.setattr(inputs, "quiet", False)
    inputs.beep((880, 10))
    assert played == [880]
