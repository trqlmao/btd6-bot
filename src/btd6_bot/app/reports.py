"""Read-only screens: the status panel, statistics and the strategy list."""

from rich.markup import escape

from ..core import settings, ui
from ..human import inputs
from ..play import strategy
from ..rules import records, towers
from . import views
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
