"""Move between the home screen and a match.

Whether a match is loaded, and which one, comes from memory. The home
screen is confirmed by its probe, which a session requires, and the
overwrite prompt is only clicked when its probe sees it. On a screen the bot
cannot place, it keeps a picture and asks the user to take over; it does not
click to find out.
"""

import random
import time

from ..core import rand, ui
from ..game import screens
from ..human import inputs
from ..rules import maps

MENU_DELAY = 1.1  # a menu screen's change, before the next button can be clicked
PREFIRE_CHANCE = 0.6  # share of menu waits spent already heading for the next button
MENU_JITTER = (0.75, 1.35)  # how far each menu wait strays from MENU_DELAY
# A click that slides in a new screen or map page needs the animation over
# before the next one, or the next click is swallowed and every later one
# lands a screen early (on the map grid, say). Never shortened by tempo.
SCREEN_SETTLE = (1.7, 2.3)


def changes_screen(point, following):
    """Return whether clicking `point` slides in a screen the `following` click needs.

    Play opens the map list, a tab click before a map tile opens or flips a
    page, a tile opens the difficulties, a difficulty opens the modes.
    """
    return (
        point is maps.PLAY
        or (point in maps.TABS.values() and following in maps.TILES)
        or point in maps.TILES
        or point in maps.DIFFICULTIES.values()
    )


LOAD_TIMEOUT = 45  # give up on a match that has not loaded after this long
ATTEMPTS = 2  # tries at loading the right match before the session ends
HOME_TIMEOUT = 25  # not on the home screen after this long: ask the user


class Navigator:
    """Menu navigation for one config and game."""

    def __init__(self, cfg, game):
        """Take the loaded config and a reader.Game (or anything with .state())."""
        self.probes = cfg.get("probes", {})
        self.game = game

    def lost(self, name, message):
        """Fail on a screen the bot does not recognise, keeping a picture of it."""
        path = inputs.snapshot(name)
        return RuntimeError(f"{message} Screenshot: {path}" if path else message)

    # -- home -----------------------------------------------------------------

    def at_home(self):
        """Return True on the home screen, as far as the bot can tell."""
        if self.game.state() is not None:
            return False
        return screens.seen(self.probes, "home") is not False  # unknown counts: the window may be minimised

    def reach_home(self):
        """Wait for the home screen, asking the user to deal with anything else."""
        deadline = time.perf_counter() + HOME_TIMEOUT
        while time.perf_counter() < deadline:
            if self.at_home():
                return
            inputs.idle(0.5)
        if screens.seen(self.probes, "collection"):
            reason = "collection event rewards: claim them and return to the home screen"
        else:
            path = inputs.snapshot("unknown")
            ui.detail(f"screenshot: {path}")
            reason = "unknown screen: take the game back to the home screen"
        inputs.summon(reason, self.at_home)

    # -- into a match ---------------------------------------------------------

    def load(self, name, location, difficulty, mode):
        """Click from the home screen into a match. Return what went wrong, or None.

        The menus are clicked without being seen, so one click swallowed by
        a popup shifts every later click onto the wrong button. Nothing is
        trusted until the match is loaded and memory names the right map,
        difficulty and mode.
        """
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
            wanted = {"map": name, "difficulty": difficulty, "mode": mode}
            return maps.mismatch(wanted, loaded, location.get("game_name"))
        return None

    def enter_match(self, name, location, difficulty, mode):
        """From the home screen, load the match and confirm it is the right one.

        A wrong or missing match is never played. The user is asked to take
        the game back to the home screen and the bot tries again; a second
        failure ends the session.
        """
        for attempt in range(ATTEMPTS):
            problem = self.load(name, location, difficulty, mode)
            if not problem:
                inputs.idle(2.5)
                if mode in maps.MODE_NOTICES:
                    inputs.click(maps.MODE_NOTICES[mode], MENU_DELAY)
                return
            path = inputs.snapshot("wrong-match")
            ui.error(f"Not playing: {problem}. Screenshot: {path}")
            if attempt + 1 < ATTEMPTS:
                inputs.summon(f"{problem}: leave it and return to the home screen", self.at_home)
                inputs.idle(3)
        raise RuntimeError(f"Could not load the match twice in a row ({problem}).")

    # -- out of a match -------------------------------------------------------

    def go_home(self, result):
        """Click through the end screens until the match is unloaded."""
        inputs.call_user(f"{result}, resetting")
        inputs.idle(4)  # end screen animation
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
