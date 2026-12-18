"""Match automation: buy towers, play a match, loop a session.

One match: from the home screen enter Monkey Meadow on Deflation, buy the
support towers and as many of the farmed tower as the cash allows, start
the round, wait for the result, and return to the home screen.

Tower XP is shared out by the cash spent on each tower type, so the goal is
simply to spend everything that the support towers do not need on the
farmed tower. The order in which that happens does not matter, which is why
the spots, the batching and the upgrade order are all randomised.
"""

import random
import time
from collections import Counter
from functools import partial

import keyboard

from . import inputs, layout, settings, towers, ui, window

PLACE_SPREAD = 0.012  # tower placement scatter, as a share of window height
SAFE_SPREAD = 0.02  # same, for the empty spot clicked to deselect
SETTLE_SECONDS = 0.4  # how long the game may take to apply a purchase
BATCH_SIZES = [1, 1, 1, 2, 3]  # farm towers placed before upgrading them
AUTO_TAB_OUT = True  # alt+tab back to the previous window once the match runs
GAME_TIMEOUT = 30 * 60  # give up on a match after this many seconds
STALL_SECONDS = 60  # no round change for this long: assume an unseen popup
LOAD_TIMEOUT = 60  # give up on a match that has not loaded after this long
OVERWRITE_AFTER = 6  # not loaded after this long: assume the save-overwrite prompt
CLICK_DELAY = 0.5
MENU_DELAY = 1.5
POLL_DELAY = 2.0
SHORT_BREAK = (0.15, 5, 40)  # chance per match, shortest, longest (seconds)
LONG_BREAK = (0.04, 60, 240)


