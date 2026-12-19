"""Monkey knowledge: what the player owns and what it does to prices.

The game's price list leaves knowledge out, so the bot applies it here.
Effects come from reader.Game.knowledge() as plain dicts, one per effect:

    {"knowledge": "CheaperDoubles", "kind": "UpgradeCost",
     "upgrade": "Double Shot", "amount": 50, "percent": 0.0}
    {"knowledge": "MilitaryConscription", "kind": "TowerDiscount",
     "towers": ["SniperMonkey", ...], "heroes": False,
     "multiplier": 0.33, "subtraction": 0.0, "charges": 1}

Everything here is pure, so it is tested without the game.
"""

from . import discounts

UNLIMITED = 100_000  # charges at or above this never run out within a match


def active(info):
    """Return the effects that apply, or [] when knowledge is off or unread."""
    if not info or not info.get("enabled"):
        return []
    return info.get("effects") or []


def not_in_match_prices(effects):
    """Return the effects a match's own price list leaves out: the game has taken the upgrade discounts off already."""
    return [e for e in effects if e["kind"] != "UpgradeCost"]


def tower_discounts(effects, tower_id):
    """Return the tower discounts that apply to placing `tower_id`."""
    return [e for e in effects if e["kind"] == "TowerDiscount" and tower_id in e["towers"]]


def charges(effect):
    """Return how many times a discount applies per match; an unread count is taken as unlimited."""
    found = effect.get("charges")
    return UNLIMITED if found is None else found


def discounted(listed, cuts, share):
    """Return what is charged for `listed` after `cuts`, [(dollars, share)], and a village's `share`.

    Dollars come off first; then all shares are added together.
    """
    dollars = sum(subtract or 0 for subtract, _ in cuts)
    return discounts.price_with(listed - dollars, share + sum(percent or 0 for _, percent in cuts))


def tower_price(listed, tower_id, effects, used=None, share=0.0):
    """Return what placing `tower_id` costs after knowledge, given its listed price.

    `used` maps a knowledge name to the charges already spent this match;
    a discount with charges left applies, one that is used up does not.
    `share` is what villages take off.
    """
    used = used or {}
    cuts = [
        (effect.get("subtraction"), effect.get("multiplier"))
        for effect in tower_discounts(effects, tower_id)
        if used.get(effect["knowledge"], 0) < charges(effect)
    ]
    return discounted(listed, cuts, share)


def spend_charges(effects, tower_id, used):
    """Record that a `tower_id` was placed: limited discounts lose a charge."""
    for effect in tower_discounts(effects, tower_id):
        if charges(effect) < UNLIMITED:
            used[effect["knowledge"]] = used.get(effect["knowledge"], 0) + 1


def upgrade_price(listed, upgrade_name, effects, share=0.0):
    """Return what upgrade `upgrade_name` costs after knowledge and a village's `share`, given its listed price."""
    cuts = [
        (effect.get("amount"), effect.get("percent"))
        for effect in effects
        if effect["kind"] == "UpgradeCost" and effect["upgrade"] == upgrade_name
    ]
    return discounted(listed, cuts, share)


def free_towers(effects):
    """Return the tower ids knowledge places for free (one per match each)."""
    return [e["tower"] for e in effects if e["kind"] == "FreeTower"]


def describe(effect):
    """Return one line that says what an effect does."""
    kind = effect["kind"]
    if kind == "TowerDiscount":
        who = "every hero" if effect["heroes"] else ", ".join(effect["towers"]) or "?"
        cut = f"-{effect['subtraction']:g}" if effect["subtraction"] else f"-{effect['multiplier']:.0%}"
        uses = "" if effect["charges"] >= UNLIMITED else f" (first {effect['charges']})"
        return f"{who} {cut}{uses}"
    if kind == "UpgradeCost":
        cut = f"-{effect['amount']}" if effect["amount"] else f"-{effect['percent']:.0%}"
        return f"{effect['upgrade']} {cut}"
    if kind == "FreeTower":
        return f"free {effect['tower']}"
    if kind == "StartingCash":
        return f"+{effect['addition']:g} starting cash"
    if kind == "TowerXp":
        return f"+{effect['multiplier']:.0%} tower XP"
    if kind == "MonkeyMoney":
        return f"x{effect['multiplier']:g} monkey money"
    return kind


def price_related(effects):
    """Return the effects that change what the bot pays or gets for free."""
    return [e for e in effects if e["kind"] in ("TowerDiscount", "UpgradeCost", "FreeTower", "StartingCash")]
