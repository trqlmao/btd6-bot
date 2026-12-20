"""Strategy files: what to play and which steps to take inside a match.

A strategy is a TOML file. Loading one only reads data, so a strategy from
someone else cannot run code. Bundled strategies ship with the package; the
user's own live in the settings folder and win over bundled ones of the same
name.

Steps, in the order they are written:

    place    tower, [exact]         put a declared tower on its spot, or exactly on it
    upgrade  tower, to              raise it to a target such as 0-3-2
    buy      tower                  place, then upgrade to the tower's own target
    spend    type, upgrades, spots  buy copies on a spot list until cash runs out
    free     type, spots, chance    place a tower that costs nothing
    start                           start the round on fast-forward
    wait     round | cash | seconds | until = "end"
    wait     bloon, [count]         until that many of a bloon, by its name in the game, are on the track
    target   tower, presses         cycle a tower's targeting
    ability  tower, name, [repeat]  use an ability once ready, or whenever it is ready
    ability  tower, name, stop      no longer use an ability that repeats
    ability  key                    press an ability key
    sell     tower                  sell a tower
    remove   obstacle, [cash]       pay to remove an obstacle, by its name in the game
    remove   spot, confirm, [cash]  the same by two recorded spots
    shuffle  steps                  run the listed steps in a random order

`type = "$farm"` stands for the tower being farmed this match, with its
upgrades, which the session takes from the rotation.
"""

import json
import tomllib
from dataclasses import dataclass, field
from importlib import resources

from ..core import settings
from ..rules import maps, towers

FARM = "$farm"
# Per step: the keys it must have, and the keys it may have.
STEPS = {
    "place": ({"tower"}, {"exact"}),
    "upgrade": ({"tower"}, {"to"}),
    "buy": ({"tower"}, set()),
    "spend": ({"type", "spots"}, {"upgrades"}),
    "free": ({"type", "spots"}, {"chance"}),
    "start": (set(), set()),
    "wait": (set(), {"round", "cash", "seconds", "until", "bloon", "count"}),
    "target": ({"tower"}, {"presses", "mode"}),
    "ability": (set(), {"key", "tower", "name", "repeat", "stop"}),
    "sell": ({"tower"}, set()),
    "shuffle": ({"steps"}, set()),
    "remove": (set(), {"obstacle", "spot", "confirm", "cash"}),
}


class Invalid(ValueError):
    """A strategy file that cannot be played as written."""


@dataclass
class Strategy:
    """One loaded strategy file."""

    key: str  # file name without extension
    name: str
    map: str
    difficulty: str
    mode: str
    towers: dict = field(default_factory=dict)  # id -> {"type", "spot", "upgrades"}
    steps: list = field(default_factory=list)
    hero: str | None = None  # the game's id of the hero to pick before the match, such as "Gwendolin"

    def flat_steps(self):
        """Yield every step, including the ones inside a shuffle."""
        for step in self.steps:
            yield step
            if step["do"] == "shuffle":
                yield from step["steps"]

    @property
    def farms(self):
        """Whether a step buys the tower from the rotation."""
        return any(step.get("type") == FARM for step in self.flat_steps())

    @property
    def spots(self):
        """Names of the single spots this strategy places towers on."""
        named = {tower["spot"] for tower in self.towers.values()}
        named |= {
            step[key]
            for step in self.flat_steps()
            if step["do"] == "remove"
            for key in ("spot", "confirm")
            if key in step
        }
        return sorted(named)

    @property
    def lists(self):
        """Names of the spot lists this strategy uses."""
        return sorted({step["spots"] for step in self.flat_steps() if "spots" in step})


def user_folder():
    """Return the folder for the user's own strategies."""
    return settings.home() / "strategies"


def available():
    """Return {key: path-like} of every strategy, the user's own winning."""
    bundled = resources.files("btd6_bot") / "strategies"
    found = {entry.name[:-5]: entry for entry in bundled.iterdir() if entry.name.endswith(".toml")}
    if user_folder().is_dir():
        found.update({path.stem: path for path in user_folder().glob("*.toml")})
    return dict(sorted(found.items()))


def check_step(step, declared, where):
    """Raise Invalid if one step is malformed; `declared` is the towers table."""
    kind = step.get("do")
    if kind not in STEPS:
        raise Invalid(f"{where}: unknown step '{kind}'. Known: {', '.join(STEPS)}")
    required, optional = STEPS[kind]
    given = set(step) - {"do"}
    if required - given:
        raise Invalid(f"{where} ({kind}): missing {', '.join(sorted(required - given))}")
    if given - required - optional:
        raise Invalid(f"{where} ({kind}): unknown {', '.join(sorted(given - required - optional))}")
    if "tower" in step and step["tower"] not in declared:
        raise Invalid(f"{where} ({kind}): tower '{step['tower']}' is not in the [towers] table")
    if "type" in step and step["type"] != FARM:
        check(towers.normalize, step["type"], where)
    for name in ("to", "upgrades"):
        if name in step and towers.upgrade_problem(step[name]):
            raise Invalid(f"{where} ({kind}): {name} = {step[name]}: {towers.upgrade_problem(step[name])}")
    if kind == "wait" and len(given) != 1 and given != {"bloon", "count"} or given == {"count"}:
        raise Invalid(f"{where} (wait): give exactly one of round, cash, seconds, until, bloon (with or without count)")
    if kind == "wait" and step.get("until", "end") != "end":
        raise Invalid(f'{where} (wait): until can only be "end"')
    if kind == "target" and len(given & {"presses", "mode"}) > 1:
        raise Invalid(f"{where} (target): give presses or mode, not both")
    if (
        kind == "ability"
        and given - {"repeat"} != {"tower", "name"}
        and given not in ({"key"}, {"tower", "name", "stop"})
    ):
        raise Invalid(f"{where} (ability): give either key, or both tower and name")
    if kind == "remove" and given - {"cash"} not in ({"obstacle"}, {"spot", "confirm"}):
        raise Invalid(f"{where} (remove): give either obstacle, or both spot and confirm")
    if kind == "shuffle":
        kinds = {inner.get("do") for inner in step["steps"]}
        if "shuffle" in kinds:
            raise Invalid(f"{where}: a shuffle cannot hold another shuffle")
        if "spend" in kinds and kinds & {"place", "buy", "upgrade"}:
            # Spend empties the wallet, so anything bought after it would fail.
            raise Invalid(f"{where}: a shuffle with spend cannot also place, buy or upgrade")
        for index, inner in enumerate(step["steps"]):
            check_step(inner, declared, f"{where}.{index + 1}")


