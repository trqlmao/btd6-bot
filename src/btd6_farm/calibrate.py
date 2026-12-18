"""Record map positions by hovering the mouse and pressing a key.

Run these inside a match on the map being farmed. Hover the mouse over the
asked spot in BTD6 and press F8 to capture it; F9 ends a list. Positions are
stored relative to the BTD6 window, so the window can be moved or resized.
"""

import keyboard
import pyautogui

from . import ui, window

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
    ui.alert(f"{prompt}  [F8 = capture]")
    while wait_key() != CAPTURE_KEY:
        pass
    return point_here()


def capture_list(prompt):
    """Capture points until the done key; at least one is required."""
    ui.alert(f"{prompt}  [F8 = add, F9 = done]")
    points = []
    while wait_key() == CAPTURE_KEY or not points:
        points.append(point_here())
    return points


def support_spots(cfg):
    """Record where each support tower goes."""
    ui.heading("Support tower spots")
    for tower in cfg["support"]:
        tower["spot"] = capture(f"Hover the spot for the {tower['upgrades']} {tower['tower']}")


def farm_spots(cfg):
    """Record the spots the farmed tower may be placed on."""
    ui.heading("Farm tower spots")
    print("  Spots are used in random order. Leave room between them so any")
    print("  tower size fits. 6-10 spots is enough.")
    cfg["farm_spots"] = capture_list("Hover each farm spot")


def safe_spot(cfg):
    """Record an empty spot, clicked to deselect towers and dismiss popups."""
    ui.heading("Safe spot")
    print("  Pick empty map with room around it: no tower, no button, not the track edge.")
    cfg["safe"] = capture("Hover the safe spot")


def everything(cfg):
    """Record every position the bot needs."""
    window.handle()  # fail early if the game is not running
    print("  Be inside a match on the map you farm. Menus need no calibration.")
    support_spots(cfg)
    farm_spots(cfg)
    safe_spot(cfg)
