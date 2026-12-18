"""Menu navigation with a fake match and fake screens."""

import pytest

from btd6_bot.game import screens
from btd6_bot.human import inputs
from btd6_bot.play import navigator
from btd6_bot.rules import maps

MEADOW = maps.KNOWN["monkey_meadow"]


class FakeMatch:
    """A match that loads only after the save-overwrite prompt is confirmed."""

    def __init__(self, needs_confirm=False, loaded=False):
        self.needs_confirm = needs_confirm
        self.loaded = loaded
        self.clicks = []

    def state(self):
        return {"cash": 0} if self.loaded and not self.needs_confirm else None

    def match_info(self):
        return None  # names unread: the navigator trusts the load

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
    for name in ("idle", "sleep", "call_user", "approach"):
        monkeypatch.setattr(inputs, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(inputs, "snapshot", lambda name, folder=None: None)
    monkeypatch.setattr(screens, "grab", lambda: None)


def enter(match, monkeypatch, probes=None):
    monkeypatch.setattr(inputs, "click", match.click)
    navigator.Navigator({"probes": probes or {}}, match).enter_match("monkey_meadow", MEADOW, "easy", "deflation")


def test_the_right_match_is_entered_and_its_notice_confirmed(quiet, monkeypatch):
    match = FakeMatch()
    match.match_info = lambda: {"map": "MonkeyMeadow", "difficulty": "Easy", "mode": "Deflation"}
    enter(match, monkeypatch)
    assert match.clicks[-1] is maps.MODE_NOTICES["deflation"]
    assert maps.OVERWRITE_OK not in match.clicks


def test_overwrite_is_only_confirmed_when_its_probe_sees_it(quiet, monkeypatch):
    monkeypatch.setattr(screens, "seen", lambda probes, name, image=None: name == "overwrite")
    match = FakeMatch(needs_confirm=True)
    enter(match, monkeypatch, {"overwrite": [{}]})
    assert match.clicks.count(maps.OVERWRITE_OK) == 1


def test_nothing_is_clicked_blind_when_a_match_does_not_load(quiet, monkeypatch):
    monkeypatch.setattr(navigator, "LOAD_TIMEOUT", -1)
    monkeypatch.setattr(inputs, "summon", lambda reason, done: None)
    match = FakeMatch(needs_confirm=True)
    with pytest.raises(RuntimeError, match="no match loaded"):
        enter(match, monkeypatch)
    assert maps.OVERWRITE_OK not in match.clicks


def test_a_wrong_match_is_never_played(quiet, monkeypatch):
    """What happened in the game: a slipped click loaded Impoppable on another map."""
    asked = []
    monkeypatch.setattr(inputs, "summon", lambda reason, done: asked.append(reason))
    match = FakeMatch()
    match.match_info = lambda: {"map": "ThreeMinesAround", "difficulty": "Hard", "mode": "Impoppable"}
    with pytest.raises(RuntimeError, match="twice in a row"):
        enter(match, monkeypatch)
    assert "map is ThreeMinesAround, not monkey_meadow" in asked[0]
    assert "mode is Impoppable, not deflation" in asked[0]
    assert maps.MODE_NOTICES["deflation"] not in match.clicks


def test_the_user_can_put_a_wrong_match_right(quiet, monkeypatch):
    loaded = [
        {"map": "ThreeMinesAround", "difficulty": "Hard", "mode": "Impoppable"},
        {"map": "MonkeyMeadow", "difficulty": "Easy", "mode": "Deflation"},
    ]
    match = FakeMatch()
    match.match_info = lambda: loaded[0]
    monkeypatch.setattr(inputs, "summon", lambda reason, done: loaded.pop(0))
    enter(match, monkeypatch)
    assert match.clicks[-1] is maps.MODE_NOTICES["deflation"]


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


def test_the_cursor_heads_for_each_next_menu_button(quiet, monkeypatch):
    match = FakeMatch()
    match.match_info = lambda: {"map": "MonkeyMeadow", "difficulty": "Easy", "mode": "Deflation"}
    approached = []
    monkeypatch.setattr(inputs, "approach", lambda point, seconds: approached.append(point))
    monkeypatch.setattr(navigator, "PREFIRE_CHANCE", 1.0)
    enter(match, monkeypatch)
    path_clicks = match.clicks[: len(approached) + 1]
    assert approached == path_clicks[1:]


def test_without_prefire_the_cursor_waits_where_it_is(quiet, monkeypatch):
    match = FakeMatch()
    match.match_info = lambda: {"map": "MonkeyMeadow", "difficulty": "Easy", "mode": "Deflation"}
    approached = []
    monkeypatch.setattr(inputs, "approach", lambda point, seconds: approached.append(point))
    monkeypatch.setattr(navigator, "PREFIRE_CHANCE", 0.0)
    enter(match, monkeypatch)
    assert approached == []


def test_clicks_that_slide_in_a_screen_wait_for_it(monkeypatch):
    from btd6_bot.play import navigator

    path = maps.menu_path({"category": "beginner", "page": 0, "slot": 0}, "easy", "deflation")
    settles = [navigator.changes_screen(p, f) for p, f in zip(path, [*path[1:], None], strict=True)]
    # Play, the tab before the tile, the tile and the difficulty slide in screens; browsing tabs and the mode do not.
    assert settles[0] and settles[-3] and settles[-2] and settles[-4]
    assert not settles[-1]
    assert sum(settles) == 4
