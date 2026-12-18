"""Small random helpers shared by the humanised parts of the bot."""

import random

JITTER = (0.85, 1.4)  # how far a "roughly this long" wait strays from its nominal length


def weighted_pick(weights):
    """Return one key of `weights` ({choice: weight}), picked by weight."""
    return random.choices(list(weights), weights=list(weights.values()))[0]


def shuffled(items):
    """Return a new list with `items` in random order."""
    items = list(items)
    random.shuffle(items)
    return items


def jittered(seconds):
    """Return `seconds` stretched or shrunk by a random JITTER factor."""
    return seconds * random.uniform(*JITTER)


def chance(probability):
    """Return True with the given probability."""
    return random.random() < probability
