"""What is happening in a match, worked out from looks at it: damage per second, income, bananas and tower XP.

Each look is a plain dict of what the readers returned at one moment:

    {"seconds": match seconds, "state", "towers", "stats", "bananas"}

Match seconds run faster than real ones in fast-forward and stop while the
game is paused, so rates mean the same at any speed. Everything is pure.
"""

from collections import deque

from . import knowledge, rounds

WINDOW = 10.0  # match seconds that "now" rates are measured over
AHEAD = 20  # rounds looked ahead for what the defence cannot handle
ANSWERS = ("camo", "lead", "purple", "camo_lead")  # traits worth a warning
XP_PERKS = {"EliteMilitaryTraining": "military", "SelfTaughtHeroes": "heroes"}  # the others count for every tower
MILITARY = {"SniperMonkey", "MonkeySub", "MonkeyBuccaneer", "MonkeyAce", "HeliPilot", "MortarMonkey", "DartlingGunner"}


def xp_factor(effects, base):
    """Return what knowledge multiplies the XP of tower type `base` by."""
    factor = 1.0
    for effect in effects:
        group = XP_PERKS.get(effect["knowledge"])
        if effect["kind"] == "TowerXp" and (group is None or (group == "military" and base in MILITARY)):
            factor *= 1 + effect["multiplier"]
    return factor


def xp_shares(towers):
    """Return {tower type: share of the XP}, by the cash spent on each. Heroes take none."""
    spent = {}
    for tower in towers:
        if not tower["is_hero"]:
            spent[tower["base"]] = spent.get(tower["base"], 0) + tower["worth"]
    total = sum(spent.values())
    return {base: worth / total for base, worth in spent.items()} if total else {}


def gaps(rows, handled):
    """Return {trait: first round} of what `rows` (see needs.by_round) bring and `handled` does not cover."""
    found = {}
    for row in rows:
        for trait in row["traits"]:
            if trait in ANSWERS and trait not in handled:
                found.setdefault(trait, row["round"])
    return found


