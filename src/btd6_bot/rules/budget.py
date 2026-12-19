"""Whether a strategy can pay for its steps in time: a walk through its steps with the cash each round brings.

Counts what rounds pay and nothing else, so the answer is careful: banana
farms, village discounts and sold towers would only add to it. Pure: the
caller brings the prices, the income and the knowledge.
"""

from . import costs, knowledge, towers

STARTING_CASH = 650  # on every difficulty; seen in the game on Easy
DEFLATION_CASH = 20_000  # all there is in that mode; seen in the game
# First round and last round by difficulty; a mode named here has its own.
ROUNDS = {"easy": (1, 40), "medium": (1, 60), "hard": (3, 80)}
MODE_ROUNDS = {"deflation": (31, 60), "impoppable": (6, 100), "chimps": (6, 100)}
NO_INCOME = ("deflation",)
HALF_INCOME = ("half_cash",)


def rounds_of(difficulty, mode):
    """Return (first round, last round) of a match."""
    return MODE_ROUNDS.get(mode) or ROUNDS[difficulty]


def starting_cash(mode, effects=()):
    """Return the cash a match starts with, knowledge included."""
    base = DEFLATION_CASH if mode == "deflation" else STARTING_CASH
    if mode in HALF_INCOME:
        base //= 2
    return base + round(sum(effect.get("addition") or 0 for effect in effects if effect["kind"] == "StartingCash"))


class Walk:
    """Steps through a strategy, keeping the round and the cash."""

    def __init__(self, declared, tables, effects, cash, income, first, locked=()):
        """Take the strategy's towers, price tables by tower id, and `income` as {round: cash}.

        The tables are those of the match's difficulty, before knowledge.
        """
        self.declared, self.tables, self.effects = declared, tables, effects
        self.cash, self.income, self.round = cash, income, first
        self.locked = locked
        self.used = {}  # knowledge name -> discounts used up
        self.tiers = {}  # tower -> what it has, once placed
        self.bought, self.problems, self.notes = [], [], []

    def advance(self, done):
        """Play rounds until `done()`, or until none is left. Return whether it came true."""
        while not done():
            if self.round not in self.income:
                return False
            self.cash += self.income[self.round]
            self.round += 1
        return True

    def affordable_at(self, cost):
        """Return the first round that starts with `cost` if nothing else is bought, or None."""
        cash, number = self.cash, self.round
        while cash < cost:
            if number not in self.income:
                return None
            cash += self.income[number]
            number += 1
        return number

    def pay(self, what, cost):
        """Buy `what` for `cost`, or note what is missing. Return whether it was bought."""
        if cost > self.cash:
            self.problems.append({"what": what, "round": self.round, "cost": cost, "cash": self.cash,
                                  "affordable_at": self.affordable_at(cost)})  # fmt: skip
            return False
        self.cash -= cost
        self.bought.append({"what": what, "round": self.round, "cost": cost, "left": self.cash})
        return True

    def place(self, name):
        """Place a declared tower."""
        kind = self.declared[name]["type"]
        tower_id = towers.game_id(kind)
        price = knowledge.tower_price(self.tables[tower_id]["tower"], tower_id, self.effects, self.used)
        if self.pay(name, price):
            knowledge.spend_charges(self.effects, tower_id, self.used)
            self.tiers[name] = (0, 0, 0)

    def upgrade(self, name, target):
        """Raise a placed tower to `target`, such as "0-3-2"."""
        if name not in self.tiers:
            return
        tower_id = towers.game_id(self.declared[name]["type"])
        goal = tuple(max(have, int(want)) for have, want in zip(self.tiers[name], target.split("-"), strict=True))
        table = costs.after_discounts(self.tables[tower_id], tower_id, self.effects)
        cost = costs.upgrade_total(table, goal, self.tiers[name], self.locked)
        what = f"{name} {'-'.join(map(str, goal))}"
        if cost is None:
            self.problems.append({"what": what, "round": self.round, "cost": None, "cash": self.cash,
                                  "affordable_at": None})  # fmt: skip
        elif cost and self.pay(what, cost):
            self.tiers[name] = goal

    def note(self, text):
        """Keep a remark once."""
        if text not in self.notes:
            self.notes.append(text)

    def take(self, step):
        """Take one step."""
        kind = step["do"]
        if kind in ("place", "buy"):
            self.place(step["tower"])
            if self.declared[step["tower"]]["type"] == "farm":
                self.note("what banana farms make is not counted")
        if kind in ("buy", "upgrade"):
            self.upgrade(step["tower"], step.get("to", self.declared[step["tower"]]["upgrades"]))
        elif kind == "wait" and "round" in step:
            self.advance(lambda: self.round >= step["round"])
        elif (kind == "wait" or (kind == "remove" and "cash" in step)) and "cash" in step:
            if not self.advance(lambda: self.cash >= step["cash"]):
                self.problems.append({"what": f"waiting for ${step['cash']:,}", "round": self.round,
                                      "cost": step["cash"], "cash": self.cash, "affordable_at": None})  # fmt: skip
        elif kind == "spend":
            self.note(f"spend is taken to use up all the cash: ${self.cash:,} in round {self.round}")
            self.cash = 0
        if kind == "remove":
            self.note("the price of removing obstacles is not counted")
        elif kind == "sell":
            self.note("the cash from sold towers is not counted")


def check(steps, declared, tables, effects, cash, income, first, locked=()):
    """Return {"bought", "problems", "notes", "cash_left", "round"} for a strategy's `steps`, in order.

    "bought" is [{"what", "round", "cost", "left"}]. "problems" is [{"what",
    "round", "cost" (None for an upgrade that is not unlocked), "cash",
    "affordable_at"}]: what could not be paid for when its turn came, and
    the round it could be bought in if nothing else were. What is not
    bought stays unbought, as it would in a match.
    """
    walk = Walk(declared, tables, effects, cash, income, first, locked)
    for step in steps:
        walk.take(step)
    return {"bought": walk.bought, "problems": walk.problems, "notes": walk.notes, "cash_left": walk.cash,
            "round": walk.round}  # fmt: skip
