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

from . import ui, window

STOP_KEY = "f10"
FINISH_KEY = "f9"  # stop after the current match
PAUSE_KEY = "f8"  # pause, and resume
FRAME = 0.004  # seconds between cursor updates
CLICK_SPREAD = 0.004  # default click scatter, as a share of window height
OVERSHOOT_CHANCE = 0.2
# How the cursor behaves while waiting: weights per mood, picked per run.
MOODS = {"still": 0.3, "wander": 0.4, "doodle": 0.3}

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


def poll_requests():
    """Read the control keys. Raise Stop if the bot should stop now."""
    global pause_key_was_down
    if stop_requested or keyboard.is_pressed(STOP_KEY) or pyautogui.position() == (0, 0):
        raise Stop
    if keyboard.is_pressed(FINISH_KEY):
        request_finish()
    down = keyboard.is_pressed(PAUSE_KEY)
    if down and not pause_key_was_down:
        set_paused(not paused)
    pause_key_was_down = down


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


def call_user(reason):
    """Beep and flash until the user tabs into BTD6. Returns at once if focused."""
    if window.is_focused():
        return
    ui.alert(f"TAB INTO BTD6: {reason}")
    while not window.is_focused():
        winsound.Beep(880, 180)
        winsound.Beep(1175, 250)
        window.flash()
        deadline = time.perf_counter() + 8
        while time.perf_counter() < deadline and not window.is_focused():
            sleep(0.1, exact=True)
    sleep(0.6, exact=True)  # let the user's hand leave the mouse


def summon(reason, done):
    """Beep and flash until the user has sorted out something the bot cannot.

    Unlike call_user this does not end when the game gets focus: it ends
    when `done()` says the problem is gone.
    """
    ui.alert(f"NEEDS YOU: {reason}")
    while not done():
        if not window.is_focused():
            winsound.Beep(880, 180)
            winsound.Beep(1175, 250)
            window.flash()
        deadline = time.perf_counter() + 8
        while time.perf_counter() < deadline and not done():
            sleep(0.25, exact=True)
    ui.ok("thanks, carrying on")


def snapshot(folder, name):
    """Save a picture of the game window for the user to look at. Return its path, or None."""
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
    winsound.Beep(660, 120)


# -- mouse ------------------------------------------------------------------


def glide(position_at, duration):
    """Drive the cursor along position_at(0..1) by wall-clock time."""
    start = time.perf_counter()
    while True:
        check_stop()
        t = (time.perf_counter() - start) / duration
        if t >= 1:
            break
        x, y = position_at(t)
        set_cursor(round(x), round(y))
        time.sleep(FRAME)
    x, y = position_at(1)
    set_cursor(round(x), round(y))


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
        set_cursor(round(x), round(y))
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


def click(point, delay=0.0, spread=None):
    """Click a window point, scattered by `spread`; spread 0 is exact.

    Without `spread`, the point's own "spread" is used (buttons carry one
    sized to the button), else a small default.
    """
    if spread is None:
        spread = point.get("spread", CLICK_SPREAD)
    call_user("the bot needs the game window")
    x, y = window.to_screen(window.near(point, spread))
    move(x, y, overshoot=bool(spread) and random.random() < OVERSHOOT_CHANCE)
    sleep(random.uniform(0.05, 0.2), exact=True)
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


def idle(seconds):
    """Wait, sometimes moving the cursor. Never moves it while tabbed out."""
    end = time.perf_counter() + seconds * random.uniform(0.85, 1.4)
    while time.perf_counter() < end:
        if mood != "still" and window.is_focused() and random.random() < 0.25:
            doodle() if mood == "doodle" and random.random() < 0.45 else wander()
        sleep(min(max(end - time.perf_counter(), 0), random.uniform(0.3, 1.2)), exact=True)
