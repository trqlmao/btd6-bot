"""Read-only screens: the status panel, statistics and the strategy list."""

from rich.markup import escape

from ..core import settings, ui
from ..human import inputs
from ..play import strategy
from ..rules import records, towers
from . import views
from .control import ControlError
from .editors import load_plan


def hours_text(hours):
    """Describe an hour limit, where 0 means none."""
    return f"{hours:g} h" if hours else "no limit"


def show_status(cfg, bot=None, running=False, game=None):
    """Print the current settings in a panel.

    `bot` is a line about the session, `running` whether one runs, and
    `game` the attached reader: while a session runs, the screen the game
    shows is read from it (memory only, no input).
    """
    plan = load_plan(cfg)
    used = records.hours(records.seconds_today(settings.history()))
    rows = []
    badge = None
    if bot:
        badge = ui.chip("RUNNING", "chip.on") if running else ui.chip("IDLE", "chip.off")
        rows.append(("Bot", bot))
    if running and game is not None:
        where = views.screen_name(game)
        rows.append(("Game screen", ui.paint(where) if where else ui.paint("between screens", "dim")))
    rows.append(("Strategy", ui.paint(cfg["strategy"], "accent")))
    if plan:
        gaps = settings.missing(cfg, plan)
        shown = f"{plan.map.replace('_', ' ').title()} · {plan.difficulty.title()} · {plan.mode.title()}"
        rows.append(("Plays", ui.paint(shown)))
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
        )),
        ("Beeps", ui.paint("on") if cfg.get("sound", True) else ui.paint("off", "dim")),
        ("Tab out", ui.paint("on") if cfg.get("tab_out", False) else ui.paint("off", "dim")),
        ("Today", (ui.bar(used, cfg["session"]["daily_hours"]) + "  " if cfg["session"]["daily_hours"] else "")
         + ui.paint(f"{used:.1f} h played", "dim")),
    ]  # fmt: skip
    ui.console.print()
    ui.panel("BTD6 bot", rows, subtitle=inputs.KEYS_HELP, badge=badge)


def show_stats(game=None):
    """Print what the bot has done today and in total, and the game's screen when `game` is attached."""
    entries = settings.history()
    today = records.today()
    periods = [records.totals([entry for entry in entries if entry["day"] == today]), records.totals(entries)]

    def line(label, show):
        """Return a table row: the label, then `show` of each period."""
        return [label, *(escape(show(totals)) for totals in periods)]

    def hourly(totals, key):
        """Return `key` per hour of bot time, or '-' before any play."""
        return f"{totals[key] / records.hours(totals['seconds']):,.0f}" if totals["seconds"] else "-"

    def results(totals):
        """Return the match results as '3 victory, 1 defeat'."""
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
    where = views.screen_name(game) if game is not None else None
    if where:
        ui.say(ui.paint("Game screen: ", "label") + ui.paint(where))


LEAKS_SHOWN = 4  # rounds named per strategy, the leakiest first
TOWERS_SHOWN = 3  # tower types named per tested round
SLOWEST_ROUNDS = 8  # rounds listed, the longest first
SPAN_TITLES = {"phase": "Where a match goes", "menu": "Menu steps", "step": "Strategy steps", "wait": "Waiting"}


def show_timings(cfg):
    """Print where the time of the strategy's last matches went, and what the bot costs the PC."""
    try:
        found = views.timings(cfg)
    except ControlError as problem:
        ui.say(ui.paint(str(problem), "dim"))
        return
    ui.heading("Timings")
    memory = f" · {found['memory_mb']:.0f} MB of memory" if found["memory_mb"] else ""
    ui.say(escape(f"{found['strategy']}, last {found['matches']} matches: {found['seconds'] / 60:.1f} min each"))
    ui.say(ui.paint(f"The bot used {found['cpu_share']:.1%} of one processor core{memory}", "dim"))
    for group, title in SPAN_TITLES.items():
        rows = found["spans"].get(group)
        if rows:
            ui.table([title, "Per match>", "Times>", "Each>", "Longest>"], [
                [escape(row["name"]), f"{row['seconds']:.1f} s", f"{row['times']:.1f}", f"{row['average']:.1f} s",
                 f"{row['longest']:.1f} s"]
                for row in rows
            ])  # fmt: skip
    slowest = sorted(found["rounds"], key=lambda row: -row["average"])[:SLOWEST_ROUNDS]
    if slowest:
        ui.table(["Slowest rounds", "Average>", "Longest>"], [
            [f"Round {row['round']}", f"{row['average']:.1f} s", f"{row['longest']:.1f} s"] for row in slowest
        ])  # fmt: skip
        ui.say(ui.paint("Round times are good to a few seconds: the bot looks about every 2.", "dim"))


