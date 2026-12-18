"""Menu screens that change the settings or record something.

Each editor takes the config, asks its questions through `ui`, and changes
the config in place; the menu saves it afterwards. Typed values go through
the same parsers the config loader trusts, so nothing invalid is stored.
"""

from ..core import settings, ui
from ..game import screens
from ..human import inputs
from ..play import recorder, strategy
from ..rules import maps, progress, towers
from . import calibrate
from .control import ControlError

NONE = "-"  # typed for "no targets" / "no goals"
NAME_CHARACTERS = "letters, digits, - and _ only"


def load_plan(cfg):
    """Return the configured strategy, or None after printing what is wrong with it."""
    try:
        return strategy.load(cfg["strategy"])
    except strategy.Invalid as problem:
        ui.error(f"Strategy problem: {problem}")
        return None


def parse_targets(text):
    """Parse 'druid:1500000 ace:paragon' into {tower: xp or "paragon"}; '-' is none."""
    targets = {}
    for entry in text.replace(",", " ").split():
        if entry == NONE:
            continue
        name, _, amount = entry.partition(":")
        if amount.lower() == "paragon":
            targets[towers.normalize(name)] = "paragon"
            continue
        if not amount.replace("_", "").isdigit():
            raise ValueError(f"{entry}: write tower:xp or tower:paragon, e.g. druid:1500000")
        targets[towers.normalize(name)] = int(amount)
    return targets


def parse_insta_goals(text):
    """Parse typed insta goals with the bot's tower names (see progress.parse_insta_goals)."""
    return progress.parse_insta_goals(text, towers.normalize)


def valid_name(text):
    """Return whether `text` can name a strategy file."""
    return bool(text) and text.replace("-", "").replace("_", "").isalnum()


def edit_rotation(cfg):
    """Change which towers are farmed."""
    ui.heading("Farm towers")
    ui.say(ui.paint("Towers: ", "label") + ui.paint(" ".join(towers.HOTKEYS), "dim"))
    ui.say("Write each as name:top-mid-bottom, separated by spaces. One is farmed per match, in turn.")
    cfg["rotation"] = ui.ask_parsed("Farm towers", towers.format_plan(cfg["rotation"]), towers.parse_plan)


def edit_targets(cfg):
    """Change the tower XP, monkey money and insta monkey counts at which the session ends."""
    ui.heading("XP targets")
    ui.say("A tower leaves the rotation once it has this much XP, as tower:xp.")
    ui.say("tower:paragon means the XP that unlocks its paragon, read from the game.")
    ui.say(f"The session ends when every tower is done. '{NONE}' for none.")
    current = " ".join(f"{tower}:{xp}" for tower, xp in cfg["xp_targets"].items()) or NONE
    cfg["xp_targets"] = ui.ask_parsed("XP targets", current, parse_targets)
    ui.say()
    ui.say("The session also ends at a monkey money balance: a number, 'heroes' for the")
    ui.say("price of every hero you do not own yet, or 0 for none.")
    cfg["money_goal"] = ui.ask_parsed("Monkey money goal", str(cfg.get("money_goal", 0)), progress.parse_goal)
    ui.say()
    ui.say("And at insta monkey counts: total:200 for all of them, or a tower, e.g. druid:10.")
    ui.say(f"Insta monkeys come from collection events and achievements, not from plain wins. '{NONE}' for none.")
    current = " ".join(f"{key}:{count}" for key, count in cfg.get("insta_goals", {}).items()) or NONE
    cfg["insta_goals"] = ui.ask_parsed("Insta goals", current, parse_insta_goals)


def edit_strategy(cfg):
    """Pick the strategy to play."""
    ui.heading("Strategy")
    names = list(strategy.available())
    for name in names:
        ui.say(ui.paint(name, "accent" if name == cfg["strategy"] else ""))
    ui.say(ui.paint(f"Your own strategy files go in {strategy.user_folder()}", "dim"))
    cfg["strategy"] = ui.ask("Strategy", cfg["strategy"], lambda text: None if text in names else "not in the list")


def edit_limits(cfg):
    """Change the session and daily time limits, screenshots and sound."""
    ui.heading("Limits")
    ui.say("Hours of bot play. 0 means no limit. Shorter sessions look less like a bot.")
    cfg["session"]["hours"] = ui.ask_number("Hours per session", cfg["session"]["hours"])
    cfg["session"]["daily_hours"] = ui.ask_number("Hours per day", cfg["session"]["daily_hours"])
    cfg["screenshots"] = ui.ask_switch("Screenshots when something goes wrong", cfg.get("screenshots"))
    cfg["sound"] = ui.ask_switch("Sound when the bot needs you", cfg.get("sound", True))
    inputs.state.configure(sound=cfg["sound"], screenshots=cfg["screenshots"])


def add_map(cfg, name):
    """Ask where an unknown map sits in the map menu. Return True if it was added."""
    ui.heading(f"Map '{name}'")
    ui.say("The bot does not know where this map is in the map menu.")
    category = ui.ask_choice("Category", "beginner", maps.TABS)
    page = int(ui.ask_number("Page inside that category, counting from 1", 1)) - 1
    slot = int(ui.ask_number("Slot on the page, 1-6, left to right, top row first", 1)) - 1
    location = {"category": category, "page": page, "slot": slot}
    problem = maps.location_problem(location)
    if problem:
        ui.error(problem)
        return False
    cfg["maps"][name] = settings.new_map_entry(location)
    return True


def record_positions(cfg):
    """Record the map positions of the current strategy."""
    plan = load_plan(cfg)
    if not plan:
        return
    if settings.map_entry(cfg, plan.map) is None and not add_map(cfg, plan.map):
        return
    ui.heading("Record positions")
    calibrate.positions(cfg, plan)


def record_screens(cfg):
    """Record screen probes, one screen at a time, saving after each."""
    names = list(screens.KNOWN)
    while True:
        ui.heading("Screen probes")
        ui.say("Each one lets the bot recognise a screen. 'home' is needed to start; the rest are optional.")
        options = [
            (str(index + 1), f"{name}{'  ✓ recorded' if name in cfg['probes'] else ''}")
            for index, name in enumerate(names)
        ]
        choice = ui.choose([*options, ("q", "Back")])
        if choice == "q":
            return
        if calibrate.probe(cfg, names[int(choice) - 1]):
            settings.save(cfg)
            ui.ok("Saved.")


def record_strategy(controller):
    """Ask for a name, then record the match the user plays as a strategy."""
    ui.heading("Strategy recorder")
    ui.say("Open the match to record, before its first round, then come back here.")
    ui.say("Play it as usual: tower hotkeys, clicks and the upgrade keys are recorded")
    ui.say("when your cash shows they went through. Nothing is sent to the game.")
    key = ui.ask("Strategy name", "my-strategy", lambda a: None if valid_name(a) else NAME_CHARACTERS)
    try:
        path = recorder.record(controller.attach(), controller.cfg, key)
    except (ControlError, RuntimeError, strategy.Invalid) as problem:
        ui.error(str(problem))
        return
    ui.ok(f"Saved {path}. Pick it under Strategy, or use it in a medal run.")
