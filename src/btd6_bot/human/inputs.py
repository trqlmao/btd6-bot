"""Human-like mouse and keyboard input, sent only while BTD6 is focused.

Every click and key press first checks that BTD6 is the foreground window.
If it is not, the user is called (beep + taskbar flash) and the bot waits;
it never takes focus itself and never types or clicks into another window.

Stop: hold F10, or put the mouse in the top-left screen corner. Hold F9 to
stop once the current match is over. F8 pauses and resumes.
"""

import ctypes
import math
import random
import time
import winsound

import keyboard
import pyautogui

from ..core import ui
from ..game import window

STOP_KEY = "f10"
FINISH_KEY = "f9"  # stop after the current match
PAUSE_KEY = "f8"  # pause, and resume
QUIET_KEY = "f7"  # do not disturb: no alerts, and the bot keeps its hands off
STILL_SECONDS = 0.8  # the mouse must rest this long before the bot takes it
AIM_TOLERANCE = 3  # pixels: further off than this and the user moved the mouse
FRAME = 0.004  # seconds between cursor updates
CLICK_SPREAD = 0.004  # default click scatter, as a share of window height
OVERSHOOT_CHANCE = 0.2
# How the cursor behaves while waiting: weights per mood, picked per run.
MOODS = {"still": 0.25, "wander": 0.3, "doodle": 0.2, "fidget": 0.15, "reader": 0.1}
TREMOR = 0.8  # pixels of hand shake along every cursor path
REAIM_CHANCE = 0.12  # share of clicks that stop just short and correct before pressing

pyautogui.FAILSAFE = False  # check_stop() handles the corner, with one exception type
pyautogui.PAUSE = 0
ctypes.windll.winmm.timeBeginPeriod(1)  # 1 ms sleeps, for smooth cursor motion
set_cursor = ctypes.windll.user32.SetCursorPos

mood = "wander"
delay_scale = 1.0  # multiplies every wait; raised for slow machines
# Requests to the running bot. The keys set them, and so can the menu or an
# MCP client from another thread; the bot notices at its next wait.
finish_requested = False
stop_requested = False
paused = False
pause_key_was_down = False
quiet = False  # do not disturb: set by QUIET_KEY, the menu or an MCP client
quiet_key_was_down = False
screenshots = False  # keep pictures of failures; set from the config
sound = True  # beep for attention; set from the config. The taskbar flash stays either way.
placed_at = None  # where the bot last put the cursor; anything else means a hand moved it


class Stop(Exception):
    """The user asked the bot to stop."""


def reset_requests():
    """Forget every stop, finish and pause request, before a new session."""
    global finish_requested, stop_requested, paused
    finish_requested = stop_requested = paused = False


def request_finish():
    """Ask the bot to stop once the current match is over."""
    global finish_requested
    if not finish_requested:
        finish_requested = True
        ui.info("Stopping after this match.")


def set_paused(value):
    """Pause or resume the bot."""
    global paused
    if value != paused:
        paused = value
        (ui.alert if value else ui.ok)("PAUSED: press F8 to resume" if value else "resumed")


def set_quiet(value):
    """Turn do-not-disturb on or off.

    While it is on the bot makes no sound, flashes nothing, and does not
    touch the mouse or keyboard; a match already running carries on.
    """
    global quiet
    if value != quiet:
        quiet = value
        (ui.info if value else ui.ok)(
            "Do not disturb: the bot keeps its hands off until F7" if value else "Do not disturb off"
        )


def poll_requests():
    """Read the control keys. Raise Stop if the bot should stop now."""
    global pause_key_was_down, quiet_key_was_down
    if stop_requested or keyboard.is_pressed(STOP_KEY) or pyautogui.position() == (0, 0):
        raise Stop
    if keyboard.is_pressed(FINISH_KEY):
        request_finish()
    down = keyboard.is_pressed(PAUSE_KEY)
    if down and not pause_key_was_down:
        set_paused(not paused)
    pause_key_was_down = down
    down = keyboard.is_pressed(QUIET_KEY)
    if down and not quiet_key_was_down:
        set_quiet(not quiet)
    quiet_key_was_down = down


def check_stop():
    """Raise Stop on a stop request, and hold here for as long as the bot is paused."""
    poll_requests()
    while paused:
        time.sleep(0.05)
        poll_requests()


def sleep(seconds, exact=False):
    """Sleep, by default for a randomised time, while watching for a stop."""
    if not exact:
        seconds *= random.uniform(0.85, 1.4)
    seconds *= delay_scale
    end = time.perf_counter() + seconds
    while True:
        check_stop()
        left = end - time.perf_counter()
        if left <= 0:
            return
        time.sleep(min(left, 0.03))


