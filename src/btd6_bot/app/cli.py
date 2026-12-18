"""Command line: an interactive menu, plus direct commands for scripts.

btd6-bot                    interactive menu
btd6-bot run                start with the saved settings
btd6-bot run --runs 10 --hours 1 --towers "druid:2-0-5 ace:2-0-5"
btd6-bot run --strategy NAME
btd6-bot calibrate          record the map positions of the current strategy
btd6-bot screens            record screen probes
btd6-bot strategies         list strategies; --copy NAME to get one to edit
btd6-bot stats              what the bot has done so far
btd6-bot config             show the settings and where they are stored
btd6-bot mcp                serve MCP on stdin/stdout, for an agent's client to start
btd6-bot --mcp [PORT]       menu or run, plus MCP on 127.0.0.1 (default port 8765)
"""

import argparse
import time

from rich.markup import escape

from ..app import calibrate, mcp_server, pages
from ..app.control import ControlError, Controller
from ..core import settings, ui
from ..game import screens
from ..human import inputs
from ..play import recorder, strategy
from ..rules import maps, progress, records, towers

MCP_MISSING = 'The MCP server needs an extra package: pip install "btd6-bot[mcp]"'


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


def show_status(cfg, bot=None):
    """Print the current settings in a panel; `bot` is a line about the running session."""
    plan = load_plan(cfg)
    used = records.hours(records.seconds_today(settings.history()))
    rows = []
    if bot:
        rows.append(("Bot", bot))
    rows.append(("Strategy", ui.paint(cfg["strategy"], "accent")))
    if plan:
        gaps = settings.missing(cfg, plan)
        rows.append(
            (
                "Plays",
                ui.paint(f"{plan.map.replace('_', ' ').title()} · {plan.difficulty.title()} · {plan.mode.title()}"),
            )
        )
        if plan.farms:
            targets = "  ".join(
                f"{tower} {xp:,}" if isinstance(xp, int) else f"{tower} {xp}" for tower, xp in cfg["xp_targets"].items()
            )
            rows.append(("Farming", ui.paint(towers.format_plan(cfg["rotation"])) + ui.paint("  one per match", "dim")))
            rows.append(("XP targets", ui.paint(targets) if targets else ui.paint("none", "dim")))
        goal = cfg.get("money_goal", 0)
        shown_goal = "price of every hero not owned" if goal == "heroes" else f"{goal:,}" if goal else ""
        rows.append(("Money goal", ui.paint(shown_goal) if shown_goal else ui.paint("none", "dim")))
        instas = "  ".join(f"{key} {count}" for key, count in cfg.get("insta_goals", {}).items())
        rows.append(("Insta goals", ui.paint(instas) if instas else ui.paint("none", "dim")))
        rows.append(
            ("Positions", ui.paint("missing: " + ", ".join(gaps), "warn") if gaps else ui.paint("recorded", "good"))
        )
    probes = ", ".join(cfg["probes"])
    rows += [
        ("Screen probes", ui.paint(probes) if probes else ui.paint("none (home is needed to start)", "warn")),
        ("Limits", ui.paint(
            f"{hours_text(cfg['session']['hours'])} per session · {hours_text(cfg['session']['daily_hours'])} per day"
        ) + ui.paint(f"  {used:.1f} h used today", "dim")),
    ]  # fmt: skip
    ui.console.print()
    ui.panel("BTD6 bot", rows, subtitle="F10 stop · F9 finish · F8 pause · F7 do not disturb")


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
    ui.say(ui.paint("Towers: ", "label") + ui.paint(" ".join(towers.HOTKEYS), "dim"))
    ui.say("Write each as name:top-mid-bottom, separated by spaces. One is farmed per match, in turn.")
    cfg["rotation"] = towers.parse_plan(ask_line("Farm towers", towers.format_plan(cfg["rotation"]), plan_problem))


def parse_targets(text):
    """Parse 'druid:1500000 ace:paragon' into {tower: xp or "paragon"}; '-' is none."""
    targets = {}
    for entry in text.replace(",", " ").split():
        if entry == "-":
            continue
        name, _, amount = entry.partition(":")
        if amount.lower() == "paragon":
            targets[towers.normalize(name)] = "paragon"
            continue
        if not amount.replace("_", "").isdigit():
            raise ValueError(f"{entry}: write tower:xp or tower:paragon, e.g. druid:1500000")
        targets[towers.normalize(name)] = int(amount)
    return targets


