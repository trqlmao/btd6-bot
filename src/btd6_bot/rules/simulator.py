"""What the simulator in `sim/` reads and prints: a map, its rounds and many defences as lines of numbers.

The format is described at the top of sim/src/input.rs. Attacks come from
the tower models the game uses, so what monkey knowledge changed in a
model counts too. What is not simulated is listed in LEFT_OUT. Pure.
"""

import math
from itertools import pairwise

from . import damage, maker, terrain

BLIMPS, CERAMICS = "Moabs", "Ceramic"  # tags of damage bonuses
BLOON_RADIUS = 8.0  # where the game gives none
FAR = 1e9
LONGEST_RANGE = 400.0  # world units; a sniper's is endless
ONE_STEP = 1 / 60  # seconds
STILL, STRAIGHT, HOMING, LOBBED, INSTANT, RETURNING = range(6)  # how a projectile moves, as input.rs numbers it
ALL, NO_BLIMPS, ONLY_BLIMPS, NOTHING = range(4)  # what a projectile touches
AIMS = {"first": 0, "last": 1, "close": 2, "strong": 3}
TRACK = 4  # aims at the point of the track nearest to the tower
AT_TRACK = ("TargetSelectedPointModel", "TargetTrackOrDefaultModel")
TOUCH, END, INTERVAL = range(3)  # when a projectile makes others
MAKES = {
    "CreateProjectileOnContactModel": TOUCH,
    "CreateProjectileOnExhaustFractionModel": END,
    "CreateProjectileOnExpireModel": END,
    "CreateProjectileOnIntervalModel": INTERVAL,
}
STOPS = ("FreezeModel", "SlowModel")
LEFT_OUT = (
    "WindModel",
    "KnockbackModel",
    "LightningModel",
    "AcidPoolModel",
    "DamageModifierForBloonStateModel",
    "CreateProjectileOnExhaustPierceModel",
    "AlternateProjectileModel",
)


def world_lines(tracks, rounds, bloons, speed, first, last):
    """Return the lines for a map and its rounds `first` to `last`.

    `tracks` is terrain()["tracks"], `rounds` one set of round_spawns(),
    `bloons` is bloon_models(base=True), `speed` what the difficulty makes of theirs.
    """
    index = {bloon_id: number for number, bloon_id in enumerate(bloons)}
    lines = []
    for bloon_id, bloon in bloons.items():
        children = " ".join(str(index[child]) for child in bloon["children"] if child in index)
        lines.append(
            f"bloon {bloon['health']} {bloon['speed'] * speed} {int(bloon['camo'])} {bloon['properties']} "
            f"{int(bloon['moab'])} {int(CERAMICS in bloon_id)} {bloon.get('radius') or BLOON_RADIUS} {children}"
        )
    for track in tracks:
        lines += ["path", *(f"point {x} {y}" for x, y in track)]
    lines += [
        f"group {number} {index[bloon_id]} {count} {start} {end}"
        for number in range(first, last + 1)
        for bloon_id, count, start, end in rounds[number - 1]
        if bloon_id in index
    ]
    return lines


def sight(now, position, reach, through_walls):
    """Return the stretches of track seen from `position` as [(path, from, to)] in distance along it."""
    found = []
    for path, track in enumerate(now["tracks"]):
        at, begun = 0.0, None
        for a, b in pairwise(track):
            length, middle = math.dist(a, b), ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            seen = math.dist(middle, position) <= reach and (through_walls or terrain.sees(now, position, middle))
            if seen and begun is None:
                begun = at
            elif not seen and begun is not None:
                found.append((path, begun, at))
                begun = None
            at += length
        if begun is not None:
            found.append((path, begun, at))
    return found


def nearest_track(now, position):
    """Return the point of the tracks nearest to `position`."""
    found = []
    for a, b in (pair for track in now["tracks"] for pair in pairwise(track)):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = dx * dx + dy * dy
        part = ((position[0] - a[0]) * dx + (position[1] - a[1]) * dy) / length if length else 0
        part = min(max(part, 0), 1)
        found.append((a[0] + part * dx, a[1] + part * dy))
    return min(found, key=lambda point: math.dist(point, position), default=position)


def emission_of(node):
    """Return (how many projectiles `node` sends out at once, the angle they spread over in degrees)."""
    for emission in damage.children(node, "emission"):
        values = emission["values"]
        count = values.get("Count") or values.get("count") or values.get("projectileCount") or 1
        return int(count), values.get("angle") or values.get("randomAngle") or 0
    return 1, 0


