"""Recognise game screens from a few recorded pixels.

The memory reader says whether a match is loaded, won or lost. It does not
say which menu or popup is showing; that comes from probes. A probe is a
handful of points on a screen with the colour each had when the user
recorded it. A screen is recognised when every point still has its colour.

The picture is taken with PrintWindow, which reads the game window even
when another window covers it, so probes work while the user is tabbed out.
It does not work on a minimised window. No probe ships with the bot: the
game's look changes between updates and events, so each one is recorded on
the user's own machine, and every probe is optional.
"""

import ctypes
from ctypes import wintypes

from PIL import Image

from ..game import window

# The screens a probe can be recorded for, with what to hover over.
KNOWN = {
    "home": "the home screen: hover parts of the Play button and one other fixed button",
    "level_up": "a level-up popup, only for when the game's menus cannot be read: hover parts that no match screen has",
    "overwrite": "the overwrite-save prompt: hover parts of its OK button",
    "collection": "a collection event reward screen: hover parts of its Collect button",
}
TOLERANCE = 28  # largest difference per colour channel that still matches
PW_CLIENT_FULL = 3  # client area only, including GPU-rendered content

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.IsIconic.argtypes = [wintypes.HWND]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.GetDIBits.argtypes = [
    wintypes.HDC,
    wintypes.HBITMAP,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.UINT,
]


class BitmapInfoHeader(ctypes.Structure):
    """BITMAPINFOHEADER, asking GetDIBits for top-down 32-bit pixels."""

    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def grab():
    """Return a picture of the game window, or None if it cannot be read (gone, minimised, capture failed)."""
    try:
        hwnd = window.handle()
        if user32.IsIconic(hwnd):
            return None
        _, _, width, height = window.rect()
    except RuntimeError:
        return None
    screen = user32.GetDC(hwnd)
    if not screen:
        return None
    memory = bitmap = previous = None
    try:
        memory = gdi32.CreateCompatibleDC(screen)
        bitmap = gdi32.CreateCompatibleBitmap(screen, width, height) if memory else None
        if not bitmap:
            return None
        previous = gdi32.SelectObject(memory, bitmap)
        if not user32.PrintWindow(hwnd, memory, PW_CLIENT_FULL):
            return None
        header = BitmapInfoHeader(ctypes.sizeof(BitmapInfoHeader), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        pixels = ctypes.create_string_buffer(width * height * 4)
        if not gdi32.GetDIBits(memory, bitmap, 0, height, pixels, ctypes.byref(header), 0):
            return None
        return Image.frombuffer("RGBA", (width, height), pixels, "raw", "BGRA", 0, 1).convert("RGB")
    finally:  # release in reverse order of creation, whatever was created
        if previous:
            gdi32.SelectObject(memory, previous)
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if memory:
            gdi32.DeleteDC(memory)
        user32.ReleaseDC(hwnd, screen)


def colour_at(image, point):
    """Return the [r, g, b] of `image` at a window point."""
    x = min(int(point["fx"] * image.width), image.width - 1)
    y = min(int(point["fy"] * image.height), image.height - 1)
    return list(image.getpixel((x, y)))


def sample(image, points):
    """Build a probe from `points` on `image`."""
    return [{"fx": point["fx"], "fy": point["fy"], "rgb": colour_at(image, point)} for point in points]


def matches(probe, image):
    """Return True if every point of `probe` has its recorded colour in `image`."""
    return bool(probe) and all(
        max(abs(now - then) for now, then in zip(colour_at(image, point), point["rgb"], strict=True)) <= TOLERANCE
        for point in probe
    )


def seen(probes, name, image=None):
    """Return whether screen `name` is showing; None when that cannot be known.

    It cannot be known without a recorded probe, or while the window is
    minimised. Pass `image` to test several screens against one picture.
    """
    if not probes.get(name):
        return None
    image = image or grab()
    return None if image is None else matches(probes[name], image)
