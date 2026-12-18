"""A farming session: which tower to farm next, when to stop, what happened.

The strategy says how to play a match. The session decides what is farmed
in each one, enforces the time limits, takes breaks, and keeps the record.
Limits live here so that no strategy file can switch them off.

The config is read again before every match, so the rotation, the XP
targets and the limits can be changed while a session runs.
"""

import random
import time
from collections import Counter

from ..core import settings, ui
from ..human import inputs
from ..play import safety, strategy
from ..play.actions import Actions
from ..play.navigator import Navigator
from ..play.runner import Runner
from ..rules import progress, towers

DEFEATS_IN_A_ROW = 2  # the strategy is not winning: stop rather than keep losing
SHORT_BREAK = (0.15, 5, 40)  # chance per match, shortest, longest (seconds)
LONG_BREAK = (0.04, 60, 240)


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
        self.warned = False
        self.xp_at_start = {entry["tower"]: self.tower_xp(entry["tower"]) for entry in self.rotation}
        self.money_at_start = self.monkey_money()
        self.unusable_keys = self.load_keys()
        self.guard = safety.Guard(cfg, game)
        inputs.screenshots = cfg.get("screenshots", False)
        inputs.sound = cfg.get("sound", True)
        self.medals = medals
        if hasattr(game, "map_list"):
            game.map_list()  # menu locations for maps the bot was not told about
        self.seconds_played = 0.0
        self.pace()
        inputs.reset_requests()

    # -- what to farm ---------------------------------------------------------

    @property
    def rotation(self):
        """The towers to farm: the plan given at the start, else the saved rotation."""
        return (self.plan or self.cfg["rotation"]) if self.strategy.farms else []

    def tower_xp(self, tower):
        """Return the unspent XP of `tower`, or None if it cannot be read."""
        return self.game.tower_xp(tower) if hasattr(self.game, "tower_xp") else None

    def monkey_money(self):
        """Return the player's monkey money, or None if it cannot be read."""
        account = self.game.account() if hasattr(self.game, "account") else None
        return account["monkey_money"] if account else None

    def money_goal(self):
        """Return the monkey money balance to reach, or None for no goal."""
        setting = self.cfg.get("money_goal", 0)
        heroes = self.game.heroes() if setting == "heroes" and hasattr(self.game, "heroes") else None
        return progress.money_goal(setting, heroes)

    def money_forecast(self):
        """Describe the monkey money balance, the gain per match, and the goal."""
        have = self.money_at_start
        if have is None:
            return None
        per_match = settings.expected_money(self.strategy.key)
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
        bindings = self.game.hotkeys() if hasattr(self.game, "hotkeys") else None
        found, unusable = towers.from_game(bindings) if bindings else ({}, {})
        towers.configure({**self.cfg.get("keys", {}), **found})
        return unusable

    def keys_needed(self):
        """Return the tower and action names this session will press."""
        needed = {"upgrade_top", "upgrade_middle", "upgrade_bottom", "start"}
        needed |= {entry["tower"] for entry in self.rotation}
        needed |= {tower["type"] for tower in self.strategy.towers.values()}
        pending = list(self.strategy.steps)
        while pending:
            step = pending.pop()
            pending.extend(step.get("steps", []))
            if step.get("type", "$").startswith("$"):
                continue
            needed.add(step["type"])
        for step in self.strategy.steps:
            if step.get("do") in ("sell", "target"):
                needed.add(step["do"])
        return needed

    def key_problem(self):
        """Return why a needed key cannot be pressed, or None when every key is usable."""
        bad = {name: why for name, why in self.unusable_keys.items() if name in self.keys_needed()}
        if not bad:
            return None
        listed = "; ".join(f"{name}: {why}" for name, why in sorted(bad.items()))
        return f"Hotkeys the strategy needs cannot be pressed ({listed}). Bind them in the game's settings."

    def pace(self):
        """Set how long waits are: the user's scale, the session's tempo and fatigue."""
        inputs.delay_scale = self.cfg.get("delay_scale", 1.0) * self.guard.speed(self.seconds_played)

    def paragon_xp(self, tower):
        """Return the XP that unlocks `tower`'s paragon, 0 if already unlocked, or None."""
        found = self.game.paragons() if hasattr(self.game, "paragons") else None
        info = (found or {}).get(towers.GAME_IDS.get(tower, tower))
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
        per_match = settings.expected_xp(self.strategy.key, tower)
        text += f", about +{per_match:,.0f} per match" if per_match else ", gain per match unknown until one is played"
        target = self.target_xp(tower)
        if target == 0:
            text += ", paragon already unlocked"
        elif target:
            left = max(target - have, 0)
            text += f", target {target:,} ({left:,} to go"
            text += f", about {-(-left // per_match):,.0f} matches)" if per_match and left else ")"
        return text

    # -- one match ------------------------------------------------------------

    def run_once(self, farmed):
        """Play one match. Return its result."""
        plan = self.strategy
        place = self.cfg["maps"][plan.map]
        started = time.perf_counter()
        xp_before = self.tower_xp(farmed["tower"]) if farmed else None
        money_before = self.monkey_money()
        self.phase = "entering the match"
        inputs.call_user("starting a match")
        inputs.pick_mood()
        self.navigator.reach_home()
        self.navigator.enter_match(plan.map, place, plan.difficulty, plan.mode)
        self.phase = "playing"
        actions = Actions(self.game, place["spots"]["safe"])
        runner = Runner(actions, self.game, plan, place["spots"], place["lists"], farmed, self.cfg.get("probes"))
        result = runner.run()
        try:
            if result not in ("timeout", "stuck"):
                self.phase = "returning home"
                self.navigator.go_home(result)
        finally:  # a match that ended counts, even when the user stops the bot on the way home
            self.finish_match(farmed, plan, result, started, xp_before, money_before, actions, runner)
        return result

    def finish_match(self, farmed, plan, result, started, xp_before, money_before, actions, runner):
        """Record a match that has ended, with what it earned."""
        xp_after = self.tower_xp(farmed["tower"]) if farmed else None
        gained = xp_after - xp_before if xp_before is not None and xp_after is not None else None
        money_after = self.monkey_money()
        money = money_after - money_before if money_before is not None and money_after is not None else None
        settings.record_run({
            "strategy": plan.key,
            "tower": farmed["tower"] if farmed else None,
            "result": result,
            "seconds": round(time.perf_counter() - started),
            "spent": dict(actions.spent),
            "level_ups": runner.level_ups,
            "xp": gained,
            "monkey_money": money,
        })  # fmt: skip
        if gained:
            ui.detail(f"{farmed['tower']} +{gained:,} XP")
        if money:
            ui.detail(f"+{money:,} monkey money (now {money_after:,})")
        self.results[result] += 1
        played = time.perf_counter() - started
        self.seconds_played += played
        self.guard.add_play(played)
        self.pace()
        self.spent.update(actions.spent)
        self.level_ups += runner.level_ups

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
        records = self.game.medals() if hasattr(self.game, "medals") else None
        if records is None:
            ui.warn("Medals cannot be read, so the medal queue cannot be built.")
            return None
        queue = progress.medal_queue(records, self.medal_plays())
        tried = getattr(self, "medals_tried", set())
        queue = [key for key in queue if key not in tried]  # one try per medal and session
        if not queue:
            return None
        tried.add(queue[0])
        self.medals_tried = tried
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
            if random.random() < chance:
                seconds = random.uniform(shortest, longest)
                ui.detail(f"break: {seconds:.0f} s")
                self.phase = "taking a break"
                inputs.idle(seconds)
                return

    def limit_reached(self, started, runs, hours):
        """Return why the session should end now, or None to keep going."""
        hours = self.cfg["session"]["hours"] if hours is None else hours
        if runs and self.count >= runs:
            return f"{runs} matches done"
        if hours and time.perf_counter() - started >= hours * 3600:
            return f"session limit of {hours:g} h reached"
        blocked = self.guard.blocked()
        if blocked:
            return blocked
        if inputs.finish_requested:
            return "asked to finish after the match"
        goal = self.money_goal()
        money = self.monkey_money() if goal else None
        if goal and money is not None and money >= goal:
            return f"monkey money goal of {goal:,} reached"
        goals = self.cfg.get("insta_goals")
        instas = self.game.insta_monkeys() if goals and hasattr(self.game, "insta_monkeys") else None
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
        if hasattr(self.game, "auto_start") and self.game.auto_start() is False:
            raise RuntimeError("Auto start is off. Turn it on in a match's escape menu, or rounds will not follow on.")
        for entry in self.rotation:
            ui.detail(self.forecast(entry["tower"]))
        if self.money_forecast():
            ui.detail(self.money_forecast())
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
                (ui.ok if result == "victory" else ui.warn)(f"match {self.count}: {result}")
                if result in ("timeout", "stuck"):
                    path = inputs.snapshot(settings.home() / "screenshots", result)
                    what = "never ended" if result == "timeout" else "stopped moving"
                    ui.error(f"Match {what}. Stopping so the bot does not click blind. Screenshot: {path}")
                    return
                defeats = defeats + 1 if result == "defeat" else 0
                if defeats >= DEFEATS_IN_A_ROW:
                    path = inputs.snapshot(settings.home() / "screenshots", "defeats")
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
            if before is not None and now is not None and now != before:
                gained.append(f"{tower} {now - before:+,} (now {now:,})")
        if gained:
            parts.append("XP: " + ", ".join(gained))
        money = self.monkey_money()
        if self.money_at_start is not None and money is not None and money != self.money_at_start:
            parts.append(f"monkey money {money - self.money_at_start:+,} (now {money:,})")
        if spent:
            parts.append(f"spent: {spent}")
        if self.level_ups:
            parts.append(f"{self.level_ups} level-ups")
        return ". ".join(parts)