def targets_problem(text):
    """Return what is wrong with typed XP targets, or None."""
    try:
        parse_targets(text)
    except ValueError as problem:
        return str(problem)
    return None


def goal_problem(text):
    """Return what is wrong with a typed monkey money goal, or None."""
    try:
        progress.parse_goal(text)
    except ValueError as problem:
        return str(problem)
    return None


def insta_goal_problem(text):
    """Return what is wrong with typed insta goals, or None."""
    try:
        progress.parse_insta_goals(text, towers.normalize)
    except ValueError as problem:
        return str(problem)
    return None


def edit_targets(cfg):
    """Change the tower XP at which a tower stops being farmed."""
    ui.heading("XP targets")
    ui.say("A tower leaves the rotation once it has this much XP, as tower:xp.")
    ui.say("tower:paragon means the XP that unlocks its paragon, read from the game.")
    ui.say("The session ends when every tower is done. '-' for none.")
    current = " ".join(f"{tower}:{xp}" for tower, xp in cfg["xp_targets"].items()) or "-"
    cfg["xp_targets"] = parse_targets(ask_line("XP targets", current, targets_problem))
    ui.say()
    ui.say("The session also ends at a monkey money balance: a number, 'heroes' for the")
    ui.say("price of every hero you do not own yet, or 0 for none.")
    cfg["money_goal"] = progress.parse_goal(ask_line("Monkey money goal", str(cfg.get("money_goal", 0)), goal_problem))
    ui.say()
    ui.say("And at insta monkey counts: total:200 for all of them, or a tower, e.g. druid:10.")
    ui.say("Insta monkeys come from collection events and achievements, not from plain wins. '-' for none.")
    current = " ".join(f"{key}:{count}" for key, count in cfg.get("insta_goals", {}).items()) or "-"
    cfg["insta_goals"] = progress.parse_insta_goals(
        ask_line("Insta goals", current, insta_goal_problem), towers.normalize
    )


def edit_strategy(cfg):
    """Pick the strategy to play."""
    ui.heading("Strategy")
    names = list(strategy.available())
    for name in names:
        ui.say(ui.paint(name, "accent" if name == cfg["strategy"] else ""))
    ui.say(ui.paint(f"Your own strategy files go in {strategy.user_folder()}", "dim"))
    cfg["strategy"] = ask_line("Strategy", cfg["strategy"], lambda text: None if text in names else "not in the list")


def edit_limits(cfg):
    """Change the session and daily time limits."""
    ui.heading("Limits")
    ui.say("Hours of bot play. 0 means no limit. Shorter sessions look less like a bot.")
    cfg["session"]["hours"] = ui.ask_number("Hours per session", cfg["session"]["hours"])
    cfg["session"]["daily_hours"] = ui.ask_number("Hours per day", cfg["session"]["daily_hours"])
    shots = "on" if cfg.get("screenshots") else "off"
    answer = ui.ask("Screenshots when something goes wrong (on/off)", shots,
                    lambda a: None if a.lower() in ("on", "off") else "on or off")  # fmt: skip
    cfg["screenshots"] = answer.lower() == "on"
    sound = "on" if cfg.get("sound", True) else "off"
    answer = ui.ask("Sound when the bot needs you (on/off)", sound,
                    lambda a: None if a.lower() in ("on", "off") else "on or off")  # fmt: skip
    cfg["sound"] = answer.lower() == "on"
    inputs.state.configure(sound=cfg["sound"])


def add_map(cfg, name):
    """Ask where an unknown map sits in the map menu. Return True if it was added."""
    ui.heading(f"Map '{name}'")
    ui.say("The bot does not know where this map is in the map menu.")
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
        ui.say("Each one lets the bot recognise a screen. 'home' is needed to start; the rest are optional.")
        names = list(screens.KNOWN)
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
    key = ui.ask("Strategy name", "my-strategy", lambda a: None if a.replace("-", "").replace("_", "").isalnum()
                 else "letters, digits, - and _ only")  # fmt: skip
    try:
        path = recorder.record(controller.attach(), controller.cfg, key)
    except (ControlError, RuntimeError, strategy.Invalid) as problem:
        ui.error(str(problem))
        return
    ui.ok(f"Saved {path}. Pick it under Strategy (menu 4), or use it in a medal run.")


