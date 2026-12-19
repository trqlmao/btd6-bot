"""The interactive menu. It stays usable while a session runs on its worker thread.

The menu draws the status panel, offers the actions that make sense right
now (a different list while a session runs), and dispatches the choice.
Every change is saved at once; a running session reads the config again
before its next match.
"""

from ..core import settings, ui
from ..human import inputs
from . import editors, pages, reports
from .control import ControlError

IDLE_MENU = [
    "Play",
    ("1", "Start", "from the home screen"),
    ("m", "Medal run", "missing medals"),
    ("d", "Do not disturb", f"{inputs.QUIET_KEY.upper()} · hands off"),
    ("b", "Beeps", "switch"),
    ("t", "Tab out", "switch"),
    "Set up",
    ("2", "Towers to farm"),
    ("3", "Goals", "XP, money, instas"),
    ("4", "Strategy"),
    ("7", "Limits and sound"),
    "Record",
    ("5", "Positions", "inside a match"),
    ("6", "Screen probes"),
    ("r", "Recorder", "play, get a strategy"),
    "Look",
    ("8", "Statistics"),
    ("9", "Account", "heroes, medals, paragons"),
    ("q", "Quit"),
]
# Recording is left out while a session runs: it uses the keys that pause and end the session.
RUNNING_MENU = [
    "Session",
    ("p", "Pause / resume"),
    ("f", "Finish after this match"),
    ("s", "Stop now"),
    ("d", "Do not disturb", f"{inputs.QUIET_KEY.upper()} · hands off"),
    ("b", "Beeps", "switch"),
    ("t", "Tab out", "switch"),
    ("r", "Refresh"),
    "Next match and more",
    ("2", "Towers to farm"),
    ("3", "Goals", "XP, money, instas"),
    ("7", "Limits and sound"),
    ("8", "Statistics"),
    ("9", "Account", "heroes, medals, paragons"),
    ("q", "Quit", "stops the session"),
]
# Choices that edit the config: the menu saves it after each.
EDITS = {
    "2": editors.edit_rotation,
    "3": editors.edit_targets,
    "4": editors.edit_strategy,
    "5": editors.record_positions,
    "6": editors.record_screens,
    "7": editors.edit_limits,
}


def with_states(entries, cfg):
    """Return menu entries with the on / off switches showing how they stand now."""
    states = {"b": cfg.get("sound", True), "t": cfg.get("tab_out", False), "d": inputs.state.quiet}
    labels = {"b": "Beeps", "t": "Tab out", "d": "Do not disturb"}
    return [
        (entry[0], f"{labels[entry[0]]}: {'on' if states[entry[0]] else 'off'}", *entry[2:])
        if entry[0] in states and not isinstance(entry, str)
        else entry
        for entry in entries
    ]


def start(controller, runs=None, hours=None, plan=None, medals=False):
    """Start a session in the background. Return True if it started."""
    try:
        chosen = controller.start(runs, hours, plan, medals=medals)
    except ControlError as problem:
        ui.error(str(problem))
        return False
    what = "strategies for missing medals" if medals else chosen.name
    ui.ok(f"Playing {what}. {inputs.KEYS_HELP}.")
    return True


def edit(controller, change):
    """Run an editor on the config, save it, and return the notice to show."""
    ui.clear()
    change(controller.cfg)
    settings.save(controller.cfg)
    return ("ok", "Saved.")


def control_session(controller, action):
    """Pause, finish or stop the running session. Return a warning notice if it already ended."""
    try:
        action(controller)
    except ControlError as problem:  # the session ended while the menu was showing
        return ("warn", str(problem))
    return None


def toggle_quiet(_controller):
    """Switch do not disturb on or off."""
    inputs.set_quiet(not inputs.state.quiet)


def toggle_beeps(controller):
    """Switch the alert beeps on or off and save it; the taskbar still flashes."""
    controller.cfg["sound"] = not controller.cfg.get("sound", True)
    inputs.state.configure(sound=controller.cfg["sound"])
    settings.save(controller.cfg)
    return ("ok", f"Beeps {'on' if controller.cfg['sound'] else 'off'}.")


def toggle_tab_out(controller):
    """Switch tabbing out of the game on or off and save it; it applies from the next match."""
    controller.cfg["tab_out"] = not controller.cfg.get("tab_out", False)
    settings.save(controller.cfg)
    if controller.cfg["tab_out"]:
        return ("ok", "Tab out on: the bot leaves the game once the round runs.")
    return ("ok", "Tab out off: the game stays focused between matches.")


def start_from_menu(controller, medals=False):
    """Start a session; keep the reason on screen if it could not start."""
    ui.clear()
    if not start(controller, medals=medals):
        ui.back()


def record(controller):
    """Run the strategy recorder."""
    ui.clear()
    editors.record_strategy(controller)
    ui.back()


def look(controller, page):
    """Open a read-only page: statistics, or the account pages."""
    ui.clear()
    if page == "stats":
        reports.show_stats(controller.game)
        reports.show_timings(controller.cfg)
        ui.back()
    else:
        pages.account_menu(controller)


# What each choice does. An action returns a notice (kind, text) to show under the panel, or None.
EDIT_ACTIONS = {key: lambda c, change=change: edit(c, change) for key, change in EDITS.items()}
RUNNING_EDITS = ("2", "3", "7")  # the rest record, or change the strategy the session plays
SHARED = {
    "d": toggle_quiet,
    "b": toggle_beeps,
    "t": toggle_tab_out,
    "8": lambda c: look(c, "stats"),
    "9": lambda c: look(c, "account"),
}
IDLE_ACTIONS = {
    **SHARED,
    **EDIT_ACTIONS,
    "1": start_from_menu,
    "m": lambda c: start_from_menu(c, medals=True),
    "r": record,
}
RUNNING_ACTIONS = {
    **SHARED,
    **{key: EDIT_ACTIONS[key] for key in RUNNING_EDITS},
    "p": lambda c: control_session(c, lambda c: c.pause(not inputs.state.paused)),
    "f": lambda c: control_session(c, lambda c: c.finish()),
    "s": lambda c: control_session(c, lambda c: c.stop()),
    "r": lambda c: None,  # refresh: the loop draws again
}


def menu(controller):
    """Show the menu until the user quits.

    Each redraw clears the screen, then shows the status, the menu, and
    the last log lines, with the prompt at the bottom. The actions offered are those of the menu that was drawn. If the
    session ends while the user chooses, controls on it report that, and
    starting is refused by the controller if one is somehow still running.
    """
    while True:
        running = controller.running()
        ui.clear()
        reports.show_status(
            controller.cfg, ui.paint(controller.describe(), "" if running else "dim"), running, controller.game
        )
        choice = ui.choose(
            with_states(RUNNING_MENU if running else IDLE_MENU, controller.cfg), before_prompt=ui.recent_log
        )
        if choice == "q":
            controller.stop()
            return
        notice = (RUNNING_ACTIONS if running else IDLE_ACTIONS)[choice](controller)
        if notice:  # logged, so it shows in the log under the menu after the redraw
            {"ok": ui.ok, "warn": ui.warn}[notice[0]](notice[1])
