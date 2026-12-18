"""Command line: an interactive menu, plus direct commands for scripts.

btd6-farm                    interactive menu
btd6-farm run                start with the saved settings
btd6-farm run --runs 10 --hours 1 --towers "druid:2-0-5 ace:2-0-5"
btd6-farm run --strategy NAME
btd6-farm calibrate          record the map positions of the current strategy
btd6-farm screens            record screen probes
btd6-farm strategies         list strategies; --copy NAME to get one to edit
btd6-farm stats              what the bot has done so far
btd6-farm config             show the settings and where they are stored
"""

import argparse
import time

from . import calibrate, inputs, maps, mem, screens, session, settings, strategy, towers, ui


def hours_text(hours):
    """Describe an hour limit, where 0 means none."""
    return f"{hours:g} h" if hours else "no limit"


def load_plan(cfg):
    """Return the configured strategy, or None after printing what is wrong with it."""
    try:
        return strategy.load(cfg["strategy"])
    except strategy.Invalid as problem:
        ui.error(f"Strategy problem: {problem}")
        return None


def show_status(cfg):
    """Print the current settings."""
    plan = load_plan(cfg)
    used = f"used today: {settings.seconds_today() / 3600:.1f} h"
    rows = [("Strategy", cfg["strategy"])]
    if plan:
        gaps = settings.missing(cfg, plan)
        rows.append(("Plays", f"{plan.map}, {plan.difficulty}, {plan.mode}"))
        if plan.farms:
            targets = " ".join(f"{tower}:{xp:,}" for tower, xp in cfg["xp_targets"].items()) or "none"
            rows.append(
                ("Farming", towers.format_plan(cfg["rotation"]) + ui.paint("  (one per match, in turn)", "dim"))
            )
            rows.append(("XP targets", targets))
        rows.append(
            ("Positions", ui.paint("missing: " + ", ".join(gaps), "yellow") if gaps else ui.paint("recorded", "green"))
        )
    rows += [
        ("Screen probes", ", ".join(cfg["probes"]) or ui.paint("none (optional)", "dim")),
        ("Session limit", hours_text(cfg["session"]["hours"])),
        ("Daily limit", f"{hours_text(cfg['session']['daily_hours'])}, {used}"),
    ]
    ui.heading("BTD6 farm")
    ui.rows(rows)


# -- editing ------------------------------------------------------------------


def plan_problem(text):
    """Return what is wrong with a typed tower plan, or None."""
    try:
        towers.parse_plan(text)
    except ValueError as problem:
        return str(problem)
    return None


def ask_line(prompt, default, check):
    """Ask through ui.ask; split out so tests can replace it."""
    return ui.ask(prompt, default, check)


def edit_rotation(cfg):
    """Change which towers are farmed."""
    ui.heading("Farm towers")
    print(f"  Towers: {ui.paint(' '.join(towers.HOTKEYS), 'dim')}")
    print("  Write each as name:top-mid-bottom, separated by spaces.")
    cfg["rotation"] = towers.parse_plan(ask_line("Farm towers", towers.format_plan(cfg["rotation"]), plan_problem))


def parse_targets(text):
    """Parse 'druid:1500000 ace:900000' into {tower: xp}; '-' is none."""
    targets = {}
    for entry in text.replace(",", " ").split():
        if entry == "-":
            continue
        name, _, amount = entry.partition(":")
        if not amount.replace("_", "").isdigit():
            raise ValueError(f"{entry}: write tower:xp, e.g. druid:1500000")
        targets[towers.normalize(name)] = int(amount)
    return targets


def targets_problem(text):
    """Return what is wrong with typed XP targets, or None."""
    try:
        parse_targets(text)
    except ValueError as problem:
        return str(problem)
    return None


def edit_targets(cfg):
    """Change the tower XP at which a tower stops being farmed."""
    ui.heading("XP targets")
    print("  A tower leaves the rotation once it has this much XP, as tower:xp.")
    print("  The session ends when every tower is done. '-' for none.")
    current = " ".join(f"{tower}:{xp}" for tower, xp in cfg["xp_targets"].items()) or "-"
    cfg["xp_targets"] = parse_targets(ask_line("XP targets", current, targets_problem))


def edit_strategy(cfg):
    """Pick the strategy to play."""
    ui.heading("Strategy")
    names = list(strategy.available())
    for name in names:
        print(f"  {name}")
    print(f"  Your own strategy files go in {strategy.user_folder()}")
    cfg["strategy"] = ask_line("Strategy", cfg["strategy"], lambda text: None if text in names else "not in the list")


def edit_limits(cfg):
    """Change the session and daily time limits."""
    ui.heading("Limits")
    print("  Hours of bot play. 0 means no limit. Shorter sessions look less like a bot.")
    cfg["session"]["hours"] = ui.ask_number("Hours per session", cfg["session"]["hours"])
    cfg["session"]["daily_hours"] = ui.ask_number("Hours per day", cfg["session"]["daily_hours"])


