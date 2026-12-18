"""The bot's run state: stop, finish, pause and do-not-disturb requests, and session-wide input settings.

The keys set the requests, and so can the menu or an MCP client from
another thread; the bot notices at its next wait. Everything lives on one
`State` object, `state`, guarded by a lock, so threads never see half a
change and tests can reset it in one call.
"""

import threading
import time
from dataclasses import dataclass, field

import keyboard
import pyautogui

from ..core import rand, ui

STOP_KEY = "f10"  # hold to stop now
FINISH_KEY = "f9"  # hold to stop once the current match is over
PAUSE_KEY = "f8"  # press to pause, and again to resume
QUIET_KEY = "f7"  # press for do not disturb: no alerts, and the bot keeps its hands off
STOP_CORNER = (0, 0)  # the cursor in this screen corner also stops the bot
KEY_POLL_INTERVAL = 0.03  # seconds between reads of the keys; stop requests are seen at once
PAUSE_POLL = 0.05  # how often a paused bot looks for resume
SLEEP_SLICE = 0.03  # longest single sleep, so a stop is noticed quickly
KEYS_HELP = " · ".join(
    f"{key.upper()} {action}"
    for key, action in ((STOP_KEY, "stop"), (FINISH_KEY, "finish"), (PAUSE_KEY, "pause"), (QUIET_KEY, "do not disturb"))
)


class Stop(Exception):
    """The user asked the bot to stop: the stop key, the screen corner, the menu or an MCP client."""


@dataclass
class State:
    """Requests to the running bot, and the input settings of the current session."""

    stop_requested: bool = False
    finish_requested: bool = False
    paused: bool = False
    quiet: bool = False  # do not disturb
    sound: bool = True  # beep for attention; the taskbar flash stays either way
    screenshots: bool = False  # keep pictures of failures
    delay_scale: float = 1.0  # multiplies every wait: the config's delay scale times the session's tempo
    mood: str = "wander"  # how the cursor behaves while waiting; see habits.MOODS
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    _pause_was_down: bool = False
    _quiet_was_down: bool = False
    _last_key_poll: float = 0.0

    def configure(self, sound=None, screenshots=None, delay_scale=None):
        """Set the session's input settings; None leaves a setting as it is."""
        with self._lock:
            if sound is not None:
                self.sound = bool(sound)
            if screenshots is not None:
                self.screenshots = bool(screenshots)
            if delay_scale is not None:
                self.delay_scale = float(delay_scale)

    def reset(self):
        """Forget every stop, finish and pause request, before a new session."""
        with self._lock:
            self.stop_requested = self.finish_requested = self.paused = False

    def request_stop(self):
        """Ask the bot to stop at its next wait."""
        self.stop_requested = True

    def request_finish(self):
        """Ask the bot to stop once the current match is over."""
        with self._lock:
            if self.finish_requested:
                return
            self.finish_requested = True
        ui.info("Stopping after this match.")

    def set_paused(self, value):
        """Pause or resume the bot."""
        with self._lock:
            if value == self.paused:
                return
            self.paused = value
        if value:
            ui.alert(f"PAUSED: press {PAUSE_KEY.upper()} to resume")
        else:
            ui.ok("resumed")

    def set_quiet(self, value):
        """Turn do-not-disturb on or off.

        While it is on the bot makes no sound, flashes nothing, and does not
        touch the mouse or keyboard; a match already running carries on.
        """
        with self._lock:
            if value == self.quiet:
                return
            self.quiet = value
        if value:
            ui.info(f"Do not disturb: the bot keeps its hands off until {QUIET_KEY.upper()}")
        else:
            ui.ok("Do not disturb off")

    def poll(self):
        """Read the control keys at most every KEY_POLL_INTERVAL. Raise Stop if the bot should stop now."""
        if self.stop_requested:
            raise Stop
        now = time.perf_counter()
        with self._lock:
            if now - self._last_key_poll < KEY_POLL_INTERVAL:
                return
            self._last_key_poll = now
            if keyboard.is_pressed(STOP_KEY) or tuple(pyautogui.position()) == STOP_CORNER:
                raise Stop
            if keyboard.is_pressed(FINISH_KEY):
                self.request_finish()
            down = keyboard.is_pressed(PAUSE_KEY)
            if down and not self._pause_was_down:
                self.set_paused(not self.paused)
            self._pause_was_down = down
            down = keyboard.is_pressed(QUIET_KEY)
            if down and not self._quiet_was_down:
                self.set_quiet(not self.quiet)
            self._quiet_was_down = down


state = State()


def check_stop():
    """Raise Stop on a stop request, and hold here for as long as the bot is paused."""
    state.poll()
    while state.paused:
        time.sleep(PAUSE_POLL)
        state.poll()


def sleep(seconds, exact=False, scaled=True):
    """Sleep while watching for a stop.

    By default the time is jittered (see rand.JITTER) and multiplied by the
    session's delay scale; `exact` skips the jitter, `scaled=False` the scale.
    """
    if not exact:
        seconds = rand.jittered(seconds)
    if scaled:
        seconds *= state.delay_scale
    end = time.perf_counter() + seconds
    while True:
        check_stop()
        left = end - time.perf_counter()
        if left <= 0:
            return
        time.sleep(min(left, SLEEP_SLICE))
