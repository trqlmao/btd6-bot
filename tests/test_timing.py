"""Match timings: the spans, the rounds, their averages and the page that shows them."""

import pytest

from btd6_bot.app import cli, control, views
from btd6_bot.core import settings, timing
from btd6_bot.rules import records


@pytest.fixture
def clock(monkeypatch):
    """Let a test set the time."""
    now = [100.0]
    monkeypatch.setattr(timing.time, "perf_counter", lambda: now[0])
    return now


def test_spans_add_up_even_when_the_block_raises(clock):
    times = timing.Timings()
    for seconds in (2, 4):
        with pytest.raises(ValueError), times.span("menu", "play"):
            clock[0] += seconds
            raise ValueError
    assert times.summary()["menu"] == {"play": [2, 6.0, 4.0]}


def test_rounds_run_from_the_start_key_to_the_end_screen(clock):
    times = timing.Timings()
    times.start_round()
    for passed, shown in ((1, 1), (9, 2), (5, 2), (5, 3)):
        clock[0] += passed
        times.mark_round(shown)
    clock[0] += 7
    times.end_round()
    assert times.summary()["rounds"] == [[1, 10.0], [2, 10.0], [3, 7.0]]


def test_rounds_nobody_saw_end_are_left_out(clock):
    times = timing.Timings()
    for shown in (1, 4, 5):
        clock[0] += 3
        times.mark_round(shown)
    assert times.summary()["rounds"] == [[4, 3.0]]


def test_the_bots_own_cost_is_measured():
    found = timing.Timings().summary()
    assert found["cpu"] >= 0 and found["memory_mb"] > 1


def entry(seconds, play, result="victory"):
    """Return a history record with timings."""
    return {
        "day": "2026-01-01", "strategy": settings.DEFAULTS["strategy"], "result": result, "seconds": seconds,
        "timing": {"phase": {"playing": [1, play, play]}, "menu": {"play": [2, 3.0, 2.0]}, "rounds": [[1, play]],
                   "seconds": seconds, "cpu": 1.0, "memory_mb": 50.0},
    }  # fmt: skip


def test_averages_leave_out_untimed_and_aborted_matches():
    found = records.timings([{"result": "victory"}, entry(100, 80), entry(200, 120), entry(999, 999, "stuck")])
    assert found["matches"] == 2 and found["seconds"] == 150 and found["memory_mb"] == 50
    assert found["cpu_share"] == pytest.approx(2 / 300)
    assert found["spans"]["phase"] == [{"name": "playing", "times": 1, "seconds": 100, "average": 100, "longest": 120}]
    assert found["spans"]["menu"][0]["average"] == 1.5
    assert found["rounds"] == [{"round": 1, "average": 100, "longest": 120}]
    assert records.timings([]) is None


def test_the_timings_command_prints_what_was_recorded(capsys):
    cli.main(["timings"])
    assert "No timed match" in capsys.readouterr().out
    with pytest.raises(control.ControlError):
        views.timings(settings.load())
    settings.record_run(entry(120, 60))
    cli.main(["timings"])
    shown = capsys.readouterr().out
    assert "Round 1" in shown and "playing" in shown and "processor core" in shown


def test_time_tabbed_out_is_counted_per_stretch(clock):
    times = timing.Timings()
    for passed, focused in ((0, True), (2, False), (2, False), (6, True), (1, False)):
        clock[0] += passed
        times.mark_focus(focused)
    clock[0] += 3
    times.end_round()  # the match ended while the user was away
    assert times.summary()["wait"] == {"tabbed out": [2, 11.0, 8.0]}
