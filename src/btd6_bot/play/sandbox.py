"""Testing a strategy in Sandbox: build what it has by a round, send that round, and see what gets through.

A round can be tested without playing the ones before it. Only the defence
is tested: Sandbox has cash to spare, so nothing here says whether a
strategy could pay for its towers in time. Every click is confirmed in
memory, and nothing is sent outside a Sandbox match.
"""

import time

from ..core import ui
from ..human import inputs
from ..rules import maps, towers, trials
from .actions import read_game

SANDBOX = "Sandbox"
BUILDS = ("place", "upgrade", "buy", "target", "sell", "remove")  # steps that change the defence
# Steps that cannot be tested, and why.
LEFT_OUT = {
    "spend": "spends all the cash there is, and Sandbox has millions",
    "free": "is left to chance",
}
INFO_PAGE = "TowerUpgradesUI"  # the page about a tower's upgrades; Escape closes it
STARTS = 3  # tries to get a round going
TRIES = 2  # for each click on the panel
REACT_SECONDS = 2.0  # how long the game may take to answer one
ROUND_SECONDS = 300  # a round still running after this long is given up on
POLL = 0.25  # seconds between looks at a running round
PANEL_DELAY = 0.4  # while the panel slides in or out


def plan_rounds(strategy, first, last):
    """Return ([(steps to take, rounds to send after them)], notes) to test `strategy` on `first` to `last`.

    A `wait` for round N means that all rounds below N are met with what
    stands by then. Waiting for cash says nothing about the round, so what
    comes after it counts as built at once, which is noted.
    """
    parts, building, notes, number = [], [], [], first
    for step in strategy.flat_steps():
        kind = step["do"]
        if kind in BUILDS or (kind == "ability" and step.get("repeat")):
            building.append({name: value for name, value in step.items() if name != "cash"})
        elif kind == "wait" and "round" in step:
            rounds = list(range(number, min(step["round"], last + 1)))
            if rounds:
                parts.append((building, rounds))
                building, number = [], rounds[-1] + 1
        elif kind == "wait" and "cash" in step:
            notes.append(f"waiting for ${step['cash']:,} is not tested: what follows is built at once")
        elif kind in LEFT_OUT:
            notes.append(f"'{kind}' is left out: it {LEFT_OUT[kind]}")
    if number <= last:
        parts.append((building, list(range(number, last + 1))))
    return parts, list(dict.fromkeys(notes))