# -- calling the user -------------------------------------------------------


def beep(*tones):
    """Play (frequency, milliseconds) tones, unless sound is off or do-not-disturb is on."""
    if sound and not quiet:
        for frequency, length in tones:
            winsound.Beep(frequency, length)


def approach(point, seconds):
    """Spend about `seconds` drifting most of the way to `point`, ahead of clicking it.

    Used while a menu screen changes, so the next click starts close by, as
    a hand already heading for the next button does. Does nothing while the
    game is not focused or do-not-disturb is on.
    """
    if quiet or not window.is_focused():
        sleep(seconds, exact=True)
        return
    started = time.perf_counter()
    sleep(seconds * random.uniform(0, 0.5), exact=True)  # sometimes set off at once, sometimes a beat later
    x, y = window.to_screen(window.near(point, point.get("spread", CLICK_SPREAD) * 2))
    now_x, now_y = pyautogui.position()
    share = random.uniform(0.35, 0.95)  # from a loose drift to nearly there
    move(now_x + (x - now_x) * share, now_y + (y - now_y) * share)
    sleep(max(seconds - (time.perf_counter() - started), 0), exact=True)


def wait_for_still_mouse():
    """Return once the mouse has not moved for STILL_SECONDS, so the bot never fights the user's hand.

    Returns at once while the cursor is still where the bot left it, so the
    check costs nothing between the bot's own actions.
    """
    if placed_at is not None and tuple(pyautogui.position()) == placed_at:
        return
    last, since = pyautogui.position(), time.perf_counter()
    while time.perf_counter() - since < STILL_SECONDS:
        sleep(0.05, exact=True)
        now = pyautogui.position()
        if now != last:
            last, since = now, time.perf_counter()


def call_user(reason):
    """Return once BTD6 is focused, do-not-disturb is off and the mouse is still.

    Beeps and flashes while the game is not focused, unless do-not-disturb
    is on, in which case it waits silently.
    """
    if window.is_focused() and not quiet:
        wait_for_still_mouse()
        return
    told = False
    while quiet or not window.is_focused():
        if not quiet:
            if not told:
                ui.alert(f"TAB INTO BTD6: {reason}")
                told = True
            beep((880, 180), (1175, 250))
            window.flash()
        deadline = time.perf_counter() + 8
        while time.perf_counter() < deadline and (quiet or not window.is_focused()):
            sleep(0.1, exact=True)
    wait_for_still_mouse()


def summon(reason, done):
    """Beep and flash until the user has sorted out something the bot cannot.

    Unlike call_user this does not end when the game gets focus: it ends
    when `done()` says the problem is gone.
    """
    ui.alert(f"NEEDS YOU: {reason}")
    while not done():
        if not window.is_focused() and not quiet:
            beep((880, 180), (1175, 250))
            window.flash()
        deadline = time.perf_counter() + 8
        while time.perf_counter() < deadline and not done():
            sleep(0.25, exact=True)
    ui.ok("thanks, carrying on")


def snapshot(folder, name):
    """Save a picture of the game window, if screenshots are on. Return its path, or None."""
    if not screenshots:
        return None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.png"
        pyautogui.screenshot(region=window.rect()).save(path)
    except Exception:  # a failed picture must never hide the error being reported
        return None
    return path


def release_user(message):
    """Tell the user, with a short beep, that the bot no longer needs the window."""
    ui.ok(message)
    if not quiet:
        beep((660, 120))


# -- mouse ------------------------------------------------------------------


def tremor():
    """Return a function of time giving a small, smooth hand shake (dx, dy) in pixels."""
    waves = [(random.uniform(3, 9), random.uniform(0, math.tau), random.uniform(0, math.tau)) for _ in range(3)]

    def shake(seconds):
        dx = sum(math.sin(rate * seconds + phase) for rate, phase, _ in waves) / len(waves)
        dy = sum(math.cos(rate * seconds + phase) for rate, _, phase in waves) / len(waves)
        return dx * TREMOR, dy * TREMOR

    return shake


def put_cursor(x, y):
    """Move the cursor, remembering where the bot put it."""
    global placed_at
    placed_at = (round(x), round(y))
    set_cursor(*placed_at)


