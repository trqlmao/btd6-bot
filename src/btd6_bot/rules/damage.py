"""What a tower's attacks do, worked out from its model.

Models are the trees reader.Game.tower_model() and placed_model() return.
They leave out values that are zero or false, so every read has a default.

The figures are what the model says, not a simulation. What is not counted
is named in "unmodelled", so a figure is never silently too low. Abilities,
and towers that a tower creates, are not counted.
"""

PURPLE, WHITE, BLACK, LEAD = 8, 4, 2, 1
IMMUNITIES = {"lead": LEAD, "black": BLACK, "white": WHITE, "purple": PURPLE}  # bits of a bloon's `properties`
ATTACKS = ("AttackModel", "AttackAirUnitModel")
INSTANT = 100_000  # damage from here up means "pops it outright", and is no rate of damage
UNLIMITED_PIERCE = 5000  # at or above this a projectile hits as much as it touches
# Projectiles made by another one: at each bloon it hits, or once when it is used up.
ON_PIERCE = "CreateProjectileOnExhaustPierceModel"  # each time `pierceInterval` pierce is used, `count` times at most
ON_HIT = ("CreateProjectileOnContactModel", ON_PIERCE)
ON_END = ("CreateProjectileOnExhaustFractionModel",)
MAKERS = ("TowerModel", *ATTACKS)  # below another behaviour: a tower or attack it brings
COUNTED_EMISSIONS = ("SingleEmissionModel", "InstantDamageEmissionModel", "ArcEmissionModel", "RandomEmissionModel",
                     "RandomArcEmissionModel", "ParallelEmissionModel", "AdoraEmissionModel",
                     "SingleEmissionAtTowerModel")  # fmt: skip
KNOWN = {
    *ATTACKS, *ON_HIT, *ON_END, *COUNTED_EMISSIONS, "DamageModel", "DamageOverTimeModel",
    "DamageModifierForTagModel", "WeaponModel", "ProjectileModel",
    "WeaponRateMinModel", "FilterBloonIfDamageTypeModel",
}  # fmt: skip
# A class with one of these in its name changes damage, or how often or how much is fired.
PSI = "PsiLimitProjectileModel"  # on a weapon that drains bloons: its damage is listed as 0
MATTERS = ("Damage", "CreateProjectile", "Crit", "Burst", "AlternateProjectile", "AttackSpeed", "AlternateWeapon", PSI)


def children(node, field):
    """Return the nodes in `field` of a model tree."""
    return node["children"].get(field, [])


def walk(node):
    """Yield `node` and everything below it."""
    yield node
    for nodes in node["children"].values():
        for child in nodes:
            yield from walk(child)


def matters(name):
    """Tell whether a model class may change the figures but is not understood here."""
    return name not in KNOWN and (name.endswith("EmissionModel") or any(word in name for word in MATTERS))


def blind(nodes):
    """Tell whether a filter among `nodes` keeps an attack from camo bloons."""
    return any(
        filter_["class"] == "FilterInvisibleModel" and filter_["values"].get("isActive", False)
        for node in nodes
        for filter_ in [node, *children(node, "filters")]
    )


def emitted(node):
    """Return how many projectiles the emission of `node` sends out at once."""
    for emission in children(node, "emission"):
        values = emission["values"]
        return values.get("Count", values.get("count", 1))
    return 1


def hits_of(projectile, count=1, times=1, drains=False):
    """Return the hits of a projectile and of those it makes.

    Each is {"damage", "pierce", "count", "times", "immune", "bonus",
    "every"}. `count` is how many fly at once and `times` how many bloons
    set it off, at most. `bonus` is {tag: extra damage}, and `every` the
    seconds between ticks of damage over time, else None. A hit of 0 only
    counts when it has a bonus, or `drains` says the weapon is Psi's.
    """
    pierce = projectile["values"].get("pierce", 1)
    found, bonus = [], {}
    behaviors = children(projectile, "behaviors")
    for node in behaviors:
        if node["class"] == "DamageModifierForTagModel":
            values = node["values"]
            bonus[values.get("tag")] = (values.get("damageMultiplier", 1), values.get("damageAddative", 0))

    def hit(node, every=None):
        values = node["values"]
        damage = values.get("damage", 0)
        extra = {tag: damage * (times_ - 1) + more for tag, (times_, more) in bonus.items()} if every is None else {}
        return {"damage": damage, "pierce": pierce, "count": count, "times": times, "bonus": extra,
                "immune": values.get("immuneBloonProperties", 0), "every": every}  # fmt: skip

    for node in behaviors:
        name = node["class"]
        if name == "DamageModel":
            dealt = hit(node)
            if dealt["damage"] or drains or any(extra > 0 for extra in dealt["bonus"].values()):
                found.append(dealt)
        elif name == "AddBehaviorToBloonModel":
            found += [
                hit(tick, tick["values"]["interval"])
                for tick in children(node, "behaviors")
                if tick["class"] == "DamageOverTimeModel" and tick["values"].get("interval")
            ]
        elif name in ON_HIT + ON_END:
            made_at = pierce if name in ON_HIT else 1
            if name == ON_PIERCE:
                made_at = min(pierce / (node["values"].get("pierceInterval") or 1), node["values"].get("count", 1))
            for made in children(node, "projectile"):
                found += hits_of(made, count * emitted(node), times * made_at, drains)
    return found


