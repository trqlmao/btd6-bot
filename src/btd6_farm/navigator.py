"""Move between the home screen and a match.

The bot only clicks on screens it can account for. Whether a match is
loaded comes from memory. Where a probe has been recorded it also confirms
the home screen and spots the overwrite prompt; without one the bot falls
back to waiting. On a screen it cannot place, it keeps a picture and asks
the user to take over.
"""

import random
import time

from . import inputs, maps, screens, settings, ui

MENU_DELAY = 1.5
LOAD_TIMEOUT = 60  # give up on a match that has not loaded after this long
OVERWRITE_AFTER = 6  # no overwrite probe: assume the prompt after this long
HOME_TIMEOUT = 25  # not on the home screen after this long: ask the user


class Navigator:
    """Menu navigation for one config and game."""

    def __init__(self, cfg, game):
        """Take the loaded config and a mem.Game (or anything with .state())."""
        self.probes = cfg.get("probes", {})
        self.game = game

    def lost(self, name, message):
        """Fail on a screen the bot does not recognise, keeping a picture of it."""
        path = inputs.snapshot(settings.home() / "screenshots", name)
        return RuntimeError(f"{message} Screenshot: {path}" if path else message)

    # -- home -----------------------------------------------------------------

    def at_home(self):
        """Return True on the home screen, as far as the bot can tell."""
        if self.game.state() is not None:
            return False
        return screens.seen(self.probes, "home") is not False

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
            path = inputs.snapshot(settings.home() / "screenshots", "unknown")
            ui.detail(f"screenshot: {path}")
            reason = "unknown screen: take the game back to the home screen"
        inputs.summon(reason, self.at_home)

    # -- into a match ---------------------------------------------------------

    def confirm_overwrite(self, waited, confirmed):
        """Click away the save-overwrite prompt once. Return True when that was done."""
        showing = screens.seen(self.probes, "overwrite")
        if showing is None:
            showing = waited > OVERWRITE_AFTER  # no probe: a match that will not load is the sign
        if showing and not confirmed:
            # A match left unfinished earlier makes the game ask before replacing its save.
            inputs.click(maps.OVERWRITE_OK, MENU_DELAY)
            return True
        return confirmed

    def enter_match(self, location, difficulty, mode):
        """From the home screen, load a match on the map at `location`."""
        for point in maps.menu_path(location, difficulty, mode):
            inputs.click(point, MENU_DELAY * random.uniform(0.7, 1.6))
        started = time.perf_counter()
        confirmed = False
        while self.game.state() is None:
            waited = time.perf_counter() - started
            if waited > LOAD_TIMEOUT:
                raise self.lost("not-loaded", "Match did not load. Is BTD6 on the home screen, in a 16:9 window?")
            confirmed = self.confirm_overwrite(waited, confirmed)
            inputs.idle(0.5)
        inputs.idle(2.5)
        if mode in maps.MODE_NOTICES:
            inputs.click(maps.MODE_NOTICES[mode], MENU_DELAY)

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
