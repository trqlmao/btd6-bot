"""What the bot can do inside a match: place, upgrade, sell, retarget.

Memory is the first feedback on a purchase where it can be read: a placed
tower shows up in `game.towers()`, an upgrade raises its tier there, the
held tower says whether its spot is valid (`game.placement()`), and the
upgrade panel (`game.selected_tower()`) says which path can be bought.
Free towers leave the cash unchanged, so the tower list, not the cash,
confirms a placement.

When those readers are missing or return None, cash is the feedback: every
action that costs money reads cash before and after, and no change means it
did not happen (invalid spot, locked upgrade, or too little cash).

Prices read from the game's memory only plan: they say what is worth
pressing. They are never trusted over the cash or the panel, and every
action works without them.
"""

import contextlib
import math
import random
import time
from collections import Counter

from ..core import rand, ui
from ..game import window
from ..game.reader.match import STATUS_BUYABLE, STATUS_CLOSED, STATUS_TOO_EXPENSIVE
from ..human import inputs
from ..rules import camera, costs, discounts, knowledge, terrain, towers

PLACE_SPREAD = 0.012  # tower placement scatter, as a share of window height
SAFE_SPREAD = 0.02  # same, for the empty spot clicked to deselect
SAFE_REACH = 0.05  # how far from the recorded safe spot another empty one is looked for, the same way
TOWER_ROOM = 0.07  # distance kept from every tower, the same way
SAFE_TRIES = 8  # random spots tried before the recorded one is used
MAP_AREA = ((0.04, 0.83), (0.12, 0.88))  # window fractions clear of the buttons around the map
SETTLE_SECONDS = 0.4  # how long the game may take to apply a purchase
BATCH_SIZES = [1, 1, 1, 2, 3]  # towers placed by `spend` before upgrading them
PLAN_TRIES = 3  # leftover plans made before the plain sweep takes over, as a price may be off
LEFTOVER_TOWERS = 3  # how many of the last towers `spend` offers its leftover cash to
ANY_UPGRADE = [5, 5, 5]  # as far as the cash and the game allow, on every path
# The game's price list leaves out the player's own discounts, so a purchase is
# tried when the cash covers this share of the listed price.
PRICE_MARGIN = 0.85
CLICK_DELAY = 0.5
PLACE_SPREADS = (PLACE_SPREAD, PLACE_SPREAD / 2, 0)  # placement tries, closer each time, the last exact
EXACT_SPREADS = (0, 0)  # the same where a tower has to fit between others, such as in a grid of farms
SETTLE_POLL = 0.03  # seconds between reads while a purchase settles
STATE_GRACE = 1.0  # seconds the match state may be unreadable before the match counts as lost
HOLD_DELAY = 0.3  # pause after a right-click that drops a held tower
# Where the button that pays for a removal shows, in world units from the
# obstacle. Taken from three removals by hand; the button itself cannot be
# read, so a miss moves on to the next. On Quiet Street the first worked for a
# car near the top, the second for ice at the bottom edge.
REMOVE_BUTTON = ((18.4, 20.8), (24.6, 6.5), (15.6, 20.0))
REMOVE_AREA = ((0.04, 0.83), (0.12, 0.90))  # like MAP_AREA, but the button comes lower for an obstacle at the bottom
REMOVE_SPREAD = 0.004  # click scatter on that button, as a share of window height
# Panel statuses that mean the press would buy nothing; any other unknown
# status falls back to the price and cash checks.
NOT_BUYABLE = (STATUS_TOO_EXPENSIVE, STATUS_CLOSED)


def point_key(point):
    """Return a hashable key for a window point, to remember which tower stands there."""
    return point["fx"], point["fy"]


def buyable(panel):
    """Return {path: cost} of the paths an upgrade panel marks as buyable now."""
    if not panel:
        return {}
    return {path: entry["cost"] for path, entry in enumerate(panel["paths"][:3]) if entry["status"] == STATUS_BUYABLE}


def parse_upgrades(text):
    """Turn '2-0-5' into [2, 0, 5]."""
    return [int(count) for count in text.split("-")]


def read_game(game, reader, *args):
    """Return game.<reader>(*args), or None when the game (or a test fake) has no such reader."""
    method = getattr(game, reader, None)
    return method(*args) if method else None


