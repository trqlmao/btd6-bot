"""Play one match by running a strategy's steps.

The match is over when the game shows its victory or defeat screen
(`game.menu()`), not when `gameWon` is set: that flag stays on through
freeplay. Only a game without the menu reader is judged by the won and
lost flags.
"""

import contextlib
import math
import time

from ..core import rand, timing, ui
from ..game import screens, window
from ..human import inputs
from ..rules import bananas, records, towers, trials
from .actions import parse_upgrades, point_key, read_game
from .strategy import FARM

GAME_TIMEOUT = 30 * 60  # give up on a match after this many seconds
MEASURE_SECONDS = 10  # between two reads of what the towers did, besides one per round
STALL_SECONDS = 60  # no round change for this long: assume an unseen popup
STALL_LIMIT = 3  # stalls in a row without the round moving: the match is stuck
POLL_DELAY = 2.0  # seconds between looks at the match while waiting
CLOSE_DELAY = 0.3  # the same while an ability or a wait for bloons depends on the moment
WATCH_MOVE_CHANCE = 0.2  # share of those waits in which the idle cursor may move
TRIP_SECONDS = 6  # longest the cursor collects bananas before the match is looked at again
BANANA_SPREAD = 0.008  # scatter around a banana, as a share of window height
BANANA_PAUSE = 0.08  # seconds over a banana, for the game to count it
FARMS_TO_PARK = 3  # farms that stand before the cursor rests between them
PARKED = 0.03  # distance from the middle of the farms, in window fractions, that counts as there
POPUP_DELAY = 0.3  # pause after each click that dismisses a popup
PAUSE_LIMIT = 5 * 60  # the pause menu open this long: close it once, and if it is back the match is stuck
RESUME_KEY = "esc"  # closes the pause menu
ENDING_GRACE = 15  # seconds the won or lost flag may stand before the end screen is named
END_SCREENS = {"VictoryUI": records.VICTORY, "DefeatUI": records.DEFEAT}  # game menu name -> result
PAUSE_SCREEN = "PauseScreenUI"  # the escape menu inside a match
LEVEL_UP = "level up"
# What a level-up shows, one after the other. Each pauses the match until it
# is clicked away, and the game does not call them popups. LevelUpTowerUnlockUI
# exists too, but has buttons nobody has looked at yet.
LEVEL_UP_SCREENS = {
    "LevelUpUI": LEVEL_UP,
    "LevelUpKnowledgeUnlockUI": "monkey knowledge point",
    "LevelUpMonkeyMoneyUI": "monkey money for a level",
}


