"""Menu navigation with a fake match and fake screens."""

import pytest

from btd6_farm import inputs, maps, navigator, screens

MEADOW = maps.KNOWN["monkey_meadow"]


class FakeMatch:
    """A match that loads only after the save-overwrite prompt is confirmed."""

    def __init__(self, needs_confirm=False, loaded=False):
        self.needs_confirm = needs_confirm
        self.loaded = loaded
        self.clicks = []

    def state(self):
        return {"cash": 0} if self.loaded and not self.needs_confirm else None

    def click(self, point, delay=0.0, spread=None):
        self.clicks.append(point)
        if point is maps.OVERWRITE_OK:
            self.needs_confirm = False
        if point in maps.MODE_SLOTS.values():
            self.loaded = True
        if point in (maps.VICTORY_HOME, maps.DEFEAT_HOME):
            self.loaded = False


@pytest.fixture
def quiet(monkeypatch):
    """No real input, no real waiting, no real screen."""
    for name in ("idle", "sleep", "call_user"):
        monkeypatch.setattr(inputs, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(inputs, "snapshot", lambda folder, name: None)
    monkeypatch.setattr(screens, "grab", lambda: None)


def enter(match, monkeypatch, probes=None):
    monkeypatch.setattr(inputs, "click", match.click)
    navigator.Navigator({"probes": probes or {}}, match).enter_match(MEADOW, "easy", "deflation")


@pytest.mark.parametrize("needs_confirm", [True, False])
def test_without_a_probe_overwrite_is_confirmed_only_when_stuck(quiet, monkeypatch, needs_confirm):
    monkeypatch.setattr(navigator, "OVERWRITE_AFTER", 0)
    match = FakeMatch(needs_confirm)
    enter(match, monkeypatch)
    assert (maps.OVERWRITE_OK in match.clicks) is needs_confirm
    assert match.clicks[-1] is maps.MODE_NOTICES["deflation"]


def test_with_a_probe_overwrite_is_confirmed_as_soon_as_it_shows(quiet, monkeypatch):
    monkeypatch.setattr(screens, "seen", lambda probes, name, image=None: name == "overwrite")
    match = FakeMatch(needs_confirm=True)
    enter(match, monkeypatch, {"overwrite": [{}]})
    assert match.clicks.count(maps.OVERWRITE_OK) == 1


def test_a_match_that_does_not_load_is_a_clear_error(quiet, monkeypatch):
    monkeypatch.setattr(navigator, "LOAD_TIMEOUT", -1)
    monkeypatch.setattr(inputs, "click", lambda *args, **kwargs: None)
    with pytest.raises(RuntimeError, match="did not load"):
        navigator.Navigator({}, FakeMatch()).enter_match(MEADOW, "easy", "deflation")


def test_go_home_clicks_through_the_end_screens(quiet, monkeypatch):
    match = FakeMatch(loaded=True)
    monkeypatch.setattr(inputs, "click", match.click)
    navigator.Navigator({}, match).go_home("victory")
    assert match.clicks == [maps.VICTORY_NEXT, maps.VICTORY_HOME]


def test_go_home_fails_when_the_match_stays_loaded(quiet, monkeypatch):
    monkeypatch.setattr(inputs, "click", lambda *args, **kwargs: None)
    monkeypatch.setattr(navigator.time, "perf_counter", iter(range(0, 10_000, 20)).__next__)
    with pytest.raises(RuntimeError, match="home screen"):
        navigator.Navigator({}, FakeMatch(loaded=True)).go_home("defeat")


def test_home_is_assumed_without_a_probe_and_checked_with_one(quiet, monkeypatch):
    match = FakeMatch()
    assert navigator.Navigator({}, match).at_home()
    monkeypatch.setattr(screens, "seen", lambda probes, name, image=None: False)
    assert not navigator.Navigator({"probes": {"home": [{}]}}, match).at_home()


def test_the_user_is_asked_to_sort_out_a_screen_that_is_not_home(quiet, monkeypatch):
    showing = {"home": False, "collection": True}
    asked = []

    def summon(reason, done):
        asked.append(reason)
        showing["home"] = True  # the user claims the rewards
        assert done()

    monkeypatch.setattr(screens, "seen", lambda probes, name, image=None: showing[name])
    monkeypatch.setattr(inputs, "summon", summon)
    monkeypatch.setattr(navigator, "HOME_TIMEOUT", -1)
    navigator.Navigator({"probes": {"home": [{}]}}, FakeMatch()).reach_home()
    assert "collection" in asked[0]
