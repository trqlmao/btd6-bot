"""Record map positions and screen probes by hovering and pressing a key.

Hover the mouse over the asked spot in BTD6 and press F8 to capture it; F9
ends a list. Positions are stored relative to the BTD6 window, so the window
can be moved or resized afterwards.
"""

import time

import keyboard
import pyautogui

from ..core import settings, ui
from ..game import screens, window

CAPTURE_KEY = "f8"
DONE_KEY = "f9"


def wait_key():
    """Block until the capture or done key is pressed and released."""
    while True:
        event = keyboard.read_event()
        if event.event_type == keyboard.KEY_UP and event.name in (CAPTURE_KEY, DONE_KEY):
            return event.name


def point_here():
    """Return the mouse position as a window point."""
    point = window.to_fraction(*pyautogui.position())
    ui.detail(f"captured {point['fx']:.3f}, {point['fy']:.3f}")
    return point


def capture(prompt):
    """Capture one point."""
    ui.alert(f"{prompt}  [{CAPTURE_KEY.upper()} = capture]")
    while wait_key() != CAPTURE_KEY:
        pass
    return point_here()


def capture_list(prompt):
    """Capture points until the done key; at least one is required."""
    ui.alert(f"{prompt}  [{CAPTURE_KEY.upper()} = add, {DONE_KEY.upper()} = done]")
    points = []
    while True:
        key = wait_key()
        if key == DONE_KEY and points:
            return points
        if key == DONE_KEY:  # done before any point: say so rather than capture by surprise
            ui.warn(f"Capture at least one point with {CAPTURE_KEY.upper()} first.")
            continue
        points.append(point_here())


def positions(cfg, plan):
    """Record every position strategy `plan` needs on its map."""
    window.handle()  # fail early if the game is not running
    entry = settings.map_entry(cfg, plan.map)
    ui.say(f"Be inside a match on {plan.map}. Menus need no recording.")
    ui.heading("Tower spots")
    for name in plan.spots:
        entry["spots"][name] = capture(f"Hover the spot called '{name}'")
    for name in plan.lists:
        ui.heading(f"Spot list '{name}'")
        ui.say("Spots are used in random order. Leave room between them so any")
        ui.say("tower size fits. 6-10 spots is enough.")
        entry["lists"][name] = capture_list(f"Hover each '{name}' spot")
    ui.heading("Safe spot")
    ui.say("Pick empty map with room around it: no tower, no button, not the track edge.")
    entry["spots"]["safe"] = capture("Hover the safe spot")


def probe(cfg, name):
    """Record the probe for screen `name` from two or more hovered points."""
    window.handle()
    ui.heading(f"Screen: {name}")
    ui.say(f"Bring up {screens.KNOWN[name]}.")
    ui.say("Capture 2 to 4 points that look different from every other screen.")
    points = capture_list("Hover each point")
    ui.say("Now move the mouse off the game's buttons. Reading the screen in 3 seconds...")
    time.sleep(3)  # a button under the mouse may be drawn highlighted
    image = screens.grab()
    if image is None:
        ui.error("Could not read the game window. Is it minimised?")
        return False
    cfg["probes"][name] = screens.sample(image, points)
    return True
