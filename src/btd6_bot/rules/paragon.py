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
the version 57 values, used when the game is not running.

Everything here is pure.
"""

TOTEM_POWER = 2000  # per paragon power totem; not in the game's degree model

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
    table = [0]
    for degree in range(2, 100):
        table.append(round((50 * degree**3 + 5025 * degree**2 + 168324 * degree + 843000) / 600))
    table.append(200_000)
    return table


DEFAULT_RULES["degrees"] = default_degrees()


def price(medium_cost, difficulty):
    """Return the paragon's price on `difficulty`, rounded like the game (to 5)."""
    return int(round(medium_cost * DIFFICULTY[difficulty] / 5) * 5)


def power(rules, cost, tier5s=0, spent=0, paid=0, pops=0, cash_earned=0, totems=0):
    """Return each part of a paragon's power and the total.

    `cost` is the paragon's price on the current difficulty. `tier5s`
    counts tier 5 towers beyond the three it is made from. `spent` is cash
    spent on other towers of the type, `paid` what the slider adds.
    """
    unit = cost / rules["money_divisor"]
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
    """Return the degree that `total` power reaches."""
    reached = 1
    for index, needed in enumerate(rules["degrees"]):
        if total >= needed:
            reached = index + 1
    return reached


def power_for(rules, wanted):
    """Return the power degree `wanted` needs."""
    return rules["degrees"][max(1, min(wanted, len(rules["degrees"]))) - 1]


def plan(rules, cost, wanted, tier5s=0, pops=0):
    """Return how to reach degree `wanted`: the extra cash or totems still needed.

    Cash and pops are filled first, up to their caps; totems make up the rest.
    """
    have = power(rules, cost, tier5s=tier5s, pops=pops)
    missing = max(0, power_for(rules, wanted) - have["total"])
    money_room = rules["max_money"] - have["money"]
    money_power = min(missing, money_room)
    cash = int(money_power * cost / rules["money_divisor"])
    totems = -(-(missing - money_power) // TOTEM_POWER)
    return {"needed": power_for(rules, wanted), "have": have["total"], "cash": cash, "totems": totems}


def account_status(paragons, tower_xp):
    """Return paragon progress per tower: unlocked, XP cost, XP held and still needed.

    `paragons` is {game tower id: {"cost", "xp", "owned"}} from the game;
    `tower_xp` is {game tower id: unspent XP}.
    """
    rows = []
    for tower, info in paragons.items():
        have = tower_xp.get(tower, 0)
        rows.append(
            {
                "tower": tower,
                "owned": info["owned"],
                "xp": info["xp"],
                "have": have,
                "missing": 0 if info["owned"] else max(0, info["xp"] - have),
                "cost": info["cost"],
            }
        )
    rows.sort(key=lambda row: (row["owned"], row["missing"]))
    return rows