def flight(named, tower_range):
    """Return (how a projectile moves, its speed, how long it lasts, how fast it turns).

    `named` is {class: values} of its behaviours.
    """
    straight = named.get("TravelStraitModel") or {}
    life = straight.get("lifespan") or (named.get("AgeModel") or {}).get("lifespan") or ONE_STEP
    speed = straight.get("speed") or 0
    if "InstantModel" in named:
        return INSTANT, 0, (named.get("AgeModel") or {}).get("lifespan") or 0, 0  # a wall of fire stays
    if "FollowPathModel" in named:  # a boomerang: its curve is taken for a way out and back
        return RETURNING, named["FollowPathModel"].get("speed") or tower_range, life, 0
    if "ArriveAtTargetModel" in named:
        return LOBBED, 0, named["ArriveAtTargetModel"].get("timeToTake") or ONE_STEP, 0
    tracks = named.get("TrackTargetModel") or named.get("TrackTargetWithinTimeModel")
    if tracks and speed:
        return HOMING, speed, life, tracks.get("turnRate") or 360
    return (STRAIGHT if speed else STILL), speed, life, 0


def meets(nodes):
    """Return which bloons the filters among `nodes` let a projectile touch."""
    filters = [one for node in nodes for one in (node, *damage.children(node, "filters"))]
    named = {one["class"] for one in filters}
    if "FilterAllModel" in named:
        return NOTHING  # it only carries what it makes
    for one in filters:
        if one["values"].get("tag") == BLIMPS and one["class"] == "FilterOutTagModel":
            return NO_BLIMPS
        if one["values"].get("tag") == BLIMPS and one["class"] == "FilterWithTagModel":
            return ONLY_BLIMPS
        if one["class"] == "FilterMoabModel":
            return ONLY_BLIMPS if one["values"].get("flip") else NO_BLIMPS
    return ALL


