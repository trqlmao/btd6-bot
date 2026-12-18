"""The controller: starting, steering and describing a session from outside it."""

import time

import pytest
from conftest import SAFE, spot

from btd6_bot.app import control
from btd6_bot.core import settings
from btd6_bot.human import inputs


class IdleGame:
    """A game on the home screen that can report tower XP."""

    def state(self):
        return None

    def tower_xp(self, tower):
        return 1000


def ready_config():
    cfg = settings.load()
    cfg["session"] = {"hours": 0, "daily_hours": 0}
    cfg["maps"]["monkey_meadow"]["spots"] = {"wizard": spot(7), "ninja": spot(8), "safe": SAFE}
    cfg["maps"]["monkey_meadow"]["lists"] = {"farm": [spot(i) for i in range(6)]}
    cfg["probes"]["home"] = [{"fx": 0.5, "fy": 0.875, "rgb": [255, 255, 255]}]
    return cfg


@pytest.fixture
def controller(monkeypatch):
    """A controller on an idle fake game whose matches take no time and no input."""
    made = control.Controller(ready_config())
    made.game = IdleGame()
    monkeypatch.setattr(control.session.Session, "run_once", lambda self, farmed: inputs.sleep(0.01) or "victory")
    monkeypatch.setattr(control.session.Session, "take_break", lambda self: None)
    monkeypatch.setattr(inputs, "poll_requests", lambda: raise_if_stopped())
    yield made
    made.stop()


def raise_if_stopped():
    if inputs.stop_requested:
        raise inputs.Stop


def test_a_session_runs_in_the_background_and_reports_its_end(controller):
    controller.start(runs=3)
    controller.wait()
    assert not controller.running()
    assert controller.outcome == "finished"
    assert controller.status()["session"]["matches_started"] == 3
    assert "last session finished" in controller.describe()


def test_only_one_session_at_a_time(controller):
    controller.start()
    with pytest.raises(control.ControlError, match="already running"):
        controller.start()


def test_stop_ends_a_running_session(controller):
    controller.start()
    assert controller.running()
    controller.stop()
    assert not controller.running()
    assert controller.outcome == "stopped by you"


def test_finish_lets_the_current_match_end_first(controller):
    controller.start()
    time.sleep(0.1)
    controller.finish()
    controller.wait()
    assert controller.outcome == "finished"
    assert controller.session.count >= 1


def test_pause_holds_the_session_until_resumed(controller):
    controller.start()
    controller.pause(True)
    time.sleep(0.15)
    held_at = controller.session.count
    time.sleep(0.15)
    assert controller.session.count == held_at
    assert "PAUSED" in controller.describe()
    controller.pause(False)
    time.sleep(0.15)
    assert controller.session.count > held_at


def test_settings_changed_while_running_apply_to_the_next_match(controller):
    controller.start()
    controller.set_rotation("sniper:0-2-4")
    time.sleep(0.15)
    assert controller.session.farmed["tower"] == "sniper"
    assert settings.load()["rotation"] == [{"tower": "sniper", "upgrades": "0-2-4"}]


def test_refusals_come_with_a_reason(controller):
    with pytest.raises(control.ControlError, match="No session"):
        controller.pause()
    with pytest.raises(control.ControlError, match="unknown tower"):
        controller.set_rotation("banana:0-0-0")
    with pytest.raises(control.ControlError, match="0 .none. or more"):
        controller.set_limits(hours=-1)
    controller.cfg["probes"] = {}
    with pytest.raises(control.ControlError, match="home screen probe"):
        controller.start()
    controller.cfg["maps"]["monkey_meadow"]["spots"] = {}
    with pytest.raises(control.ControlError, match="Record positions first"):
        controller.start()


def test_a_loaded_match_blocks_the_start(controller):
    controller.game.state = lambda: {"cash": 0}
    with pytest.raises(control.ControlError, match="home screen"):
        controller.start()


def test_targets_and_limits_are_saved(controller):
    controller.set_targets({"Druid": 5000})
    controller.set_limits(hours=1, daily_hours=3)
    saved = settings.load()
    assert saved["xp_targets"] == {"druid": 5000}
    assert saved["session"] == {"hours": 1.0, "daily_hours": 3.0}
