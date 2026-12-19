"""Cursor motion, clicks and key presses that look like a hand on a mouse.

Every click and key press waits until BTD6 is focused
(`alerts.wait_for_window`). A cursor path that is under way stops the moment
the game loses focus, by raising HandsOff, so the bot never drags the cursor
across a window the user tabbed to.
"""

import atexit
import ctypes
import math
import random
import time

import keyboard
import pyautogui

from ..core import rand, ui
from ..game import window
from . import alerts
from .state import check_stop, sleep, state

FRAME = 0.004  # seconds between cursor updates
FOCUS_CHECK = 0.05  # seconds between focus checks while the cursor travels
CLICK_SPREAD = 0.004  # default click scatter, as a share of window height
AIM_TOLERANCE = 3  # pixels: further off than this and the user moved the mouse
AIM_ATTEMPTS = 10  # tries to land on a target before giving up
TREMOR = 0.8  # pixels of hand shake along every cursor path
TREMOR_RATES = (3, 9)  # radians per second of each shake wave
GLIDE_SCALE = (0.8, 1.3)  # how far the session's tempo may slow or speed the hand
# A path from A to B: duration = base + distance / speed, eased slow-fast-slow and bent sideways.
MOVE_BASE = (0.2, 0.45)
MOVE_SPEED = (1800, 4200)  # pixels per second on top of the base
MOVE_BEND = 0.18  # sideways bend of each control point, as a share of the distance
MOVE_EASE = (1.6, 2.4)
OVERSHOOT_CHANCE = 0.2
OVERSHOOT = (0.04, 0.12)  # run past the target by this share of the distance
OVERSHOOT_JITTER = 6  # pixels
OVERSHOOT_PAUSE = (0.04, 0.12)  # pause past the target before correcting
REAIM_CHANCE = 0.12  # share of clicks that stop just short and correct before pressing
REAIM_OFFSET = 9  # pixels short of the target
REAIM_PAUSE = (0.08, 0.25)
SETTLE = (0.05, 0.2)  # pause on the target before pressing
BUTTON_HOLD = (0.04, 0.13)
KEY_HOLD = (0.03, 0.1)
KEY_PAUSE = (0.09, 0.32)  # pause after a key press
HESITATE_CHANCE = 0.1
HESITATE = (0.3, 0.9)
APPROACH_DELAY = (0, 0.5)  # share of the wait spent before setting off
APPROACH_SHARE = (0.35, 0.95)  # share of the way covered: a loose drift to nearly there
STILL_SECONDS = 0.8  # the mouse must rest this long before the bot takes it
STILL_POLL = 0.05
NEEDS_WINDOW = "the bot needs the game window"
LEFT, RIGHT = "left", "right"
TAB_OUT = "alt+tab"

pyautogui.FAILSAFE = False  # state.poll handles the corner, with one exception type
pyautogui.PAUSE = 0
_set_cursor = ctypes.windll.user32.SetCursorPos
ctypes.windll.winmm.timeBeginPeriod(1)  # 1 ms sleeps, for smooth cursor motion
atexit.register(ctypes.windll.winmm.timeEndPeriod, 1)

HAND_GONE = 15  # seconds the cursor has to lie still, with the game focused, before it counts as free again
placed_at = None  # where the bot last put the cursor; anything else means a hand moved it


class HandsOff(Exception):
    """The game lost focus while the cursor was travelling."""


def may_move():
    """Tell whether the bot may touch the mouse now: only while the game is focused."""
    return window.is_focused()


_resting = (None, 0.0)  # where a hand left the cursor, and when it was first seen there


def mouse_is_ours():
    """Tell whether the bot may move the cursor without fighting a hand.

    It may while the cursor lies where the bot left it, or once it has not
    moved for HAND_GONE with the game focused, as after tabbing back in.
    Call it regularly: it only knows what it saw at each call.
    """
    global _resting
    if not may_move():
        _resting = (None, 0.0)
        return False
    here, now = position(), time.perf_counter()
    if here == placed_at:
        return True
    if here != _resting[0]:
        _resting = (here, now)
    return now - _resting[1] >= HAND_GONE