def weapon(attack, node):
    """Return what one weapon of an attack does, or None for one that does no damage."""
    rate = node["values"].get("rate")
    drains = any(behavior["class"] == PSI for behavior in children(node, "behaviors"))
    hits = [hit for made in children(node, "projectile") for hit in hits_of(made, emitted(node), drains=drains)]
    if not hits or not rate:
        return None
    projectiles = children(node, "projectile")
    nodes = [*children(attack, "behaviors"), *projectiles]
    nodes += [behavior for projectile in projectiles for behavior in children(projectile, "behaviors")]
    return {"shots_per_second": 1 / rate, "sees_camo": not blind(nodes), "hits": hits}


def single(hits, shots, tag=None, immune=0):
    """Return the damage per second to one bloon: one projectile of each kind hits it, once.

    `tag` adds the bonus against that kind of bloon. Hits that cannot hurt
    a bloon with the `immune` bits count nothing. Damage over time is
    counted once, as it does not stack here.
    """
    total = 0
    for hit in hits:
        if hit["immune"] & immune or hit["damage"] >= INSTANT:
            continue
        damage = hit["damage"] + hit["bonus"].get(tag, 0)
        total += damage / hit["every"] if hit["every"] else damage * shots
    return total


def most(hits, shots):
    """Return the damage per second when every projectile uses all its pierce, or None with unlimited pierce."""
    direct = [hit for hit in hits if not hit["every"] and hit["damage"] < INSTANT]
    if any(hit["pierce"] * hit["times"] >= UNLIMITED_PIERCE for hit in direct):
        return None
    return sum(hit["damage"] * hit["pierce"] * hit["count"] * hit["times"] for hit in direct) * shots


def profile(tree):
    """Return what the tower of model `tree` does to bloons.

    {"single", "most": damage per second to one bloon, and with every
    projectile used up (None: no limit); "against": {tag: single} for the
    tags it has a bonus on; "instant": whether a hit pops a bloon
    outright, which the figures leave out; "sees_camo"; "pops": {"lead", "black", "white",
    "purple": whether it can, and "camo_lead"}; "weapons"; "unmodelled":
    the names of what was not counted}.
    """
    attacks = [node for node in children(tree, "behaviors") if node["class"] in ATTACKS]
    weapons = [weapon(attack, node) for attack in attacks for node in children(attack, "weapons")]
    weapons = [entry for entry in weapons if entry]
    unmodelled = {node["class"] for attack in attacks for node in walk(attack) if matters(node["class"])}
    unmodelled |= {
        node["class"]
        for node in children(tree, "behaviors")
        if node["class"] not in ATTACKS
        and (node["class"] == "AbilityModel" or any(matters(n["class"]) or n["class"] in MAKERS for n in walk(node)))
    }
    uses = [most(entry["hits"], entry["shots_per_second"]) for entry in weapons]
    tags = sorted({tag for entry in weapons for hit in entry["hits"] for tag in hit["bonus"] if tag})

    def total(**against):
        return sum(single(entry["hits"], entry["shots_per_second"], **against) for entry in weapons)

    return {
        "single": total(),
        "most": None if None in uses else sum(uses),
        "against": {tag: total(tag=tag) for tag in tags},
        "instant": any(hit["damage"] >= INSTANT for entry in weapons for hit in entry["hits"]),
        "sees_camo": any(entry["sees_camo"] for entry in weapons),
        "pops": {
            **{name: can_hurt(weapons, bits) for name, bits in IMMUNITIES.items()},
            "camo_lead": can_hurt(weapons, LEAD, camo=True),
        },
        "weapons": weapons,
        "unmodelled": sorted(unmodelled),
    }


def can_hurt(weapons, properties, camo=False):
    """Tell whether any of `weapons` damages a bloon with these `properties`, and camo if asked."""
    return any(
        (entry["sees_camo"] or not camo) and not hit["immune"] & properties
        for entry in weapons
        for hit in entry["hits"]
    )