class Bot:
    """Plays matches with the towers and spots in `cfg`, reading `game` state."""

    def __init__(self, cfg, game):
        """Take the loaded config and a mem.Game (or anything with .state())."""
        self.cfg = cfg
        self.game = game
        self.results = Counter()
        inputs.delay_scale = cfg.get("delay_scale", 1.0)
        inputs.finish_requested = False

    def lost(self, name, message):
        """Fail on a screen the bot does not recognise, keeping a picture of it."""
        path = inputs.snapshot(settings.home() / "screenshots", name)
        return RuntimeError(f"{message} Screenshot: {path}" if path else message)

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

    # -- buying ---------------------------------------------------------------

    def deselect(self, delay=CLICK_DELAY):
        """Click empty map: deselects a tower and dismisses popups."""
        inputs.click(self.cfg["safe"], delay, spread=SAFE_SPREAD)

    def drop_held_tower(self):
        """Right-click, which cancels a placement still attached to the cursor."""
        inputs.tap("right")
        inputs.sleep(0.3)

    def place(self, tower, spot, price=None):
        """Place a tower near `spot`. Return (where, cost), or (None, 0).

        Cash not dropping means the placement was invalid, so it is retried
        closer to, and finally exactly on, the spot. With a known `price`,
        too little cash is recognised as such and not retried.
        """
        before = self.cash()
        for spread in (PLACE_SPREAD, PLACE_SPREAD / 2, 0):
            if price and before < price:
                break
            target = window.near(spot, spread)
            inputs.press(towers.key(tower))
            inputs.click(target, CLICK_DELAY, spread=0)
            after = self.cash_after(before)
            if after != before:
                return target, before - after
            self.drop_held_tower()
        return None, 0

    def upgrade(self, upgrades):
        """Buy upgrades for the selected tower, paths interleaved at random.

        A press that costs nothing means that path is locked or too
        expensive, and it is dropped. Any order towards a legal target is
        itself legal, so the interleaving cannot block a later upgrade.
        """
        remaining = {path: int(count) for path, count in enumerate(upgrades.split("-")) if int(count)}
        while remaining:
            path = random.choices(list(remaining), weights=list(remaining.values()))[0]
            before = self.cash()
            inputs.press(towers.UPGRADE_KEYS[path])
            if self.cash_after(before) == before:
                del remaining[path]
                continue
            remaining[path] -= 1
            if not remaining[path]:
                del remaining[path]

    def upgrade_at(self, target, upgrades):
        """Select the tower at `target`, upgrade it, and deselect."""
        inputs.click(target, CLICK_DELAY, spread=0)
        self.upgrade(upgrades)
        self.deselect()

    def buy(self, tower, spot, upgrades):
        """Place and upgrade one tower. Return True if it was placed."""
        target, _ = self.place(tower, spot)
        if target:
            self.upgrade_at(target, upgrades)
        return bool(target)

    def buy_farm_towers(self, tower, upgrades, spots):
        """Spend the remaining cash on `tower`, across `spots`.

        Towers go down in small batches of random size, and each batch is
        then upgraded in random order. Buying stops when a placement fails
        with less cash left than the tower costs.
        """
        queue = list(spots)
        price = None
        while queue:
            placed = []
            for _ in range(min(random.choice(BATCH_SIZES), len(queue))):
                target, cost = self.place(tower, queue.pop(0), price)
                price = price or cost
                if target:
                    placed.append(target)
                elif price and self.cash() < price:
                    queue.clear()
                    break
            for target in random.sample(placed, len(placed)):
                self.upgrade_at(target, upgrades)

    def place_free(self, tower, spot):
        """Put down a tower that costs nothing, such as the free glue gunner.

        It earns no XP share, and without a cost its placement cannot be
        confirmed, so any tower left on the cursor is dropped afterwards.
        """
        inputs.press(towers.key(tower))
        inputs.click(window.near(spot, PLACE_SPREAD), CLICK_DELAY, spread=0)
        self.drop_held_tower()

    def set_up_towers(self, farmed):
        """Buy everything for one match, in a random order."""
        spots = random.sample(self.cfg["farm_spots"], len(self.cfg["farm_spots"]))
        steps = [
            partial(self.buy, tower["tower"], tower["spot"], tower["upgrades"])
            for tower in random.sample(self.cfg["support"], len(self.cfg["support"]))
        ]
        steps.append(partial(self.buy_farm_towers, farmed["tower"], farmed["upgrades"], spots))
        for extra in self.cfg["extras"]:
            # Each extra takes a farm spot of its own, as long as one stays for farming.
            if len(spots) > 1 and random.random() < extra["chance"]:
                steps.insert(random.randint(0, len(steps)), partial(self.place_free, extra["tower"], spots.pop()))
        for step in steps:
            step()
        ui.detail(f"cash left: {self.cash()}")

    # -- match flow -----------------------------------------------------------

    def enter_match(self):
        """From the home screen, load Monkey Meadow on Deflation."""
        for point in layout.menu_path():
            inputs.click(point, MENU_DELAY * random.uniform(0.7, 1.6))
        started = time.perf_counter()
        confirmed = False
        while self.game.state() is None:
            waited = time.perf_counter() - started
            if waited > LOAD_TIMEOUT:
                raise self.lost("not-loaded", "Match did not load. Is BTD6 on the home screen, in a 16:9 window?")
            if waited > OVERWRITE_AFTER and not confirmed:
                # A match left unfinished earlier makes the game ask before replacing its save.
                inputs.click(layout.OVERWRITE_OK, MENU_DELAY)
                confirmed = True
            inputs.idle(0.5)
        inputs.idle(2.5)
        inputs.click(layout.DEFLATION_OK, MENU_DELAY)

    def start_round(self):
        """Start the round on fast-forward and hand the PC back to the user."""
        inputs.press("space")  # start
        inputs.press("space")  # fast forward
        inputs.release_user("match running, you can tab out")
        if AUTO_TAB_OUT and window.is_focused():
            keyboard.send("alt+tab")

    def wait_for_end(self):
        """Return 'victory', 'defeat' or 'timeout'.

        The mouse stays the user's for the whole match, except to click away
        a popup that pauses it.
        """
        start = time.perf_counter()
        last_round, last_change = None, start
        while time.perf_counter() - start < GAME_TIMEOUT:
            inputs.sleep(POLL_DELAY)
            state = self.game.state()
            if state is None:
                continue
            if state["won"]:
                return "victory"
            if state["lost"]:
                return "defeat"
            if state["round"] != last_round:
                last_round, last_change = state["round"], time.perf_counter()
            if state["popup"] or time.perf_counter() - last_change > STALL_SECONDS:
                inputs.call_user("popup is pausing the match")
                self.deselect(0.3)
                self.deselect(0.3)
                last_change = time.perf_counter()
        return "timeout"

    def go_home(self, result):
        """Click through the end screens until the match is unloaded."""
        inputs.call_user(f"{result}, resetting")
        inputs.idle(4)  # end screen animation
        for _ in range(6):
            for button in layout.end_buttons(result):
                inputs.click(button, MENU_DELAY)
            deadline = time.perf_counter() + 10
            while time.perf_counter() < deadline:
                if self.game.state() is None:
                    inputs.idle(3)  # home screen settling
                    return
                inputs.sleep(0.5, exact=True)
        raise self.lost("not-home", "Could not get back to the home screen.")

    def run_once(self, farmed):
        """Play one match farming `farmed`. Return its result."""
        started = time.perf_counter()
        inputs.call_user("starting a match")
        inputs.pick_mood()
        self.enter_match()
        self.set_up_towers(farmed)
        self.start_round()
        result = self.wait_for_end()
        if result != "timeout":
            self.go_home(result)
        settings.record_run(farmed["tower"], result, time.perf_counter() - started)
        self.results[result] += 1
        return result

    # -- session --------------------------------------------------------------

    def take_break(self):
        """Sometimes pause between matches, briefly or for a few minutes."""
        for chance, shortest, longest in (LONG_BREAK, SHORT_BREAK):
            if random.random() < chance:
                seconds = random.uniform(shortest, longest)
                ui.detail(f"break: {seconds:.0f} s")
                inputs.idle(seconds)
                return

    def limit_reached(self, count, started, runs, hours):
        """Return why the session should end now, or None to keep going."""
        daily = self.cfg["session"]["daily_hours"]
        if runs and count >= runs:
            return f"{runs} matches done"
        if hours and time.perf_counter() - started >= hours * 3600:
            return f"session limit of {hours:g} h reached"
        if daily and settings.seconds_today() >= daily * 3600:
            return f"daily limit of {daily:g} h reached"
        return None

    def farm(self, plan, runs=None, hours=None):
        """Play matches, rotating through `plan`, until a limit is reached.

        `runs` and `hours` override the config's session limits; 0 or None
        for `runs` means no match limit.
        """
        hours = self.cfg["session"]["hours"] if hours is None else hours
        started = time.perf_counter()
        count = 0
        while True:
            reason = self.limit_reached(count, started, runs, hours)
            if reason:
                ui.info(f"Stopping: {reason}.")
                return
            if inputs.finish_requested:
                ui.info("Stopping: asked to finish after the match.")
                return
            if count:
                self.take_break()
            farmed = plan[count % len(plan)]
            count += 1
            ui.info(f"match {count}: farming {farmed['tower']} {farmed['upgrades']}")
            result = self.run_once(farmed)
            (ui.ok if result == "victory" else ui.warn)(f"match {count}: {result}")
            if result == "timeout":
                path = inputs.snapshot(settings.home() / "screenshots", "timeout")
                ui.error(f"Match never ended. Stopping so the bot does not click blind. Screenshot: {path}")
                return
