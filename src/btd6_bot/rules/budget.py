"""Whether a strategy can pay for its steps in time: a walk through its steps with the cash each round brings.

Counts what rounds and banana farms pay, what villages take off, what sold
towers bring back and what obstacles cost. Pure: the caller brings the
game's numbers, see `Walk`.
"""

from . import costs, damage, discounts, knowledge, towers

FARM = "BananaFarm"
VILLAGE = "MonkeyVillage"


def starting_bonus(effects):
    """Return the starting cash that knowledge adds."""
    return round(sum(effect.get("addition") or 0 for effect in effects if effect["kind"] == "StartingCash"))


def farm_income(tree):
    """Return (cash per round, whether it goes to a bank) of the farm of model `tree`, every banana picked up."""
    nodes = list(damage.walk(tree))

    def total(kind, value):
        return sum(node["values"].get(value) or 0 for node in nodes if node["class"] == kind)

    bananas = total("EmissionsPerRoundFilterModel", "count")
    worth = total("CashModel", "minimum") * (1 + total("CashModel", "bonusMultiplier"))
    return bananas * worth + total("PerRoundCashBonusTowerModel", "cashPerRound"), bool(total("BankModel", "capacity"))


def zones_of(tree, name, position):
    """Return the discount zones of a village of model `tree` at `position`, as discounts.share_at takes them."""
    return [
        {
            "tower": name,
            "position": position,
            "range": tree["values"]["range"],
            "discount": node["values"]["discountMultiplier"],
            "stack": node["values"]["stackName"],
            "stack_limit": node["values"]["stackLimit"],
            "highest_tier": node["values"]["tierCap"],
        }
        for node in damage.walk(tree)
        if node["class"] == "DiscountZoneModel"
    ]


