"""What the bot can do inside a match: place, upgrade, sell, retarget.

Cash is the only feedback on a purchase. Every action that costs money reads
cash before and after; no change means it did not happen (invalid spot,
locked upgrade, or too little cash).
"""

import random
import time
from collections import Counter

from . import inputs, towers, window

PLACE_SPREAD = 0.012  # tower placement scatter, as a share of window height
SAFE_SPREAD = 0.02  # same, for the empty spot clicked to deselect
SETTLE_SECONDS = 0.4  # how long the game may take to apply a purchase
BATCH_SIZES = [1, 1, 1, 2, 3]  # towers placed by `spend` before upgrading them
LEFTOVER_TOWERS = 3  # how many of the last towers `spend` offers its leftover cash to
ANY_UPGRADE = [5, 5, 5]  # as far as the cash and the game allow, on every path
CLICK_DELAY = 0.5


def parse_upgrades(text):
    """Turn '2-0-5' into [2, 0, 5]."""
    return [int(count) for count in text.split("-")]


class Actions:
    """Match actions against `game`, with `safe` as the empty spot to click."""

    def __init__(self, game, safe):
        """Take a mem.Game (or anything with .state()) and the safe point."""
        self.game = game
        self.safe = safe
        self.spent = Counter()  # cash spent per tower type this match

    # -- cash -----------------------------------------------------------------

    def cash(self):
        """Return the current cash; a match must be loaded."""
        state = self.game.state()
        if state is None:
            raise RuntimeError("Lost track of the match while buying.")
        return state["cash"]

    def cash_after(self, before):
        """Return the cash once a purchase has landed, or `before` if none did."""
        deadline = time.perf_counter() + SETTLE_SECONDS
        while True:
            now = self.cash()
            if now != before or time.perf_counter() >= deadline:
                return now
            time.sleep(0.03)

    # -- selection ------------------------------------------------------------

    def deselect(self, delay=CLICK_DELAY):
        """Click empty map: deselects a tower and dismisses popups."""
        inputs.click(self.safe, delay, spread=SAFE_SPREAD)

    def select(self, target):
        """Click a placed tower, exactly where it was put."""
        inputs.click(target, CLICK_DELAY, spread=0)

    def drop_held_tower(self):
        """Right-click, which cancels a placement still attached to the cursor."""
        inputs.tap("right")
        inputs.sleep(0.3)

    # -- buying ---------------------------------------------------------------

    def place(self, kind, spot, price=None):
        """Place a tower of type `kind` near `spot`. Return (where, cost), or (None, 0).

        Cash not dropping means the placement was invalid, so it is retried
        closer to, and finally exactly on, the spot. With a known `price`,
        too little cash is recognised as such and not retried.
        """
        before = self.cash()
        for spread in (PLACE_SPREAD, PLACE_SPREAD / 2, 0):
            if price and before < price:
                break
            target = window.near(spot, spread)
            inputs.press(towers.key(kind))
            inputs.click(target, CLICK_DELAY, spread=0)
            after = self.cash_after(before)
            if after != before:
                self.spent[kind] += before - after
                return target, before - after
            self.drop_held_tower()
        return None, 0

    def upgrade(self, kind, wanted):
        """Buy upgrades for the selected tower. Return how many went through per path.

        `wanted` is the number of upgrades to buy on each path. Paths are
        interleaved at random: any order towards a legal target is itself
        legal, so the order cannot block a later upgrade. A press that costs
        nothing means that path is locked or too expensive, and it is dropped.
        """
        remaining = {path: count for path, count in enumerate(wanted) if count > 0}
        bought = [0, 0, 0]
        while remaining:
            path = random.choices(list(remaining), weights=list(remaining.values()))[0]
            before = self.cash()
            inputs.press(towers.UPGRADE_KEYS[path])
            after = self.cash_after(before)
            if after == before:
                del remaining[path]
                continue
            self.spent[kind] += before - after
            bought[path] += 1
            remaining[path] -= 1
            if not remaining[path]:
                del remaining[path]
        return bought

    def upgrade_at(self, kind, target, wanted):
        """Select the tower at `target`, upgrade it, and deselect."""
        self.select(target)
        bought = self.upgrade(kind, wanted)
        self.deselect()
        return bought

    def spend(self, kind, upgrades, queue):
        """Spend the remaining cash on towers of type `kind`, taking spots from `queue`.

        Towers go down in small batches of random size, and each batch is
        then upgraded in random order. Buying stops when a placement fails
        with less cash left than the tower costs; unused spots stay queued.

        What is left then goes into any upgrade it still pays for, also off
        the asked paths: a cheap tier on another path earns the same XP per
        cash as an expensive one. Prices are not known, so this is found by
        trying, on the last towers only, since earlier ones are complete.
        """
        price = None
        broke = False
        standing = []
        while queue and not broke:
            placed = []
            for _ in range(min(random.choice(BATCH_SIZES), len(queue))):
                target, cost = self.place(kind, queue[0], price)
                price = price or cost
                if target:
                    queue.pop(0)
                    placed.append(target)
                elif price and self.cash() < price:
                    broke = True
                    break
                else:
                    queue.pop(0)  # a spot nothing fits on
            for target in random.sample(placed, len(placed)):
                self.upgrade_at(kind, target, parse_upgrades(upgrades))
            standing += placed
        for target in reversed(standing[-LEFTOVER_TOWERS:]):
            self.upgrade_at(kind, target, ANY_UPGRADE)

    def place_free(self, kind, spot):
        """Put down a tower that costs nothing, such as a free glue gunner.

        It earns no XP share, and without a cost its placement cannot be
        confirmed, so any tower left on the cursor is dropped afterwards.
        """
        inputs.press(towers.key(kind))
        inputs.click(window.near(spot, PLACE_SPREAD), CLICK_DELAY, spread=0)
        self.drop_held_tower()

    # -- other actions --------------------------------------------------------

    def sell(self, target):
        """Sell the tower at `target`."""
        self.select(target)
        inputs.press(towers.key("sell"))
        self.deselect()

    def retarget(self, target, presses):
        """Cycle the targeting of the tower at `target` `presses` times."""
        self.select(target)
        for _ in range(presses):
            inputs.press(towers.key("target"))
        self.deselect()