def show_results():
    """Print how well each strategy did in its last matches, best first for the same map and mode."""
    try:
        found = views.strategy_results()
    except ControlError as problem:
        ui.say(ui.paint(str(problem), "dim"))
        return
    ui.heading("Results")
    ui.table(["Strategy", "Plays", "Won>", "Lives lost>", "Leaks at", "Spent>", "Time>"], [
        [escape(row["strategy"]), escape(row["plays"]), f"{row['wins']}/{row['matches'] - row['unfinished']}",
         "-" if row["lives_lost"] is None else f"{row['lives_lost']:.1f}",
         ", ".join(str(leak["round"]) for leak in row["leaks"][:LEAKS_SHOWN]) or "-",
         "-" if row["cash_spent"] is None else f"${row['cash_spent']:,.0f}",
         "-" if row["seconds"] is None else f"{row['seconds'] / 60:.1f} min"]
        for row in found
    ])  # fmt: skip
    ui.say(ui.paint("Averages per finished match. Lives are seen about every 2 seconds.", "dim"))


def show_solves(found):
    """Print what the engine has solved, given as engine.solves() returns it."""
    if not found:
        ui.say(ui.paint("Nothing solved yet.", "dim"))
        return
    ui.heading("Solves")
    ui.table(["Map", "Difficulty", "Mode", "Attempts>", "Best", "Cost>"], [
        [escape(row["map"]), row["difficulty"], escape(row["mode"]), str(row["attempts"]),
         "won" if row["won"] else f"lost in round {row['last_round']}" if row["last_round"] else "-",
         "-" if row["cost"] is None else f"${row['cost']:,}"]
        for row in found
    ])  # fmt: skip


def make_strategy(controller, name, difficulty, mode):
    """Propose a strategy for the open map, save it as `name` and print what it buys when."""
    try:
        if not name:
            raise ControlError("Name it with --strategy NAME.")
        ui.detail("planning takes up to a minute")
        found = views.make_strategy(controller.attach(), controller.cfg, name, difficulty, mode)
    except (ControlError, RuntimeError) as problem:
        ui.error(str(problem))
        return
    ui.heading(f"{name}: {found['map']}, {difficulty} {mode}")
    ui.table(["Round>", "Buys", "Cost>"], [
        [str(buy["round"]), f"{buy['tower']} {'-'.join(map(str, buy['tiers']))}", f"${buy['cost']:,}"]
        for buy in found["buys"]
    ])  # fmt: skip
    if found["gaps"]:
        ui.warn(f"No answer found for round {', '.join(map(str, found['gaps']))}.")
    if found["no_key"]:
        ui.warn(f"Left out, as the game has no usable hotkey for them: {', '.join(found['no_key'])}")
    ui.ok(f"Saved to {found['path']}")
    ui.say(f"Test it before you play it: btd6-bot test --strategy {name}")


def show_budget(controller):
    """Print whether the strategy can pay for its steps in time."""
    try:
        found = views.strategy_budget(controller.attach(), controller.cfg["strategy"])
    except (ControlError, RuntimeError) as problem:
        ui.error(str(problem))
        return
    ui.heading(f"Budget of {found['strategy']}")
    ui.say(f"Rounds {found['rounds'][0]} to {found['rounds'][1]}, ${found['starting_cash']:,} to start with")
    ui.table(["Round>", "Buys", "Cost>", "Cash left>"], [
        [str(row["round"]), escape(row["what"]), f"${row['cost']:,}", f"${row['left']:,}"] for row in found["bought"]
    ])  # fmt: skip
    for row in found["problems"]:
        if row["cost"] is None:
            ui.warn(f"{row['what']}: needs an upgrade you have not unlocked")
            continue
        later = f"; there is enough by round {row['affordable_at']}" if row["affordable_at"] else ""
        ui.warn(f"round {row['round']}, {row['what']}: costs ${row['cost']:,}, cash ${row['cash']:,}{later}")
    if not found["problems"]:
        ui.ok("It can pay for every step in time.")
    for note in found["notes"]:
        ui.say(ui.paint(note, "dim"))


def show_test(found):
    """Print what a Sandbox test found, see play.sandbox.test."""
    ui.heading(f"Sandbox test of {found['strategy']}")
    ui.table(["Round>", "Lives lost>", "Time>", "Most damage"], [
        [str(row["round"]), f"{row['lives_lost']:,}" if row["finished"] else "did not end", f"{row['seconds']:.0f} s",
         escape(", ".join(f"{base} {done:,}" for base, done in list(row["damage"].items())[:TOWERS_SHOWN]))]
        for row in found["rounds"]
    ])  # fmt: skip
    held = found["holds_to"]
    ui.say(f"Holds to round {held}." if held else "The first round already leaked.")
    if found["leaks"]:
        ui.say(f"Leaks in round {', '.join(map(str, found['leaks']))}.")
    for note in found["notes"]:
        ui.say(ui.paint(note, "dim"))


def show_strategies(copy=None):
    """List the strategies, or copy one into the user's folder for editing."""
    if copy:
        try:
            ui.ok(f"Edit this file: {strategy.copy_to_user(copy)}")
        except strategy.Invalid as problem:
            ui.error(str(problem))
        return
    body = []
    for name, plays in views.strategies().items():
        if plays.startswith("invalid: "):
            body.append([escape(name), ui.paint(plays.removeprefix("invalid: "), "bad"), "", ""])
        else:
            body.append([ui.paint(name, "accent"), *(escape(part) for part in plays.split(", "))])
    ui.heading("Strategies")
    ui.table(["Name", "Map", "Difficulty", "Mode"], body)
    ui.say(ui.paint(f"Your own strategy files go in {strategy.user_folder()}", "dim"))
