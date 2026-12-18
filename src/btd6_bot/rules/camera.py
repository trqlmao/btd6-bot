"""The match camera: world units of the simulation against window fractions.

Towers, bloons and the cursor report positions in world units. The match
camera maps them linearly onto the game window's client area, with its own
scale per axis (the map is not drawn square). The numbers were measured on
Monkey Meadow at 2560x1440 on six points (cursor and placed towers). They
are a property of the camera, so they are expected to hold on other maps
and resolutions, but that is not verified.

Pure math: no game, no window.
"""

# world x = fraction x * X_SCALE + X_OFFSET, and the same for y.
X_SCALE = 357.1
X_OFFSET = -155.4
Y_SCALE = 232.0
Y_OFFSET = -115.8


def world_to_fraction(wx, wy):
    """Return the (fx, fy) client fractions where world point (wx, wy) is drawn."""
    return (wx - X_OFFSET) / X_SCALE, (wy - Y_OFFSET) / Y_SCALE


def fraction_to_world(fx, fy):
    """Return the world point (wx, wy) drawn at client fractions (fx, fy)."""
    return fx * X_SCALE + X_OFFSET, fy * Y_SCALE + Y_OFFSET


def to_point(wx, wy):
    """Return world point (wx, wy) as a position dict {"fx", "fy"}, as strategies use."""
    fx, fy = world_to_fraction(wx, wy)
    return {"fx": fx, "fy": fy}
