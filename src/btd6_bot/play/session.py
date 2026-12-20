"""A farming session: which tower to farm next, when to stop, what happened.

The strategy says how to play a match. The session decides what is farmed
in each one, enforces the time limits, takes breaks, and keeps the record.
Limits live here so that no strategy file can switch them off.

The session reads the shared config live, not a copy, so changes made
from the menu or an MCP client (rotation, XP targets, limits) apply from
its next decision, normally the next match.
"""

import contextlib
import random
import time
from collections import Counter
from dataclasses import dataclass, field

from ..core import rand, settings, timing, ui
from ..human import inputs
from ..rules import progress, records, towers
from . import safety, strategy
from .actions import Actions
from .navigator import Navigator
from .runner import Runner

DEFEATS_IN_A_ROW = 2  # the strategy is not winning: stop rather than keep losing
SHORT_BREAK = (0.15, 5, 40)  # chance per match, shortest, longest (seconds)
LONG_BREAK = (0.04, 60, 240)
ALWAYS_PRESSED = {"upgrade_top", "upgrade_middle", "upgrade_bottom", "start"}  # keys every match uses
KEYED_STEPS = ("sell", "target")  # steps that press a key of their own name
PHASES = ("idle", "entering the match", "playing", "returning home", "resting", "taking a break")


@dataclass
class MatchRecord:
    """What a match started with, and what it used, until it is written to the history."""

    strategy: str
    tower: str | None
    xp_before: int | None
    money_before: int | None
    started: float = field(default_factory=time.perf_counter)

    def seconds(self):
        """Return the seconds since the match started."""
        return time.perf_counter() - self.started


def gain(before, after):
    """Return after - before, or None if either is unknown."""
    return after - before if before is not None and after is not None else None


def end_details(summary, seen=None):
    """Return the history fields taken from an end screen's summary: last round and freeplay.

    `seen` is the last round the bot saw. It wins when it is later, as the
    summary has said 0 after real wins on round 60 and round 80.
    """
    if not summary:
        return {}
    details = {"freeplay": summary.get("freeplay")}
    if summary.get("final_round") is not None:
        details["final_round"] = max(
            summary["final_round"] + 1, seen or 0
        )  # the summary counts from 0, the game shows from 1
    return details


