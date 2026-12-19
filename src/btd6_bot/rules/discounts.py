"""What village discounts do to a price.

Zones come from reader.Game.discount_zones() as plain dicts. The rule was
worked out from prices in a Sandbox match: shares are added together, not
applied one after the other, and the price is rounded to the nearest $5.
"""

import math

PRICE_STEP = 5  # the game charges multiples of this


def share_at(zones, position, tier=0, tower=None):
    """Return the share of the price taken off at `position` by `zones`.

    `tier` is the tier being bought, 0 for placing a tower. `tower` is the
    id of the tower being upgraded: a village gives itself no discount. Of
    the zones with the same stack name only the largest few count, up to
    their limit.
    """
    stacks = {}
    for zone in zones:
        near = math.dist(zone["position"], position) <= zone["range"]
        if near and tier <= zone["highest_tier"] and zone["tower"] != tower:
            stacks.setdefault(zone["stack"], []).append(zone)
    return sum(
        sum(sorted((zone["discount"] for zone in stack), reverse=True)[: stack[0]["stack_limit"]])
        for stack in stacks.values()
    )


def price_with(listed, share):
    """Return what the game charges for something listed at `listed`, with `share` off in total.

    A knowledge discount in percent is part of the same sum: add it to `share`.
    """
    return max(0, math.floor(listed * (1 - share) / PRICE_STEP + 0.5) * PRICE_STEP)
