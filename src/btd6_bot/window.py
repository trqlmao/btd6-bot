"""Locate the BTD6 window so positions survive moving or resizing it.

Points are dicts of fractions of the window's client area: {"fx", "fy"}.
"""

import ctypes
import math
import random
from ctypes import wintypes

TITLE = "BloonsTD6"
EDGE = 0.02  # randomised points keep this far inside the window

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()
user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.FlashWindow.argtypes = [wintypes.HWND, wintypes.BOOL]


def handle():
    """Return the BTD6 window handle, or raise if the game is not running."""
    hwnd = user32.FindWindowW(None, TITLE)
    if not hwnd:
        raise RuntimeError(f'Window "{TITLE}" not found. Is BTD6 running?')
    return hwnd


def rect():
    """Return (left, top, width, height) of the client area in screen pixels."""
    hwnd = handle()
    size = wintypes.RECT()
    origin = wintypes.POINT(0, 0)
    user32.GetClientRect(hwnd, ctypes.byref(size))
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    return origin.x, origin.y, size.right, size.bottom


def to_screen(point):
    """Convert a window point to screen pixels."""
    left, top, width, height = rect()
    return round(left + point["fx"] * width), round(top + point["fy"] * height)


def to_fraction(x, y):
    """Convert screen pixels to a window point."""
    left, top, width, height = rect()
    return {"fx": round((x - left) / width, 5), "fy": round((y - top) / height, 5)}


def near(point, spread):
    """Return a random point within `spread` (a share of window height) of `point`."""
    if not spread:
        return point
    _, _, width, height = rect()
    radius = height * spread * math.sqrt(random.random())
    angle = random.uniform(0, math.tau)
    fx = point["fx"] + math.cos(angle) * radius / width
    fy = point["fy"] + math.sin(angle) * radius / height
    return {"fx": min(max(fx, EDGE), 1 - EDGE), "fy": min(max(fy, EDGE), 1 - EDGE)}


def is_focused():
    """Return whether BTD6 is the foreground window."""
    return user32.GetForegroundWindow() == handle()


def flash():
    """Flash the BTD6 taskbar button."""
    user32.FlashWindow(handle(), True)