class Session:
    """Plays matches of one strategy until a limit or target is reached."""

    def __init__(self, cfg, game, plan=None, medals=False):
        """Take the loaded config and a reader.Game; `plan` replaces the saved rotation.

        With `medals`, each match plays the next strategy whose medal the
        profile is missing, instead of the configured strategy.
        """
        self.cfg = cfg
        self.game = game
        self.strategy = strategy.load(cfg["strategy"])
        self.plan = plan
        self.navigator = Navigator(cfg, game)
        self.results = Counter()
        self.spent = Counter()
        self.level_ups = 0
        self.turn = 0
        self.count = 0  # matches started
        self.phase = "idle"  # what the bot is doing, for whoever asks
        self.farmed = None  # the rotation entry of the current match
        self.done = set()  # towers that reached their target
        self.medals_tried = set()  # medal strategies already played this session
        self.warned = False
        self.xp_at_start = {entry["tower"]: self.tower_xp(entry["tower"]) for entry in self.rotation}
        self.money_at_start = self.monkey_money()
        self.unusable_keys = self.load_keys()
        self.guard = safety.Guard(cfg, game)
        inputs.state.configure(sound=cfg["sound"], screenshots=cfg["screenshots"])
        self.medals = medals
        self.ask("map_list")  # menu locations for maps the bot was not told about
        self.seconds_played = 0.0
        self.pace()
        inputs.reset_requests()

    def ask(self, reader, *args):
        """Call game reader `reader`, or return None if this game has no such reader (as in tests)."""
        method = getattr(self.game, reader, None)
        return method(*args) if method else None

    # -- what to farm ---------------------------------------------------------

    @property
    def rotation(self):
        """The towers to farm: the plan given at the start, else the saved rotation."""
        return (self.plan or self.cfg["rotation"]) if self.strategy.farms else []

    def tower_xp(self, tower):
        """Return the unspent XP of `tower`, or None if it cannot be read."""
        return self.ask("tower_xp", tower)

    def monkey_money(self):
        """Return the player's monkey money, or None if it cannot be read."""
        account = self.ask("account")
        return account["monkey_money"] if account else None

    def money_goal(self):
        """Return the monkey money balance to reach, or None for no goal."""
        setting = self.cfg.get("money_goal", 0)
        heroes = self.ask("heroes") if setting == "heroes" else None
        return progress.money_goal(setting, heroes)

    def money_forecast(self):
        """Describe the monkey money balance, the gain per match, and the goal."""
        have = self.money_at_start
        if have is None:
            return None
        per_match = records.expected_money(settings.history(), self.strategy.key)
        text = f"{have:,} monkey money"
        text += f", about +{per_match:,.0f} per match" if per_match else ""
        goal = self.money_goal()
        if goal:
            left = progress.matches_left(have, goal, per_match)
            text += f", goal {goal:,} ({max(goal - have, 0):,} to go"
            text += f", about {left:,} matches)" if left else ")"
        return text

    def load_keys(self):
        """Use the game's own key bindings; return {name: why} for those the bot cannot press.

        Keys in the config fill in only what the game's bindings cannot be
        read for, since the game reacts to its own bindings.
        """
        bindings = self.ask("hotkeys")
        found, unusable = towers.from_game(bindings) if bindings else ({}, {})
        towers.configure({**self.cfg.get("keys", {}), **found})
        return unusable

    def keys_needed(self):
        """Return the tower and action names this session will press."""
        needed = set(ALWAYS_PRESSED)
        needed |= {entry["tower"] for entry in self.rotation}
        needed |= {tower["type"] for tower in self.strategy.towers.values()}
        for step in self.strategy.flat_steps():
            if not step.get("type", "$").startswith("$"):  # "$farm" and the like are filled in per match
                needed.add(step["type"])
            if step["do"] in KEYED_STEPS:
                needed.add(step["do"])
        return needed

    def key_problem(self):
        """Return why a needed key cannot be pressed, or None when every key is usable."""
        needed = self.keys_needed()
        bad = {name: why for name, why in self.unusable_keys.items() if name in needed}
        if not bad:
            return None
        listed = "; ".join(f"{name}: {why}" for name, why in sorted(bad.items()))
        return f"Hotkeys the strategy needs cannot be pressed ({listed}). Bind them in the game's settings."

    def pace(self):
        """Set how long waits are: the user's scale, the session's tempo and fatigue."""
        inputs.state.configure(delay_scale=self.cfg["delay_scale"] * self.guard.speed(self.seconds_played))

    def paragon_xp(self, tower):
        """Return the XP that unlocks `tower`'s paragon, 0 if already unlocked, or None."""
        info = (self.ask("paragons") or {}).get(towers.game_id(tower))
        if info is None:
            return None
        return 0 if info["owned"] else info["xp"]

    def target_xp(self, tower):
        """Return `tower`'s XP target as a number: 0 for an unlocked paragon, None for no target.

        A target of "paragon" is resolved from the game each time.
        """
        target = self.cfg.get("xp_targets", {}).get(tower)
        return self.paragon_xp(tower) if target == "paragon" else target or None

    def reached_target(self, tower):
        """Return True once `tower` has the XP the user asked for.

        A target of "paragon" means the XP that unlocks the tower's paragon,
        read from the game; an unlocked paragon counts as reached.
        """
        target = self.target_xp(tower)
        if target == 0:
            return True  # its paragon is already unlocked
        if not target:
            return False
        have = self.tower_xp(tower)
        if have is None:
            if not self.warned:
                ui.warn("Tower XP cannot be read, so XP targets are ignored this session.")
                self.warned = True
            return False
        return have >= target

    def next_farmed(self):
        """Return the rotation entry for the next match, or None when all are done."""
        active = []
        for entry in self.rotation:
            if self.reached_target(entry["tower"]):
                if entry["tower"] not in self.done:
                    ui.ok(f"{entry['tower']} reached its XP target and leaves the rotation")
                    self.done.add(entry["tower"])
            else:
                active.append(entry)
        if not active:
            return None
        entry = active[self.turn % len(active)]
        self.turn += 1
        return entry

    def forecast(self, tower):
        """Describe where `tower` stands: XP now, per match, and to its target."""
        have = self.tower_xp(tower)
        if have is None:
            return f"{tower}: XP cannot be read"
        text = f"{tower}: {have:,} XP"
        per_match = records.expected_xp(settings.history(), self.strategy.key, tower)
        text += f", about +{per_match:,.0f} per match" if per_match else ", gain per match unknown until one is played"
        target = self.target_xp(tower)
        if target == 0:
            text += ", paragon already unlocked"
        elif target:
            left = progress.matches_left(have, target, per_match)
            text += f", target {target:,} ({max(target - have, 0):,} to go"
            text += f", about {left:,.0f} matches)" if left else ")"
        return text

    # -- one match ------------------------------------------------------------

    @contextlib.contextmanager
    def timed_phase(self, name):
        """Say what the bot is doing, and time it."""
        self.phase = name
        with timing.match.span(timing.PHASE, name):
            yield

    def run_once(self, farmed):
        """Play one match. Return its result."""
        plan = self.strategy
        place = settings.map_entry(self.cfg, plan.map)
        tower = farmed["tower"] if farmed else None
        record = MatchRecord(plan.key, tower, self.tower_xp(tower) if tower else None, self.monkey_money())
        timing.match.reset()
        with self.timed_phase("entering the match"):
            inputs.call_user("starting a match")
            inputs.pick_mood()
            self.navigator.reach_home()
            if plan.hero:
                self.navigator.choose_hero(plan.hero)
            self.navigator.enter_match(plan.map, place, plan.difficulty, plan.mode)
        actions = Actions(self.game, place["spots"]["safe"])
        runner = Runner(
            actions,
            self.game,
            plan,
            place["spots"],
            place["lists"],
            farmed,
            self.cfg.get("probes"),
            tab_out=self.cfg.get("tab_out", False),
            idle_moves=self.cfg.get("idle_moves", True),
            collect=self.cfg.get("collect_bananas", True),
        )
        with self.timed_phase("playing"):
            result = runner.run()
        try:
            if result not in records.ABORTED:
                with self.timed_phase("returning home"):
                    self.navigator.go_home(result)
        finally:  # a match that ended counts, even when the user stops the bot on the way home
            summary = getattr(runner, "summary", None)
            trial = runner.trial.report()
            self.finish_match(record, result, actions.spent, runner.level_ups, summary, runner.last_round, trial)
        return result

    def finish_match(self, record, result, spent, level_ups, summary=None, last_round=None, trial=None):
        """Write a match that has ended to the history, report what it earned, and update the session.

        Besides the history line this counts the result, the play time
        towards the next rest and the session's fatigue, the cash spent and
        the level-ups. `summary` is the end screen's reading: its monkey
        money is what the match paid out, and wins over the balance change.
        `trial` is how well the strategy did, as trials.Trial reports it.
        """
        xp_after = self.tower_xp(record.tower) if record.tower else None
        money_after = self.monkey_money()
        xp, money = gain(record.xp_before, xp_after), gain(record.money_before, money_after)
        if summary and summary.get("monkey_money") is not None:
            money = summary["monkey_money"]
        seconds = record.seconds()
        settings.record_run({
            "strategy": record.strategy,
            "tower": record.tower,
            "result": result,
            "seconds": round(seconds),
            "spent": dict(spent),
            "level_ups": level_ups,
            "xp": xp,
            "monkey_money": money,
            **end_details(summary, last_round),
            "timing": timing.match.summary(),
            **({"trial": trial} if trial else {}),
        })  # fmt: skip
        if xp:
            ui.detail(f"{record.tower} +{xp:,} XP")
        if money:
            now = f" (now {money_after:,})" if money_after is not None else ""
            ui.detail(f"+{money:,} monkey money{now}")
        self.results[result] += 1
        self.seconds_played += seconds
        self.guard.add_play(seconds)
        self.pace()
        self.spent.update(spent)
        self.level_ups += level_ups

    # -- limits ---------------------------------------------------------------

    def medal_plays(self):
        """Return (key, map, difficulty, mode) of every strategy that can be played now."""
        plays = []
        for key in strategy.available():
            try:
                found = strategy.load(key)
            except strategy.Invalid:
                continue
            if not found.farms and not settings.missing(self.cfg, found):
                plays.append((key, found.map, found.difficulty, found.mode))
        return plays

    def next_medal(self):
        """Return the strategy for the next missing medal, or None when there is none left."""
        medals = self.ask("medals")
        if medals is None:
            ui.warn("Medals cannot be read, so the medal queue cannot be built.")
            return None
        queue = progress.medal_queue(medals, self.medal_plays())
        queue = [key for key in queue if key not in self.medals_tried]  # one try per medal and session
        if not queue:
            return None
        self.medals_tried.add(queue[0])
        return strategy.load(queue[0])

    def take_break(self):
        """Rest after a stretch of play, else sometimes pause briefly or for a few minutes."""
        rest = self.guard.rest_due()
        if rest:
            ui.info(f"Resting for {rest / 60:.0f} min after a stretch of play.")
            self.phase = "resting"
            inputs.idle(rest)
            return
        for chance, shortest, longest in (LONG_BREAK, SHORT_BREAK):
            if rand.chance(chance):
                seconds = random.uniform(shortest, longest)
                ui.detail(f"break: {seconds:.0f} s")
                self.phase = "taking a break"
                inputs.idle(seconds)
                return

    def limit_reached(self, started, runs, hours):
        """Return why the session should end now, or None to keep going.

        `hours` None means the config's session limit; 0 there means none.
        """
        hours = self.cfg["session"]["hours"] if hours is None else hours
        if runs and self.count >= runs:
            return f"{runs} matches done"
        if hours and time.perf_counter() - started >= hours * records.SECONDS_PER_HOUR:
            return f"session limit of {hours:g} h reached"
        blocked = self.guard.blocked()
        if blocked:
            return blocked
        if inputs.state.finish_requested:
            return "asked to finish after the match"
        goal = self.money_goal()
        money = self.monkey_money() if goal else None
        if goal and money is not None and money >= goal:
            return f"monkey money goal of {goal:,} reached"
        goals = self.cfg.get("insta_goals")
        instas = self.ask("insta_monkeys") if goals else None
        if goals and instas is not None and not progress.insta_goals_left(goals, instas):
            return "every insta monkey goal reached"
        return None

    def farm(self, runs=None, hours=None):
        """Play matches until a limit or every XP target is reached.

        `runs` and `hours` override the config's session limits; 0 or None
        for `runs` means no match limit.
        """
        problem = self.key_problem()
        if problem:
            raise RuntimeError(problem)
        if self.ask("auto_start") is False:
            raise RuntimeError("Auto start is off. Turn it on in a match's escape menu, or rounds will not follow on.")
        for entry in self.rotation:
            ui.detail(self.forecast(entry["tower"]))
        money = self.money_forecast()
        if money:
            ui.detail(money)
        started = time.perf_counter()
        defeats = 0
        try:
            while True:
                reason = self.limit_reached(started, runs, hours)
                if reason:
                    ui.info(f"Stopping: {reason}.")
                    return
                if self.medals:
                    following = self.next_medal()
                    if following is None:
                        ui.info("Stopping: every missing medal with a strategy is done.")
                        return
                    self.strategy = following
                self.farmed = None
                if self.strategy.farms:
                    self.farmed = self.next_farmed()
                    if self.farmed is None:
                        ui.info("Stopping: every tower in the rotation has reached its XP target.")
                        return
                if self.count:
                    self.take_break()
                self.count += 1
                farmed = self.farmed
                what = f"farming {farmed['tower']} {farmed['upgrades']}" if farmed else self.strategy.name
                ui.info(f"match {self.count}: {what}")
                result = self.run_once(farmed)
                (ui.ok if result == records.VICTORY else ui.warn)(f"match {self.count}: {result}")
                if result in records.ABORTED:
                    path = inputs.snapshot(result)
                    what = "never ended" if result == records.TIMEOUT else "stopped moving"
                    ui.error(f"Match {what}. Stopping so the bot does not click blind. Screenshot: {path}")
                    return
                defeats = defeats + 1 if result == records.DEFEAT else 0
                if defeats >= DEFEATS_IN_A_ROW:
                    path = inputs.snapshot("defeats")
                    ui.error(f"{defeats} defeats in a row: the strategy is not winning. Stopping. Screenshot: {path}")
                    return
        finally:
            self.phase = "idle"

    def summary(self):
        """Return one line describing the session so far."""
        results = ", ".join(f"{count} {result}" for result, count in self.results.items()) or "no finished matches"
        spent = ", ".join(f"{tower} ${cash:,}" for tower, cash in self.spent.most_common())
        parts = [results]
        gained = []
        for tower, before in self.xp_at_start.items():
            now = self.tower_xp(tower)
            if gain(before, now):
                gained.append(f"{tower} {now - before:+,} (now {now:,})")
        if gained:
            parts.append("XP: " + ", ".join(gained))
        money = self.monkey_money()
        if gain(self.money_at_start, money):
            parts.append(f"monkey money {money - self.money_at_start:+,} (now {money:,})")
        if spent:
            parts.append(f"spent: {spent}")
        if self.level_ups:
            parts.append(f"{self.level_ups} level-ups")
        return ". ".join(parts)