# -- commands -----------------------------------------------------------------


def start(controller, runs=None, hours=None, plan=None, medals=False):
    """Start a session in the background. Return True if it started."""
    try:
        chosen = controller.start(runs, hours, plan, medals=medals)
    except ControlError as problem:
        ui.error(str(problem))
        return False
    what = "strategies for missing medals" if medals else chosen.name
    ui.ok(f"Playing {what}. F10 stops, F9 stops after this match, F8 pauses, F7 do not disturb.")
    return True


def run_to_the_end(controller, runs, hours, plan):
    """Play a session in the foreground, for the `run` command."""
    if start(controller, runs, hours, plan):
        try:
            controller.wait()
        except KeyboardInterrupt:
            controller.stop()


def show_stats():
    """Print what the bot has done today and in total."""
    entries = settings.history()
    today = time.strftime("%Y-%m-%d")
    periods = [records.totals([entry for entry in entries if entry["day"] == today]), records.totals(entries)]

    def line(label, show):
        return [label, *(escape(show(totals)) for totals in periods)]

    def hourly(totals, key):
        return f"{totals[key] / records.hours(totals['seconds']):,.0f}" if totals["seconds"] else "-"

    def results(totals):
        return ", ".join(f"{count} {result}" for result, count in totals["results"].items()) or "none"

    ui.heading("Statistics")
    ui.table(["", "Today", "All time"], [
        line("Matches", lambda t: f"{t['matches']} ({results(t)})"),
        line("Bot time", lambda t: ui.hours(t["seconds"])),
        line("Per match", lambda t: f"{t['average'] / 60:.1f} min"),
        line("Tower XP gained", lambda t: f"{t['xp']:,}"),
        line("Monkey money gained", lambda t: f"{t['monkey_money']:,}"),
        line("Monkey money per hour", lambda t: hourly(t, "monkey_money")),
        line("Tower XP per hour", lambda t: hourly(t, "xp")),
        line("Level-ups seen", lambda t: str(t["level_ups"])),
        *(
            line(f"Cash on {tower}", lambda t, tower=tower: f"${t['spent'].get(tower, 0):,}")
            for tower in periods[1]["spent"]
        ),
    ])  # fmt: skip


def show_strategies(copy=None):
    """List the strategies, or copy one into the user's folder for editing."""
    if copy:
        try:
            ui.ok(f"Edit this file: {strategy.copy_to_user(copy)}")
        except strategy.Invalid as problem:
            ui.error(str(problem))
        return
    body = []
    for name in strategy.available():
        try:
            plan = strategy.load(name)
            body.append([ui.paint(name, "accent"), escape(plan.map), escape(plan.difficulty), escape(plan.mode)])
        except strategy.Invalid as problem:
            body.append([escape(name), ui.paint(str(problem), "bad"), "", ""])
    ui.heading("Strategies")
    ui.table(["Name", "Map", "Difficulty", "Mode"], body)
    ui.say(ui.paint(f"Your own strategy files go in {strategy.user_folder()}", "dim"))


IDLE_MENU = [
    "Play",
    ("1", "Start (be on the BTD6 home screen)"),
    ("m", "Medal run: your strategies for medals you are missing"),
    "Set up",
    ("2", "Towers to farm"),
    ("3", "Goals: XP, monkey money, insta monkeys"),
    ("4", "Strategy"),
    ("7", "Limits, screenshots and sound"),
    ("d", "Do not disturb on / off (F7): no alerts, hands off the mouse"),
    "Record",
    ("5", "Positions (be inside a match)"),
    ("6", "Screen probes"),
    ("r", "Strategy recorder: play a match yourself, get a strategy"),
    "Look",
    ("8", "Statistics"),
    ("9", "Account: heroes, medals, achievements, instas, powers"),
    ("q", "Quit"),
]
RUNNING_MENU = [
    "Session",
    ("p", "Pause / resume"),
    ("d", "Do not disturb on / off (F7): no alerts, hands off the mouse"),
    ("f", "Finish after this match"),
    ("s", "Stop now"),
    ("r", "Refresh"),
    "Change from the next match",
    ("2", "Towers to farm"),
    ("3", "Goals: XP, monkey money, insta monkeys"),
    ("7", "Limits, screenshots and sound"),
    "Look",
    ("8", "Statistics"),
    ("9", "Account: heroes, medals, achievements, instas, powers"),
    ("q", "Quit (stops the session)"),
]
EDITS = {
    "2": edit_rotation,
    "3": edit_targets,
    "4": edit_strategy,
    "5": record_positions,
    "6": record_screens,
    "7": edit_limits,
}