def glide(position_at, duration):
    """Drive the cursor along position_at(0..1) by wall-clock time, with a slight hand shake.

    Slower sessions (a higher delay_scale from tempo and fatigue) move the hand a little slower too.
    """
    duration *= min(max(delay_scale, 0.8), 1.3)
    shake = tremor()
    start = time.perf_counter()
    while True:
        check_stop()
        elapsed = time.perf_counter() - start
        t = elapsed / duration
        if t >= 1:
            break
        x, y = position_at(t)
        dx, dy = shake(elapsed)
        fade = min(t, 1 - t) * 2  # no shake at either end, so the cursor lands where it should
        put_cursor(x + dx * fade, y + dy * fade)
        time.sleep(FRAME)
    x, y = position_at(1)
    put_cursor(x, y)


def move(x, y, overshoot=False):
    """Move the mouse along a randomly curved path, slow-fast-slow."""
    start_x, start_y = pyautogui.position()
    if overshoot:
        # Run past the target a little, then correct, as a hand does.
        past = random.uniform(0.04, 0.12)
        move(x + (x - start_x) * past + random.randint(-6, 6), y + (y - start_y) * past + random.randint(-6, 6))
        sleep(random.uniform(0.04, 0.12), exact=True)
        start_x, start_y = pyautogui.position()
    distance = math.hypot(x - start_x, y - start_y)
    if distance < 2:
        put_cursor(x, y)
        return
    # Two control points pushed sideways off the straight line.
    normal_x, normal_y = -(y - start_y) / distance, (x - start_x) / distance
    bend_1, bend_2 = (random.uniform(-0.18, 0.18) * distance for _ in range(2))
    c1 = (start_x + (x - start_x) * 0.3 + normal_x * bend_1, start_y + (y - start_y) * 0.3 + normal_y * bend_1)
    c2 = (start_x + (x - start_x) * 0.7 + normal_x * bend_2, start_y + (y - start_y) * 0.7 + normal_y * bend_2)
    ease = random.uniform(1.6, 2.4)

    def position_at(linear):
        t = linear**ease / (linear**ease + (1 - linear) ** ease)
        u = 1 - t
        return (
            u**3 * start_x + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t**3 * x,
            u**3 * start_y + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t**3 * y,
        )

    glide(position_at, random.uniform(0.2, 0.45) + distance / random.uniform(1800, 4200))


def tap(button="left"):
    """Press and release a mouse button where the cursor is."""
    call_user("the bot needs the game window")
    pyautogui.mouseDown(button=button)
    time.sleep(random.uniform(0.04, 0.13))
    pyautogui.mouseUp(button=button)


def on_target(x, y):
    """Tell whether the cursor is still where the bot put it."""
    now_x, now_y = pyautogui.position()
    return abs(now_x - x) <= AIM_TOLERANCE and abs(now_y - y) <= AIM_TOLERANCE


def click(point, delay=0.0, spread=None):
    """Click a window point, scattered by `spread`; spread 0 is exact.

    Without `spread`, the point's own "spread" is used (buttons carry one
    sized to the button), else a small default.
    """
    if spread is None:
        spread = point.get("spread", CLICK_SPREAD)
    x, y = window.to_screen(window.near(point, spread))
    for _ in range(10):
        call_user("the bot needs the game window")
        if random.random() < REAIM_CHANCE:
            # Stop a few pixels short, look, then nudge onto the target.
            move(x + random.randint(-9, 9), y + random.randint(-9, 9))
            sleep(random.uniform(0.08, 0.25), exact=True)
        move(x, y, overshoot=bool(spread) and random.random() < OVERSHOOT_CHANCE)
        sleep(random.uniform(0.05, 0.2), exact=True)
        if on_target(x, y):
            break
        ui.detail("mouse moved by hand; waiting for it to rest, then aiming again")
    else:
        raise RuntimeError("The mouse kept moving while the bot aimed, so it did not click.")
    tap()
    sleep(delay)


# -- keyboard ---------------------------------------------------------------


def press(key):
    """Press a key for a human-length moment, then pause a varying time."""
    call_user("the bot needs the game window")
    keyboard.press(key)
    time.sleep(random.uniform(0.03, 0.1))
    keyboard.release(key)
    pause = random.uniform(0.09, 0.32)
    if random.random() < 0.1:
        pause += random.uniform(0.3, 0.9)  # occasional hesitation
    sleep(pause, exact=True)


# -- idle cursor behaviour --------------------------------------------------


def pick_mood():
    """Choose how the cursor behaves during waits, until the next call."""
    global mood
    mood = random.choices(list(MOODS), weights=MOODS.values())[0]


