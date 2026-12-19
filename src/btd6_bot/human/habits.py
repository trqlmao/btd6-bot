"""What the cursor does while the bot waits: idle habits picked by a per-run mood.

Habits only run while the bot may move the mouse, and stop as soon as it
may not (see motion.HandsOff).
"""

import contextlib
import math
import random
import time

from ..core import rand, timing
from ..game import window
from .motion import HandsOff, glide, may_move, move, position
from .state import sleep, state

# How the cursor behaves while waiting: weights per mood, picked per run.
MOODS = {"still": 0.25, "wander": 0.3, "doodle": 0.2, "fidget": 0.15, "reader": 0.1}
HABIT_CHANCE = 0.25  # chance per idle beat that a habit runs at all
IDLE_BEAT = (0.3, 1.2)  # seconds between idle decisions
DRIFT_CHANCE = 0.5  # wander: drift near the cursor rather than jump across the window
DRIFT = 0.08  # wander drift, as a share of window height
WANDER_AREA = (0.15, 0.85)  # wander targets, as window fractions
DOODLE_SIZE = (0.04, 0.11)  # as a share of window height
DOODLE_AREA = (0.2, 0.8)
DOODLE_STRETCH = (0.75, 1.3)  # boxes become rectangles, circles ovals
DOODLE_WOBBLE = 0.12  # of the size
DOODLE_SPEED = (450, 1000)  # pixels per second
FIDGET_RADIUS = (6, 22)  # pixels
FIDGET_TURNS = (1, 2.5)
FIDGET_TURN_TIME = (0.5, 0.9)  # seconds per turn
PANEL_X = (0.87, 0.97)  # the tower panel on the right, as window fractions
PANEL_Y = (0.15, 0.85)
PANEL_STOPS = (2, 4)
PANEL_PAUSE = (0.3, 1.1)
PARK_EDGES = (  # (fx range, fy range): top, left and bottom edges
    ((0.05, 0.95), (0.02, 0.06)),
    ((0.02, 0.06), (0.1, 0.9)),
    ((0.3, 0.7), (0.94, 0.98)),
)


def pick_mood():
    """Choose how the cursor behaves during waits, until the next call."""
    state.mood = rand.weighted_pick(MOODS)


def wander():
    """Move the cursor somewhere harmless inside the game window."""
    if rand.chance(DRIFT_CHANCE):  # small drift from where it is
        target = window.near(window.to_fraction(*position()), DRIFT)
    else:
        target = {"fx": random.uniform(*WANDER_AREA), "fy": random.uniform(*WANDER_AREA)}
    move(*window.to_screen(target))


def shape_points(center_x, center_y, size):
    """Return the corners of a rough star, box, triangle or circle, in drawing order, closed."""
    shape = random.choice(["star", "box", "triangle", "circle"])
    corners = {"star": 5, "box": 4, "triangle": 3, "circle": random.randint(9, 14)}[shape]
    order = [0, 2, 4, 1, 3, 0] if shape == "star" else [*range(corners), 0]
    if rand.chance(0.5):
        order.reverse()
    turn = random.uniform(0, math.tau)
    stretch = random.uniform(*DOODLE_STRETCH)
    wobble = size * DOODLE_WOBBLE
    points = []
    for corner in order:
        angle = turn + math.tau * corner / corners
        points.append((
            center_x + math.cos(angle) * size * stretch + random.uniform(-wobble, wobble),
            center_y + math.sin(angle) * size + random.uniform(-wobble, wobble),
        ))  # fmt: skip
    return points


def doodle():
    """Trace a rough shape in one continuous stroke."""
    left, top, width, height = window.rect()
    points = shape_points(
        left + width * random.uniform(*DOODLE_AREA),
        top + height * random.uniform(*DOODLE_AREA),
        height * random.uniform(*DOODLE_SIZE),
    )
    move(*points[0])
    marks = [0.0]  # distance travelled on reaching each point
    for (ax, ay), (bx, by) in zip(points, points[1:], strict=False):
        marks.append(marks[-1] + math.hypot(bx - ax, by - ay))

    def position_at(linear):
        """Return the point `linear` (0..1) of the way along the stroke, half eased."""
        eased = linear * linear * (3 - 2 * linear)
        travelled = (0.5 * linear + 0.5 * eased) * marks[-1]
        index = max(i for i, mark in enumerate(marks[:-1]) if mark <= travelled)
        share = (travelled - marks[index]) / ((marks[index + 1] - marks[index]) or 1)
        (ax, ay), (bx, by) = points[index], points[index + 1]
        return ax + (bx - ax) * share, ay + (by - ay) * share

    glide(position_at, marks[-1] / random.uniform(*DOODLE_SPEED))


def fidget():
    """Make a few small loose circles where the cursor is, as an idle hand does."""
    x, y = position()
    radius = random.uniform(*FIDGET_RADIUS)
    turns = random.uniform(*FIDGET_TURNS)
    direction = random.choice((-1, 1))
    start = random.uniform(0, math.tau)

    def position_at(linear):
        """Return the point on the loose circle at `linear` (0..1), starting at the cursor."""
        angle = start + direction * math.tau * turns * linear
        wobble = 1 + 0.25 * math.sin(linear * 7)
        return (
            x + math.cos(angle) * radius * wobble - math.cos(start) * radius,
            y + math.sin(angle) * radius * wobble - math.sin(start) * radius,
        )

    glide(position_at, turns * random.uniform(*FIDGET_TURN_TIME))


def read_panel():
    """Drift down the tower panel on the right, pausing as if reading prices."""
    for _ in range(random.randint(*PANEL_STOPS)):
        move(*window.to_screen({"fx": random.uniform(*PANEL_X), "fy": random.uniform(*PANEL_Y)}))
        sleep(random.uniform(*PANEL_PAUSE), exact=True)


def park():
    """Leave the cursor near an edge of the game window, out of the way."""
    fx, fy = random.choice(PARK_EDGES)
    move(*window.to_screen({"fx": random.uniform(*fx), "fy": random.uniform(*fy)}))


IDLE_HABITS = {  # what each mood tends to do, with weights
    "wander": {wander: 0.8, park: 0.2},
    "doodle": {doodle: 0.45, wander: 0.55},
    "fidget": {fidget: 0.6, wander: 0.25, park: 0.15},
    "reader": {read_panel: 0.5, wander: 0.3, park: 0.2},
}


def idle(seconds):
    """Wait about `seconds`, sometimes moving the cursor; never while tabbed out or on do not disturb."""
    with timing.match.span(timing.WAIT, "idling"):
        _idle(seconds)


def _idle(seconds):
    """Do what `idle` describes."""
    end = time.perf_counter() + rand.jittered(seconds) * state.delay_scale
    while time.perf_counter() < end:
        if state.mood != "still" and rand.chance(HABIT_CHANCE) and may_move():
            with contextlib.suppress(HandsOff):  # the user tabbed out or asked for quiet mid-habit
                rand.weighted_pick(IDLE_HABITS.get(state.mood, IDLE_HABITS["wander"]))()
        sleep(min(max(end - time.perf_counter(), 0), random.uniform(*IDLE_BEAT)), exact=True, scaled=False)
