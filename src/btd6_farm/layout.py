"""Where BTD6's menu buttons are, for a 16:9 window."""

import random

# Click scatter per button size, as a share of window height.
SMALL = 0.018
MEDIUM = 0.03
LARGE = 0.05


def at(x, y, spread):
    """Return a button centre given in 2560x1440 pixels as window fractions.

    `spread` is how far from the centre a click may land, so that clicks do
    not hit the exact middle of a button every time.
    """
    return {"fx": x / 2560, "fy": y / 1440, "spread": spread}


PLAY = at(1280, 1260, MEDIUM)
BEGINNER_TAB = at(780, 1325, SMALL)
OTHER_TABS = [at(x, 1325, SMALL) for x in (1110, 1460, 1790)]  # intermediate, advanced, expert
MONKEY_MEADOW = at(490, 300, LARGE)  # first map on the first beginner page
EASY = at(840, 550, LARGE)
DEFLATION = at(1700, 600, MEDIUM)
DEFLATION_OK = at(1260, 1010, SMALL)
OVERWRITE_OK = at(
    1520, 980, SMALL
)  # "overwrite save?" prompt after picking the mode  # "you start with $20,000" notice
VICTORY_NEXT = at(1270, 1210, SMALL)
VICTORY_HOME = at(930, 1130, SMALL)
DEFEAT_HOME = at(755, 1100, SMALL)


def menu_path():
    """Clicks from the home screen into Monkey Meadow, Easy, Deflation.

    The beginner tab only shows its first page when entered from another
    tab, so the route always passes through at least one. Which tabs, and
    how many pages get flipped on the way, varies per call.
    """
    browse = [random.choice(OTHER_TABS)]
    while len(browse) < 4 and random.random() < 0.35:
        # Same tab again flips its page; another tab is a look elsewhere.
        browse.append(browse[-1] if random.random() < 0.5 else random.choice(OTHER_TABS))
    return [PLAY, *browse, BEGINNER_TAB, MONKEY_MEADOW, EASY, DEFLATION]


def end_buttons(result):
    """Buttons that lead from the end screen back to the home screen."""
    return [VICTORY_NEXT, VICTORY_HOME] if result == "victory" else [DEFEAT_HOME]
