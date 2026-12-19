"""Proposes a strategy: which towers to buy, where, and in which round.

Works out how much health of each kind a round sends, and how much of it
the towers could take off while the bloons are in their range. When the
next round is more than they can handle, it buys what holds the most rounds
per dollar; cash that is not needed for that goes into farms that pay back.

An estimate, not a simulation: bloon spacing, slows, buffs, abilities and
heroes are left out. What it proposes has to be tested in Sandbox, and
`margins` makes it buy more for the rounds that leaked there. Pure.
"""

import math
from itertools import pairwise

from . import budget, camera, costs, damage, knowledge, terrain, towers

# Towers that shoot at what is in their range, the ones this can judge. The others need aiming or support something.
SHOOTERS = ("dart", "boomerang", "bomb", "tack", "ice", "sniper", "sub", "wizard", "super", "ninja", "alchemist",
            "druid", "mermonkey", "engineer")  # fmt: skip
ON_WATER = ("sub",)
MISJUDGED = {"FireAlternateWeaponModel"}  # attacks that take turns are added up, so the damage reads too high
UNSUPPORTED = ("sandbox", "double_hp_moabs", "reverse", "apopalypse")  # modes whose rounds or bloons are not known here

SPREAD_SECONDS = 8.0  # for how long a round's bloons keep coming past one place
ENOUGH = 3.0  # times as strong as needed is strong enough to stop buying
SAVE_ROUNDS = 8  # how far ahead it may save for something better
CROWD = 4  # bloons one shot is taken to hit at most, whatever its pierce
MARGIN = 1.5  # times the health of a round that the towers should be able to take off
SCATTER = 3.0  # world units a placed tower may lie off its spot, kept free around each
GRID_STEP = 8.0  # world units between the places tried for a tower
EVERYWHERE = 1000.0  # a range beyond this covers the whole map
MAX_TOWERS = 12
BUYS_PER_ROUND = 6
FARM_TIERS = ((0, 0, 0), (1, 0, 0), (2, 0, 0), (3, 0, 0))
PAYBACK = 1.5  # times its price a farm has to bring in before the last round


def demand(groups, bloons):
    """Return {(camo, immunity bits, blimp): {"health", "travel"}} of a round, everything inside the bloons included.

    "travel" is the health times speed, so that travel / health is the mean speed.
    """
    found = {}

    def add(bloon_id, count):
        bloon = bloons[bloon_id]
        entry = found.setdefault((bloon["camo"], bloon["properties"], bloon["moab"]), {"health": 0, "travel": 0})
        entry["health"] += bloon["health"] * count
        entry["travel"] += bloon["health"] * count * bloon["speed"]
        for child in bloon["children"]:
            add(child, count)

    for bloon_id, count in groups:
        if bloon_id in bloons:
            add(bloon_id, count)
    return found


def weapon_rate(entry, camo, immune, blimp):
    """Return the damage per second of one weapon (see damage.weapon) to one kind of bloon."""
    if camo and not entry["sees_camo"]:
        return 0.0
    hits = [hit for hit in entry["hits"] if not hit["immune"] & immune and hit["damage"] < damage.INSTANT]
    one = damage.single(hits, entry["shots_per_second"], "Moabs" if blimp else None)
    if blimp:
        return one
    crowd = damage.most(hits, entry["shots_per_second"])
    return one * CROWD if crowd is None else min(max(crowd, one), one * CROWD)


def roomy(footprint):
    """Return a round footprint with room for the scatter of its click; farms are placed exactly."""
    return {"radius": footprint["radius"] + SCATTER} if "radius" in footprint else footprint