def position():
    """Return the cursor's screen position."""
    return tuple(pyautogui.position())


def tremor():
    """Return a function of time giving a small, smooth hand shake (dx, dy) in pixels."""
    waves = [
        (random.uniform(*TREMOR_RATES), random.uniform(0, math.tau), random.uniform(0, math.tau)) for _ in range(3)
    ]

    def shake(seconds):
        """Return the shake (dx, dy) at `seconds` into the path."""
        dx = sum(math.sin(rate * seconds + phase) for rate, phase, _ in waves) / len(waves)
        dy = sum(math.cos(rate * seconds + phase) for rate, _, phase in waves) / len(waves)
        return dx * TREMOR, dy * TREMOR

    return shake


def put_cursor(x, y):
    """Move the cursor, remembering where the bot put it."""
    global placed_at
    placed_at = (round(x), round(y))
    _set_cursor(*placed_at)


def glide(position_at, duration):
    """Drive the cursor along position_at(0..1) by wall-clock time, with a slight hand shake.

    Slower sessions (a higher delay scale from tempo and fatigue) move the
    hand a little slower too. Raises HandsOff as soon as the bot may no
    longer move the mouse.
    """
    duration *= min(max(state.delay_scale, GLIDE_SCALE[0]), GLIDE_SCALE[1])
    shake = tremor()
    start = last_check = time.perf_counter()
    while True:
        check_stop()
        now = time.perf_counter()
        if now - last_check >= FOCUS_CHECK:
            if not may_move():
                raise HandsOff
            last_check = now
        t = (now - start) / duration
        if t >= 1:
            break
        x, y = position_at(t)
        dx, dy = shake(now - start)
        fade = min(t, 1 - t) * 2  # no shake at either end, so the cursor lands where it should
        put_cursor(x + dx * fade, y + dy * fade)
        time.sleep(FRAME)
    put_cursor(*position_at(1))


def move(x, y, overshoot=False):
    """Move the mouse along a randomly curved path, slow-fast-slow."""
    start_x, start_y = position()
    if overshoot:
        # Run past the target a little, then correct, as a hand does.
        past = random.uniform(*OVERSHOOT)
        jitter = OVERSHOOT_JITTER
        move(
            x + (x - start_x) * past + random.randint(-jitter, jitter),
            y + (y - start_y) * past + random.randint(-jitter, jitter),
        )
        sleep(random.uniform(*OVERSHOOT_PAUSE), exact=True)
        start_x, start_y = position()
    distance = math.hypot(x - start_x, y - start_y)
    if distance < 2:
        put_cursor(x, y)
        return
    # Two control points pushed sideways off the straight line.
    normal_x, normal_y = -(y - start_y) / distance, (x - start_x) / distance
    bend_1, bend_2 = (random.uniform(-MOVE_BEND, MOVE_BEND) * distance for _ in range(2))
    c1 = (start_x + (x - start_x) * 0.3 + normal_x * bend_1, start_y + (y - start_y) * 0.3 + normal_y * bend_1)
    c2 = (start_x + (x - start_x) * 0.7 + normal_x * bend_2, start_y + (y - start_y) * 0.7 + normal_y * bend_2)
    ease = random.uniform(*MOVE_EASE)

    def position_at(linear):
        """Return the point on the eased cubic Bezier path at `linear` (0..1)."""
        t = linear**ease / (linear**ease + (1 - linear) ** ease)
        u = 1 - t
        return (
            u**3 * start_x + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t**3 * x,
            u**3 * start_y + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t**3 * y,
        )

    glide(position_at, random.uniform(*MOVE_BASE) + distance / random.uniform(*MOVE_SPEED))