class Walk:
    """Steps through a strategy, keeping the round and the cash."""

    def __init__(self, declared, tables, effects, setup, income, model, places=None, obstacles=None, locked=()):
        """Take a strategy's towers and the numbers of its match.

        tables      price tables by tower id, at the match's prices before knowledge
        setup       what the mode sets, see modes.setup_of; its "cash" includes knowledge
        income      {round: cash the round pays}
        model       function from a tower's name, such as "BananaFarm-200", to its model tree or None
        places      {tower: (x, y) in world units}, for the villages' reach
        obstacles   {name: {"cost", "cost_step"}} of the map's obstacles
        """
        self.declared, self.tables, self.effects, self.setup = declared, tables, effects, setup
        self.cash, self.income, self.round = round(setup["cash"]), income, setup["first"]
        self.model, self.places, self.obstacles = model, places or {}, obstacles or {}
        self.locked = locked
        self.used = {}  # knowledge name -> discounts used up
        self.tiers = {}  # tower -> what it has, once placed
        self.paid = {}  # tower -> cash spent on it
        self.farms = {}  # farm -> cash per round
        self.zones = {}  # village -> its discount zones
        self.removed = 0  # obstacles so far; some get dearer with each
        self.bought, self.problems, self.notes = [], [], []

    def tower_id(self, name):
        """Return the game id of a declared tower."""
        return towers.game_id(self.declared[name]["type"])

    def share(self, name, tier=0):
        """Return what villages take off for a declared tower, to place it or for an upgrade to `tier`."""
        if name not in self.places:
            return 0.0
        zones = [zone for found in self.zones.values() for zone in found]
        return discounts.share_at(zones, self.places[name], tier, name)

    def look_up(self, name):
        """Work out the income or the discounts of a farm or village after it changed."""
        tower_id = self.tower_id(name)
        if tower_id not in (FARM, VILLAGE):
            return
        tiers = self.tiers[name]
        tree = self.model(tower_id + (f"-{''.join(map(str, tiers))}" if any(tiers) else ""))
        if tree is None:
            self.note(f"the model of {name} cannot be read, so what it brings is not counted")
        elif tower_id == VILLAGE:
            if name in self.places:
                self.zones[name] = zones_of(tree, name, self.places[name])
        else:
            cash, banked = farm_income(tree)
            self.farms[name] = 0 if banked else cash * self.setup["income"]
            if banked:
                self.note("what banks hold is not counted: the bot does not empty them")

    def round_cash(self, number):
        """Return what round `number` brings with the farms that stand now."""
        return self.income[number] + round(sum(self.farms.values()))

    def advance(self, done):
        """Play rounds until `done()`, or until none is left. Return whether it came true."""
        while not done():
            if self.round not in self.income:
                return False
            self.cash += self.round_cash(self.round)
            self.round += 1
        return True

    def affordable_at(self, cost):
        """Return the first round that starts with `cost` if nothing else is bought, or None."""
        cash, number = self.cash, self.round
        while cash < cost:
            if number not in self.income:
                return None
            cash += self.round_cash(number)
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
        tower_id = self.tower_id(name)
        if tower_id in self.setup["locked"]:
            self.refuse(name)
            return
        price = knowledge.tower_price(
            self.tables[tower_id]["tower"], tower_id, self.effects, self.used, self.share(name)
        )
        if self.pay(name, price):
            knowledge.spend_charges(self.effects, tower_id, self.used)
            self.tiers[name], self.paid[name] = (0, 0, 0), price
            self.look_up(name)

    def refuse(self, what):
        """Note something that cannot be bought at any price."""
        self.problems.append({"what": what, "round": self.round, "cost": None, "cash": self.cash,
                              "affordable_at": None})  # fmt: skip

    def upgrade(self, name, target):
        """Raise a placed tower to `target`, such as "0-3-2"."""
        if name not in self.tiers:
            return
        tower_id = self.tower_id(name)
        goal = tuple(max(have, int(want)) for have, want in zip(self.tiers[name], target.split("-"), strict=True))
        table = costs.after_discounts(self.tables[tower_id], tower_id, self.effects, self.share(name, 1))
        cost = costs.upgrade_total(table, goal, self.tiers[name], self.locked)
        what = f"{name} {'-'.join(map(str, goal))}"
        if cost is None:
            self.refuse(what)
        elif cost and self.pay(what, cost):
            self.tiers[name] = goal
            self.paid[name] += cost
            self.look_up(name)

    def sell(self, name):
        """Sell a placed tower."""
        if name not in self.tiers:
            return
        self.cash += round(self.paid.pop(name) * self.setup["sell"])
        for kept in (self.tiers, self.farms, self.zones):
            kept.pop(name, None)

    def remove(self, step):
        """Pay for an obstacle."""
        known = self.obstacles.get(step.get("obstacle"))
        if known is None:
            self.note("an obstacle has no known price, so it is not counted: open the map once to read it")
        elif self.pay(f"removing {step['obstacle']}", round(known["cost"] + known["cost_step"] * self.removed)):
            self.removed += 1

    def note(self, text):
        """Keep a remark once."""
        if text not in self.notes:
            self.notes.append(text)

    def take(self, step):
        """Take one step."""
        kind = step["do"]
        if kind == "wait" and "round" in step:
            self.advance(lambda: self.round >= step["round"])
        elif kind in ("wait", "remove") and "cash" in step and not self.advance(lambda: self.cash >= step["cash"]):
            self.problems.append({"what": f"waiting for ${step['cash']:,}", "round": self.round,
                                  "cost": step["cash"], "cash": self.cash, "affordable_at": None})  # fmt: skip
        if kind in ("place", "buy"):
            self.place(step["tower"])
        if kind in ("buy", "upgrade"):
            self.upgrade(step["tower"], step.get("to", self.declared[step["tower"]]["upgrades"]))
        elif kind == "sell":
            self.sell(step["tower"])
        elif kind == "remove":
            self.remove(step)
        elif kind == "spend":
            self.note(f"spend is taken to use up all the cash: ${self.cash:,} in round {self.round}")
            self.cash = 0


def check(steps, walk):
    """Take `steps` in order with a fresh Walk. Return {"bought", "problems", "notes", "cash_left", "round"}.

    "bought" is [{"what", "round", "cost", "left"}]. "problems" is [{"what",
    "round", "cost" (None for what is locked), "cash", "affordable_at"}]:
    what could not be paid for when its turn came, and the round it could
    be bought in if nothing else were. What is not bought stays unbought,
    as it would in a match.
    """
    for step in steps:
        walk.take(step)
    return {"bought": walk.bought, "problems": walk.problems, "notes": walk.notes, "cash_left": walk.cash,
            "round": walk.round}  # fmt: skip