class Ground:
    """Finds the place where a tower sees the most track."""

    def __init__(self, now):
        """Take the map as reader.Game.terrain() gives it."""
        self.now = now
        self.track = [
            (((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), math.dist(a, b))
            for track in now["tracks"]
            for a, b in pairwise(track)
        ]
        self.track = [(middle, length) for middle, length in self.track if terrain.ground_at(now["areas"], middle)]
        self.paths = max(len(now["tracks"]), 1)
        self.free, self.seen, self.ranked = {}, {}, {}

    def places(self, footprint, on):
        """Return the places where a tower of this size fits on the empty map."""
        key = (tuple(sorted(footprint.items())), on)
        if key not in self.free:
            (left, top), (right, bottom) = (
                camera.fraction_to_world(x, y) for x, y in zip(terrain.PLACE_X, terrain.PLACE_Y, strict=True)
            )
            lattice = [(left + i * GRID_STEP, top + j * GRID_STEP)
                       for i in range(int((right - left) / GRID_STEP) + 1)
                       for j in range(int((bottom - top) / GRID_STEP) + 1)]  # fmt: skip
            self.free[key] = [spot for spot in lattice if terrain.fits(self.now, spot, footprint, on=on)]
        return self.free[key]

    def coverage(self, position, reach, through_walls=False):
        """Return the length of track a bloon walks in sight of `position`, the mean over the paths in use."""
        key = (position, reach, through_walls)
        if key not in self.seen:
            self.seen[key] = sum(
                length
                for middle, length in self.track
                if math.dist(middle, position) <= reach
                and (through_walls or terrain.sees(self.now, position, middle))
            ) / self.paths  # fmt: skip
        return self.seen[key]

    def best(self, build, taken):
        """Return the free place where `build` (see Maker.build) covers the most track, or None."""
        size, reach, through = build["footprint"], build["reach"], build["through_walls"]
        key = (tuple(sorted(size.items())), build["on"], reach, through)
        if key not in self.ranked:
            # What sees everything from anywhere stands far off, and leaves the track to the others.
            places = self.places(size, build["on"])
            self.ranked[key] = (
                sorted(places, key=lambda spot: -terrain.to_track(self.now, spot))
                if reach > EVERYWHERE
                else sorted(places, key=lambda spot: -self.coverage(spot, reach, through))
            )
        for spot in self.ranked[key]:
            if not any(terrain.overlap(spot, size, *other) for other in taken):
                return spot
        return None


class Maker:
    """Builds up a defence round by round."""

    def __init__(self, numbers, rounds, bloons, now, model, footprint, margins=None, kinds=SHOOTERS):
        """Take everything about the match.

        numbers    (setup, effects, income, tables, locked) as budget.Walk takes them
        rounds     the round set, [[(bloon id, count)]]
        bloons     reader.Game.bloon_models(base=True)
        now        reader.Game.terrain()
        model      function from a tower's name to its model tree or None
        footprint  function from a model tree to its footprint or None
        margins    {round: factor} to raise MARGIN by for that round
        """
        self.setup, self.effects, self.income, self.tables, self.locked = numbers
        self.model, self.footprint = model, footprint
        self.ground, self.now = Ground(now), now
        self.margins = margins or {}
        self.kinds = [kind for kind in kinds if towers.game_id(kind) not in self.setup["locked"]]
        self.demands = {number: demand(rounds[number - 1], bloons) for number in self.income}
        self.last = max(self.income)
        self.cash, self.round = self.setup["cash"], self.setup["first"]
        self.builds, self.used = {}, {}
        self.team = []  # {"id", "type", "tiers", "position", "build"}
        self.farms = []  # {"id", "tiers", "position"}
        self.buys = []  # {"round", "tower", "tiers" (None: placed), "cost"}
        self.gaps = []  # rounds it found no answer to
        self.slots = None  # free places for farms

    # -- what a tower does ----------------------------------------------------

    def build(self, kind, tiers):
        """Return what a tower of `kind` with `tiers` does, or None if it cannot be judged."""
        if (kind, tiers) not in self.builds:
            self.builds[kind, tiers] = self._build(kind, tiers)
        return self.builds[kind, tiers]

    def _build(self, kind, tiers):
        """Work out build() from the tower's model."""
        tree = self.model(towers.game_id(kind) + (f"-{''.join(map(str, tiers))}" if any(tiers) else ""))
        size = self.footprint(tree) if tree else None
        profile = damage.profile(tree) if tree else None
        if not size or not profile["weapons"] or MISJUDGED & set(profile["unmodelled"]):
            return None
        attacks = [node for node in damage.children(tree, "behaviors") if node["class"] in damage.ATTACKS]
        return {
            "weapons": profile["weapons"],
            "rates": {},  # kind of bloon -> damage per second, filled in as asked
            "footprint": size,
            "on": ("water",) if kind in ON_WATER else terrain.LAND,
            "reach": max(node["values"].get("range") or 0 for node in attacks),
            "through_walls": bool(tree["values"].get("ignoreBlockers"))
            or any(node["values"].get("attackThroughWalls") for node in attacks),
        }

    def power(self, build, position, kind, speed):
        """Return the health a tower can take off one kind of bloon as it passes at `speed`."""
        reach = build["reach"]
        seen = self.ground.coverage(position, min(reach, EVERYWHERE), build["through_walls"] or reach > EVERYWHERE)
        if not seen:
            return 0.0
        if kind not in build["rates"]:
            build["rates"][kind] = sum(weapon_rate(entry, *kind) for entry in build["weapons"])
        return build["rates"][kind] * (SPREAD_SECONDS + seen / speed)

    def margin(self, number):
        """Return how many times a round's health the defence needs."""
        return MARGIN * self.margins.get(number, 1.0)

    def strength(self, number, team):
        """Return how well `team` handles round `number`: 1 or more is enough.

        Each kind of bloon needs an answer of its own, and the whole round
        needs the time of all towers: the shares of their power that each
        kind takes up are added together.
        """
        load = 0.0
        for kind, need in self.demands[number].items():
            speed = max(need["travel"] / need["health"], 1.0) * self.setup["speed"]
            power = sum(self.power(tower["build"], tower["position"], kind, speed) for tower in team)
            if not power:
                return 0.0
            load += need["health"] / power
        return 1 / (load * self.margin(number)) if load else math.inf

    def holds_until(self, team, number):
        """Return the first round from `number` on that `team` is too weak for; last + 1 if none is."""
        while number <= self.last and self.strength(number, team) >= 1:
            number += 1
        return number

    # -- what can be bought ---------------------------------------------------

    def price(self, kind, tiers, start=None):
        """Return what a new tower with `tiers` costs, or raising one from `start`; None if it is locked."""
        tower_id = towers.game_id(kind)
        table = self.tables.get(tower_id)
        if table is None:
            return None
        upgrades = costs.upgrade_total(
            costs.after_discounts(table, tower_id, self.effects), tiers, start or (0, 0, 0), self.locked
        )
        if upgrades is None or start is not None:
            return upgrades
        return upgrades + knowledge.tower_price(table["tower"], tower_id, self.effects, self.used)

    def taken(self):
        """Return [(position, footprint)] of everything that stands."""
        return [(tower["position"], tower["size"]) for tower in [*self.team, *self.farms]]

    def allowed(self, kind, tiers, but=None):
        """Tell whether the game lets this tower have `tiers`: there is one of each tier 5 in a match."""
        top = [tier == costs.TOP_TIER for tier in tiers]
        return not any(
            mine and other["tiers"][path] == costs.TOP_TIER
            for other in self.team
            if other["type"] == kind and other["id"] != but
            for path, mine in enumerate(top)
        )

    def options(self, limit):
        """Return every buy up to `limit` as {"cost", "team" (after it), "tower" (the new or raised one), "start"}."""
        found, taken = [], self.taken()
        for kind in self.kinds if len(self.team) < MAX_TOWERS else ():
            for tiers in costs.permutations():
                cost = self.price(kind, tiers)
                if cost is None or cost > limit or not self.build(kind, tiers) or not self.allowed(kind, tiers):
                    continue
                build = self.build(kind, tiers)
                position = self.ground.best(build, taken)
                if position:
                    count = sum(tower["type"] == kind for tower in self.team) + 1
                    tower = {"id": f"{kind}{count}", "type": kind, "tiers": tiers, "position": position,
                             "build": build, "size": roomy(build["footprint"])}  # fmt: skip
                    found.append({"cost": cost, "team": [*self.team, tower], "tower": tower, "start": None})
        for index, old in enumerate(self.team):
            for tiers in costs.permutations(old["tiers"]):
                cost = self.price(old["type"], tiers, old["tiers"])
                if not cost or cost > limit or not self.build(old["type"], tiers):
                    continue
                if not self.allowed(old["type"], tiers, old["id"]):
                    continue
                tower = {**old, "tiers": tiers, "build": self.build(old["type"], tiers)}
                team = [*self.team[:index], tower, *self.team[index + 1 :]]
                found.append({"cost": cost, "team": team, "tower": tower, "start": old["tiers"]})
        return found

    def answer(self, number, limit):
        """Return the buy for `limit` that holds the most rounds from `number` on per dollar, or None.

        If none holds round `number`, the one that brings it nearest.
        """
        best, best_score = None, (0, self.strength(number, self.team))
        for option in self.options(limit):
            now = self.strength(number, option["team"])
            score = (1, (self.holds_until(option["team"], number) - number) / option["cost"]) if now >= 1 else (0, now)
            if score > best_score:
                best, best_score = option, score
        return best

    def buy(self, option):
        """Take an option."""
        tower = option["tower"]
        self.team, self.cash = option["team"], self.cash - option["cost"]
        if option["start"] is None:
            knowledge.spend_charges(self.effects, towers.game_id(tower["type"]), self.used)
        self.record(tower, option["start"] is None, option["cost"])

    def record(self, tower, is_new, cost):
        """Keep a buy for the strategy's steps."""
        self.buys.append({"round": self.round, "tower": tower["id"], "new": is_new, "tiers": tower["tiers"],
                          "cost": cost})  # fmt: skip

    # -- farms ----------------------------------------------------------------

    def farm_cash(self, tiers):
        """Return what a farm with `tiers` brings per round."""
        tree = self.model(budget.FARM + (f"-{''.join(map(str, tiers))}" if any(tiers) else ""))
        return budget.farm_income(tree)[0] * self.setup["income"] if tree else 0

    def earnings(self):
        """Return what all farms bring per round."""
        return round(sum(self.farm_cash(farm["tiers"]) for farm in self.farms))

    def farm_places(self):
        """Return the free places for farms, side by side."""
        if self.slots is None:
            tree = self.model(budget.FARM)
            size = self.footprint(tree) if tree else None
            grid = terrain.farm_grid(self.now, size, self.taken()) if size and "width" in size else None
            self.slots = [(spot, size) for spot in grid["around"]] if grid else []
        return [(spot, size) for spot, size in self.slots
                if not any(terrain.overlap(spot, size, *other) for other in self.taken())]  # fmt: skip

    def invest(self, spare):
        """Put up to `spare` into the farm that pays back soonest. Return whether one was bought."""
        if budget.FARM in self.setup["locked"] or not self.setup["income"]:
            return False
        choices, places = [], self.farm_places()
        if places:
            farm = {"id": f"farm{len(self.farms) + 1}", "position": places[0][0], "size": places[0][1]}
            for tiers in FARM_TIERS:
                choices.append((farm, tiers, self.price("farm", tiers), self.farm_cash(tiers), True))
        for farm in self.farms:
            for tiers in FARM_TIERS:
                if tiers > farm["tiers"]:
                    more = self.farm_cash(tiers) - self.farm_cash(farm["tiers"])
                    choices.append((farm, tiers, self.price("farm", tiers, farm["tiers"]), more, False))
        left = self.last - self.round + 1
        choices = [c for c in choices if c[2] and c[2] <= spare and c[3] * left >= c[2] * PAYBACK]
        if not choices:
            return False
        farm, tiers, cost, _, is_new = min(choices, key=lambda choice: choice[2] / choice[3])
        farm["tiers"] = tiers
        if is_new:
            self.farms.append(farm)
            knowledge.spend_charges(self.effects, budget.FARM, self.used)
        self.cash -= cost
        self.record(farm, is_new, cost)
        return True

    def farms_pay(self):
        """Tell whether a farm bought now would still pay back."""
        cost, left = self.price("farm", FARM_TIERS[0]), self.last - self.round + 1
        open_to = budget.FARM not in self.setup["locked"] and (self.farm_places() or self.farms)
        return bool(open_to and cost and self.farm_cash(FARM_TIERS[0]) * left >= cost * PAYBACK)

    def reinforce(self, spare):
        """Put up to `spare` into the weakest round ahead, once farms no longer pay. Return whether it did."""
        if self.farms_pay():
            return False
        weakest = min(range(self.round, self.last + 1), key=lambda number: self.strength(number, self.team))
        before = self.strength(weakest, self.team)
        if before >= ENOUGH:
            return False
        until = min(self.round + SAVE_ROUNDS, weakest)
        coming = sum(self.income[number] + self.earnings() for number in range(self.round, until))
        gains = []
        for index, option in enumerate(self.options(spare + coming)):
            gained = min(self.strength(weakest, option["team"]), ENOUGH) - before
            gains.append((gained / math.sqrt(option["cost"]), index, option))
        gain, _, option = max(gains, default=(0, 0, None))
        if gain <= 0 or option["cost"] > spare:
            return False  # worth saving for
        self.buy(option)
        return True

    def spare(self):
        """Return the cash that can be missed: what is left after paying for the next weak round in time."""
        weak = self.holds_until(self.team, self.round)
        if weak > self.last:
            return self.cash
        coming = sum(self.income[number] for number in range(self.round, weak)) + self.earnings() * (weak - self.round)
        option = self.answer(weak, self.cash + coming)
        return min(self.cash, self.cash + coming - option["cost"]) if option else 0

    # -- the whole match ------------------------------------------------------

    def make(self):
        """Plan every round. Return {"towers", "steps", "places", "gaps", "buys", "cash_left"}."""
        for number in sorted(self.income):
            self.round = number
            for _ in range(BUYS_PER_ROUND):
                if self.strength(self.round, self.team) >= 1:
                    break
                option = self.answer(self.round, self.cash)
                if option is None:
                    break
                self.buy(option)
            if self.strength(self.round, self.team) < 1:
                self.gaps.append(self.round)
            else:
                while (spare := self.spare()) > 0 and (self.invest(spare) or self.reinforce(spare)):
                    pass
            self.cash += self.income[self.round] + self.earnings()
        return {
            "towers": {tower["id"]: {"type": tower.get("type", "farm"), "upgrades": "-".join(map(str, tower["tiers"]))}
                       for tower in [*self.team, *self.farms]},
            "steps": self.steps(),
            "places": {tower["id"]: tower["position"] for tower in [*self.team, *self.farms]},
            "gaps": self.gaps,
            "buys": self.buys,
            "cash_left": self.cash,
        }  # fmt: skip

    def steps(self):
        """Return the buys as strategy steps."""
        found, number = [], self.setup["first"]
        started = False
        for buy in self.buys:
            if buy["round"] > number:
                if not started:
                    found.append({"do": "start"})
                    started = True
                number = buy["round"]
                found.append({"do": "wait", "round": number})
            if buy["new"]:
                exact = {"exact": True} if buy["tower"].startswith("farm") else {}  # they stand side by side
                found.append({"do": "place", "tower": buy["tower"], **exact})
            if any(buy["tiers"]):
                found.append({"do": "upgrade", "tower": buy["tower"], "to": "-".join(map(str, buy["tiers"]))})
        if not started:
            found.append({"do": "start"})
        return [*found, {"do": "wait", "until": "end"}]
