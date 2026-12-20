"""Menu navigation against a scripted menu state machine, and the timed fallback without one."""

import sys

import pytest

from btd6_bot.game import screens
from btd6_bot.human import inputs
from btd6_bot.play import navigator
from btd6_bot.rules import maps

MEADOW = maps.KNOWN["monkey_meadow"]
DEFLATION = {"map": "Tutorial", "difficulty": "Easy", "mode": "Deflation"}


@pytest.fixture
def asked(monkeypatch):
    """Record summons; the 'user' then takes the game home (or does what the test sets)."""
    reasons = []
    user = {"act": None}

    def summon(reason, done):
        reasons.append(reason)
        if user["act"]:
            user["act"]()
        assert done()

    monkeypatch.setattr(inputs, "summon", summon)
    monkeypatch.setattr(screens, "grab", lambda: None)
    return reasons, user


def go_home_by_hand(game):
    """What a user does when summoned: close popups and leave for the home screen."""

    def act():
        game.popup_list.clear()
        game.lock_until = -1.0
        game.loaded = False
        game.screen = "MainMenuUi"
        game.picked = {"map": None, "difficulty": None, "mode": None}

    return act


def enter(game, cfg=None, difficulty="easy", mode="deflation", location=MEADOW):
    navigator.Navigator(cfg or {}, game).enter_match("monkey_meadow", location, difficulty, mode)


def test_a_match_is_entered_from_the_wrong_tab_and_page(menu_game, asked):
    game = menu_game()
    game.tab, game.page = 3, 2
    enter(game)
    assert game.match_info() == DEFLATION
    assert game.popup_list == [] or all(p["closes"] for p in game.popup_list)  # notice dismissed
    assert "first_time_ok" in game.menu_clicks
    assert asked[0] == []


def test_the_open_tab_is_not_clicked_away_from_its_page(menu_game, asked, monkeypatch):
    monkeypatch.setattr(navigator, "BROWSE_CHANCE", 0.0)
    game = menu_game()
    game.tab, game.page = 0, 4  # beginner, last page: one click wraps to the first
    enter(game)
    assert game.menu_clicks[:3] == ["play", "tab0", "tile0"]


def test_browsing_still_ends_on_the_map(menu_game, asked, monkeypatch):
    monkeypatch.setattr(navigator, "BROWSE_CHANCE", 1.0)
    for _ in range(10):
        game = menu_game()
        enter(game)
        assert game.match_info() == DEFLATION


def test_a_swallowed_tile_click_is_tried_again(menu_game, asked, monkeypatch):
    monkeypatch.setattr(navigator, "BROWSE_CHANCE", 0.0)
    game = menu_game()
    real = game.menu_click

    def click(point):
        if point is maps.TILES[0] and "tile0" not in game.menu_clicks:
            game.swallow = 1
        real(point)

    monkeypatch.setattr(inputs, "click", lambda point, delay=0.0, spread=None: click(point))
    enter(game)
    assert game.menu_clicks.count("tile0") == 2
    assert game.match_info() == DEFLATION


def test_a_slow_screen_change_is_waited_out(menu_game, asked, monkeypatch):
    game = menu_game()
    # The map select once stayed transitioning for 8 s, past STEP_TIMEOUT.
    monkeypatch.setattr(sys.modules[type(game).__module__], "SLIDE", navigator.STEP_TIMEOUT + 3)
    enter(game)
    assert game.match_info() == DEFLATION
    assert asked[0] == []


def test_a_save_of_the_same_run_is_replaced(menu_game, asked):
    game = menu_game()
    game.saves = [{"map": "Tutorial", "difficulty": "Easy", "mode": "Deflation", "round": 61}]
    enter(game)
    assert "overwrite_ok" in game.menu_clicks
    assert game.match_info() == DEFLATION
    assert asked[0] == []


