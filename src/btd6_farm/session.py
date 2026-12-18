"""A farming session: which tower to farm next, when to stop, what happened.

The strategy says how to play a match. The session decides what is farmed
in each one, enforces the time limits, takes breaks, and keeps the record.
Limits live here so that no strategy file can switch them off.
"""

import random
import time
from collections import Counter

from . import inputs, settings, strategy, towers, ui
from .actions import Actions
from .navigator import Navigator
from .runner import Runner

SHORT_BREAK = (0.15, 5, 40)  # chance per match, shortest, longest (seconds)
LONG_BREAK = (0.04, 60, 240)


class Session:
    """Plays matches of one strategy until a limit or target is reached."""

    def __init__(self, cfg, game, plan=None):
        """Take the loaded config and a mem.Game; `plan` replaces the saved rotation."""
        self.cfg = cfg
        self.game = game
        self.strategy = strategy.load(cfg["strategy"])
        self.rotation = list(plan or cfg["rotation"]) if self.strategy.farms else []
        self.targets = cfg.get("xp_targets", {})
        self.navigator = Navigator(cfg, game)
        self.results = Counter()
        self.spent = Counter()
        self.level_ups = 0
        self.turn = 0
        self.warned = False
        self.xp_at_start = {entry["tower"]: self.tower_xp(entry["tower"]) for entry in self.rotation}
        towers.configure(cfg.get("keys", {}))
        inputs.delay_scale = cfg.get("delay_scale", 1.0)
        inputs.finish_requested = False

    # -- what to farm ---------------------------------------------------------

    def tower_xp(self, tower):
        """Return the unspent XP of `tower`, or None if it cannot be read."""
        return self.game.tower_xp(tower) if hasattr(self.game, "tower_xp") else None

    def reached_target(self, tower):
        """Return True once `tower` has the XP the user asked for."""
        if tower not in self.targets:
            return False
        have = self.tower_xp(tower)
        if have is None:
            if not self.warned:
                ui.warn("Tower XP cannot be read, so XP targets are ignored this session.")
                self.warned = True
            return False
        return have >= self.targets[tower]

    def next_farmed(self):
        """Return the rotation entry for the next match, or None when all are done."""
        done = [entry for entry in self.rotation if self.reached_target(entry["tower"])]
        for entry in done:
            ui.ok(f"{entry['tower']} reached its XP target and leaves the rotation")
            self.rotation.remove(entry)
        if not self.rotation:
            return None
        entry = self.rotation[self.turn % len(self.rotation)]
        self.turn += 1
        return entry

    # -- one match ------------------------------------------------------------

    def run_once(self, farmed):
        """Play one match. Return its result."""
        plan = self.strategy
        place = self.cfg["maps"][plan.map]
        started = time.perf_counter()
        inputs.call_user("starting a match")
        inputs.pick_mood()
        self.navigator.reach_home()
        self.navigator.enter_match(place, plan.difficulty, plan.mode)
        actions = Actions(self.game, place["spots"]["safe"])
        runner = Runner(actions, self.game, plan, place["spots"], place["lists"], farmed, self.cfg.get("probes"))
        result = runner.run()
        if result != "timeout":
            self.navigator.go_home(result)
        settings.record_run({
            "strategy": plan.key,
            "tower": farmed["tower"] if farmed else None,
            "result": result,
            "seconds": round(time.perf_counter() - started),
            "spent": dict(actions.spent),
            "level_ups": runner.level_ups,
        })  # fmt: skip
        self.results[result] += 1
        self.spent.update(actions.spent)
        self.level_ups += runner.level_ups
        return result

    # -- limits ---------------------------------------------------------------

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
        if inputs.finish_requested:
            return "asked to finish after the match"
        return None

    def farm(self, runs=None, hours=None):
        """Play matches until a limit or every XP target is reached.

        `runs` and `hours` override the config's session limits; 0 or None
        for `runs` means no match limit.
        """
        hours = self.cfg["session"]["hours"] if hours is None else hours
        if hasattr(self.game, "auto_start") and self.game.auto_start() is False:
            raise RuntimeError("Auto start is off. Turn it on in a match's escape menu, or rounds will not follow on.")
        started = time.perf_counter()
        count = 0
        while True:
            reason = self.limit_reached(count, started, runs, hours)
            if reason:
                ui.info(f"Stopping: {reason}.")
                return
            farmed = None
            if self.strategy.farms:
                farmed = self.next_farmed()
                if farmed is None:
                    ui.info("Stopping: every tower in the rotation has reached its XP target.")
                    return
            if count:
                self.take_break()
            count += 1
            what = f"farming {farmed['tower']} {farmed['upgrades']}" if farmed else self.strategy.name
            ui.info(f"match {count}: {what}")
            result = self.run_once(farmed)
            (ui.ok if result == "victory" else ui.warn)(f"match {count}: {result}")
            if result == "timeout":
                path = inputs.snapshot(settings.home() / "screenshots", "timeout")
                ui.error(f"Match never ended. Stopping so the bot does not click blind. Screenshot: {path}")
                return

    def summary(self):
        """Return one line describing the session so far."""
        results = ", ".join(f"{count} {result}" for result, count in self.results.items()) or "no finished matches"
        spent = ", ".join(f"{tower} ${cash:,}" for tower, cash in self.spent.most_common())
        parts = [results]
        gained = []
        for tower, before in self.xp_at_start.items():
            now = self.tower_xp(tower)
            if before is not None and now is not None and now != before:
                gained.append(f"{tower} {now - before:+,} (now {now:,})")
        if gained:
            parts.append("XP: " + ", ".join(gained))
        if spent:
            parts.append(f"spent: {spent}")
        if self.level_ups:
            parts.append(f"{self.level_ups} level-ups")
        return ". ".join(parts)