def add_map(cfg, name):
    """Ask where an unknown map sits in the map menu. Return True if it was added."""
    ui.heading(f"Map '{name}'")
    print("  The bot does not know where this map is in the map menu.")
    category = ask_line("Category", "beginner", lambda text: None if text in maps.TABS else "not a category")
    page = int(ui.ask_number("Page inside that category, counting from 1", 1)) - 1
    slot = int(ui.ask_number("Slot on the page, 1-6, left to right, top row first", 1)) - 1
    location = {"category": category, "page": page, "slot": slot}
    if maps.location_problem(location):
        ui.error(maps.location_problem(location))
        return False
    cfg["maps"][name] = {**location, "spots": {}, "lists": {}}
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
    """Record screen probes, one screen at a time."""
    while True:
        ui.heading("Screen probes")
        print("  Optional. Each one lets the bot recognise a screen and react faster.")
        names = list(screens.KNOWN)
        options = [
            (str(index + 1), f"{name}{'  (recorded)' if name in cfg['probes'] else ''}")
            for index, name in enumerate(names)
        ]
        choice = ui.choose([*options, ("q", "Back")])
        if choice == "q":
            return
        if calibrate.probe(cfg, names[int(choice) - 1]):
            settings.save(cfg)
            ui.ok("Saved.")


# -- commands -----------------------------------------------------------------


def start(cfg, runs=None, hours=None, plan=None):
    """Run a farming session and print its summary."""
    chosen = load_plan(cfg)
    if not chosen:
        return
    gaps = settings.missing(cfg, chosen)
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
    run = session.Session(cfg, game, plan)
    ui.info(f"Playing {chosen.name}. F10 stops, F9 stops after this match, F8 pauses.")
    try:
        run.farm(runs, hours)
    except inputs.Stop:
        ui.warn("Stopped by you.")
    except RuntimeError as problem:
        ui.error(f"Stopped: {problem}")
    ui.info(f"Session: {run.summary()}. Bot time today: {settings.seconds_today() / 3600:.1f} h")


def show_stats():
    """Print what the bot has done today and in total."""
    entries = settings.history()
    today = time.strftime("%Y-%m-%d")
    for title, chosen in (("Today", [entry for entry in entries if entry["day"] == today]), ("All time", entries)):
        totals = settings.totals(chosen)
        results = ", ".join(f"{count} {result}" for result, count in totals["results"].items()) or "none"
        spent = ", ".join(f"{tower} ${cash:,}" for tower, cash in totals["spent"].items()) or "not recorded"
        ui.heading(title)
        ui.rows([
            ("Matches", f"{totals['matches']} ({results})"),
            ("Bot time", f"{totals['seconds'] / 3600:.1f} h, {totals['average'] / 60:.1f} min per match"),
            ("Level-ups seen", str(totals["level_ups"])),
            ("Cash spent", spent),
        ])  # fmt: skip


def show_strategies(copy=None):
    """List the strategies, or copy one into the user's folder for editing."""
    if copy:
        try:
            ui.ok(f"Edit this file: {strategy.copy_to_user(copy)}")
        except strategy.Invalid as problem:
            ui.error(str(problem))
        return
    ui.heading("Strategies")
    for name in strategy.available():
        try:
            plan = strategy.load(name)
            print(f"  {name}: {plan.map}, {plan.difficulty}, {plan.mode}")
        except strategy.Invalid as problem:
            print(f"  {ui.paint(str(problem), 'red')}")
    print(f"\n  Your own strategy files go in {strategy.user_folder()}")


MENU = [
    ("1", "Start (be on the BTD6 home screen)", None),
    ("2", "Choose the towers to farm", edit_rotation),
    ("3", "XP targets", edit_targets),
    ("4", "Choose the strategy", edit_strategy),
    ("5", "Record positions (be inside a match)", record_positions),
    ("6", "Record screen probes", record_screens),
    ("7", "Session and daily limits", edit_limits),
    ("8", "Statistics", None),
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
        if choice == "8":
            show_stats()
            continue
        next(action for key, _, action in MENU if key == choice)(cfg)
        settings.save(cfg)
        ui.ok("Saved.")


def main(argv=None):
    """Entry point of the btd6-farm command."""
    commands = ["menu", "run", "calibrate", "screens", "strategies", "stats", "config"]
    parser = argparse.ArgumentParser(prog="btd6-farm", description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", default="menu", choices=commands)
    parser.add_argument("--runs", type=int, help="run: stop after this many matches")
    parser.add_argument("--hours", type=float, help="run: stop after this many hours (overrides the saved limit)")
    parser.add_argument("--towers", type=towers.parse_plan, help='run: towers to farm, e.g. "druid:2-0-5 ace:2-0-5"')
    parser.add_argument("--strategy", help="run, calibrate: use this strategy instead of the saved one")
    parser.add_argument("--copy", metavar="NAME", help="strategies: copy NAME into your folder to edit it")
    args = parser.parse_args(argv)

    cfg = settings.load()
    towers.configure(cfg["keys"])
    if args.strategy:
        cfg["strategy"] = args.strategy
    if args.command == "menu":
        menu(cfg)
    elif args.command == "run":
        start(cfg, args.runs, args.hours, args.towers)
    elif args.command == "calibrate":
        record_positions(cfg)
        settings.save(cfg)
        ui.ok("Saved.")
    elif args.command == "screens":
        record_screens(cfg)
    elif args.command == "strategies":
        show_strategies(args.copy)
    elif args.command == "stats":
        show_stats()
    else:
        show_status(cfg)
        print(f"\n  Settings file: {settings.config_path()}")