def test_a_save_of_another_run_is_left_to_the_user(menu_game, asked):
    reasons, user = asked
    game = menu_game()
    game.saves = [{"map": "Tutorial", "difficulty": "Hard", "mode": "Standard", "round": 40}]
    user["act"] = go_home_by_hand(game)
    with pytest.raises(RuntimeError, match="kept the save"):
        enter(game)
    assert "your save on Tutorial Hard Standard" in reasons[0]
    assert not any(name.startswith(("mode_", "overwrite")) for name in game.menu_clicks)


def test_overwrite_saves_lets_the_bot_replace_any_save(menu_game, asked):
    game = menu_game()
    game.saves = [{"map": "Tutorial", "difficulty": "Hard", "mode": "Standard", "round": 40}]
    enter(game, cfg={"overwrite_saves": True})
    assert game.match_info() == DEFLATION
    assert asked[0] == []


def test_an_unexpected_overwrite_prompt_goes_to_the_user(menu_game, asked, monkeypatch):
    """Saves unreadable: the bot does not know whose run the prompt would replace."""
    reasons, user = asked
    game = menu_game()
    game.saves = [{"map": "Tutorial", "difficulty": "Easy", "mode": "Deflation", "round": 5}]
    monkeypatch.setattr(game, "saved_games", lambda: None)
    user["act"] = go_home_by_hand(game)
    with pytest.raises(RuntimeError, match="twice"):
        enter(game)
    assert "Overwrite save?" in reasons[0]
    assert "overwrite_ok" not in game.menu_clicks


def test_a_popup_over_home_summons_the_user(menu_game, asked):
    reasons, user = asked
    game = menu_game()
    game.popup_list.append({"title": "Daily reward", "ok": "OK", "cancel": None, "closes": None})
    user["act"] = go_home_by_hand(game)
    enter(game)
    assert "Daily reward" in reasons[0]
    assert game.match_info() == DEFLATION


def test_the_wrong_map_is_never_played(menu_game, asked):
    reasons, user = asked
    game = menu_game()
    user["act"] = go_home_by_hand(game)
    with pytest.raises(RuntimeError, match="twice"):
        enter(game, location={"category": "beginner", "page": 0, "slot": 1})
    assert "picked map Map0x1" in reasons[0]
    assert not any(name in maps.DIFFICULTY_IDS for name in game.menu_clicks)


@pytest.mark.parametrize(
    "screen",
    ["MapSelectUI", "DifficultySelectUI", "ModeSelectUI", "PauseScreenUI", "HotkeysUI", "VictoryUI", "DefeatUI"],
)
def test_known_screens_find_their_way_home_alone(menu_game, asked, screen):
    game = menu_game(screen)
    navigator.Navigator({}, game).reach_home()
    assert game.screen == "MainMenuUi" and game.state() is None
    assert asked[0] == []


def test_victory_clicks_next_then_home(menu_game, asked):
    game = menu_game("VictoryUI")
    navigator.Navigator({}, game).go_home("victory")
    assert game.menu_clicks == ["victory_next", "victory_home"]


def test_an_unknown_screen_summons_the_user(menu_game, asked):
    reasons, user = asked
    game = menu_game("StoreUI")
    user["act"] = go_home_by_hand(game)
    navigator.Navigator({}, game).reach_home()
    assert "unknown screen" in reasons[0]
    assert game.menu_clicks == []


def test_a_running_match_is_not_left_on_its_own(menu_game, asked):
    reasons, user = asked
    game = menu_game(None)
    user["act"] = go_home_by_hand(game)
    navigator.Navigator({}, game).reach_home()
    assert reasons and game.menu_clicks == []


def test_a_wrong_loaded_match_is_left_and_retried(menu_game, asked, monkeypatch):
    reasons, _user = asked
    game = menu_game()
    info = [{"map": "ThreeMinesAround", "difficulty": "Hard", "mode": "Impoppable"}]
    real = game.match_info
    monkeypatch.setattr(game, "match_info", lambda: info.pop() if info else real())
    enter(game)
    assert ("key", "esc") in game.menu_clicks and "pause_home" in game.menu_clicks
    assert game.match_info() == DEFLATION
    assert reasons == []


