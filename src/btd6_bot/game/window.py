"""Locate the BTD6 window so positions survive moving or resizing it.

Points are dicts of fractions of the window's client area: {"fx", "fy"}.
"""

import ctypes
import math
import random
from ctypes import wintypes

TITLE = "BloonsTD6"
WINDOW_CLASS = "UnityWndClass"  # with the title, so a folder or browser tab called BloonsTD6 never matches
EDGE = 0.02  # randomised points keep this far inside the window
PER_MONITOR_AWARE_V2 = -4  # DPI_AWARENESS_CONTEXT: real pixels on every monitor, whatever its scaling

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
if not user32.SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2):
    user32.SetProcessDPIAware()  # older Windows, or awareness already set: system-wide awareness
user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetForegroundWindow.argtypes = []
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.FlashWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetCursorPos.argtypes = [ctypes.c_void_p]
VK_LBUTTON = 0x01
KEY_DOWN = 0x8000


def handle():
    """Return the handle of BTD6's main window, or raise RuntimeError if the game is not running."""
    hwnd = user32.FindWindowW(WINDOW_CLASS, TITLE)
    if not hwnd:
        raise RuntimeError(f'Window "{TITLE}" not found. Is BTD6 running?')
    return hwnd


def rect():
    """Return (left, top, width, height) of the client area in screen pixels.

    Raise RuntimeError if the game is gone or its window has no size
    (minimised), so no position is ever worked out from a zero size.
    """
    hwnd = handle()
    size = wintypes.RECT()
    origin = wintypes.POINT(0, 0)
    if not user32.GetClientRect(hwnd, ctypes.byref(size)) or not user32.ClientToScreen(hwnd, ctypes.byref(origin)):
        raise RuntimeError("The BTD6 window went away.")
    if size.right <= 0 or size.bottom <= 0:
        raise RuntimeError("The BTD6 window is minimised.")
    return origin.x, origin.y, size.right, size.bottom


def to_screen(point):
    """Convert a window point to screen pixels. Raises RuntimeError like rect()."""
    left, top, width, height = rect()
    return round(left + point["fx"] * width), round(top + point["fy"] * height)


def to_fraction(x, y):
    """Convert screen pixels to a window point. Raises RuntimeError like rect()."""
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


def left_button_down():
    """Return whether the left mouse button is held (read only, for watching the user)."""
    return bool(user32.GetAsyncKeyState(VK_LBUTTON) & KEY_DOWN)


def cursor_point():
    """Return the cursor as a window point, or None outside the game window."""
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    found = to_fraction(point.x, point.y)
    return found if 0 <= found["fx"] <= 1 and 0 <= found["fy"] <= 1 else None


def is_focused():
    """Return whether BTD6 is the foreground window."""
    return user32.GetForegroundWindow() == handle()


def flash():
    """Flash the BTD6 taskbar button."""
    user32.FlashWindow(handle(), True)