class Arsenal:
    """Turns towers into the simulator's projectiles and units, each kept once."""

    def __init__(self):
        """Start with no projectiles."""
        self.shots = []  # the lines of each
        self.units = []  # the lines of each tower as it stands somewhere for some rounds
        self.placed = {}  # what a unit is -> its number
        self.known = {}  # its lines -> its number
        self.weapons = {}  # id of a model tree -> (the tree, its weapons)
        self.left_out = set()  # classes in LEFT_OUT that came up

    def lines(self):
        """Return the lines of every projectile and unit, which come before those of the plans."""
        return [line for one in (*self.shots, *self.units) for line in one]

    def add(self, projectile, tower_range):
        """Return the number of a projectile, or None if neither it nor what it makes does anything."""
        parts = damage.children(projectile, "behaviors")
        named = {part["class"]: part["values"] for part in parts}
        effects = [line for part in parts for line in self.effects(part, parts)]
        makes = [line for part in parts if part["class"] in MAKES for line in self.makes(part, tower_range)]
        if "PierceUpTowersModel" in named:
            heat = named["PierceUpTowersModel"]
            more = int("HeatItUpDamageBuffModel" in named)  # the model does not say how much
            effects.append(f"heat {heat.get('increase') or 0} {more} {heat.get('lifespan') or 0}")
        self.left_out.update(name for name in named if name in LEFT_OUT)
        if not effects and not makes:
            return None
        move, speed, life, turn = flight(named, tower_range)
        radius = projectile["values"].get("radius") or 0
        linked = named.get("LinkProjectileRadiusToTowerRangeModel")
        if linked is not None:
            radius = tower_range + (linked.get("projectileRadiusOffset") or 0)
        rehit = (named.get("ClearHitBloonsModel") or {}).get("interval") or 0
        refills = int("RefreshPierceModel" in named)
        touches = meets([projectile, *parts])
        pierce = max(projectile["values"].get("pierce") or 1, 1)
        lines = (f"shot {move} {speed} {life} {radius} {pierce} {turn} {rehit} {touches} {refills}", *effects, *makes)
        if lines not in self.known:
            self.known[lines] = len(self.shots)
            self.shots.append(lines)
        return self.known[lines]

    @staticmethod
    def effects(part, parts):
        """Return the lines for what behaviour `part` of a projectile does to a bloon it touches."""
        name, values = part["class"], part["values"]
        tagged = {
            one["values"].get("tag"): one["values"] for one in parts if one["class"] == "DamageModifierForTagModel"
        }
        if name == "DamageModel":
            base = values.get("damage") or 0
            if base >= damage.INSTANT:
                return []
            more = [
                base * (bonus.get("damageMultiplier", 1) - 1) + bonus.get("damageAddative", 0)
                for bonus in (tagged.get(BLIMPS, {}), tagged.get(CERAMICS, {}))
            ]
            immune = values.get("immuneBloonProperties") or 0
            return [f"hurt {base} {more[0]} {more[1]} {immune}"] if base or any(more) else []
        if name == "AddBehaviorToBloonModel":
            lasts = values.get("lifespan") or FAR
            return [
                f"burn {tick['values'].get('damage') or 0} {tick['values']['interval']} {lasts} "
                f"{tick['values'].get('immuneBloonProperties') or 0}"
                for tick in damage.children(part, "behaviors")
                if tick["class"] == "DamageOverTimeModel" and tick["values"].get("interval")
            ]
        if name == "RemoveBloonModifiersModel":
            return ["strip"] if values.get("cleanseCamo") else []
        if name in STOPS:
            spared = any(
                one["class"] == "SlowModifierForTagModel"
                and one["values"].get("tag") == BLIMPS
                and one["values"].get("preventMutation")
                for one in parts
            )
            blimps = int(name == "SlowModel" and not spared)
            lasts, layers = values.get("lifespan") or 0, min(values.get("layers") or 1, 999)
            return [f"slow {values.get('multiplier') or 0} {lasts} {blimps} {layers} {int(name == 'FreezeModel')}"]
        return []

    def makes(self, part, tower_range):
        """Return the lines for the projectiles that behaviour `part` makes."""
        count, angle = emission_of(part)
        every = part["values"].get("interval") or (part["values"].get("intervalFrames") or 60) * ONE_STEP
        numbers = [self.add(made, tower_range) for made in damage.children(part, "projectile")]
        return [f"makes {MAKES[part['class']]} {one} {count} {angle} {every}" for one in numbers if one is not None]

    def of(self, tree):
        """Return (the weapons of a tower model, the lines of its abilities that are not weapons).

        A weapon is {"rate", "camo", "shot" (the middle of its line), "ability", "span", "after",
        "track" (whether it aims at the track), "name" (of its ability, or None)}.
        """
        if id(tree) not in self.weapons:
            found = [one for attack in self.attacks(tree) for one in self.weapons_in(tree, attack)]
            self.weapons[id(tree)] = (tree, (found + list(self.abilities(tree)), self.turbos(tree)))
        return self.weapons[id(tree)][1]  # the tree is kept with it, so that its id stays its own

    @staticmethod
    def attacks(node):
        """Return the attacks among the behaviours of `node`."""
        return [one for one in damage.children(node, "behaviors") if one["class"] in damage.ATTACKS]

    def weapons_in(self, tree, attack):
        """Yield the weapons of one attack, and after each the shots it adds every so often."""
        reach = min(attack["values"].get("range") or tree["values"].get("range") or 0, LONGEST_RANGE)
        for node in damage.children(attack, "weapons"):
            parts = damage.children(node, "behaviors")
            self.left_out.update(part["class"] for part in parts if part["class"] in LEFT_OUT)
            crit = next((part["values"] for part in parts if part["class"] == "CritMultiplierModel"), None)
            critical = f"{round((crit['lower'] + crit['upper']) / 2)} {crit['damage']}" if crit else "0 0"
            yield from self.weapon(attack, node, node["values"].get("rate"), reach, critical)
            for part in parts:
                if part["class"] == "BonusProjectileAfterIntervalModel":
                    after = int(part["values"].get("interval") or 1)
                    yield from self.weapon(attack, part, part["values"].get("cooldown") or ONE_STEP, reach, after=after)

    def weapon(self, attack, node, rate, reach, critical="0 0", after=0):
        """Yield a weapon for each projectile of `node` that does something."""
        count, angle = emission_of(node)
        for made in damage.children(node, "projectile"):
            number = self.add(made, reach)
            if number is not None and rate:
                filters = [*damage.children(attack, "behaviors"), made, *damage.children(made, "behaviors")]
                yield {"rate": rate, "camo": not damage.blind(filters), "shot": f"{number} {count} {angle} {critical}",
                       "ability": 0, "span": 0, "after": after,
                       "track": any(one["class"] in AT_TRACK for one in damage.children(attack, "behaviors")),
                       "name": None}  # fmt: skip

    def abilities(self, tree):
        """Yield the weapons that abilities bring. They are used as soon as they are ready and see a bloon."""
        for ability in damage.children(tree, "behaviors"):
            if ability["class"] != "AbilityModel":
                continue
            cooldown = ability["values"].get("cooldown") or FAR
            for part in damage.children(ability, "behaviors"):
                if part["class"] != "ActivateAttackModel":
                    if part["class"] != "TurboModel" and not part["class"].startswith("Create"):
                        self.left_out.add(part["class"])
                    continue
                span = part["values"].get("lifespan") or ONE_STEP
                for attack in (one for one in damage.walk(part) if one["class"] in damage.ATTACKS):
                    for one in self.weapons_in(tree, attack):
                        once = part["values"].get("isOneShot") or one["rate"] > span
                        yield {**one, "name": ability["values"].get("displayName"), "ability": cooldown,
                               "rate": ONE_STEP if once else one["rate"],
                               "span": ONE_STEP / 2 if once else span}  # fmt: skip

    @staticmethod
    def turbos(tree):
        """Return the line for an ability that makes the tower itself faster, as a list."""
        return [
            f"turbo {ability['values'].get('cooldown') or FAR} {part['values'].get('lifespan') or 0} "
            f"{part['values'].get('multiplier') or 1} {part['values'].get('extraDamage') or 0}"
            for ability in damage.children(tree, "behaviors")
            if ability["class"] == "AbilityModel"
            for part in damage.children(ability, "behaviors")
            if part["class"] == "TurboModel"
        ][:1]


