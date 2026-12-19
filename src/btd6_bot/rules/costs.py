"""What towers cost with their upgrades, and how to leave the least cash unspent.

A price table is what reader.Game.prices() or price_list() returns:
{"tower": cost, "paths": [five prices per path], "names": [five upgrade
names per path]}. `effects` are the knowledge effects, and `share` is what
villages take off (see discounts.share_at).
"""

from . import discounts, knowledge

# Cost of everything by difficulty, as a share of the Medium price. A match's
# own price table already includes it.
DIFFICULTY = {"easy": 0.85, "medium": 1.0, "hard": 1.08, "impoppable": 1.2}
TOP_TIER = 5
SIDE_TIER = 2  # the highest tier of a second path
DISCOUNTED_TIER = 3  # villages take nothing off above it


def legal(tiers):
    """Tell whether the game allows these tiers: two paths, and only one of them above tier 2."""
    return (
        all(0 <= tier <= TOP_TIER for tier in tiers)
        and sum(tier > 0 for tier in tiers) <= 2
        and sum(tier > SIDE_TIER for tier in tiers) <= 1
    )


def permutations(start=(0, 0, 0)):
    """Return every legal (top, middle, bottom) that a tower at `start` can become, itself included."""
    ranges = [range(tier, TOP_TIER + 1) for tier in start]
    return [(a, b, c) for a in ranges[0] for b in ranges[1] for c in ranges[2] if legal((a, b, c))]


def at_difficulty(table, difficulty):
    """Return a Medium price table as it is on `difficulty`, a name or the factor itself."""
    factor = DIFFICULTY.get(difficulty, difficulty)

    def scaled(price):
        return None if price is None else discounts.price_with(price, 1 - factor)

    # A wizard at $212.50 is sold for $210, an upgrade at $297.50 for $300.
    tower = discounts.price_with(round(table["tower"] * factor), 0)
    return {**table, "tower": tower, "paths": [[scaled(p) for p in path] for path in table["paths"]]}


def after_discounts(table, tower_id, effects=(), share=0.0):
    """Return a price table with knowledge and a village share taken off.

    The tower's price has no knowledge discounts with limited charges, which
    are gone after the first few.
    """
    lasting = [e for e in effects if knowledge.charges(e) >= knowledge.UNLIMITED or e["kind"] != "TowerDiscount"]
    paths = [
        [
            None
            if price is None
            else knowledge.upgrade_price(price, name, effects, share if tier <= DISCOUNTED_TIER else 0.0)
            for tier, (price, name) in enumerate(zip(prices, names, strict=True), 1)
        ]
        for prices, names in zip(table["paths"], table["names"], strict=True)
    ]
    return {**table, "tower": knowledge.tower_price(table["tower"], tower_id, lasting, share=share), "paths": paths}


def upgrade_total(table, tiers, start=(0, 0, 0), locked=()):
    """Return what upgrading from `start` to `tiers` costs, or None if an upgrade has no price or is in `locked`."""
    total = 0
    for prices, names, low, high in zip(table["paths"], table["names"], start, tiers, strict=True):
        for tier in range(low, high):
            if prices[tier] is None or names[tier] in locked:
                return None
            total += prices[tier]
    return total


def all_totals(table, locked=()):
    """Return [{"tiers", "upgrades", "total"}] for every permutation that can be bought, cheapest first."""
    rows = []
    for tiers in permutations():
        upgrades = upgrade_total(table, tiers, locked=locked)
        if upgrades is not None:
            rows.append({"tiers": list(tiers), "upgrades": upgrades, "total": table["tower"] + upgrades})
    return sorted(rows, key=lambda row: row["total"])


def spend_plan(cash, standing, locked=()):
    """Return the upgrades that leave the least of `cash`: {"spent", "left", "buy"}.

    `standing` is [{"id", "tiers", "table"}], each table with that tower's
    own discounts. "buy" is [{"id", "from", "to", "cost"}] for the towers to
    upgrade. Exact: every combination of legal upgrades is considered. Bit n
    of a set stands for "n dollars can be spent".
    """
    choices = []
    for tower in standing:
        start = tuple(tower["tiers"])
        found = {tiers: upgrade_total(tower["table"], tiers, start, locked) for tiers in permutations(start)}
        by_cost = {}  # one way to reach each cost is enough
        for tiers, cost in found.items():
            if cost is not None and cost <= cash:
                by_cost.setdefault(cost, tiers)
        choices.append(by_cost or {0: start})
    within = (1 << (cash + 1)) - 1
    reachable = [1]
    for by_cost in choices:
        sums = 0
        for cost in by_cost:
            sums |= reachable[-1] << cost
        reachable.append(sums & within)
    spent = left = reachable[-1].bit_length() - 1
    buy = []
    for index in range(len(standing) - 1, -1, -1):
        cost = next(c for c in choices[index] if c <= left and reachable[index] >> (left - c) & 1)
        left -= cost
        if cost:
            tower = standing[index]
            to = list(choices[index][cost])
            buy.append({"id": tower["id"], "from": list(tower["tiers"]), "to": to, "cost": cost})
    return {"spent": spent, "left": cash - spent, "buy": buy[::-1]}
