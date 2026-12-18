"""What the bot can do inside a match: place, upgrade, sell, retarget.

Cash is the only feedback on a purchase. Every action that costs money reads
cash before and after; no change means it did not happen (invalid spot,
locked upgrade, or too little cash).

Prices read from the game's memory only plan: they say what is worth
pressing. They are never trusted over the cash, and every action works
without them.
"""

import random
import time
from collections import Counter

from ..game import window
from ..human import inputs
from ..rules import knowledge, towers

PLACE_SPREAD = 0.012  # tower placement scatter, as a share of window height
SAFE_SPREAD = 0.02  # same, for the empty spot clicked to deselect
SETTLE_SECONDS = 0.4  # how long the game may take to apply a purchase
BATCH_SIZES = [1, 1, 1, 2, 3]  # towers placed by `spend` before upgrading them
LEFTOVER_TOWERS = 3  # how many of the last towers `spend` offers its leftover cash to
ANY_UPGRADE = [5, 5, 5]  # as far as the cash and the game allow, on every path
# The game's price list leaves out the player's own discounts, so a purchase is
# tried when the cash covers this share of the listed price.
PRICE_MARGIN = 0.85
CLICK_DELAY = 0.5


def parse_upgrades(text):
    """Turn '2-0-5' into [2, 0, 5]."""
    return [int(count) for count in text.split("-")]


