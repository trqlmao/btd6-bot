"""Move between the home screen and a match, one verified click at a time.

Every click is a step with an expected outcome read from memory: the menu
on screen (`game.menu()`), the map, difficulty and mode picked
(`game.selection()`), the map select tab and page (`game.map_page()`) and
the popups (`game.popups()`). A click whose screen did not change is tried
once more; any other screen, or a popup the bot did not expect, gets a
picture and the user. From any menu screen the bot knows, it finds its own
way back to the home screen with Escape or the screen's Home button.

Only when the menu reader is broken (`game.menu()` None for a whole step)
does a step fall back to the old timed click, and the home screen and the
overwrite prompt fall back to their probes in `screens.py`.
"""

import random
import time

from ..core import rand, timing, ui
from ..game import screens
from ..human import inputs
from ..rules import maps
from .actions import read_game

MENU_DELAY = 1.1  # a menu screen's change, before the next button can be clicked
PREFIRE_CHANCE = 0.6  # share of menu waits spent already heading for the next button
MENU_JITTER = (0.75, 1.35)  # how far each menu wait strays from MENU_DELAY
# A click that slides in a new screen or map page needs the animation over
# before the next one, or the next click is swallowed. Never shortened by
# tempo. With the menu reader working this is a cap: the wait ends early
# once memory shows the new screen settled, plus HUMAN_BEAT.
SCREEN_SETTLE = (1.7, 2.3)
HUMAN_BEAT = (0.15, 0.45)  # a person's look at a screen that has arrived, before acting on it
# Tab and arrow clicks slide the tiles without any flag in memory: the page
# number changes at once, so the tiles get this long before one is clicked.
PAGE_SLIDE = (0.45, 0.7)
POLL = 0.1  # between memory reads while waiting for a screen
STEP_TIMEOUT = 5  # an expected screen that has not come after this long
# A screen still sliding in when STEP_TIMEOUT ends gets this much longer:
# the first map select after a match once stayed transitioning for 8 s.
SLOW_SCREEN_TIMEOUT = 20
RETRIES = 1  # extra clicks on a button whose screen stayed as it was
BACK_KEY = "esc"  # Escape: one menu back, or pause in a match
BROWSE_CHANCE = 0.35  # chance of looking at another map page before going to the map's
BROWSE_MOST = 3  # pages looked at on the way, at most

LOAD_TIMEOUT = 45  # give up on a match that has not loaded after this long
NOTICE_WAIT = 3  # after the load, how long a first-time panel may take to appear
ATTEMPTS = 2  # tries at loading the right match before the session ends
HERO_TIMEOUT = 3  # for a clicked hero to show, or to be picked
HOME_TIMEOUT = 25  # not on the home screen after this long: ask the user
RECOVERY_STEPS = 10  # clicks spent finding the way home before asking the user

HOME = "MainMenuUi"
MAP_SELECT = "MapSelectUI"
DIFFICULTY_SELECT = "DifficultySelectUI"
MODE_SELECT = "ModeSelectUI"
PAUSE = "PauseScreenUI"
HOTKEYS = "HotkeysUI"
HERO_SCREEN = "HeroDetailsUI"
VICTORY = "VictoryUI"
DEFEAT = "DefeatUI"
# Screens left with Escape, and the screen Escape leads to.
BACK_TO = {
    MAP_SELECT: HOME,
    DIFFICULTY_SELECT: MAP_SELECT,
    MODE_SELECT: DIFFICULTY_SELECT,
    HERO_SCREEN: HOME,
    HOTKEYS: PAUSE,
}
# Screens left with their Home button.
HOME_BUTTONS = {PAUSE: maps.PAUSE_HOME, VICTORY: maps.VICTORY_HOME, DEFEAT: maps.DEFEAT_HOME}
OVERWRITE_TITLE = "Overwrite save?"


