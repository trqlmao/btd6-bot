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
btd6-farm mcp                serve MCP on stdin/stdout, for an agent's client to start
btd6-farm --mcp [PORT]       menu or run, plus MCP on 127.0.0.1 (default port 8765)
"""

import argparse
import time

from rich.markup import escape

from . import calibrate, inputs, knowledge, maps, mcp_server, progress, screens, settings, strategy, towers, ui
from .control import ControlError, Controller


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
    used = settings.seconds_today() / 3600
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
            targets = "  ".join(f"{tower} {xp:,}" for tower, xp in cfg["xp_targets"].items())
            rows.append(("Farming", ui.paint(towers.format_plan(cfg["rotation"])) + ui.paint("  one per match", "dim")))
            rows.append(("XP targets", ui.paint(targets) if targets else ui.paint("none", "dim")))
        goal = cfg.get("money_goal", 0)
        shown_goal = "price of every hero not owned" if goal == "heroes" else f"{goal:,}" if goal else ""
        rows.append(("Money goal", ui.paint(shown_goal) if shown_goal else ui.paint("none", "dim")))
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
    ui.panel("BTD6 farm", rows, subtitle="F10 stop · F9 finish · F8 pause")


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


def goal_problem(text):
    """Return what is wrong with a typed monkey money goal, or None."""
    try:
        progress.parse_goal(text)
    except ValueError as problem:
        return str(problem)
    return None


def edit_targets(cfg):
    """Change the tower XP at which a tower stops being farmed."""
    ui.heading("XP targets")
    ui.say("A tower leaves the rotation once it has this much XP, as tower:xp.")
    ui.say("The session ends when every tower is done. '-' for none.")
    current = " ".join(f"{tower}:{xp}" for tower, xp in cfg["xp_targets"].items()) or "-"
    cfg["xp_targets"] = parse_targets(ask_line("XP targets", current, targets_problem))
    ui.say()
    ui.say("The session also ends at a monkey money balance: a number, 'heroes' for the")
    ui.say("price of every hero you do not own yet, or 0 for none.")
    cfg["money_goal"] = progress.parse_goal(ask_line("Monkey money goal", str(cfg.get("money_goal", 0)), goal_problem))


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


# -- commands -----------------------------------------------------------------


def start(controller, runs=None, hours=None, plan=None):
    """Start a session in the background. Return True if it started."""
    try:
        chosen = controller.start(runs, hours, plan)
    except ControlError as problem:
        ui.error(str(problem))
        return False
    ui.ok(f"Playing {chosen.name}. F10 stops, F9 stops after this match, F8 pauses.")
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
    periods = [settings.totals([entry for entry in entries if entry["day"] == today]), settings.totals(entries)]

    def line(label, show):
        return [label, *(escape(show(totals)) for totals in periods)]

    def hourly(totals, key):
        return f"{totals[key] * 3600 / totals['seconds']:,.0f}" if totals["seconds"] else "-"

    def results(totals):
        return ", ".join(f"{count} {result}" for result, count in totals["results"].items()) or "none"

    ui.heading("Statistics")
    ui.table(["", "Today", "All time"], [
        line("Matches", lambda t: f"{t['matches']} ({results(t)})"),
        line("Bot time", lambda t: f"{t['seconds'] / 3600:.1f} h"),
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


MEDAL_ROWS = 8  # maps listed as closest to every medal


def show_account(controller):
    """Print monkey money, rank and the monkey knowledge that changes what the bot pays."""
    try:
        game = controller.attach()
    except ControlError as problem:
        ui.warn(str(problem))
        return
    account = game.account()
    info = game.knowledge()
    rows = []
    if account:
        rows += [
            ("Monkey money", ui.paint(f"{account['monkey_money']:,}", "accent")),
            ("Rank", ui.paint(account["rank"])),
        ]
        per_match = settings.expected_money(controller.cfg["strategy"])
        if per_match:
            rows.append(("Per match", ui.paint(f"about +{per_match:,.0f}", "good")))
    options = game.game_settings()
    if options:
        names = {"auto_start": "auto start", "double_cash": "double cash", "drop_and_lock": "drop and lock",
                 "hints": "hints"}  # fmt: skip
        rows.append(("Game settings", "  ".join(
            ui.paint(f"{label} {'on' if options[key] else 'off'}", "good" if options[key] else "dim")
            for key, label in names.items()
        )))  # fmt: skip
    if info:
        state = ui.paint("on", "good") if info["enabled"] else ui.paint("switched off in the game", "warn")
        rows.append(("Knowledge", ui.paint(f"{len(info['owned'])} owned, ") + state))
        if info["disabled"]:
            rows.append(("Disabled", ui.paint(", ".join(info["disabled"]), "warn")))
    ui.console.print()
    ui.panel("Account", rows or [("Profile", ui.paint("cannot be read", "warn"))])
    show_heroes(game, account)
    show_medals(game)
    if not info:
        return
    effects = knowledge.active(info)
    groups = [
        ("Tower prices", "TowerDiscount"),
        ("Upgrade prices", "UpgradeCost"),
        ("Free towers", "FreeTower"),
        ("Starting cash", "StartingCash"),
        ("Tower XP", "TowerXp"),
        ("Monkey money", "MonkeyMoney"),
    ]
    body = []
    for title, kind in groups:
        for index, effect in enumerate(e for e in effects if e["kind"] == kind):
            label = ui.paint(title, "label") if index == 0 else ""
            body.append([label, escape(effect["knowledge"]), escape(knowledge.describe(effect))])
    if body:
        ui.table(["", "Knowledge", "Effect"], body, title="What the bot accounts for")


def show_heroes(game, account):
    """Print the heroes not owned yet, their prices, and what is left to save."""
    heroes = game.heroes()
    if not heroes:
        ui.warn("Heroes cannot be read.")
        return
    missing = progress.missing_heroes(heroes)
    selected = progress.shown(heroes["selected"] or "?")
    owned = len(heroes["owned"] & heroes["prices"].keys())  # the profile also keeps heroes no longer sold
    title = f"Heroes: {owned} of {len(heroes['prices'])} owned, {selected} selected"
    if not missing:
        ui.heading(title)
        ui.say(ui.paint("Every hero is owned.", "good"))
        return
    balance = account["monkey_money"] if account else None
    body, running = [], 0
    for hero, price in missing:
        running += price
        reach = ui.paint("affordable", "good") if balance is not None and balance >= running else ""
        body.append([escape(progress.shown(hero)), f"{price:,}", f"{running:,}", reach])
    ui.table(["Hero to buy", "Price>", "Running total>", ""], body, title=title)
    if balance is not None:
        ui.say(
            ui.paint(f"{max(progress.heroes_cost(heroes) - balance, 0):,} monkey money to go for all of them.", "dim")
        )


def show_medals(game):
    """Print single-player medal totals and the maps closest to every medal."""
    summary = progress.medal_summary(game.medals())
    if not summary["maps"]:
        ui.warn("Medals cannot be read.")
        return
    title = (
        f"Medals: {summary['earned']:,} of {summary['possible']:,} on {summary['maps']} maps you have opened, "
        f"{summary['complete']} complete"
    )
    body = [
        [escape(progress.shown(name)), f"{earned}/{progress.MEDALS_PER_MAP}", escape(", ".join(missing))]
        for name, earned, missing in summary["closest"][:MEDAL_ROWS]
    ]
    ui.table(["Closest maps", "Medals>", "Missing"], body, title=title)
    ui.say(ui.paint("Single-player medals only; co-op medals are not counted.", "dim"))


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
    "Set up",
    ("2", "Towers to farm"),
    ("3", "XP and monkey money goals"),
    ("4", "Strategy"),
    ("7", "Session and daily limits"),
    "Record",
    ("5", "Positions (be inside a match)"),
    ("6", "Screen probes"),
    "Look",
    ("8", "Statistics"),
    ("9", "Account: money, heroes, medals, knowledge"),
    ("q", "Quit"),
]
RUNNING_MENU = [
    "Session",
    ("p", "Pause / resume"),
    ("f", "Finish after this match"),
    ("s", "Stop now"),
    ("r", "Refresh"),
    "Change from the next match",
    ("2", "Towers to farm"),
    ("3", "XP and monkey money goals"),
    ("7", "Session and daily limits"),
    "Look",
    ("8", "Statistics"),
    ("9", "Account: money, heroes, medals, knowledge"),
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
        if choice == "1":
            ui.clear()
            if not start(controller):
                ui.back()  # keep the reason on screen
        elif choice in ("8", "9"):
            ui.clear()
            show_stats() if choice == "8" else show_account(controller)
            ui.back()
        elif choice in ("p", "f", "s"):
            try:
                {"p": lambda: controller.pause(not inputs.paused), "f": controller.finish, "s": controller.stop}[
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
        ui.error('The MCP server needs an extra package: pip install "btd6-farm[mcp]"')
        return False
    ui.ok(f"MCP server: {url}")
    return True


def main(argv=None):
    """Entry point of the btd6-farm command."""
    commands = ["menu", "run", "calibrate", "screens", "strategies", "stats", "account", "config", "mcp"]
    parser = argparse.ArgumentParser(prog="btd6-farm", description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", default="menu", choices=commands)
    parser.add_argument("--runs", type=int, help="run: stop after this many matches")
    parser.add_argument("--hours", type=float, help="run: stop after this many hours (overrides the saved limit)")
    parser.add_argument("--towers", type=towers.parse_plan, help='run: towers to farm, e.g. "druid:2-0-5 ace:2-0-5"')
    parser.add_argument("--strategy", help="run, calibrate: use this strategy instead of the saved one")
    parser.add_argument("--copy", metavar="NAME", help="strategies: copy NAME into your folder to edit it")
    parser.add_argument(
        "--mcp", metavar="PORT", type=int, nargs="?", const=8765, help="menu, run: also serve MCP on 127.0.0.1:PORT"
    )
    parser.add_argument("--live", action="store_true", help="mcp: let the MCP client click and type in the game")
    args = parser.parse_args(argv)

    cfg = settings.load()
    towers.configure(cfg["keys"])
    if args.strategy:
        cfg["strategy"] = args.strategy
    if args.live:
        cfg["mcp_live_input"] = True
    controller = Controller(cfg)
    if args.command == "mcp":
        try:
            mcp_server.serve_stdio(controller)
        except ImportError:
            ui.error('The MCP server needs an extra package: pip install "btd6-farm[mcp]"')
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
        show_account(controller)
    else:
        show_status(cfg)
        ui.say(ui.paint(f"Settings file: {settings.config_path()}", "dim"))