def wait_for_still_mouse():
    """Return once the mouse has not moved for STILL_SECONDS, so the bot never fights the user's hand.

    Returns at once while the cursor is still where the bot left it, so the
    check costs nothing between the bot's own actions.
    """
    if placed_at is not None and position() == placed_at:
        return
    last, since = position(), time.perf_counter()
    while time.perf_counter() - since < STILL_SECONDS:
        sleep(STILL_POLL, exact=True, scaled=False)
        now = position()
        if now != last:
            last, since = now, time.perf_counter()


def take_mouse(reason=NEEDS_WINDOW):
    """Block until the bot may act: the game focused and the user's hand at rest."""
    alerts.wait_for_window(reason)
    wait_for_still_mouse()


def approach(point, seconds):
    """Spend about `seconds` drifting most of the way to `point`, ahead of clicking it.

    Used while a menu screen changes, so the next click starts close by, as
    a hand already heading for the next button does. Only waits while the
    bot may not move the mouse, and gives up the drift if that changes.
    """
    end = time.perf_counter() + seconds * state.delay_scale
    if may_move():
        try:
            sleep(seconds * random.uniform(*APPROACH_DELAY), exact=True)  # set off at once, or a beat later
            x, y = window.to_screen(window.near(point, point.get("spread", CLICK_SPREAD) * 2))
            now_x, now_y = position()
            share = random.uniform(*APPROACH_SHARE)
            move(now_x + (x - now_x) * share, now_y + (y - now_y) * share)
        except HandsOff:
            pass
    sleep(max(end - time.perf_counter(), 0), exact=True, scaled=False)


def tap(button=LEFT):
    """Press and release a mouse button where the cursor is, once the bot may act."""
    take_mouse()
    pyautogui.mouseDown(button=button)
    time.sleep(random.uniform(*BUTTON_HOLD))
    pyautogui.mouseUp(button=button)


def on_target(x, y):
    """Tell whether the cursor is still where the bot put it."""
    now_x, now_y = position()
    return abs(now_x - x) <= AIM_TOLERANCE and abs(now_y - y) <= AIM_TOLERANCE


def click(point, delay=0.0, spread=None):
    """Click a window point, scattered by `spread`; spread 0 is exact.

    Without `spread`, the point's own "spread" is used (buttons carry one
    sized to the button), else a small default. Blocks while the bot may
    not act, re-aims when a hand moves the mouse, and raises RuntimeError
    after AIM_ATTEMPTS failed aims.
    """
    if spread is None:
        spread = point.get("spread", CLICK_SPREAD)
    x, y = window.to_screen(window.near(point, spread))
    for _ in range(AIM_ATTEMPTS):
        take_mouse()
        try:
            if rand.chance(REAIM_CHANCE):
                # Stop a few pixels short, look, then nudge onto the target.
                offset = REAIM_OFFSET
                move(x + random.randint(-offset, offset), y + random.randint(-offset, offset))
                sleep(random.uniform(*REAIM_PAUSE), exact=True)
            move(x, y, overshoot=bool(spread) and rand.chance(OVERSHOOT_CHANCE))
            sleep(random.uniform(*SETTLE), exact=True)
        except HandsOff:
            continue  # take_mouse waits for the game again
        if on_target(x, y):
            break
        ui.detail("mouse moved by hand; waiting for it to rest, then aiming again")
    else:
        raise RuntimeError("The mouse kept moving while the bot aimed, so it did not click.")
    tap()
    sleep(delay)


def press(key):
    """Press a key for a human-length moment, then pause a varying time."""
    take_mouse()
    keyboard.press(key)
    time.sleep(random.uniform(*KEY_HOLD))
    keyboard.release(key)
    pause = random.uniform(*KEY_PAUSE)
    if rand.chance(HESITATE_CHANCE):
        pause += random.uniform(*HESITATE)
    sleep(pause, exact=True)


def tab_out():
    """Switch away from the game to the user's previous window, if the bot may still act."""
    if may_move():
        keyboard.send(TAB_OUT)