class Meter:
    """Adds up looks at one match. A new match needs a new Meter (see `same_match`)."""

    def __init__(self, map_category="beginner", effects=()):
        """Take the map's difficulty category and the player's active knowledge effects."""
        self.category = map_category
        self.effects = effects
        self.looks = deque()  # the looks of the last WINDOW seconds, and one before
        self.first = None
        self.met = {}  # tower id -> the first look it was in
        self.income = deque()  # (match seconds, cash that came in)
        self.earned = 0  # all cash that came in while watching
        self.bananas = {}  # id -> the last sight of a banana still on the ground
        self.made = deque()  # (match seconds, cash) of each banana that appeared
        self.lost = 0  # cash in bananas that ran out
        self.counted = 0  # the last round whose XP was shared out
        self.xp = {}  # tower type -> XP of the rounds that ended while watching

    def same_match(self, look):
        """Tell whether `look` can belong to this match: time and rounds only go up."""
        if not self.looks:
            return True
        last = self.looks[-1]
        return look["seconds"] >= last["seconds"] and look["state"]["round"] >= last["state"]["round"]

    def add(self, look):
        """Take in the next look at the match."""
        now = look["seconds"]
        if self.looks:
            last = self.looks[-1]
            # Cash spent between two looks hides what came in between them, so income reads a little low.
            gained = look["state"]["cash"] - last["state"]["cash"]
            if gained > 0:
                self.income.append((now, gained))
                self.earned += gained
            for number in range(last["state"]["round"], look["state"]["round"]):
                self.end_round(number, last)
        self.see_bananas(look)
        self.first = self.first or look
        for tower_id in look["stats"] or {}:
            self.met.setdefault(tower_id, look)
        self.looks.append(look)
        while len(self.looks) > 2 and self.looks[1]["seconds"] <= now - WINDOW:
            self.looks.popleft()

    def end_round(self, number, look):
        """Share out the XP of round `number` among the towers of `look`, once."""
        if number <= self.counted:
            return
        self.counted = number
        xp = rounds.xp_for_round(number, look["state"]["end_round"] + 1, self.category)
        for base, share in xp_shares(look["towers"]).items():
            self.xp[base] = self.xp.get(base, 0) + xp * share * xp_factor(self.effects, base)

    def win(self):
        """Count the last round, which no later round shows the end of."""
        if self.looks:
            self.end_round(self.looks[-1]["state"]["round"], self.looks[-1])

    def see_bananas(self, look):
        """Count new bananas, and the ones that ran out. Bananas that cannot be read change nothing."""
        if look["bananas"] is None:
            return
        now, seen = look["seconds"], {banana["id"]: banana for banana in look["bananas"]}
        passed = now - self.looks[-1]["seconds"] if self.looks else 0
        for banana_id, banana in self.bananas.items():
            left = banana["seconds_left"]
            if banana_id not in seen and left is not None and left <= passed:
                self.lost += banana["cash"]
        if self.looks:
            self.made.extend((now, banana["cash"]) for key, banana in seen.items() if key not in self.bananas)
        self.bananas = seen

    def per_minute(self, events):
        """Return the cash per match minute in `events`, over the last minute watched."""
        now = self.looks[-1]["seconds"]
        while events and events[0][0] < now - 60:
            events.popleft()
        watched = min(now - self.first["seconds"], 60)
        return sum(cash for _, cash in events) * 60 / watched if watched > 0 else 0.0

    def rate(self, tower_id, key, since):
        """Return how fast total `key` of a tower grew since look `since`, or since it was placed, per match second."""
        now, met = self.looks[-1], self.met.get(tower_id, since)
        since = max(since, met, key=lambda look: look["seconds"])
        before, after = (since["stats"] or {}).get(tower_id), (now["stats"] or {}).get(tower_id)
        passed = now["seconds"] - since["seconds"]
        return (after[key] - before[key]) / passed if before and after and passed > 0 else 0.0

    def report(self):
        """Return the match as plain data, or None before the first look.

        {"round", "cash", "lives", "watched" (match seconds), "dps" (now),
        "income" and "bananas_made" (cash per match minute), "earned",
        "ground": {"count", "cash"}, "lost", "xp": {type: XP}, "towers":
        [{id, base, tiers, is_hero, dps, average_dps, damage, cash_earned}]
        by damage}.
        """
        if not self.looks:
            return None
        now = self.looks[-1]
        stats = now["stats"] or {}
        towers = [
            {
                **{key: tower[key] for key in ("id", "base", "tiers", "is_hero")},
                "dps": self.rate(tower["id"], "damage", self.looks[0]),
                "average_dps": self.rate(tower["id"], "damage", self.first),
                "damage": stats.get(tower["id"], {}).get("damage"),
                "cash_earned": stats.get(tower["id"], {}).get("cash_earned"),
            }
            for tower in now["towers"]
        ]
        return {
            "round": now["state"]["round"],
            "cash": now["state"]["cash"],
            "lives": now["state"]["lives"],
            "watched": now["seconds"] - self.first["seconds"],
            "dps": sum(tower["dps"] for tower in towers),
            "income": self.per_minute(self.income),
            "earned": self.earned,
            "bananas_made": self.per_minute(self.made),
            "ground": {"count": len(self.bananas), "cash": sum(b["cash"] for b in self.bananas.values())},
            "lost": self.lost,
            "xp": {base: round(xp) for base, xp in sorted(self.xp.items(), key=lambda item: -item[1])},
            "towers": sorted(towers, key=lambda tower: -(tower["damage"] or 0)),
        }


def active_xp_effects(info):
    """Return the knowledge effects on tower XP from reader.Game.knowledge()."""
    return [effect for effect in knowledge.active(info) if effect["kind"] == "TowerXp"]