class Sandbox:
    """Drives the round controls of a loaded Sandbox match."""

    def __init__(self, game):
        """Take a reader.Game. Raise RuntimeError unless a Sandbox match is loaded."""
        self.game = game
        info = game.match_info()
        if not info or info["mode"] != SANDBOX:
            raise RuntimeError("This needs a Sandbox match.")

    @staticmethod
    def settled(check, seconds=REACT_SECONDS):
        """Poll `check()` until it is true or `seconds` are over; return its last value."""
        end = time.perf_counter() + seconds
        while not (found := check()) and time.perf_counter() < end:
            inputs.sleep(POLL, exact=True)
        return found

    def state(self):
        """Return game.state(), or raise if the match is gone."""
        found = self.settled(self.game.state)
        if found is None:
            raise RuntimeError("Lost track of the Sandbox match.")
        return found

    def clear(self, actions):
        """Close a tower's info page and deselect the tower, which would lie over the round controls."""
        self.close_page()
        if actions.tower_selected():
            actions.deselect()

    def close_page(self):
        """Close a tower's info page; raise if any other screen is open over the match."""
        for _ in range(TRIES):
            if self.screen() == INFO_PAGE:
                inputs.press("esc")
                self.settled(lambda: self.screen() is None)
        if self.screen() is not None:
            raise RuntimeError(f"The screen {self.screen()} is open over the match.")

    def screen(self):
        """Return the name of the screen over the match, or None."""
        return (read_game(self.game, "menu") or {}).get("name")

    def show_panel(self, wanted):
        """Open or close the bloon panel, which holds the round controls."""
        for _ in range(TRIES):
            if read_game(self.game, "bloon_panel") is wanted:
                return
            inputs.click(maps.SANDBOX_PANEL, PANEL_DELAY)
            if self.settled(lambda: read_game(self.game, "bloon_panel") is wanted):
                return
        raise RuntimeError(f"The bloon panel did not {'open' if wanted else 'close'}.")

    def set_round(self, number):
        """Type `number` into the panel's round field."""
        for _ in range(TRIES):
            inputs.click(maps.SANDBOX_ROUND)
            for digit in str(number):
                inputs.press(digit)
            inputs.press("enter")
            if self.settled(lambda: self.state()["round"] == number - 1):  # the round before counts as done
                return
        raise RuntimeError(f"The round could not be set to {number}.")

    def begin(self, number, actions):
        """Start round `number`, beginning anew if something gets in the way, such as a click that selects a tower."""
        for attempt in range(STARTS):
            self.clear(actions)
            try:
                self.show_panel(True)
                self.start_round(number)
                return
            except RuntimeError:
                if attempt + 1 == STARTS:
                    raise

    def start_round(self, number):
        """Send round `number` and see it start."""
        self.set_round(number)
        for _ in range(TRIES):
            inputs.click(maps.SANDBOX_SEND, 0)
            if self.settled(lambda: self.state()["round_running"] or self.state()["round"] == number):
                break
        shown = self.state()["round"]
        if shown != number:
            raise RuntimeError(f"Round {number} did not start; the game shows {shown}.")

    def speed_up(self):
        """Turn fast-forward on, which the game then remembers. Only while a round runs: else the key sends one."""
        if read_game(self.game, "fast_forward") is False and self.state()["round_running"]:
            inputs.press(towers.key("start"))
            self.settled(lambda: read_game(self.game, "fast_forward") is not False)

    def play_round(self, number, actions, during=None):
        """Send round `number` and watch it to its end; call `during(state)` at every look.

        Returns {"round", "lives_lost", "seconds", "damage" ({tower type:
        done in this round}), "finished"}.
        """
        before, trial = self.damage(), trials.Trial()
        trial.look(self.state())
        self.begin(number, actions)
        started = time.perf_counter()
        self.speed_up()
        while time.perf_counter() - started < ROUND_SECONDS:
            state = self.state()
            trial.look(state)
            if not state["round_running"]:
                break
            if during:
                during(state)
            inputs.sleep(POLL, exact=True)
        after = self.damage()
        done = {}
        for tower_id, (base, total) in after.items():
            done[base] = done.get(base, 0) + round(total - before.get(tower_id, (base, 0))[1])
        return {
            "round": number,
            "lives_lost": trial.report()["lives_lost"],
            "seconds": round(time.perf_counter() - started, 1),
            "damage": {base: amount for base, amount in sorted(done.items(), key=lambda item: -item[1]) if amount},
            "finished": not self.state()["round_running"],
        }

    def damage(self):
        """Return {tower id: (tower type, damage done so far)}."""
        trial = trials.Trial()
        trial.look_at_towers(read_game(self.game, "towers"), read_game(self.game, "tower_stats"))
        return trial.damage


def test(game, runner, first, last, most_leaks=None):
    """Test the strategy of `runner` on rounds `first` to `last`. Return what happened.

    {"strategy", "rounds" (see Sandbox.play_round), "leaks" ([round]),
    "holds_to" (the last round before anything got through, None if the
    first one leaked), "notes"}. A round that never ends, or cannot be
    started, stops the test; what was found until then is kept. So do
    `most_leaks` rounds that leaked.
    """
    sandbox = Sandbox(game)
    if game.towers():
        raise RuntimeError("There are towers on the map already. Start from an empty Sandbox match.")
    parts, notes = plan_rounds(runner.strategy, first, last)
    rows = []
    for note in notes:
        ui.warn(note)
    try:
        for steps, numbers in parts:
            sandbox.clear(runner.actions)
            if steps:
                sandbox.show_panel(False)  # the shop's keys need the shop
            for step in steps:
                runner.do(step)
            for number in numbers:
                row = sandbox.play_round(number, runner.actions, runner.use_repeated)
                rows.append(row)
                lost = row["lives_lost"]
                (ui.warn if lost else ui.ok)(f"round {number}: {f'{lost:,} lives lost' if lost else 'held'}")
                if not row["finished"]:
                    raise RuntimeError(f"Round {number} did not end.")
                if most_leaks and sum(bool(one["lives_lost"]) for one in rows) >= most_leaks:
                    raise RuntimeError(f"{most_leaks} rounds leaked.")
    except RuntimeError as problem:
        if not rows:
            raise
        notes.append(f"stopped early: {problem}")
    leaks = [row["round"] for row in rows if row["lives_lost"]]
    clean = [row["round"] for row in rows if row["finished"] and (not leaks or row["round"] < leaks[0])]
    return {
        "strategy": runner.strategy.key,
        "rounds": rows,
        "leaks": leaks,
        "holds_to": clean[-1] if clean else None,
        "notes": notes,
    }