def test_the_reader_gap_during_a_scene_switch_is_not_a_failure(menu_game, asked):
    game = menu_game("PauseScreenUI")
    navigator.Navigator({}, game).reach_home()
    assert game.screen == "MainMenuUi"
    assert asked[0] == []


# -- heroes ----------------------------------------------------------------------


@pytest.fixture
def hero_game(menu_game, monkeypatch):
    """A game at home with a hero screen: Psi is picked, Gwendolin and Sauda are owned, Ezili is not."""
    monkeypatch.setattr(maps, "HEROES", maps.at(900, 1300, maps.SMALL))
    game = menu_game()
    game.hero = {"owned": {"Psi", "Gwendolin", "Sauda"}, "prices": {}, "selected": "Psi"}
    game.shown, game.order, game.bought, real = "Psi", list(maps.HERO_ORDER), [], game.menu_click

    def click(point):
        if game.screen == "MainMenuUi" and point is maps.HEROES:
            game._go("HeroDetailsUI")
        elif game.screen == "HeroDetailsUI" and point in maps.HERO_TILES:
            game.shown = game.order[maps.HERO_TILES.index(point)]
        elif game.screen == "HeroDetailsUI" and point is maps.HERO_SELECT:
            if game.shown in game.hero["owned"]:
                game.hero["selected"] = game.shown
            else:
                game.bought.append(game.shown)
        else:
            real(point)

    game.menu_click = click
    game.heroes = lambda: dict(game.hero)
    game.hero_shown = lambda: game.shown if game.screen == "HeroDetailsUI" else None
    return game


def test_a_hero_is_picked_and_the_bot_comes_back_home(hero_game, asked):
    navigator.Navigator({}, hero_game).choose_hero("Gwendolin")
    assert hero_game.hero["selected"] == "Gwendolin" and hero_game.screen == "MainMenuUi"
    assert not hero_game.bought and not asked[0]


def test_a_hero_on_another_tile_is_searched_for(hero_game, asked):
    hero_game.order.reverse()
    navigator.Navigator({}, hero_game).choose_hero("Gwendolin")
    assert hero_game.hero["selected"] == "Gwendolin" and not hero_game.bought


def test_a_hero_already_picked_needs_no_click(hero_game, asked):
    navigator.Navigator({}, hero_game).choose_hero("Psi")
    assert hero_game.menu_clicks == [] and hero_game.screen == "MainMenuUi"


def test_a_hero_that_is_not_owned_is_never_bought(hero_game, asked):
    with pytest.raises(RuntimeError, match="not unlocked"):
        navigator.Navigator({}, hero_game).choose_hero("Ezili")
    assert hero_game.screen == "MainMenuUi" and not hero_game.bought


def test_the_pick_button_is_left_alone_while_another_hero_shows(hero_game, asked):
    nav = navigator.Navigator({}, hero_game)
    hero_game._go("HeroDetailsUI")
    hero_game.shown = "Ezili"
    asked[1]["act"] = hero_game._home
    with pytest.raises(navigator.Lost):
        nav.pick_shown("Gwendolin")
    assert not hero_game.bought and hero_game.hero["selected"] == "Psi"


def test_the_user_picks_a_hero_whose_tile_is_not_known(hero_game, asked):
    asked[1]["act"] = lambda: hero_game.hero.update(selected="Geraldo")
    hero_game.hero["owned"].add("Geraldo")
    navigator.Navigator({}, hero_game).choose_hero("Geraldo")
    assert asked[0] == ["pick Geraldo and return home"]


# -- the timed fallback, when the menu reader is broken -------------------------