class Runner:
    """Runs `strategy` in the loaded match.

    `spots` maps spot names to points and `lists` maps list names to lists
    of points, both for the strategy's map. `farmed` is the rotation entry
    that `$farm` stands for, or None. With `tab_out`, the bot switches back
    to the previous window once the round runs. With `idle_moves`, the
    cursor sometimes moves while the rounds run, as long as nobody else
    uses the mouse. `collect` lets it pick up bananas on the same terms.
    """

    def __init__(
        self,
        actions,
        game,
        strategy,
        spots,
        lists,
        farmed=None,
        probes=None,
        tab_out=False,
        idle_moves=False,
        collect=False,
    ):
        """Prepare a match; spot lists are used in a fresh random order."""
        self.actions = actions
        self.game = game
        self.strategy = strategy
        self.spots = spots
        self.queues = {name: rand.shuffled(points) for name, points in lists.items()}
        self.farmed = farmed
        self.probes = probes or {}
        self.tab_out = tab_out
        self.idle_moves = idle_moves
        self.collect = collect
        self.tried = set()  # ids of the bananas the cursor went to, so none is tried twice
        self.collected = 0  # cash of the bananas picked up
        self.placed = {}  # tower id -> where it stands
        self.levels = {}  # tower id -> upgrades bought per path
        self.level_ups = 0
        self.trial = trials.Trial()  # how well the strategy does
        self.measured = None  # when the towers were last read for it
        self.repeated = []  # (tower id, ability name) used whenever ready
        self.levelling = None  # what a level-up showed at the last look
        self.started = time.perf_counter()
        self.last_round, self.last_change = None, self.started
        self.stalls = 0  # stalls in a row, for the stuck watchdog
        self.resumed = False  # the pause menu was closed once already
        self.summary = None  # game.end_summary() read on the end screen, when it can be
        self.progress = None  # what last showed the match moving: round, lives, cash while a round runs
        self.paused_since = None  # when the pause menu was first seen open
        self.ending_since = None  # when won or lost was first set without an end screen

    # -- steps ----------------------------------------------------------------

    def step_place(self, step):
        """Place a declared tower on its spot."""
        tower = self.strategy.towers[step["tower"]]
        target, _ = self.actions.place(tower["type"], self.spots[tower["spot"]], exact=bool(step.get("exact")))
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
        if len(queue) > 1 and rand.chance(step.get("chance", 1.0)):
            self.actions.place_free(step["type"], queue.pop())

    def step_start(self, step):
        """Start the round on fast-forward and hand the PC back to the user."""
        inputs.press(towers.key("start"))  # start
        timing.match.start_round()
        # The same key toggles fast-forward, which the game remembers between
        # matches. Where its state can be read it is only pressed when needed.
        fast = self.game.fast_forward()  # None when unread: press, as a match starts without it
        if not fast:
            inputs.press(towers.key("start"))
        inputs.release_user("round running, you can tab out")
        if self.tab_out:
            inputs.tab_out()

    def step_wait(self, step):
        """Wait for a round, a cash amount, some seconds, bloons of one kind, or the end of the match."""
        if "bloon" in step:
            return self.wait_for_bloons(step["bloon"], step.get("count", 1))
        if "seconds" in step:
            end = time.perf_counter() + step["seconds"]
            return self.watch(lambda state: time.perf_counter() >= end)
        if "round" in step:
            return self.watch(lambda state: state["round"] >= step["round"])
        if "cash" in step:
            return self.watch(lambda state: state["cash"] >= step["cash"])
        return self.watch(lambda state: False)

    def wait_for_bloons(self, name, count):
        """Wait until `count` bloons called `name` are on the track, at the longest until the round is over."""
        began = (self.game.state() or {}).get("round")

        def there(state):
            if began is not None and state["round"] > began:
                ui.warn(f"{count} {name} never showed in round {began}")
                return True
            return sum(bloon["name"] == name for bloon in read_game(self.game, "bloons") or []) >= count

        return self.watch(there, CLOSE_DELAY)

    def step_target(self, step):
        """Set a placed tower's targeting by name, or cycle it."""
        if step["tower"] not in self.placed:
            return
        target = self.placed[step["tower"]]
        if "mode" not in step:
            self.actions.retarget(target, step.get("presses", 1))
        elif not self.actions.set_target(target, step["mode"]):
            ui.warn(f"could not set {step['tower']} to target {step['mode']}")

    def step_ability(self, step):
        """Use a tower's ability by name once it is ready, or from then on whenever it is; or press a key."""
        if "key" in step:
            inputs.press(step["key"])
            return None
        tower, name = step["tower"], step["name"]
        if tower not in self.placed:
            return None
        tower_id = self.actions.ids.get(point_key(self.placed[tower]))
        if step.get("stop"):
            self.repeated = [one for one in self.repeated if one != (tower_id, name)]
            return None
        slot = self.actions.ability_slot(tower_id, name)
        if slot is None or slot["key"] is None:
            ui.warn(f"{tower} has no ability '{name}' the bot can use, left alone")
            return None
        if step.get("repeat"):
            self.repeated.append((tower_id, name))
            return None

        def ready(state):
            found = self.actions.ability_slot(tower_id, name)
            return found is None or bool(found["ready"] and not state.get("between_rounds"))

        result = self.watch(ready, CLOSE_DELAY)
        if not result and not self.actions.use_ability(tower_id, name):
            ui.warn(f"ability '{name}' of {tower} was not used")
        return result

    def use_repeated(self, state):
        """Use the abilities set to repeat that are ready. Never asks for the window: only while it has focus."""
        if not self.repeated or state.get("between_rounds"):  # Sandbox is never between rounds
            return
        for tower_id, name in self.repeated:
            if not window.is_focused():
                return
            self.actions.use_ability(tower_id, name)

    def step_sell(self, step):
        """Sell a placed tower."""
        if step["tower"] in self.placed:
            self.actions.sell(self.placed.pop(step["tower"]))

    def step_remove(self, step):
        """Remove an obstacle once cash allows, by its name or by two recorded spots."""
        if "obstacle" in step:
            return self.remove_named(step["obstacle"], step.get("cash", 0))
        if "cash" in step:
            result = self.watch(lambda state: state["cash"] >= step["cash"])
            if result:
                return result
        if not self.actions.remove_obstacle(self.spots[step["spot"]], self.spots[step["confirm"]]):
            ui.warn(f"obstacle at '{step['spot']}' was not removed")
        return None

    def remove_named(self, name, least):
        """Wait for the price of obstacle `name`, and for `least` cash, then remove it."""
        found = self.actions.obstacle(name)
        if found is None:
            ui.warn(f"obstacle {name} is not on this map or cannot be read, left alone")
            return None
        if not found["active"]:
            return None
        needed = max(found["cost"], least)
        result = self.watch(lambda state: state["cash"] >= needed)
        if result:
            return result
        if self.actions.remove_named(name):
            ui.info(f"obstacle {name} removed for ${found['cost']:,}")
        else:
            ui.warn(f"obstacle {name} was not removed")
        return None

    def step_shuffle(self, step):
        """Run the listed steps in a random order."""
        for inner in rand.shuffled(step["steps"]):
            result = self.do(inner)
            if result:
                return result
        return None

    def do(self, step):
        """Run one step. Return the match result if the match ended during it."""
        run = getattr(self, f"step_{step['do']}")
        if step["do"] == "shuffle":
            return run(step)  # its inner steps are timed instead
        with timing.match.span(timing.STEP, step["do"]):
            return run(step)

    # -- waiting --------------------------------------------------------------

    def ended(self, state):
        """Return the match result once the game shows an end screen, else None.

        The end screen's summary is kept in `summary`. A game without the
        menu reader is judged by its won and lost flags.
        """
        read = getattr(self.game, "menu", None)
        if read is None:
            return self.flag_result(state)
        menu = read()  # None while a scene changes: look again next time
        if menu is None:
            # A menu reader that stays unreadable past the grace would
            # otherwise hold a finished match until GAME_TIMEOUT.
            return self.flag_result(state) if self.grace_over() else None
        result = END_SCREENS.get(menu["name"])
        if result:
            read_summary = getattr(self.game, "end_summary", None)
            self.summary = read_summary() if read_summary else None
        return result

    @staticmethod
    def flag_result(state):
        """Return the result the state's won and lost flags give, or None."""
        if state is None:
            return None
        return records.VICTORY if state["won"] else records.DEFEAT if state["lost"] else None

    def grace_over(self):
        """Return True once won or lost has stood for ENDING_GRACE with no end screen named."""
        return self.ending_since is not None and time.perf_counter() - self.ending_since >= ENDING_GRACE

    def menu_name(self):
        """Return the name of the open menu, or None when there is none or it cannot be read."""
        menu = read_game(self.game, "menu")
        return menu["name"] if menu else None

    def level_up(self):
        """Return what a level-up shows now, such as "level up", or None. Counts each level-up once."""
        before, self.levelling = self.levelling, LEVEL_UP_SCREENS.get(self.menu_name())
        if not self.levelling and screens.seen(self.probes, "level_up"):
            self.levelling = LEVEL_UP
        self.level_ups += self.levelling == LEVEL_UP != before
        return self.levelling

    def moved(self, state):
        """Return True when the match moved since the last look.

        A new round is progress. Where the state says so, lives changing,
        or cash changing while a round runs, is progress too: a long round
        is not a stall.
        """
        running = state.get("round_running")
        now = (state["round"], state.get("lives"), state["cash"] if running else None)
        if now == self.progress:
            return False
        self.progress = now
        return True

    def ending(self, state):
        """Return True while won or lost is set but the end screen is not named yet.

        Clicks then would land on an end screen still animating in. In
        freeplay won stays set with no end screen, so after ENDING_GRACE
        the match is watched as usual again.
        """
        if getattr(self.game, "menu", None) is None or not (state["won"] or state["lost"]):
            self.ending_since = None
            return False
        if self.ending_since is None:
            self.ending_since = time.perf_counter()
        return time.perf_counter() - self.ending_since < ENDING_GRACE

    def paused(self):
        """Handle the pause menu. Return None to keep watching, or STUCK when it stays open.

        A paused match is not a stall: it is not clicked at and does not
        count towards the stuck watchdog. Left open for PAUSE_LIMIT, it is
        closed once (the user may have stepped away); open that long again,
        the match is stuck and the session stops.
        """
        now = time.perf_counter()
        self.last_change = now
        if self.paused_since is None:
            self.paused_since = now
            ui.detail("match paused from its menu")
        if now - self.paused_since < PAUSE_LIMIT:
            return None
        self.paused_since = None
        if self.resumed:
            return records.STUCK
        self.resumed = True
        inputs.call_user("the match has been paused for a while: resuming")
        inputs.press(RESUME_KEY)
        return None

    def popup_showing(self, state):
        """Return why the match looks paused by a popup, or None."""
        if self.levelling:
            return self.levelling
        if state["popup"]:
            return "popup"
        if time.perf_counter() - self.last_change > STALL_SECONDS:
            return "round is not advancing"
        return None

    def watch(self, done, delay=POLL_DELAY):
        """Poll the match every `delay` seconds until `done(state)`. Return the result if the match ends first.

        The mouse stays the user's: the bot only clicks away a popup that
        pauses the match, and see `rest` for the idle cursor.
        """
        while time.perf_counter() - self.started < GAME_TIMEOUT:
            state = self.game.state()
            result = self.ended(state)
            if result:
                return result
            if state is not None:
                timing.match.mark_round(state["round"])
                self.measure(state)
                if done(state):
                    return None
                if not self.level_up() and self.ending(state):  # a level-up can cover the end screen
                    inputs.sleep(POLL_DELAY)
                    continue
                if state.get("paused") and self.menu_name() == PAUSE_SCREEN:
                    result = self.paused()
                    if result:
                        return result
                    inputs.sleep(POLL_DELAY)
                    continue
                self.paused_since = None
                if self.moved(state):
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
                else:
                    self.use_repeated(state)
            self.rest(CLOSE_DELAY if self.repeated else delay)
        return records.TIMEOUT

    def measure(self, state):
        """Note how the match goes: lives and cash at every look, the towers' damage now and then."""
        now, new_round = time.perf_counter(), state["round"] != self.trial.round
        self.trial.look(state)
        if new_round or self.measured is None or now - self.measured >= MEASURE_SECONDS:
            self.measured = now
            self.trial.look_at_towers(read_game(self.game, "towers"), read_game(self.game, "tower_stats"))

    def rest(self, delay=POLL_DELAY):
        """Wait `delay` seconds until the next look at the match, collecting bananas or sometimes moving the cursor.

        Only while no hand uses it (see motion.mouse_is_ours), so never
        while the user is tabbed out, which is timed here too.
        """
        timing.match.mark_focus(window.is_focused())
        free = (self.idle_moves or self.collect) and inputs.mouse_is_ours()  # asked every time: it watches the hand
        if free and self.collect and self.collect_bananas():
            return
        centre = self.farm_centre() if free and self.collect else None
        if centre:
            self.park(centre)
            inputs.sleep(delay)
        elif free and self.idle_moves and rand.chance(WATCH_MOVE_CHANCE * delay / POLL_DELAY):
            inputs.idle(delay)
        else:
            inputs.sleep(delay)

    def farm_centre(self):
        """Return the window point in the middle of the placed farms, or None with fewer than FARMS_TO_PARK."""
        farms = [at for name, at in self.placed.items() if self.strategy.towers[name]["type"] == "farm"]
        if len(farms) < FARMS_TO_PARK:
            return None
        return {axis: (min(at[axis] for at in farms) + max(at[axis] for at in farms)) / 2 for axis in ("fx", "fy")}

    def park(self, centre):
        """Keep the cursor between the farms, where it picks up what falls near it."""
        cursor = window.cursor_point()
        if cursor and math.dist((cursor["fx"], cursor["fy"]), (centre["fx"], centre["fy"])) <= PARKED:
            return
        with contextlib.suppress(inputs.HandsOff):
            inputs.move(*window.to_screen(window.near(centre, BANANA_SPREAD)))

    def waiting_bananas(self):
        """Return the bananas on the ground the cursor has not been to, [] if they cannot be read."""
        return [found for found in read_game(self.game, "bananas") or [] if found["id"] not in self.tried]

    def collect_bananas(self):
        """Move over the bananas on the ground when it is worth a trip. Return True if it was.

        Reads them again after each move, as one pass picks up several.
        Ends early when a hand takes the mouse or the game loses focus.
        """
        waiting = self.waiting_bananas()
        if not waiting or not bananas.worth_a_trip(waiting):
            return False
        end, last = time.perf_counter() + TRIP_SECONDS, None
        with timing.match.span(timing.WAIT, "collecting bananas"):
            while waiting and time.perf_counter() < end and inputs.mouse_is_ours():
                last = bananas.next_one(waiting, last)
                try:
                    inputs.move(*window.to_screen(window.near(bananas.spot(last), BANANA_SPREAD)))
                except inputs.HandsOff:
                    break
                self.tried.add(last["id"])
                inputs.sleep(BANANA_PAUSE, exact=True)
                left = read_game(self.game, "bananas")
                if left is None:
                    break
                still = {found["id"] for found in left}
                self.collected += sum(found["cash"] for found in waiting if found["id"] not in still)
                waiting = [found for found in left if found["id"] not in self.tried]
        return True

    def run(self):
        """Run every step, then wait for the match to end. Return its result."""
        result = next(filter(None, map(self.do, self.strategy.steps)), None) or self.watch(lambda state: False)
        timing.match.end_round()
        if self.collected:
            ui.detail(f"bananas: picked up about ${self.collected:,.0f}")
        return result