class Actions:
    """Match actions against `game`, with `safe` as the empty spot to click."""

    def __init__(self, game, safe):
        """Take a reader.Game (or anything with .state()) and the safe point."""
        self.game = game
        self.safe = safe
        self.spent = Counter()  # cash spent per tower type this match
        self.tables = {}  # tower type -> the game's price table, or None
        self.paid = {}  # (type, path, tier) -> what that upgrade really cost
        self.locked = set()  # (type, path, tier) the game refused, or the player has not unlocked
        self.refused = {}  # (type, path, tier) -> presses that bought nothing with the cash there
        self.charges = {}  # knowledge name -> limited discounts used this match
        self._effects = None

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

    def remove_obstacle(self, spot, confirm):
        """Click an obstacle, then the button that pays to remove it. Return True if cash went down."""
        before = self.cash()
        inputs.click(spot, CLICK_DELAY, spread=0)
        inputs.click(confirm, CLICK_DELAY)
        removed = self.cash_after(before) < before
        if not removed:
            self.deselect()  # close whatever opened
        return removed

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
                knowledge.spend_charges(self.effects(), towers.GAME_IDS.get(kind, kind), self.charges)
                return target, before - after
            self.drop_held_tower()
        return None, 0

    def upgrade(self, kind, wanted, tiers=None):
        """Buy upgrades for the selected tower. Return how many went through per path.

        `wanted` is the number of upgrades to buy on each path. Paths are
        interleaved at random: any order towards a legal target is itself
        legal, so the order cannot block a later upgrade. A press that costs
        nothing means that path is locked or too expensive, and it is dropped.

        `tiers` is what the tower already has on each path, and is updated.
        With it, a tier the game prices out of reach is skipped unpressed.
        """
        remaining = {path: count for path, count in enumerate(wanted) if count > 0}
        bought = [0, 0, 0]
        while remaining:
            path = random.choices(list(remaining), weights=list(remaining.values()))[0]
            before = self.cash()
            tier = tiers[path] if tiers else None
            cost = self.upgrade_price(kind, path, tier) if tiers else None
            if tiers and (tier >= 5 or (kind, path, tier) in self.locked or (cost and before < cost * PRICE_MARGIN)):
                del remaining[path]
                continue
            inputs.press(towers.UPGRADE_KEYS[path])
            after = self.cash_after(before)
            if after == before:
                if cost and before >= cost:
                    # The cash was there: not unlocked yet, not allowed, or the press
                    # went astray. Only a second refusal marks it locked.
                    key = (kind, path, tier)
                    self.refused[key] = self.refused.get(key, 0) + 1
                    if self.refused[key] >= 2:
                        self.locked.add(key)
                del remaining[path]
                continue
            self.spent[kind] += before - after
            bought[path] += 1
            if tiers:
                self.paid[kind, path, tier] = before - after
                tiers[path] += 1
            remaining[path] -= 1
            if not remaining[path]:
                del remaining[path]
        return bought

    def upgrade_at(self, kind, target, wanted, tiers=None):
        """Select the tower at `target`, upgrade it, and deselect."""
        self.select(target)
        bought = self.upgrade(kind, wanted, tiers)
        self.deselect()
        return bought

    # -- prices ---------------------------------------------------------------

    def effects(self):
        """Return the player's active knowledge effects, read once per match."""
        if self._effects is None:
            read = getattr(self.game, "knowledge", None)
            self._effects = knowledge.active(read() if read else None)
        return self._effects

    def prices(self, kind):
        """Return the price table for a tower type with knowledge applied, or None.

        Upgrade prices lose the player's knowledge discounts. A tier the
        player has not unlocked is marked locked, so it is never pressed.
        """
        if kind not in self.tables:
            read = getattr(self.game, "prices", None)
            table = read(towers.GAME_IDS.get(kind, kind)) if read else None
            if table and table.get("names"):
                unlocked = getattr(self.game, "unlocked_upgrades", lambda: None)()
                paths = [list(path) for path in table["paths"]]
                for path in range(3):
                    for tier, name in enumerate(table["names"][path]):
                        if name is None or paths[path][tier] is None:
                            continue
                        paths[path][tier] = knowledge.upgrade_price(paths[path][tier], name, self.effects())
                        if unlocked and name not in unlocked:
                            self.locked.add((kind, path, tier))
                table = {**table, "paths": paths}
            self.tables[kind] = table
        return self.tables[kind]

    def tower_price(self, kind):
        """Return what the next tower of type `kind` costs after knowledge, or None."""
        table = self.prices(kind)
        if not table:
            return None
        return knowledge.tower_price(table["tower"], towers.GAME_IDS.get(kind, kind), self.effects(), self.charges)

    def upgrade_price(self, kind, path, tier):
        """Return what the next upgrade on `path` costs for a tower at `tier`, or None.

        A price already paid in this match wins over the game's table, which
        can miss a discount the bot does not know about.
        """
        if (kind, path, tier) in self.paid:
            return self.paid[kind, path, tier]
        table = self.prices(kind)
        return table["paths"][path][tier] if table and tier < 5 else None

    def options(self, kind, tiers):
        """Return {path: price} of the upgrades a tower at `tiers` may buy with the cash at hand.

        The game allows upgrades on two paths, and beyond tier 2 on one.
        """
        cash = self.cash()
        found = {}
        for path in range(3):
            after = list(tiers)
            after[path] += 1
            legal = after[path] <= 5 and sum(t > 0 for t in after) <= 2 and sum(t > 2 for t in after) <= 1
            cost = self.upgrade_price(kind, path, tiers[path]) if legal else None
            if cost and cash >= cost * PRICE_MARGIN and (kind, path, tiers[path]) not in self.locked:
                found[path] = cost
        return found

    def spend_leftover(self, kind, standing):
        """Put what is left into any upgrade it still pays for, on any path.

        A cheap tier on another path earns the same XP per cash as an
        expensive one. With prices, every tower is considered and only
        upgrades within reach are pressed, dearest first. Without them, the
        last few towers are offered every path and the cash decides.
        """
        if not self.prices(kind):
            for target, _ in reversed(standing[-LEFTOVER_TOWERS:]):
                self.upgrade_at(kind, target, ANY_UPGRADE)
            return
        for target, tiers in reversed(standing):
            if not self.options(kind, tiers):
                continue
            self.select(target)
            while choices := self.options(kind, tiers):
                # Each pass buys the upgrade, or learns that it is locked or dearer than listed.
                path = max(choices, key=choices.get)
                wanted = [0, 0, 0]
                wanted[path] = 1
                if not any(self.upgrade(kind, wanted, tiers)) and (kind, path, tiers[path]) not in self.locked:
                    # Out of reach at this cash, margin included, so it is not offered again.
                    self.paid[kind, path, tiers[path]] = int(self.cash() / PRICE_MARGIN) + 1
            self.deselect()

    def spend(self, kind, upgrades, queue):
        """Spend the remaining cash on towers of type `kind`, taking spots from `queue`.

        Towers go down in small batches of random size, and each batch is
        then upgraded in random order. Buying stops when a placement fails
        with less cash left than the tower costs; unused spots stay queued.
        The rest goes to `spend_leftover`.
        """
        price = None  # what a tower really cost; the table's price is only a first guess
        broke = False
        standing = []  # (where, tiers) of every tower placed here
        while queue and not broke:
            placed = []
            for _ in range(min(random.choice(BATCH_SIZES), len(queue))):
                listed = self.tower_price(kind)
                guess = price or (listed and listed * PRICE_MARGIN)
                target, cost = self.place(kind, queue[0], guess)
                if listed is None or listed == self.tower_price(kind):
                    price = price or cost  # a one-off discount is not the usual price
                if target:
                    queue.pop(0)
                    placed.append((target, [0, 0, 0]))
                elif guess and self.cash() < guess:
                    broke = True
                    break
                else:
                    queue.pop(0)  # a spot nothing fits on
            for target, tiers in random.sample(placed, len(placed)):
                self.upgrade_at(kind, target, parse_upgrades(upgrades), tiers)
            standing += placed
        self.spend_leftover(kind, standing)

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