def changes_screen(point, following):
    """Return whether clicking `point` slides in a screen the `following` click needs.

    Play opens the map list, a tab click before a map tile opens or flips a
    page, a tile opens the difficulties, a difficulty opens the modes. Used
    by the timed fallback.
    """
    return (
        point is maps.PLAY
        or (point in maps.TABS.values() and following in maps.TILES)
        or point in maps.TILES
        or point in maps.DIFFICULTIES.values()
    )


class Lost(Exception):
    """The game is somewhere the bot did not lead it; the user has been asked to take it home."""


class Navigator:
    """Menu navigation for one config and game."""

    def __init__(self, cfg, game):
        """Take the loaded config and a reader.Game (or a fake with the same reads)."""
        self.probes = cfg.get("probes", {})
        self.overwrite_saves = bool(cfg.get("overwrite_saves", False))
        self.game = game

    def lost(self, name, message):
        """Fail on a screen the bot does not recognise, keeping a picture of it."""
        path = inputs.snapshot(name)
        return RuntimeError(f"{message} Screenshot: {path}" if path else message)

    # -- reading the screen ---------------------------------------------------

    def read(self, name, *args):
        """Return game.<name>(*args), or None if the game cannot tell (or has no such read)."""
        return read_game(self.game, name, *args)

    def look(self):
        """Return everything the menus show: {menu, selection, page, popups}, any of them None."""
        return {
            "menu": self.read("menu"),
            "selection": self.read("selection"),
            "page": self.read("map_page"),
            "popups": self.read("popups"),
        }

    @staticmethod
    def screen(seen):
        """Return the open menu's name in a look(), or None."""
        return seen["menu"]["name"] if seen["menu"] else None

    @staticmethod
    def settled(seen):
        """Return whether a look() shows a readable menu that is not between screens."""
        return seen["menu"] is not None and not seen["menu"]["transitioning"]

    @staticmethod
    def same(before, after):
        """Return whether a click left the menus as they were: the click did nothing."""
        keys = ("selection", "page", "popups")
        return Navigator.screen(before) == Navigator.screen(after) and all(before[key] == after[key] for key in keys)

    def stuck(self, name, reason):
        """Keep a picture and ask the user to take the game home; raise Lost once they have."""
        path = inputs.snapshot(name)
        if path:
            ui.detail(f"screenshot: {path}")
        inputs.summon(f"{reason}: take the game back to the home screen", self.at_home)
        raise Lost(reason)

    # -- one step -------------------------------------------------------------

    def wait_for(self, expect, timeout, floor=0.0):
        """Poll memory until expect(look()) holds or `timeout` passes. Return (look, met, readable).

        `floor` is the least time to wait; it ends early once the screen is
        met and settled. `readable` is False when menu() was None on every
        read: the reader is broken, not just between scenes.
        """
        start = time.perf_counter()
        readable = False
        while True:
            seen = self.look()
            readable = readable or seen["menu"] is not None
            met = expect(seen)
            elapsed = time.perf_counter() - start
            if met and (self.settled(seen) or elapsed >= floor):
                return seen, True, readable
            if elapsed >= timeout:
                return seen, False, readable
            inputs.sleep(POLL, exact=True, scaled=False)

    def act(self, action, following):
        """Send one click (a point) or key press (a string), heading for `following` while the screen moves."""
        if isinstance(action, str):
            inputs.press(action)
        else:
            inputs.click(action)
        if following is not None and rand.chance(PREFIRE_CHANCE):
            inputs.approach(following, MENU_DELAY * random.uniform(*MENU_JITTER) * random.uniform(0.3, 0.6))

    def step(self, action, expect, name, following=None, timeout=STEP_TIMEOUT, floor=0.0):
        """Click `action` (or press it), then wait for the screen `expect` describes.

        A screen that stayed exactly as it was gets the click once more,
        aimed afresh; anything else gets the user. Returns the look() that
        met the expectation, or None when the menus could not be read for
        the whole step (the reader is broken; the step then waited the old
        timed way instead).
        """
        with timing.match.span(timing.MENU, name):
            return self._step(action, expect, name, following, timeout, floor)

    def _step(self, action, expect, name, following, timeout, floor):
        """Do what `step` describes."""
        before = self.look()
        for attempt in range(1 + RETRIES):
            self.act(action, following)
            seen, met, readable = self.wait_for(expect, timeout, floor)
            if not met and seen["menu"] is not None and seen["menu"]["transitioning"]:
                # The game is still busy changing screens: judge the click once it is done.
                seen, met, _ = self.wait_for(expect, SLOW_SCREEN_TIMEOUT, floor)
            if met:
                inputs.sleep(random.uniform(*HUMAN_BEAT), exact=True)
                return seen
            if not readable and before["menu"] is None:
                inputs.sleep(MENU_DELAY * random.uniform(*MENU_JITTER), exact=True)
                return None
            if not self.same(before, seen) or attempt == RETRIES:
                shown = self.screen(seen) or "a loading screen"
                self.stuck(f"lost-{name}", f"expected the {name} step to work, but the game shows {shown}")
            ui.detail(f"the {name} click did nothing; clicking again")
        return None  # not reached: the last attempt either met or got stuck

    def no_popup(self, seen, name):
        """Ask the user about any popup on screen before the bot clicks under it."""
        if seen["popups"]:
            titles = ", ".join(str(popup.get("title")) for popup in seen["popups"])
            self.stuck(f"popup-{name}", f"an unexpected popup is open ({titles})")

    # -- home -----------------------------------------------------------------

    def at_home(self):
        """Return True on the home screen, as far as the bot can tell."""
        if self.game.state() is not None:
            return False
        seen = self.look()
        if seen["menu"] is not None:
            return self.screen(seen) == HOME and not seen["popups"]
        return screens.seen(self.probes, "home") is not False  # unknown counts: the window may be minimised

    def recover(self, leave_match=False):
        """Find the way to the home screen from a screen the bot knows. Return whether it got there.

        Menus go back with Escape; pause, victory and defeat use their Home
        button. A match still running is only left when `leave_match` (the
        bot loaded the wrong one). Returns False on any screen it does not
        know, or a popup, so the caller can ask the user.
        """
        for _ in range(RECOVERY_STEPS):
            seen = self.look()
            name = self.screen(seen)
            if seen["menu"] is None or seen["menu"]["transitioning"]:
                seen, met, readable = self.wait_for(self.settled, STEP_TIMEOUT)
                if not met:
                    return False
                name = self.screen(seen)
            if seen["popups"]:
                return False
            if name == HOME:
                return self.game.state() is None
            try:
                if name in BACK_TO:
                    self.step(BACK_KEY, self.shows(BACK_TO[name]), f"back-from-{name}")
                elif name == VICTORY:
                    self.leave_victory()
                elif name in HOME_BUTTONS:
                    self.step(HOME_BUTTONS[name], self.shows(HOME), f"home-from-{name}", floor=MENU_DELAY)
                elif name is None and seen["menu"]["in_game"] and leave_match:
                    self.step(BACK_KEY, self.shows(PAUSE), "pause")
                else:
                    return False
            except Lost:
                return self.at_home()
        return False

    def leave_victory(self):
        """Click Next on the victory stats card, then Home.

        Next changes nothing memory shows, so it is a timed click; only Home
        is checked. Clicking Next again on the button panel is harmless.
        """
        inputs.click(maps.VICTORY_NEXT)
        inputs.sleep(MENU_DELAY * random.uniform(*MENU_JITTER), exact=True)
        self.step(maps.VICTORY_HOME, self.shows(HOME), "victory-home", floor=MENU_DELAY)

    @staticmethod
    def shows(name):
        """Return an expectation: the menu called `name` is on screen and settled."""
        return lambda seen: Navigator.settled(seen) and Navigator.screen(seen) == name

    def reach_home(self, leave_match=False):
        """Get to the home screen, on its own from known screens, else by asking the user."""
        if self.at_home():
            return
        if self.read("menu") is not None and self.recover(leave_match) and self.at_home():
            return
        deadline = time.perf_counter() + HOME_TIMEOUT
        while time.perf_counter() < deadline:
            if self.at_home():
                return
            if self.read("menu") is not None:
                break  # the menus are readable and not home: waiting will not change that
            inputs.idle(0.5)
        if screens.seen(self.probes, "collection"):
            reason = "collection event rewards: claim them and return to the home screen"
        else:
            path = inputs.snapshot("unknown")
            ui.detail(f"screenshot: {path}")
            reason = "unknown screen: take the game back to the home screen"
        inputs.summon(reason, self.at_home)

    # -- heroes ---------------------------------------------------------------

    def picked_hero(self):
        """Return the id of the hero the next match gets, or None if unknown."""
        return (self.read("heroes") or {}).get("selected")

    def choose_hero(self, hero):
        """From the home screen, make `hero` the one the next match gets, and come back.

        The button that picks a hero buys one that is not owned, so it is only
        pressed while memory says that `hero` is owned and the one shown.
        """
        heroes = self.read("heroes")
        if heroes is None:
            raise RuntimeError("Stopped: the heroes cannot be read, so the bot cannot tell which one is picked.")
        if heroes["selected"] == hero:
            return
        if hero not in (heroes["owned"] or ()):
            raise RuntimeError(f"Stopped: the strategy needs {hero}, which is not unlocked.")
        if hero not in maps.HERO_ORDER:  # further down the list, which the bot cannot scroll
            inputs.summon(f"pick {hero} and return home", lambda: self.picked_hero() == hero and self.at_home())
            return
        try:
            self.no_popup(self.look(), "home")
            self.step(maps.HEROES, self.shows(HERO_SCREEN), "heroes", floor=min(SCREEN_SETTLE))
            if not self.show_hero(hero):
                self.stuck("hero", f"{hero} was not found on the hero screen")
            self.pick_shown(hero)
            self.step(BACK_KEY, self.shows(HOME), f"back-from-{HERO_SCREEN}")
        except Lost as error:
            if self.picked_hero() != hero:
                raise RuntimeError(f"Stopped: {error}.") from None
        ui.detail(f"hero {hero} picked")

    def show_hero(self, hero):
        """Click the tile of `hero`, then the others in sight, until it shows. Return whether it does."""
        first = maps.HERO_ORDER.index(hero)
        tiles = [maps.HERO_TILES[first], *maps.HERO_TILES[:first], *maps.HERO_TILES[first + 1 :]]
        for tile in [None, *tiles]:
            if tile is not None:
                inputs.click(tile)
            timeout = HERO_TIMEOUT if tile is tiles[0] else MENU_DELAY
            if self.wait_for(lambda seen: self.read("hero_shown") == hero, timeout if tile else 0)[1]:
                inputs.sleep(random.uniform(*HUMAN_BEAT), exact=True)
                return True
            if self.screen(self.look()) != HERO_SCREEN:
                return False
        return False

    def pick_shown(self, hero):
        """Press the button for the hero shown, once everything says that it is `hero` and owned."""
        inputs.call_user("picking a hero")  # now, not between the check and the click
        seen = self.look()
        self.no_popup(seen, "hero")
        owned = (self.read("heroes") or {}).get("owned") or ()
        if not self.shows(HERO_SCREEN)(seen) or hero not in owned or self.read("hero_shown") != hero:
            self.stuck("hero", f"the hero screen does not show {hero}")
        inputs.click(maps.HERO_SELECT)
        if not self.wait_for(lambda seen: self.picked_hero() == hero, HERO_TIMEOUT)[1]:
            self.stuck("hero", f"{hero} could not be picked")

    # -- into a match ---------------------------------------------------------

    def load(self, name, location, difficulty, mode):
        """Click from the home screen into a match. Return what went wrong, or None.

        Each menu click is checked against memory before the next. Nothing
        is trusted until the match is loaded and memory names the right
        map, difficulty and mode.
        """
        if self.read("menu") is None:
            return self.load_blind(name, location, difficulty, mode)
        try:
            self.no_popup(self.look(), "home")
            self.step(maps.PLAY, self.shows(MAP_SELECT), "play", floor=min(SCREEN_SETTLE))
            self.to_map(name, location)
            self.pick_difficulty(difficulty)
            self.pick_mode(name, location, difficulty, mode)
        except Lost as error:
            return str(error)
        return self.check_match(name, location, difficulty, mode)

    def to_map(self, name, location):
        """On the map select screen, open the map's page and click its tile, checked by the map picked."""
        target = (maps.CATEGORIES.index(location["category"]), location["page"])
        pages = maps.page_counts(self.read("map_list") or [])
        if rand.chance(BROWSE_CHANCE):
            self.browse(pages, target)
        page = self.read("map_page")
        route = maps.page_route((page["tab"], page["page"]), target, pages) if page else None
        if route is None:
            route = self.blind_route(location)
        tile = maps.TILES[location["slot"]]
        for index, (move, there) in enumerate(route):
            following = maps.page_button(route[index + 1][0]) if index + 1 < len(route) else tile
            self.page_step(move, there, following)
        inputs.sleep(random.uniform(*PAGE_SLIDE), exact=True)
        page = self.read("map_page")
        if page is not None and (page["tab"], page["page"]) != target:
            self.stuck("wrong-page", f"the map list shows tab {page['tab']} page {page['page']}, not {target}")
        picked = self.step(
            tile,
            lambda seen: self.shows(DIFFICULTY_SELECT)(seen) and seen["selection"],
            "map",
            floor=min(SCREEN_SETTLE),
        )
        chosen = picked and picked["selection"] and picked["selection"]["map"]
        if picked and not maps.is_map(name, chosen, location.get("game_name")):
            self.stuck("wrong-map", f"picked map {chosen}, not {name}")

    def page_step(self, move, there, following):
        """Click a tab or arrow and check the map list moved to page `there`, (tab, page)."""
        expected = {"tab": there[0], "page": there[1]}
        self.step(
            maps.page_button(move),
            lambda seen: self.settled(seen) and seen["page"] == expected,
            "map-page",
            following,
        )
        inputs.sleep(random.uniform(*PAGE_SLIDE), exact=True)

    def browse(self, pages, target):
        """Look at a few other map pages first, as a person deciding would, each click checked."""
        for _ in range(random.randint(1, BROWSE_MOST)):
            page = self.read("map_page")
            if page is None:
                return
            here = (page["tab"], page["page"])
            moves = [("tab", tab) for tab in range(len(maps.CATEGORIES))]
            if len(pages) == len(maps.CATEGORIES):
                moves += [("arrow", "left"), ("arrow", "right")]
            options = [(move, maps.page_after(move, *here, pages)) for move in moves]
            options = [(move, there) for move, there in options if there and there != target]
            if not options:
                return
            self.page_step(*random.choice(options), None)

    @staticmethod
    def blind_route(location):
        """Return the tab clicks to a map's page when the open page cannot be read.

        Another tab first, so the map's tab opens at its first page, then
        one more click on it per page.
        """
        tab = maps.CATEGORIES.index(location["category"])
        other = (tab + 1) % len(maps.CATEGORIES)
        route = [(("tab", other), (other, 0))]
        return route + [(("tab", tab), (tab, page)) for page in range(location["page"] + 1)]

    def pick_difficulty(self, difficulty):
        """Click a difficulty and check it is the one picked."""
        game_id = maps.DIFFICULTY_IDS[difficulty]

        def expect(seen):
            chosen = seen["selection"] and seen["selection"]["difficulty"]
            return self.shows(MODE_SELECT)(seen) and maps.is_named(difficulty, chosen)

        self.step(maps.DIFFICULTIES[difficulty], expect, "difficulty", floor=min(SCREEN_SETTLE))
        ui.detail(f"difficulty {game_id} picked")

    def save_on(self, name, location):
        """Return the profile's save on this map, False if there is none, or None if unreadable."""
        saves = self.read("saved_games")
        if saves is None:
            return None
        return next((save for save in saves if maps.is_map(name, save["map"], location.get("game_name"))), False)

    def pick_mode(self, name, location, difficulty, mode):
        """Click the mode, deal with the overwrite prompt, and wait for the match to load.

        Any save on the map makes the game ask before replacing it. A save
        of this very difficulty and mode is replaced without asking anyone
        (the run the bot farms); another one is the user's run, kept unless
        the config's `overwrite_saves` is on.
        """
        save = self.save_on(name, location)
        if save:
            ours = maps.is_named(difficulty, save["difficulty"]) and maps.is_named(mode, save["mode"])
            if not ours and not self.overwrite_saves:
                self.ask_about_save(save)
                return
        button = maps.mode_button(difficulty, mode)

        def started(seen):
            menu = seen["menu"]
            return self.game.state() is not None or bool(menu and (menu["in_game"] or menu["lock"] > 0))

        def prompted(seen):
            return self.screen(seen) == MODE_SELECT and bool(seen["popups"]) and not started(seen)

        seen = self.step(button, lambda seen: started(seen) or prompted(seen), "mode")
        if seen is not None and not started(seen):
            self.confirm_overwrite(seen, save)
        self.wait_for_load()

    def ask_about_save(self, save):
        """Ask the user whether a save that is not the bot's may go. Return once a match loads; else Lost."""
        what = f"{save['map']} {save['difficulty']} {save['mode']}, round {save['round']}"
        inputs.summon(
            f"your save on {what} would be replaced: pick the mode yourself to replace it, "
            "or take the game to the home screen to keep it (set overwrite_saves to skip this)",
            lambda: self.game.state() is not None or self.at_home(),
        )
        if self.game.state() is None:
            raise Lost(f"kept the save on {what}")
        self.wait_for_load()

    def confirm_overwrite(self, seen, save):
        """Click OK on the overwrite prompt, only when it is the one expected.

        Its text is None while the popup opens, or where it cannot be read;
        then one popup on the mode screen right after a predicted save is
        taken to be it. Anything else is the user's to deal with.
        """
        popups = seen["popups"]
        title = popups[0].get("title") if len(popups) == 1 else None
        expected = save and len(popups) == 1 and title in (OVERWRITE_TITLE, None)
        if not expected:
            what = title or "a popup the bot cannot read"
            self.stuck("overwrite", f"after the mode click the game shows {what}")

        def accepted(seen):
            menu = seen["menu"]
            chosen = seen["selection"] and seen["selection"]["mode"]
            return self.game.state() is not None or bool(chosen) or bool(menu and (menu["lock"] > 0 or menu["in_game"]))

        self.step(maps.OVERWRITE_OK, accepted, "overwrite")

    def wait_for_load(self):
        """Wait for the match to load; raise Lost if it does not."""
        deadline = time.perf_counter() + LOAD_TIMEOUT
        with timing.match.span(timing.MENU, "loading"):
            while self.game.state() is None:
                if time.perf_counter() > deadline:
                    raise Lost("no match loaded")
                inputs.idle(0.5)

    def dismiss_notice(self):
        """Close the first-time panel a match opens with, if one comes, checked by memory.

        The panel shows a moment after the load lock clears, so the bot
        waits for the lock and then up to NOTICE_WAIT for it.
        """

        def unlocked(seen):
            return seen["menu"] is not None and seen["menu"]["lock"] == 0

        seen, _met, _readable = self.wait_for(unlocked, STEP_TIMEOUT)
        seen, shown, _readable = self.wait_for(
            lambda seen: bool(seen["popups"]) and seen["menu"] is not None and seen["menu"]["in_game"], NOTICE_WAIT
        )
        if not shown:
            return
        if len(seen["popups"]) != 1:
            self.stuck("notice", "more than one popup opened with the match")
        # The panel lingers about a second after OK, so the click is checked
        # by the list emptying, with time for the closing animation.
        self.step(maps.FIRST_TIME_OK, lambda seen: seen["popups"] == [], "notice", timeout=STEP_TIMEOUT)

    def check_match(self, name, location, difficulty, mode):
        """Close the opening notice, then compare the loaded match with the one asked for."""
        try:
            self.dismiss_notice()
        except Lost as error:
            return str(error)
        loaded = self.game.match_info()
        if loaded:
            wanted = {"map": name, "difficulty": difficulty, "mode": mode}
            return maps.mismatch(wanted, loaded, location.get("game_name"))
        return None

    def load_blind(self, name, location, difficulty, mode):
        """Click from the home screen into a match on timing alone (the menu reader is broken)."""
        path = maps.menu_path(location, difficulty, mode)
        for point, following in zip(path, [*path[1:], None], strict=True):
            inputs.click(point)
            wait = MENU_DELAY * random.uniform(*MENU_JITTER)  # inputs.sleep applies the delay scale
            if changes_screen(point, following):
                wait = max(wait, random.uniform(*SCREEN_SETTLE) / inputs.state.delay_scale)
            if following is None or not rand.chance(PREFIRE_CHANCE):
                inputs.sleep(wait, exact=True)
            else:
                inputs.approach(following, wait)  # head for the next button while the screen changes
        started = time.perf_counter()
        confirmed = False
        while self.game.state() is None:
            if time.perf_counter() - started > LOAD_TIMEOUT:
                return "no match loaded"
            if not confirmed and screens.seen(self.probes, "overwrite"):
                # A match left unfinished earlier makes the game ask before replacing its save.
                inputs.click(maps.OVERWRITE_OK, MENU_DELAY)
                confirmed = True
            inputs.idle(0.5)
        loaded = self.game.match_info()
        if loaded:
            problem = maps.mismatch(
                {"map": name, "difficulty": difficulty, "mode": mode}, loaded, location.get("game_name")
            )
            if problem:
                return problem  # a wrong match gets no click at all
        inputs.idle(2.5)
        if mode in maps.MODE_NOTICES:
            inputs.click(maps.MODE_NOTICES[mode], MENU_DELAY)
        return None

    def enter_match(self, name, location, difficulty, mode):
        """From the home screen, load the match and confirm it is the right one.

        A wrong or missing match is never played. The bot finds its way
        home again (asking the user only on a screen it does not know) and
        tries once more; a second failure ends the session.
        """
        for attempt in range(ATTEMPTS):
            problem = self.load(name, location, difficulty, mode)
            if not problem:
                return
            path = inputs.snapshot("wrong-match")
            ui.error(f"Not playing: {problem}. Screenshot: {path}")
            if problem.startswith("kept the save"):
                raise RuntimeError(f"Stopped: {problem}.")
            if attempt + 1 < ATTEMPTS:
                if self.read("menu") is not None:
                    self.reach_home(leave_match=True)
                else:
                    inputs.summon(f"{problem}: leave it and return to the home screen", self.at_home)
                inputs.idle(3)
        raise RuntimeError(f"Could not load the match twice in a row ({problem}).")

    # -- out of a match -------------------------------------------------------

    def go_home(self, result):
        """Leave the end screen for the home screen, checked by memory where it can be read."""
        inputs.call_user(f"{result}, resetting")
        inputs.idle(4)  # end screen animation
        if self.read("menu") is not None:
            self.reach_home()
            return
        for _ in range(6):
            for button in maps.end_buttons(result):
                inputs.click(button, MENU_DELAY)
            deadline = time.perf_counter() + 10
            while time.perf_counter() < deadline:
                if self.game.state() is None:
                    inputs.idle(3)  # home screen settling
                    self.reach_home()
                    return
                inputs.sleep(0.5, exact=True)
        raise self.lost("not-home", "Could not get back to the home screen.")