def check(function, value, where):
    """Call `function(value)`, turning its ValueError into Invalid."""
    try:
        return function(value)
    except ValueError as problem:
        raise Invalid(f"{where}: {problem}") from None


def check_order(strategy):
    """Raise Invalid if a tower is used before a step has placed it."""
    placed = set()

    def visit(step, where):
        kind = step["do"]
        if kind in ("place", "buy"):
            placed.add(step["tower"])
        elif kind in ("upgrade", "target", "sell") and step["tower"] not in placed:
            raise Invalid(f"{where} ({kind}): tower '{step['tower']}' is not placed yet")

    for index, step in enumerate(strategy.steps):
        where = f"step {index + 1}"
        if step["do"] == "shuffle":
            # Order inside a shuffle is unknown, so its placements count only afterwards.
            before = set(placed)
            for inner in step["steps"]:
                if inner["do"] in ("upgrade", "target", "sell") and inner["tower"] not in before:
                    raise Invalid(f"{where}: '{inner['tower']}' must be placed before the shuffle that uses it")
                visit(inner, where)
        else:
            visit(step, where)


def parse(key, data):
    """Build a Strategy from parsed TOML, raising Invalid on any mistake."""
    for name in ("map", "difficulty", "mode", "steps"):
        if name not in data:
            raise Invalid(f"missing '{name}'")
    check(lambda mode: maps.mode_button(data["difficulty"], mode), data["mode"], "mode")
    hero = data.get("hero")
    if hero is not None and not (isinstance(hero, str) and hero.isalnum()):
        raise Invalid('hero: needs the game\'s name of a hero, such as "Gwendolin"')
    declared = {}
    for tower_id, tower in data.get("towers", {}).items():
        if "type" not in tower or "spot" not in tower:
            raise Invalid(f"towers.{tower_id}: needs type and spot")
        upgrades = tower.get("upgrades", "0-0-0")
        if towers.upgrade_problem(upgrades):
            raise Invalid(f"towers.{tower_id}: upgrades = {upgrades}: {towers.upgrade_problem(upgrades)}")
        kind = check(towers.normalize, tower["type"], f"towers.{tower_id}")
        declared[tower_id] = {"type": kind, "spot": tower["spot"], "upgrades": upgrades}
    for index, step in enumerate(data["steps"]):
        check_step(step, declared, f"step {index + 1}")
    strategy = Strategy(
        key, data.get("name", key), data["map"], data["difficulty"], data["mode"], declared, data["steps"], hero
    )
    check_order(strategy)
    return strategy


def load(key):
    """Load the strategy called `key`, raising Invalid if it is unknown or wrong."""
    found = available()
    if key not in found:
        raise Invalid(f"no strategy '{key}'. Available: {', '.join(found) or 'none'}")
    try:
        data = tomllib.loads(found[key].read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as problem:
        raise Invalid(f"{key}: not valid TOML: {problem}") from None
    try:
        return parse(key, data)
    except Invalid as problem:
        raise Invalid(f"{key}: {problem}") from None


def save_user(key, text):
    """Validate TOML `text` and save it as the user's strategy `key`. Return its path."""
    if not key.replace("-", "").replace("_", "").isalnum():
        raise Invalid("a strategy name may only hold letters, digits, - and _")
    try:
        parse(key, tomllib.loads(text))
    except tomllib.TOMLDecodeError as problem:
        raise Invalid(f"not valid TOML: {problem}") from None
    user_folder().mkdir(parents=True, exist_ok=True)
    path = user_folder() / f"{key}.toml"
    path.write_text(text, encoding="utf-8")
    return path


def to_toml(data):
    """Return the TOML text of a strategy given as parse() takes it, its steps without nesting."""

    def lines(table):
        return [f"{name} = {json.dumps(value)}" for name, value in table.items()]  # JSON's plain values are TOML's

    text = lines({name: value for name, value in data.items() if name not in ("towers", "steps")})
    for name, tower in data["towers"].items():
        text += ["", f"[towers.{name}]", *lines(tower)]
    for step in data["steps"]:
        text += ["", "[[steps]]", *lines(step)]
    return "\n".join(text) + "\n"


def copy_to_user(key):
    """Copy a strategy into the user's folder for editing. Return the new path."""
    found = available()
    if key not in found:
        raise Invalid(f"no strategy '{key}'")
    user_folder().mkdir(parents=True, exist_ok=True)
    path = user_folder() / f"{key}.toml"
    if not path.exists():
        path.write_text(found[key].read_text(encoding="utf-8"), encoding="utf-8")
    return path