def wander():
    """Move the cursor somewhere harmless inside the game window."""
    if random.random() < 0.5:  # small drift from where it is
        target = window.near(window.to_fraction(*pyautogui.position()), 0.08)
    else:
        target = {"fx": random.uniform(0.15, 0.85), "fy": random.uniform(0.15, 0.85)}
    move(*window.to_screen(target))


def doodle():
    """Trace a rough star, box, triangle or circle in one continuous stroke."""
    left, top, width, height = window.rect()
    size = height * random.uniform(0.04, 0.11)
    center_x = left + width * random.uniform(0.2, 0.8)
    center_y = top + height * random.uniform(0.2, 0.8)
    shape = random.choice(["star", "box", "triangle", "circle"])
    corners = {"star": 5, "box": 4, "triangle": 3, "circle": random.randint(9, 14)}[shape]
    order = [0, 2, 4, 1, 3, 0] if shape == "star" else [*range(corners), 0]
    if random.random() < 0.5:
        order.reverse()
    turn = random.uniform(0, math.tau)
    stretch = random.uniform(0.75, 1.3)  # boxes become rectangles, circles ovals
    wobble = size * 0.12
    points = []
    for corner in order:
        angle = turn + math.tau * corner / corners
        points.append(
            (
                center_x + math.cos(angle) * size * stretch + random.uniform(-wobble, wobble),
                center_y + math.sin(angle) * size + random.uniform(-wobble, wobble),
            )
        )
    move(*points[0])

    marks = [0.0]  # distance travelled on reaching each point
    for (ax, ay), (bx, by) in zip(points, points[1:], strict=False):
        marks.append(marks[-1] + math.hypot(bx - ax, by - ay))

    def position_at(linear):
        eased = linear * linear * (3 - 2 * linear)
        travelled = (0.5 * linear + 0.5 * eased) * marks[-1]
        index = max(i for i, mark in enumerate(marks[:-1]) if mark <= travelled)
        share = (travelled - marks[index]) / ((marks[index + 1] - marks[index]) or 1)
        (ax, ay), (bx, by) = points[index], points[index + 1]
        return ax + (bx - ax) * share, ay + (by - ay) * share

    glide(position_at, marks[-1] / random.uniform(450, 1000))


def fidget():
    """Make a few small loose circles where the cursor is, as an idle hand does."""
    x, y = pyautogui.position()
    radius = random.uniform(6, 22)
    turns = random.uniform(1, 2.5)
    direction = random.choice((-1, 1))
    start = random.uniform(0, math.tau)

    def position_at(linear):
        angle = start + direction * math.tau * turns * linear
        wobble = 1 + 0.25 * math.sin(linear * 7)
        return x + math.cos(angle) * radius * wobble - math.cos(start) * radius, y + math.sin(
            angle
        ) * radius * wobble - math.sin(start) * radius

    glide(position_at, turns * random.uniform(0.5, 0.9))


def read_panel():
    """Drift down the tower panel on the right, pausing as if reading prices."""
    for _ in range(random.randint(2, 4)):
        move(*window.to_screen({"fx": random.uniform(0.87, 0.97), "fy": random.uniform(0.15, 0.85)}))
        sleep(random.uniform(0.3, 1.1), exact=True)


def park():
    """Leave the cursor near an edge of the game window, out of the way."""
    edge = random.choice([(random.uniform(0.05, 0.95), random.uniform(0.02, 0.06)),
                          (random.uniform(0.02, 0.06), random.uniform(0.1, 0.9)),
                          (random.uniform(0.3, 0.7), random.uniform(0.94, 0.98))])  # fmt: skip
    move(*window.to_screen({"fx": edge[0], "fy": edge[1]}))


IDLE_HABITS = {  # what each mood tends to do, with weights
    "wander": {wander: 0.8, park: 0.2},
    "doodle": {doodle: 0.45, wander: 0.55},
    "fidget": {fidget: 0.6, wander: 0.25, park: 0.15},
    "reader": {read_panel: 0.5, wander: 0.3, park: 0.2},
}


def idle(seconds):
    """Wait, sometimes moving the cursor. Never moves it while tabbed out."""
    end = time.perf_counter() + seconds * random.uniform(0.85, 1.4)
    while time.perf_counter() < end:
        if mood != "still" and window.is_focused() and random.random() < 0.25:
            habits = IDLE_HABITS.get(mood, IDLE_HABITS["wander"])
            random.choices(list(habits), weights=habits.values())[0]()
        sleep(min(max(end - time.perf_counter(), 0), random.uniform(0.3, 1.2)), exact=True)