class Actions:
    """Match actions against `game`, with `safe` as the empty spot to click."""

    def __init__(self, game, safe):
        """Take a reader.Game (or anything with .state()) and the safe point."""
        self.game = game
        self.safe = safe
        self.spent = Counter()  # cash spent per tower type this match
        self.tables = {}  # tower type -> the game's price table, or None
        self.paid = {}  # (type, path, tier, village share) -> what that upgrade really cost
        self.locked = set()  # (type, path, tier) the game refused, or the player has not unlocked
        self.refused = {}  # (type, path, tier) -> presses that bought nothing with the cash there
        self.charges = {}  # knowledge name -> limited discounts used this match
        self.ids = {}  # point_key(where) -> the game's id of the tower placed there
        self._effects = None

    def read(self, reader, *args):
        """Call game reader `reader`, or return None if this game has no such reader."""
        return read_game(self.game, reader, *args)

    def settled(self, check):
        """Poll `check()` until it returns something truthy or the game had time to react; return its last value."""
        deadline = time.perf_counter() + SETTLE_SECONDS
        while True:
            found = check()
            if found or time.perf_counter() >= deadline:
                return found
            time.sleep(SETTLE_POLL)

    # -- cash -----------------------------------------------------------------

    def cash(self):
        """Return the current cash; a match must be loaded.

        The state reads as None for a moment when any of its values is
        unsure, so it is only given up on after STATE_GRACE seconds.
        """
        deadline = time.perf_counter() + STATE_GRACE
        while (state := self.game.state()) is None:
            if time.perf_counter() >= deadline:
                raise RuntimeError("Lost track of the match while buying.")
            time.sleep(SETTLE_POLL)
        return state["cash"]

    def cash_after(self, before):
        """Return the cash once a purchase has landed, or `before` if none did."""
        deadline = time.perf_counter() + SETTLE_SECONDS
        while True:
            now = self.cash()
            if now != before or time.perf_counter() >= deadline:
                return now
            time.sleep(SETTLE_POLL)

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

    def obstacle(self, name):
        """Return the obstacle called `name` as terrain() lists it, or None if it is not there or cannot be read."""
        ground = self.read("terrain")
        return next((one for one in ground["removables"] if one["name"] == name), None) if ground else None

    def tower_selected(self):
        """Return True while a tower is selected, so that its panel is open."""
        selected = self.read("selected_tower")
        return bool(selected) and (selected["id"] is not None or selected["panel"]["showing"])

    def remove_named(self, name):
        """Pay to remove the obstacle called `name`. Return True once the game no longer has it.

        Every click is checked in memory, and an open tower panel is closed
        first, as its sell button could lie under the click.
        """

        def gone():
            found = self.obstacle(name)
            return found is not None and not found["active"]

        found = self.obstacle(name)
        if found is None:
            return False
        x, y = found["position"]
        for right, down in REMOVE_BUTTON:
            if gone():
                return True
            button = camera.to_point(x + right, y + down)
            if not all(
                low <= button[axis] <= high for axis, (low, high) in zip(("fx", "fy"), REMOVE_AREA, strict=True)
            ):
                continue  # off the map, where the game's own buttons are
            if self.tower_selected():
                self.deselect()
            inputs.click(camera.to_point(x, y), CLICK_DELAY, spread=REMOVE_SPREAD)
            if self.tower_selected():
                continue  # the click took a tower instead
            inputs.click(button, CLICK_DELAY, spread=REMOVE_SPREAD)
            if self.settled(gone):
                return True
            self.deselect()  # close whatever opened
        return gone()

    def deselect(self, delay=CLICK_DELAY):
        """Click empty map: deselects a tower and dismisses popups."""
        inputs.click(self.empty_spot(), delay, spread=SAFE_SPREAD)

    def empty_spot(self):
        """Return a random empty spot near the recorded safe one, or that one.

        Only used where the towers can be read, so that none of them gets
        clicked, and only on the map itself, away from the buttons.
        """
        placed = read_game(self.game, "towers")
        if placed is None:
            return self.safe
        _, _, width, height = window.rect()
        towers_at = [camera.world_to_fraction(*tower["position"]) for tower in placed]
        for _ in range(SAFE_TRIES):
            spot = window.near(self.safe, SAFE_REACH)
            on_map = all(low <= spot[axis] <= high for axis, (low, high) in zip(("fx", "fy"), MAP_AREA, strict=True))
            if on_map and all(
                math.hypot((spot["fx"] - fx) * width / height, spot["fy"] - fy) >= TOWER_ROOM for fx, fy in towers_at
            ):
                return spot
        return self.safe

    def select(self, target):
        """Click a placed tower, exactly where it was put."""
        inputs.click(target, CLICK_DELAY, spread=0)

    def drop_held_tower(self):
        """Right-click, which cancels a placement still attached to the cursor."""
        inputs.tap("right")
        inputs.sleep(HOLD_DELAY)

    # -- memory checks --------------------------------------------------------

    def standing(self):
        """Return {id: tower} of the placed towers, or None if they cannot be read."""
        found = self.read("towers")
        return None if found is None else {tower["id"]: tower for tower in found}

    def holding(self):
        """Return whether a tower is held for placement, or None if that cannot be read."""
        held = self.read("placement")
        return None if held is None else held["holding"]

    def spot_valid(self, target):
        """Hover the held tower over `target`; return whether the game would take it there.

        True or False as the game's placement ghost says, None when that
        cannot be read (no reader, no mesh yet, or the user took the mouse),
        in which case the caller clicks and lets the outcome decide.
        """
        if not self.holding():
            return None
        try:
            inputs.move(*window.to_screen(target))
        except inputs.HandsOff:
            return None

        def judged():
            held = self.read("placement")
            return held if held and held["holding"] and held["valid"] is not None else None

        held = self.settled(judged)
        return held["valid"] if held else None

    def new_tower(self, kind, known):
        """Return the id of a tower placed since `known` ({id: tower}), or None.

        A tower of the wanted type wins; another new one (the game's name
        for the type may differ from the bot's) is taken only when it is
        the only new tower.
        """

        def appeared():
            now = self.standing() or {}
            return [tower for tower_id, tower in now.items() if tower_id not in known]

        new = self.settled(appeared)
        if not new:
            return None
        wanted = towers.game_id(kind)
        matching = [tower for tower in new if tower.get("base") == wanted]
        if matching:
            return matching[0]["id"]
        return new[0]["id"] if len(new) == 1 else None

    def tiers_of(self, tower_id):
        """Return the tiers of tower `tower_id` as the game lists them, or None."""
        found = (self.standing() or {}).get(tower_id) if tower_id is not None else None
        return list(found["tiers"]) if found else None

    def panel(self, tower_id):
        """Return the upgrade panel if it shows tower `tower_id`.

        False when the game shows another tower or no panel, None when the
        selection cannot be read (then only cash can tell what happened).
        """
        if tower_id is None:
            return None
        selected = self.read("selected_tower")
        if selected is None:
            return None
        if selected["id"] != tower_id or not selected["panel"]["showing"]:
            return False
        return selected["panel"]

    def confirm_selection(self, tower_id):
        """Wait for the panel of tower `tower_id` after clicking it; return it, False or None as `panel`."""
        return self.settled(lambda: self.panel(tower_id))

    # -- buying ---------------------------------------------------------------

    def place(self, kind, spot, price=None, exact=False):
        """Place a tower of type `kind` near `spot`. Return (where, cost), or (None, 0).

        Each try lands closer to, and the last exactly on, the spot. Where
        memory can be read, the held tower is hovered first and an invalid
        spot is skipped without a click, and the tower list confirms the
        placement (a free tower leaves the cash as it was). Otherwise cash
        not dropping means the spot was invalid. With a known `price`, too
        little cash is recognised as such and not retried. With `exact`,
        every try lands on the spot itself.
        """
        before = self.cash()
        known = self.standing()
        for spread in EXACT_SPREADS if exact else PLACE_SPREADS:
            if price and before < price:
                break
            target = window.near(spot, spread)
            if not (known is not None and self.holding()):
                self.leave_shop(target)
                inputs.press(towers.key(kind))  # a held tower stays held: pressing again could drop it
            if self.spot_valid(target) is False:
                continue  # the game shows the spot as blocked: try the next one, still holding
            inputs.click(target, CLICK_DELAY, spread=0)
            if known is not None:
                tower_id = self.new_tower(kind, known)
                if tower_id is not None:
                    self.ids[point_key(target)] = tower_id
                    return target, self.paid_for(kind, before, self.cash())
                continue
            after = self.cash_after(before)
            if after != before:
                return target, self.paid_for(kind, before, after)
            self.drop_held_tower()
        if known is not None and self.holding() is not False:
            self.drop_held_tower()  # once, after the last try
        return None, 0

    @staticmethod
    def leave_shop(target):
        """Move the cursor to `target` if it is not over the map: the game holds no tower while it is over the shop."""
        cursor = window.cursor_point()
        if cursor and terrain.over_map(cursor["fx"], cursor["fy"]):
            return
        with contextlib.suppress(inputs.HandsOff):  # the press waits for the user to be done
            inputs.move(*window.to_screen(target))

    def paid_for(self, kind, before, after):
        """Book a placed tower's cost from the cash `before` and `after`; return it."""
        cost = before - after
        if cost > 0:  # a free tower costs nothing and uses no discount
            self.spent[kind] += cost
            knowledge.spend_charges(self.effects(), towers.game_id(kind), self.charges)
        return cost

    def upgrade(self, kind, wanted, tiers=None, tower_id=None):
        """Buy upgrades for the selected tower. Return how many went through per path.

        `wanted` is the number of upgrades to buy on each path. Paths are
        interleaved at random: any order towards a legal target is itself
        legal, so the order cannot block a later upgrade. A path that cannot
        be bought is dropped.

        With `tower_id` and a readable panel, the panel's status decides
        whether a path is pressed, and the tower's tier in memory confirms
        the purchase. Otherwise a press that costs nothing means that path
        is locked or too expensive.

        `tiers` is what the tower already has on each path, and is updated.
        With it, a tier the game prices out of reach is skipped unpressed.
        """
        remaining = {path: count for path, count in enumerate(wanted) if count > 0}
        bought = [0, 0, 0]
        while remaining:
            path = rand.weighted_pick(remaining)
            panel = self.panel(tower_id)
            if panel is False:
                break  # the selection moved: no press may land on another tower
            status = panel["paths"][path]["status"] if panel and path < len(panel["paths"]) else None
            if status in NOT_BUYABLE:
                del remaining[path]
                continue
            before = self.cash()
            tier = tiers[path] if tiers else None
            share = self.village_share(tower_id, tier + 1) if tiers else 0.0
            cost = self.upgrade_price(kind, path, tier, share) if tiers else None
            unknown = status != STATUS_BUYABLE  # without the panel's word, the prices decide
            if (
                unknown
                and tiers
                and (tier >= 5 or (kind, path, tier) in self.locked or (cost and before < cost * PRICE_MARGIN))
            ):
                del remaining[path]
                continue
            had = self.tiers_of(tower_id) if not unknown else None
            inputs.press(towers.UPGRADE_KEYS[path])
            if had is not None:
                raised = self.settled(
                    lambda had=had, path=path: (now := self.tiers_of(tower_id)) and now[path] > had[path]
                )
                after = self.cash()
            else:
                after = self.cash_after(before)
                raised = after != before
            if not raised:
                if not unknown or (cost and before >= cost):
                    # The cash was there: not unlocked yet, not allowed, or the press
                    # went astray. Only a second refusal marks it locked.
                    key = (kind, path, tier)
                    self.refused[key] = self.refused.get(key, 0) + 1
                    if self.refused[key] >= 2:
                        self.locked.add(key)
                del remaining[path]
                continue
            self.spent[kind] += max(before - after, 0)
            bought[path] += 1
            if tiers:
                if before > after:
                    self.paid[kind, path, tier, share] = before - after
                tiers[path] += 1
            remaining[path] -= 1
            if not remaining[path]:
                del remaining[path]
        return bought

    def upgrade_at(self, kind, target, wanted, tiers=None):
        """Select the tower at `target`, upgrade it, and deselect.

        When the game can say which tower is selected, nothing is pressed
        unless it is the tower placed at `target` with its panel showing.
        """
        tower_id = self.ids.get(point_key(target))
        self.select(target)
        if self.confirm_selection(tower_id) is False:
            self.deselect()
            return [0, 0, 0]
        bought = self.upgrade(kind, wanted, tiers, tower_id)
        self.deselect()
        return bought

    # -- prices ---------------------------------------------------------------

    def effects(self):
        """Return the player's knowledge effects that the match's prices leave out, read once per match."""
        if self._effects is None:
            read = getattr(self.game, "knowledge", None)
            self._effects = knowledge.not_in_match_prices(knowledge.active(read() if read else None))
        return self._effects

    def prices(self, kind):
        """Return the match's price table for a tower type, or None.

        The game has taken the knowledge discounts off upgrades already. A
        tier the player has not unlocked is marked locked, so it is never
        pressed.
        """
        if kind not in self.tables:
            read = getattr(self.game, "prices", None)
            table = read(towers.game_id(kind)) if read else None
            if table and table.get("names"):
                unlocked = getattr(self.game, "unlocked_upgrades", lambda: None)()
                for path in range(3):
                    for tier, name in enumerate(table["names"][path]):
                        if name and unlocked and name not in unlocked:
                            self.locked.add((kind, path, tier))
            self.tables[kind] = table
        return self.tables[kind]

    def village_share(self, tower_id, tier):
        """Return the share villages take off when the tower `tower_id` is upgraded to `tier`; 0.0 if unknown."""
        tower = (self.standing() or {}).get(tower_id) if tower_id is not None else None
        zones = self.read("discount_zones") if tower else None
        return discounts.share_at(zones, tower["position"], tier, tower_id) if zones else 0.0

    def tower_price(self, kind, spot=None):
        """Return what the next tower of type `kind` costs after knowledge and villages around `spot`, or None."""
        table = self.prices(kind)
        if not table:
            return None
        zones = self.read("discount_zones") if spot else None
        share = discounts.share_at(zones, camera.fraction_to_world(spot["fx"], spot["fy"])) if zones else 0.0
        return knowledge.tower_price(table["tower"], towers.game_id(kind), self.effects(), self.charges, share)

    def upgrade_price(self, kind, path, tier, share=0.0):
        """Return what the next upgrade on `path` costs for a tower at `tier`, or None.

        `share` is what villages take off there (see village_share).

        A price already paid in this match wins over the game's table, which
        can miss a discount the bot does not know about.
        """
        if (kind, path, tier, share) in self.paid:
            return self.paid[kind, path, tier, share]
        table = self.prices(kind)
        if not table or tier >= 5:
            return None
        listed = table["paths"][path][tier]
        if not share or listed is None:
            return listed
        name = table["names"][path][tier] if table.get("names") else None
        return knowledge.upgrade_price(listed, name, self.effects(), share)

    def options(self, kind, tiers, tower_id=None):
        """Return {path: price} of the upgrades a tower at `tiers` may buy with the cash at hand.

        The game allows upgrades on two paths, and beyond tier 2 on one.
        """
        cash = self.cash()
        found = {}
        for path in range(3):
            after = list(tiers)
            after[path] += 1
            legal = after[path] <= 5 and sum(t > 0 for t in after) <= 2 and sum(t > 2 for t in after) <= 1
            share = self.village_share(tower_id, after[path]) if legal else 0.0
            cost = self.upgrade_price(kind, path, tiers[path], share) if legal else None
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
        ids = [self.ids.get(point_key(target)) for target, _ in standing]
        if standing and None not in ids and getattr(self.game, "selected_tower", None):
            if not self.spend_by_plan(kind, standing):
                ui.detail("leftover plan not possible, buying what the panels offer")
                self.spend_leftover_by_panel(kind, standing)
            return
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
                    self.paid[kind, path, tiers[path], 0.0] = int(self.cash() / PRICE_MARGIN) + 1
            self.deselect()

    def spend_by_plan(self, kind, standing):
        """Buy the upgrades that together leave the least cash. Return True once a plan was bought in full.

        Plans again when a purchase did not go through. False means the
        plan cannot be made or kept, so the caller should look at the panels
        instead.
        """
        table = self.prices(kind)
        if not table or not table.get("names"):
            return False
        for _ in range(PLAN_TRIES):
            locked = {table["names"][path][tier] for type_, path, tier in self.locked if type_ == kind}
            choices = []
            for index, (target, tiers) in enumerate(standing):
                share = self.village_share(self.ids[point_key(target)], 1)
                prices = costs.after_discounts(table, towers.game_id(kind), self.effects(), share)
                choices.append({"id": index, "tiers": tiers, "table": prices})
            plan = costs.spend_plan(self.cash(), choices, locked)
            if not plan["buy"]:
                ui.detail(f"leftover plan: no upgrade fits the ${plan['left']:,} left")
                return True
            ui.detail(f"leftover plan: ${plan['spent']:,} on {len(plan['buy'])} towers, ${plan['left']:,} stays")
            for step in plan["buy"]:
                target, tiers = standing[step["id"]]
                wanted = [new - old for new, old in zip(step["to"], step["from"], strict=True)]
                if self.upgrade_at(kind, target, wanted, tiers) != wanted:
                    ui.detail(f"leftover plan: {kind} did not get {step['to']}, planning again")
                    break  # what is left is not what was planned with
            else:
                return True  # cash that came in meanwhile is for the next step
        return False

    def spend_leftover_by_panel(self, kind, standing):
        """Leftover sweep driven by the upgrade panel: buy what it marks buyable, dearest first.

        With prices, towers with nothing in reach are not even selected.
        """
        for target, tiers in reversed(standing):
            tower_id = self.ids[point_key(target)]
            if self.prices(kind) and not self.options(kind, tiers, tower_id):
                continue
            self.select(target)
            panel = self.confirm_selection(tower_id)
            while choices := buyable(panel):
                path = max(choices, key=choices.get)
                wanted = [0, 0, 0]
                wanted[path] = 1
                if not any(self.upgrade(kind, wanted, tiers, tower_id)):
                    break  # the panel said buyable and the tier did not move: leave this tower
                panel = self.panel(tower_id)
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
                listed = self.tower_price(kind, queue[0])
                guess = price or (listed and listed * PRICE_MARGIN)
                target, cost = self.place(kind, queue[0], guess)
                if listed is None or listed == self.tower_price(kind, target or queue[0]):
                    price = price or cost  # a one-off discount is not the usual price
                if target:
                    queue.pop(0)
                    placed.append((target, [0, 0, 0]))
                elif guess and self.cash() < guess:
                    broke = True
                    break
                else:
                    queue.pop(0)  # a spot nothing fits on
            for target, tiers in rand.shuffled(placed):
                self.upgrade_at(kind, target, parse_upgrades(upgrades), tiers)
            standing += placed
        self.spend_leftover(kind, standing)

    def place_free(self, kind, spot):
        """Put down a tower that costs nothing, such as a free glue gunner.

        It earns no XP share. Where the tower list can be read it confirms
        the placement as for any tower; otherwise, without a cost, the
        placement cannot be confirmed, so any tower left on the cursor is
        dropped afterwards.
        """
        if self.standing() is not None:
            self.place(kind, spot)
            return
        inputs.press(towers.key(kind))
        inputs.click(window.near(spot, PLACE_SPREAD), CLICK_DELAY, spread=0)
        self.drop_held_tower()

    # -- other actions --------------------------------------------------------

    def sell(self, target):
        """Sell the tower at `target`."""
        self.select(target)
        inputs.press(towers.key("sell"))
        self.deselect()

    def ability_slot(self, tower_id, name):
        """Return {key, copies, ready} of the key that uses ability `name` of tower `tower_id`, or None.

        `copies` are the ids of the towers sharing the key and `ready` those
        that could use it now. `key` is None for one the bot cannot press.
        """
        for slot in self.read("ability_keys") or []:
            copies = {one["tower"] for one in slot["abilities"] if (one["name"] or "").lower() == name.lower()}
            if tower_id in copies:
                ready = {
                    one["tower"]
                    for one in self.read("abilities") or []
                    if one["ready"] and one["tower"] in copies and (one["name"] or "").lower() == name.lower()
                }
                key = None if slot["modifier"] else towers.key_name(slot["path"])
                return {"key": key, "copies": copies, "ready": ready}
        return None

    def use_ability(self, tower_id, name):
        """Press the key of a ready ability once. Return True if a cooldown started."""
        slot = self.ability_slot(tower_id, name)
        if not slot or not slot["key"] or not slot["ready"]:
            return False
        inputs.press(slot["key"])

        def used():
            now = self.ability_slot(tower_id, name)
            return now is not None and bool(slot["ready"] - now["ready"])

        return self.settled(used)

    def target_mode(self, tower_id):
        """Return the targeting mode tower `tower_id` is set to, or None."""
        tower = (self.standing() or {}).get(tower_id)
        return tower and tower["target"]

    def set_target(self, target, mode):
        """Switch the tower at `target` to targeting `mode`, such as "Strong". Return True once the game shows it."""
        tower_id = self.ids.get(point_key(target))
        modes = (self.read("target_modes") or {}).get(tower_id) or []
        current = self.target_mode(tower_id)
        if mode not in modes or current not in modes:
            return False
        if current != mode:
            self.retarget(target, (modes.index(mode) - modes.index(current)) % len(modes))
        return bool(self.settled(lambda: self.target_mode(tower_id) == mode))

    def retarget(self, target, presses):
        """Cycle the targeting of the tower at `target` `presses` times."""
        self.select(target)
        for _ in range(presses):
            inputs.press(towers.key("target"))
        self.deselect()
