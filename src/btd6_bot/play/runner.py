"""Play one match by running a strategy's steps."""

import random
import time

from ..core import ui
from ..game import screens
from ..human import inputs
from ..rules import records, towers
from .actions import parse_upgrades
from .strategy import FARM

AUTO_TAB_OUT = True  # alt+tab back to the previous window once the round runs
GAME_TIMEOUT = 30 * 60  # give up on a match after this many seconds
STALL_SECONDS = 60  # no round change for this long: assume an unseen popup
STALL_LIMIT = 3  # stalls in a row without the round moving: the match is stuck
POLL_DELAY = 2.0  # seconds between looks at the match while waiting
POPUP_DELAY = 0.3  # pause after each click that dismisses a popup


class Runner:
    """Runs `strategy` in the loaded match.

    `spots` maps spot names to points and `lists` maps list names to lists
    of points, both for the strategy's map. `farmed` is the rotation entry
    that `$farm` stands for, or None.
    """

    def __init__(self, actions, game, strategy, spots, lists, farmed=None, probes=None):
        """Prepare a match; spot lists are used in a fresh random order."""
        self.actions = actions
        self.game = game
        self.strategy = strategy
        self.spots = spots
        self.queues = {name: random.sample(points, len(points)) for name, points in lists.items()}
        self.farmed = farmed
        self.probes = probes or {}
        self.placed = {}  # tower id -> where it stands
        self.levels = {}  # tower id -> upgrades bought per path
        self.level_ups = 0
        self.started = time.perf_counter()
        self.last_round, self.last_change = None, self.started
        self.stalls = 0  # stalls in a row, for the stuck watchdog

    # -- steps ----------------------------------------------------------------

    def step_place(self, step):
        """Place a declared tower on its spot."""
        tower = self.strategy.towers[step["tower"]]
        target, _ = self.actions.place(tower["type"], self.spots[tower["spot"]])
        if target:
            self.placed[step["tower"]] = target
            self.levels[step["tower"]] = [0, 0, 0]
        else:
            ui.warn(f"could not place {step['tower']}; later steps for it are skipped")

    def step_upgrade(self, step):
        """Raise a placed tower to a target, buying only what it still lacks."""
        name = step["tower"]
        if name not in self.placed:
            return
        tower = self.strategy.towers[name]
        goal = parse_upgrades(step.get("to", tower["upgrades"]))
        wanted = [max(goal[path] - self.levels[name][path], 0) for path in range(3)]
        if any(wanted):
            bought = self.actions.upgrade_at(tower["type"], self.placed[name], wanted)
            self.levels[name] = [have + new for have, new in zip(self.levels[name], bought, strict=True)]

    def step_buy(self, step):
        """Place a tower and upgrade it to its own target."""
        self.step_place(step)
        self.step_upgrade(step)

    def step_spend(self, step):
        """Spend what is left on one tower type."""
        kind, upgrades = step["type"], step.get("upgrades", "0-0-0")
        if kind == FARM:
            kind, upgrades = self.farmed["tower"], self.farmed["upgrades"]
        self.actions.spend(kind, upgrades, self.queues[step["spots"]])
        ui.detail(f"cash left: {self.actions.cash()}")

    def step_free(self, step):
        """Sometimes place a free tower on a spare spot of a list."""
        queue = self.queues[step["spots"]]
        # It takes a spot of its own, as long as one stays for paid towers.
        if len(queue) > 1 and random.random() < step.get("chance", 1.0):
            self.actions.place_free(step["type"], queue.pop())

    def step_start(self, step):
        """Start the round on fast-forward and hand the PC back to the user."""
        inputs.press(towers.key("start"))  # start
        # The same key toggles fast-forward, which the game remembers between
        # matches. Where its state can be read it is only pressed when needed.
        fast = self.game.fast_forward() if hasattr(self.game, "fast_forward") else None
        if not fast:
            inputs.press(towers.key("start"))
        inputs.release_user("round running, you can tab out")
        if AUTO_TAB_OUT:
            inputs.tab_out()

    def step_wait(self, step):
        """Wait for a round, a cash amount, some seconds, or the end of the match."""
        if "seconds" in step:
            end = time.perf_counter() + step["seconds"]
            return self.watch(lambda state: time.perf_counter() >= end)
        if "round" in step:
            return self.watch(lambda state: state["round"] >= step["round"])
        if "cash" in step:
            return self.watch(lambda state: state["cash"] >= step["cash"])
        return self.watch(lambda state: False)

    def step_target(self, step):
        """Cycle a placed tower's targeting."""
        if step["tower"] in self.placed:
            self.actions.retarget(self.placed[step["tower"]], step.get("presses", 1))

    def step_ability(self, step):
        """Press an ability key."""
        inputs.press(step["key"])

    def step_sell(self, step):
        """Sell a placed tower."""
        if step["tower"] in self.placed:
            self.actions.sell(self.placed.pop(step["tower"]))

    def step_remove(self, step):
        """Remove an obstacle once cash allows: wait for `cash`, click the obstacle, then confirm."""
        if "cash" in step:
            result = self.watch(lambda state: state["cash"] >= step["cash"])
            if result:
                return result
        if not self.actions.remove_obstacle(self.spots[step["spot"]], self.spots[step["confirm"]]):
            ui.warn(f"obstacle at '{step['spot']}' was not removed")
        return None

    def step_shuffle(self, step):
        """Run the listed steps in a random order."""
        for inner in random.sample(step["steps"], len(step["steps"])):
            result = self.do(inner)
            if result:
                return result
        return None

    def do(self, step):
        """Run one step. Return the match result if the match ended during it."""
        return getattr(self, f"step_{step['do']}")(step)

    # -- waiting --------------------------------------------------------------

    def popup_showing(self, state):
        """Return why the match looks paused by a popup, or None."""
        if screens.seen(self.probes, "level_up"):
            self.level_ups += 1
            return "level up"
        if state["popup"]:
            return "popup"
        if time.perf_counter() - self.last_change > STALL_SECONDS:
            return "round is not advancing"
        return None

    def watch(self, done):
        """Poll the match until `done(state)`. Return the result if the match ends first.

        The mouse stays the user's the whole time, except to click away a
        popup that pauses the match.
        """
        while time.perf_counter() - self.started < GAME_TIMEOUT:
            state = self.game.state()
            if state is not None:
                if state["won"]:
                    return records.VICTORY
                if state["lost"]:
                    return records.DEFEAT
                if done(state):
                    return None
                if state["round"] != self.last_round:
                    self.last_round, self.last_change = state["round"], time.perf_counter()
                    self.stalls = 0
                reason = self.popup_showing(state)
                if reason == "round is not advancing":
                    self.stalls += 1
                    if self.stalls >= STALL_LIMIT:
                        return records.STUCK
                if reason:
                    inputs.call_user(f"{reason}: the match is paused")
                    self.actions.deselect(POPUP_DELAY)
                    self.actions.deselect(POPUP_DELAY)
                    self.last_change = time.perf_counter()
            inputs.sleep(POLL_DELAY)
        return records.TIMEOUT

    def run(self):
        """Run every step, then wait for the match to end. Return its result."""
        for step in self.strategy.steps:
            result = self.do(step)
            if result:
                return result
        return self.watch(lambda state: False)
