"""Command line: an interactive menu, plus direct commands for scripts.

btd6-farm                    interactive menu
btd6-farm run                start farming with the saved settings
btd6-farm run --runs 10 --hours 1 --towers "druid:2-0-5 ace:2-0-5"
btd6-farm calibrate          record every map position again
btd6-farm config             show the settings and where they are stored
"""

import argparse

from . import bot, calibrate, inputs, mem, settings, towers, ui


def hours_text(hours):
    """Describe an hour limit, where 0 means none."""
    return f"{hours:g} h" if hours else "no limit"


def show_status(cfg):
    """Print the current settings."""
    gaps = settings.missing(cfg)
    used = f"used today: {settings.seconds_today() / 3600:.1f} h"
    extras = " ".join(f"{extra['tower']}:{extra['chance'] * 100:g}%" for extra in cfg["extras"]) or "none"
    ui.heading("BTD6 farm")
    ui.rows([
        ("Farming", towers.format_plan(cfg["rotation"]) + ui.paint("  (one per match, in turn)", "dim")),
        ("Support", towers.format_plan(cfg["support"])),
        ("Free extras", extras),
        ("Farm spots", str(len(cfg["farm_spots"]))),
        ("Session limit", hours_text(cfg["session"]["hours"])),
        ("Daily limit", f"{hours_text(cfg['session']['daily_hours'])}, {used}"),
        ("Positions", ui.paint("missing: " + ", ".join(gaps), "yellow") if gaps else ui.paint("recorded", "green")),
    ])  # fmt: skip


def plan_problem(text):
    """Return what is wrong with a typed tower plan, or None."""
    try:
        towers.parse_plan(text)
    except ValueError as problem:
        return str(problem)
    return None


def ask_plan(prompt, current):
    """Ask for a tower plan such as 'druid:2-0-5 ace:2-0-5'."""
    print(f"  Towers: {ui.paint(' '.join(towers.HOTKEYS), 'dim')}")
    print("  Write each as name:top-mid-bottom, separated by spaces.")
    return towers.parse_plan(ask_line(prompt, towers.format_plan(current), plan_problem))


def ask_line(prompt, default, check):
    """Ask through ui.ask; split out so tests can replace it."""
    return ui.ask(prompt, default, check)


def edit_rotation(cfg):
    """Change which towers are farmed."""
    ui.heading("Farm towers")
    cfg["rotation"] = ask_plan("Farm towers", cfg["rotation"])


def edit_support(cfg):
    """Change the support towers, keeping the spot of any tower that stays."""
    ui.heading("Support towers")
    spots = {tower["tower"]: tower.get("spot") for tower in cfg["support"]}
    cfg["support"] = [
        {**tower, "spot": spots.get(tower["tower"])} for tower in ask_plan("Support towers", cfg["support"])
    ]
    if any(not tower["spot"] for tower in cfg["support"]):
        ui.warn("New support towers need a spot: record positions next, inside a match.")


def extras_problem(text):
    """Return what is wrong with a typed extras list, or None."""
    try:
        parse_extras(text)
    except ValueError as problem:
        return str(problem)
    return None


def parse_extras(text):
    """Parse 'glue:50' (tower:percent chance per match) into extras; '-' is none."""
    extras = []
    for entry in text.replace(",", " ").replace("-", " ").split():
        name, _, chance = entry.partition(":")
        percent = float(chance.rstrip("%") or 100)
        if not 0 <= percent <= 100:
            raise ValueError(f"{entry}: chance is a percentage from 0 to 100")
        extras.append({"tower": towers.normalize(name), "chance": percent / 100})
    return extras


def edit_extras(cfg):
    """Change the free towers that are put down on some matches."""
    ui.heading("Free extras")
    print("  Towers that cost nothing (such as a free glue gunner), as name:chance%.")
    print("  They are placed on a spare farm spot and never upgraded. '-' for none.")
    current = " ".join(f"{extra['tower']}:{extra['chance'] * 100:g}" for extra in cfg["extras"]) or "-"
    cfg["extras"] = parse_extras(ui.ask("Free extras", current, extras_problem))


def edit_limits(cfg):
    """Change the session and daily time limits."""
    ui.heading("Limits")
    print("  Hours of bot play. 0 means no limit. Shorter sessions look less like a bot.")
    cfg["session"]["hours"] = ui.ask_number("Hours per session", cfg["session"]["hours"])
    cfg["session"]["daily_hours"] = ui.ask_number("Hours per day", cfg["session"]["daily_hours"])


def record_positions(cfg):
    """Record every map position."""
    ui.heading("Record positions")
    calibrate.everything(cfg)


def start(cfg, runs=None, hours=None, plan=None):
    """Run a farming session and print its summary."""
    gaps = settings.missing(cfg)
    if gaps:
        ui.error("Record positions first. Missing: " + ", ".join(gaps))
        return
    try:
        game = mem.Game()
    except (OSError, LookupError, RuntimeError) as problem:
        ui.error(f"Cannot read the game: {problem}")
        return
    if game.state() is not None:
        ui.error("A match is loaded. Go to the BTD6 home screen first.")
        return
    session = bot.Bot(cfg, game)
    ui.info(f"Farming {towers.format_plan(plan or cfg['rotation'])}. Hold F10 to stop, F9 to stop after this match.")
    try:
        session.farm(plan or cfg["rotation"], runs, hours)
    except inputs.Stop:
        ui.warn("Stopped by you.")
    except RuntimeError as problem:
        ui.error(f"Stopped: {problem}")
    summary = ", ".join(f"{count} {result}" for result, count in session.results.items()) or "no finished matches"
    ui.info(f"Session: {summary}. Bot time today: {settings.seconds_today() / 3600:.1f} h")


MENU = [
    ("1", "Start farming (be on the BTD6 home screen)", None),
    ("2", "Choose the towers to farm", edit_rotation),
    ("3", "Choose the support towers", edit_support),
    ("4", "Record positions (be inside a match)", record_positions),
    ("5", "Free extras", edit_extras),
    ("6", "Session and daily limits", edit_limits),
    ("q", "Quit", None),
]


def menu(cfg):
    """Show the menu until the user quits; every change is saved at once."""
    while True:
        show_status(cfg)
        print()
        choice = ui.choose([(key, label) for key, label, _ in MENU])
        if choice == "q":
            return
        if choice == "1":
            start(cfg)
            continue
        next(action for key, _, action in MENU if key == choice)(cfg)
        settings.save(cfg)
        ui.ok("Saved.")


def main(argv=None):
    """Entry point of the btd6-farm command."""
    parser = argparse.ArgumentParser(prog="btd6-farm", description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", default="menu", choices=["menu", "run", "calibrate", "config"])
    parser.add_argument("--runs", type=int, help="run: stop after this many matches")
    parser.add_argument("--hours", type=float, help="run: stop after this many hours (overrides the saved limit)")
    parser.add_argument("--towers", type=towers.parse_plan, help='run: towers to farm, e.g. "druid:2-0-5 ace:2-0-5"')
    args = parser.parse_args(argv)

    cfg = settings.load()
    if args.command == "menu":
        menu(cfg)
    elif args.command == "run":
        start(cfg, args.runs, args.hours, args.towers)
    elif args.command == "calibrate":
        record_positions(cfg)
        settings.save(cfg)
        ui.ok("Saved.")
    else:
        show_status(cfg)
        print(f"\n  Settings file: {settings.config_path()}")
