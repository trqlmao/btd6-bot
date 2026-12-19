"""Getting the user's attention: beeps, taskbar flashes, and pictures of what went wrong.

Nothing here touches the mouse or keyboard. With sound off nothing beeps;
with do-not-disturb on nothing beeps or flashes, and the bot only waits.
"""

import time
import winsound

import pyautogui

from ..core import settings, timing, ui
from ..game import window
from .state import sleep, state

ALERT_TONES = ((880, 180), (1175, 250))  # (Hz, ms): the bot needs the user
DONE_TONE = ((660, 120),)  # the bot no longer needs the window
NAG_INTERVAL = 8  # seconds between beeps while the user is needed
WINDOW_POLL = 0.1
DONE_POLL = 0.25


def beep(*tones):
    """Play (frequency, milliseconds) tones, unless sound is off or do-not-disturb is on."""
    if state.sound and not state.quiet:
        for frequency, length in tones:
            winsound.Beep(frequency, length)


def nag(still_needed, poll):
    """Beep and flash every NAG_INTERVAL while `still_needed()` and the game is not focused.

    Silent while do-not-disturb is on. Returns once `still_needed()` is False.
    """
    with timing.match.span(timing.WAIT, "for you"):
        _nag(still_needed, poll)


def _nag(still_needed, poll):
    """Do what `nag` describes."""
    while still_needed():
        if not state.quiet and not window.is_focused():
            beep(*ALERT_TONES)
            window.flash()
        deadline = time.perf_counter() + NAG_INTERVAL
        while time.perf_counter() < deadline and still_needed():
            sleep(poll, exact=True, scaled=False)


def wait_for_window(reason):
    """Return once BTD6 is focused and do-not-disturb is off, calling the user meanwhile."""

    def blocked():
        """Tell whether the bot may not act yet."""
        return state.quiet or not window.is_focused()

    if not blocked():
        return
    if not state.quiet:
        ui.alert(f"TAB INTO BTD6: {reason}")
    nag(blocked, WINDOW_POLL)


def summon(reason, done):
    """Call the user until they have sorted out something the bot cannot.

    Unlike wait_for_window this does not end when the game gets focus: it
    ends when `done()` says the problem is gone.
    """
    ui.alert(f"NEEDS YOU: {reason}")
    nag(lambda: not done(), DONE_POLL)
    ui.ok("thanks, carrying on")


def release_user(message):
    """Tell the user, with a short beep, that the bot no longer needs the window."""
    ui.ok(message)
    beep(*DONE_TONE)


def snapshot(name, folder=None):
    """Save a picture of the game window, if screenshots are on. Return its path, or None.

    Pictures go to the settings folder's screenshots folder unless `folder` is given.
    """
    if not state.screenshots:
        return None
    try:
        folder = folder or settings.screenshots_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.png"
        pyautogui.screenshot(region=window.rect()).save(path)
    except Exception:  # a failed picture must never hide the error being reported
        return None
    return path