def plan_line(now, teams, seen, arsenal):
    """Return the line of one defence, given as {round: team} with teams as Maker.team.

    `seen` keeps what sight() found between calls. The towers go into
    `arsenal`, whose lines() have to be sent before those of the plans.
    """
    spans = {}  # (tower, what it is then) -> [first round, last round, tower, build, aid]
    for number, team in sorted(teams.items()):
        for tower in team:
            build = maker.Maker.at_round(tower, number)
            if "support" in build:
                continue
            aid = maker.Maker.aid(team, tower["position"])
            hold = tuple(sorted(tower.get("holds", {}).get(number, {}).items()))
            key = (tower["id"], id(build), aid, hold)
            if key in spans and spans[key][1] == number - 1:
                spans[key][1] = number
            else:
                spans[(*key, number) if key in spans else key] = [number, number, tower, build, aid, hold]
    return " ".join(["plan", *(str(unit(now, *span, seen, arsenal)) for span in spans.values())])


def unit(now, first, last, tower, build, aid, hold, seen, arsenal):
    """Return the number of a tower that stands from round `first` to `last`, adding it to `arsenal` if it is new.

    `hold` is ((ability, seconds it is held back in each of these rounds), ...).
    """
    position = tower["position"]
    aim = AIMS[tower.get("aim", "first")]
    key = (id(build["tree"]), position, aid, first, last, aim, hold)
    if key not in arsenal.placed:
        speed, sees, pops_all = aid
        where = (position, build["reach"], build["through_walls"] or build["reach"] > maker.EVERYWHERE)
        if where not in seen:
            seen[where] = [f"sees {path} {a} {b}" for path, a, b in sight(now, *where)]
        weapons, turbos = arsenal.of(build["tree"])
        lines = [
            f"weapon {one['rate'] / speed} {int(one['camo'] or sees)} {int(pops_all)} {one['shot']} "
            f"{TRACK if one['track'] else aim} {one['ability']} {one['span']} {one['after']} "
            f"{dict(hold).get(one['name'], 0)}"
            for one in weapons
        ]
        x, y = nearest_track(now, position)
        lines.append(f"drops {x} {y}")
        place = f"{position[0]} {position[1]} {min(build['reach'], LONGEST_RANGE)}"
        arsenal.placed[key] = len(arsenal.units)
        arsenal.units.append([f"unit {first} {last} {place}", *seen[where], *turbos, *lines])
    return arsenal.placed[key]


def results(text):
    """Return what the simulator printed: per plan {round: lives lost}."""
    return [
        {int(number): float(lost) for number, lost in (pair.split(":") for pair in line.split())}
        for line in text.splitlines()
    ]
