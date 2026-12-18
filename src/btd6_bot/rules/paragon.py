"""Paragon degree calculator and account paragon progress.

A paragon's degree (1 to 100) comes from its power. Power is the sum of
four capped parts:

- extra tier 5 towers of the same type, beyond the three it is made from
- cash spent on other towers of that type (or paid in with the slider)
- pops by towers of that type, plus cash they earned (support towers)
- Geraldo's paragon power totems, which have no cap

The game keeps the divisors, the caps and the power each degree needs in
`GameModel.paragonDegreeDataModel`; `reader.Game.paragon_rules` reads them,
so a balance patch updates the calculator by itself. `DEFAULT_RULES` are
the RULES_VERSION values, used when the game is not running or reads wrong
(see `usable_rules`).

Everything here is pure.
"""

import bisect
import math

TOTEM_POWER = 2000  # per paragon power totem; not in the game's degree model
DEGREES = 100
DEGREE_100_POWER = 200_000  # the last degree breaks the formula below
# Power for degree d (2..99): (A d^3 + B d^2 + C d + D) / DIVISOR, from the wiki; the game rounds it.
DEGREE_FORMULA = (50, 5025, 168324, 843000)
DEGREE_DIVISOR = 600
PRICE_STEP = 5  # the game rounds paragon prices to this
RULES_VERSION = 57  # the game version DEFAULT_RULES come from

DEFAULT_RULES = {
    "max_pops": 125_000,
    "max_money": 80_000,
    "max_tier5": 50_000,
    "pops_per_power": 180.0,
    "money_divisor": 20_000.0,
    "tier5_power": 6000.0,
    "cash_earned_factor": 4.0,
    "paid_penalty": 0.05,
    "degrees": None,  # filled in below
}

# Difficulty price multipliers, applied to the Medium price.
DIFFICULTY = {"easy": 0.85, "medium": 1.0, "hard": 1.08, "impoppable": 1.2}


def default_degrees():
    """Return the power each degree needs (index 0 is degree 1), by the wiki's formula.

    The wiki floors; the game rounds, and this matches the game's own table.
    """
    a, b, c, d = DEGREE_FORMULA
    table = [0]
    for degree in range(2, DEGREES):
        table.append(round((a * degree**3 + b * degree**2 + c * degree + d) / DEGREE_DIVISOR))
    table.append(DEGREE_100_POWER)
    return table


DEFAULT_RULES["degrees"] = default_degrees()
POSITIVE_RULES = ("max_pops", "max_money", "max_tier5", "pops_per_power", "money_divisor", "cash_earned_factor")


def usable_rules(read):
    """Return the rules read from the game if they make sense, else DEFAULT_RULES.

    A read that went astray (a zero divisor, a short degree table) must not
    reach the arithmetic below.
    """
    if not read or len(read.get("degrees") or []) != DEGREES:
        return DEFAULT_RULES
    if any(not isinstance(read.get(key), int | float) or read[key] <= 0 for key in POSITIVE_RULES):
        return DEFAULT_RULES
    return read


def price(medium_cost, difficulty):
    """Return the paragon's price on `difficulty`, rounded like the game (to PRICE_STEP)."""
    if difficulty not in DIFFICULTY:
        raise ValueError(f"unknown difficulty '{difficulty}' ({', '.join(DIFFICULTY)})")
    return int(round(medium_cost * DIFFICULTY[difficulty] / PRICE_STEP) * PRICE_STEP)


def power(rules, cost, tier5s=0, spent=0, paid=0, pops=0, cash_earned=0, totems=0):
    """Return each part of a paragon's power and the total.

    `cost` is the paragon's price on the current difficulty. `tier5s`
    counts tier 5 towers beyond the three it is made from. `spent` is cash
    spent on other towers of the type, `paid` what the slider adds (it
    counts for less, by "paid_penalty"). Returns {"tier5", "money", "pops",
    "totems", "total"}.
    """
    if cost <= 0:
        raise ValueError("a paragon's price is more than 0")
    unit = cost / rules["money_divisor"]  # cash per point of power
    money = int(spent / unit) + int(paid / (unit * (1 + rules["paid_penalty"])))
    pops_part = int(pops / rules["pops_per_power"])
    cash_part = int(cash_earned / (rules["pops_per_power"] / rules["cash_earned_factor"]))
    parts = {
        "tier5": min(int(tier5s * rules["tier5_power"]), rules["max_tier5"]),
        "money": min(money, rules["max_money"]),
        "pops": min(pops_part + cash_part, rules["max_pops"]),
        "totems": totems * TOTEM_POWER,
    }
    parts["total"] = sum(parts.values())
    return parts


def degree(rules, total):
    """Return the degree (1 to 100) that `total` power reaches."""
    return max(1, bisect.bisect_right(rules["degrees"], total))


def power_for(rules, wanted):
    """Return the power degree `wanted` needs."""
    return rules["degrees"][max(1, min(wanted, len(rules["degrees"]))) - 1]


def plan(rules, cost, wanted, tier5s=0, pops=0):
    """Return how to reach degree `wanted`: the extra cash or totems still needed.

    `cash` is cash to spend on other towers of the type (not the slider);
    it fills the money cap first, and totems make up the rest. Returns
    {"needed", "have", "cash", "totems"}.
    """
    have = power(rules, cost, tier5s=tier5s, pops=pops)
    missing = max(0, power_for(rules, wanted) - have["total"])
    money_room = rules["max_money"] - have["money"]
    money_power = min(missing, money_room)
    cash = math.ceil(money_power * cost / rules["money_divisor"])  # power() floors, so round the cash up
    totems = math.ceil((missing - money_power) / TOTEM_POWER)
    return {"needed": power_for(rules, wanted), "have": have["total"], "cash": cash, "totems": totems}


def account_status(paragons, tower_xp):
    """Return paragon progress per tower: unlocked, XP cost, XP held and still needed.

    `paragons` is {game tower id: {"cost", "xp", "owned"}} from the game;
    `tower_xp` is {game tower id: unspent XP}.
    """
    rows = []
    for tower, info in paragons.items():
        have = tower_xp.get(tower, 0)
        xp = info["xp"] or 0  # an unreadable cost counts as nothing to earn
        rows.append(
            {
                "tower": tower,
                "owned": info["owned"],
                "xp": xp,
                "have": have,
                "missing": 0 if info["owned"] else max(0, xp - have),
                "cost": info["cost"],
            }
        )
    rows.sort(key=lambda row: (row["owned"], row["missing"]))
    return rows