def menu(controller):
    """Show the menu until the user quits; it stays usable while a session runs.

    Every change is saved at once, and a running session picks it up at its
    next match. Recording is left out while running: it uses F8 and F9,
    which pause and end the session.
    """
    cfg = controller.cfg
    notice = None  # one line shown under the panel, e.g. that a change was saved
    while True:
        running = controller.running()
        ui.clear()
        show_status(cfg, ui.paint(controller.describe(), "good" if running else "dim"))
        if notice:
            notice()
            notice = None
        choice = ui.choose(RUNNING_MENU if running else IDLE_MENU)
        if choice == "q":
            controller.stop()
            return
        if choice == "r" and not running:
            ui.clear()
            record_strategy(controller)
            ui.back()
        elif choice in ("1", "m"):
            ui.clear()
            if not start(controller, medals=choice == "m"):
                ui.back()  # keep the reason on screen
        elif choice in ("8", "9"):
            ui.clear()
            if choice == "8":
                show_stats()
                ui.back()
            else:
                pages.account_menu(controller)
        elif choice == "d":
            inputs.set_quiet(not inputs.state.quiet)
        elif choice in ("p", "f", "s"):
            try:
                {"p": lambda: controller.pause(not inputs.state.paused), "f": controller.finish, "s": controller.stop}[
                    choice
                ]()
            except ControlError as problem:  # the session ended while the menu was showing
                notice = lambda problem=problem: ui.warn(str(problem))  # noqa: E731
        elif choice in EDITS:
            ui.clear()
            EDITS[choice](cfg)
            settings.save(cfg)
            notice = lambda: ui.ok("Saved.")  # noqa: E731


def serve_mcp(controller, port):
    """Start the local MCP server next to the menu. Return True if it is up."""
    try:
        url = mcp_server.serve_http(controller, port)
    except ImportError:
        ui.error(MCP_MISSING)
        return False
    except (OSError, ValueError) as problem:
        ui.error(str(problem))
        return False
    ui.ok(f"MCP server: {url}")
    return True


def main(argv=None):
    """Entry point of the btd6-bot command."""
    commands = ["menu", "run", "calibrate", "screens", "strategies", "stats", "account", "config", "mcp"]
    parser = argparse.ArgumentParser(prog="btd6-bot", description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", default="menu", choices=commands)
    parser.add_argument("--runs", type=int, help="run: stop after this many matches")
    parser.add_argument("--hours", type=float, help="run: stop after this many hours (overrides the saved limit)")
    parser.add_argument("--towers", type=towers.parse_plan, help='run: towers to farm, e.g. "druid:2-0-5 ace:2-0-5"')
    parser.add_argument("--strategy", help="run, calibrate: use this strategy instead of the saved one")
    parser.add_argument("--copy", metavar="NAME", help="strategies: copy NAME into your folder to edit it")
    parser.add_argument(
        "--mcp",
        metavar="PORT",
        type=int,
        nargs="?",
        const=mcp_server.DEFAULT_PORT,
        help="menu, run: also serve MCP on 127.0.0.1:PORT",
    )
    parser.add_argument("--live", action="store_true", help="mcp: let the MCP client click and type in the game")
    args = parser.parse_args(argv)

    cfg = settings.load()
    towers.configure(cfg["keys"])
    if args.strategy and args.command in ("run", "calibrate"):
        cfg["strategy"] = args.strategy
    controller = Controller(cfg, live_input=args.live)
    if args.command == "mcp":
        try:
            mcp_server.serve_stdio(controller)
        except ImportError:
            ui.error(MCP_MISSING)
        finally:
            controller.stop()
        return
    port = args.mcp or cfg["mcp_port"]
    if port and args.command in ("menu", "run"):
        serve_mcp(controller, port)
    if args.command == "menu":
        menu(controller)
    elif args.command == "run":
        run_to_the_end(controller, args.runs, args.hours, args.towers)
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
    elif args.command == "account":
        pages.show_everything(controller)
    else:
        show_status(cfg)
        ui.say(ui.paint(f"Settings file: {settings.config_path()}", "dim"))
