"""Which bananas to pick up, and in what order. Takes them as reader.Game.bananas() lists them."""

import math

from . import camera

SOON = 10  # match seconds left at which a banana should be fetched; fast-forward makes that about 3
ENOUGH = 4  # this many lying around are worth a trip before any is about to run out
MARGIN = 0.03  # nearest to the window's edge a target may be; the screen's corner stops the bot


def worth_a_trip(bananas):
    """Tell whether it is time to pick up `bananas`: several are waiting, or one runs out soon."""
    times = [banana["seconds_left"] for banana in bananas if banana["seconds_left"] is not None]
    return len(bananas) >= ENOUGH or any(left <= SOON for left in times)


def next_one(bananas, last=None):
    """Return the banana to go for: the nearest to `last`, or to start with the one that runs out first."""
    if last is None:
        return min(bananas, key=lambda banana: math.inf if banana["seconds_left"] is None else banana["seconds_left"])
    return min(bananas, key=lambda banana: math.dist(banana["position"], last["position"]))


def spot(banana):
    """Return the window point to move over for `banana`, kept off the window's edges."""
    point = camera.to_point(*banana["position"])
    return {axis: min(max(value, MARGIN), 1 - MARGIN) for axis, value in point.items()}
