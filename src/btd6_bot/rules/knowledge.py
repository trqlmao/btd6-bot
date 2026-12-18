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

UNLIMITED = 100_000  # charges at or above this never run out within a match


def active(info):
    """Return the effects that apply, or [] when knowledge is off or unread."""
    if not info or not info.get("enabled"):
        return []
    return info.get("effects") or []


def tower_discounts(effects, tower_id):
    """Return the tower discounts that apply to placing `tower_id`."""
    return [e for e in effects if e["kind"] == "TowerDiscount" and tower_id in e["towers"]]


def charges(effect):
    """Return how many times a discount applies per match; an unread count is taken as unlimited."""
    found = effect.get("charges")
    return UNLIMITED if found is None else found


def discounted(price, subtract, share):
    """Return `price` less `subtract`, then less `share` of what is left."""
    return (price - (subtract or 0)) * (1 - (share or 0))


def tower_price(listed, tower_id, effects, used=None):
    """Return what placing `tower_id` costs after knowledge, given its listed price.

    `used` maps a knowledge name to the charges already spent this match;
    a discount with charges left applies, one that is used up does not.
    """
    used = used or {}
    price = listed
    for effect in tower_discounts(effects, tower_id):
        if used.get(effect["knowledge"], 0) >= charges(effect):
            continue
        price = discounted(price, effect.get("subtraction"), effect.get("multiplier"))
    return max(0, round(price))


def spend_charges(effects, tower_id, used):
    """Record that a `tower_id` was placed: limited discounts lose a charge."""
    for effect in tower_discounts(effects, tower_id):
        if charges(effect) < UNLIMITED:
            used[effect["knowledge"]] = used.get(effect["knowledge"], 0) + 1


def upgrade_price(listed, upgrade_name, effects):
    """Return what upgrade `upgrade_name` costs after knowledge, given its listed price."""
    price = listed
    for effect in effects:
        if effect["kind"] == "UpgradeCost" and effect["upgrade"] == upgrade_name:
            price = discounted(price, effect.get("amount"), effect.get("percent"))
    return max(0, round(price))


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