class FakeMatch:
    """A match with no menu reads, which loads only after the save-overwrite prompt is confirmed."""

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


def enter_blind(match, monkeypatch, probes=None):
    monkeypatch.setattr(inputs, "click", match.click)
    navigator.Navigator({"probes": probes or {}}, match).enter_match("monkey_meadow", MEADOW, "easy", "deflation")


def test_blind_entry_confirms_the_notice(quiet, monkeypatch):
    match = FakeMatch()
    match.match_info = lambda: {"map": "MonkeyMeadow", "difficulty": "Easy", "mode": "Deflation"}
    enter_blind(match, monkeypatch)
    assert match.clicks[-1] is maps.MODE_NOTICES["deflation"]
    assert maps.OVERWRITE_OK not in match.clicks


def test_blind_overwrite_is_only_confirmed_when_its_probe_sees_it(quiet, monkeypatch):
    monkeypatch.setattr(screens, "seen", lambda probes, name, image=None: name == "overwrite")
    match = FakeMatch(needs_confirm=True)
    enter_blind(match, monkeypatch, {"overwrite": [{}]})
    assert match.clicks.count(maps.OVERWRITE_OK) == 1


def test_blind_nothing_is_clicked_when_a_match_does_not_load(quiet, monkeypatch):
    monkeypatch.setattr(navigator, "LOAD_TIMEOUT", -1)
    monkeypatch.setattr(inputs, "summon", lambda reason, done: None)
    match = FakeMatch(needs_confirm=True)
    with pytest.raises(RuntimeError, match="no match loaded"):
        enter_blind(match, monkeypatch)
    assert maps.OVERWRITE_OK not in match.clicks


def test_blind_a_wrong_match_is_never_played(quiet, monkeypatch):
    asked = []
    monkeypatch.setattr(inputs, "summon", lambda reason, done: asked.append(reason))
    match = FakeMatch()
    match.match_info = lambda: {"map": "ThreeMinesAround", "difficulty": "Hard", "mode": "Impoppable"}
    with pytest.raises(RuntimeError, match="twice in a row"):
        enter_blind(match, monkeypatch)
    assert "map is ThreeMinesAround, not monkey_meadow" in asked[0]
    assert maps.MODE_NOTICES["deflation"] not in match.clicks


def test_blind_go_home_clicks_through_the_end_screens(quiet, monkeypatch):
    match = FakeMatch(loaded=True)
    monkeypatch.setattr(inputs, "click", match.click)
    navigator.Navigator({}, match).go_home("victory")
    assert match.clicks == [maps.VICTORY_NEXT, maps.VICTORY_HOME]


def test_blind_go_home_fails_when_the_match_stays_loaded(quiet, monkeypatch):
    monkeypatch.setattr(inputs, "click", lambda *args, **kwargs: None)
    monkeypatch.setattr(navigator.time, "perf_counter", iter(range(0, 10_000, 20)).__next__)
    with pytest.raises(RuntimeError, match="home screen"):
        navigator.Navigator({}, FakeMatch(loaded=True)).go_home("defeat")


def test_home_is_assumed_without_a_probe_and_checked_with_one(quiet, monkeypatch):
    match = FakeMatch()
    assert navigator.Navigator({}, match).at_home()
    monkeypatch.setattr(screens, "seen", lambda probes, name, image=None: False)
    assert not navigator.Navigator({"probes": {"home": [{}]}}, match).at_home()


def test_blind_collection_rewards_are_left_to_the_user(quiet, monkeypatch):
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


def test_blind_clicks_that_slide_in_a_screen_wait_for_it():
    path = maps.menu_path({"category": "beginner", "page": 0, "slot": 0}, "easy", "deflation")
    settles = [navigator.changes_screen(p, f) for p, f in zip(path, [*path[1:], None], strict=True)]
    assert settles[0] and settles[-3] and settles[-2] and settles[-4]
    assert not settles[-1]
    assert sum(settles) == 4
