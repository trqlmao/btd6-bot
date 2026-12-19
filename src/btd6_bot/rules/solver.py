"""Learning from Sandbox: which rounds to plan more strength for, and which attempt was the best.

Takes what play.sandbox.test reports. Pure.
"""

STRONGER = 1.6  # times the strength to plan a round that leaked with, on top of what it was planned with
NEIGHBOURS = 1.25  # the same for the rounds next to it, as their bloons can overlap in a match


def learn(margins, found):
    """Return the margins (see maker.Maker) for the next attempt, after a test that found `found`."""
    raised = dict(margins)
    for leak in found["leaks"]:
        for number, factor in ((leak - 1, NEIGHBOURS), (leak, STRONGER), (leak + 1, NEIGHBOURS)):
            raised[number] = round(raised.get(number, 1.0) * factor, 3)
    return raised


def score(found):
    """Return what to compare attempts by, larger is better: the last round held, then the fewest lives lost."""
    return found["holds_to"] or 0, -sum(row["lives_lost"] for row in found["rounds"])


def solved(found, last):
    """Tell whether every round up to `last` was held."""
    return not found["leaks"] and found["holds_to"] == last
