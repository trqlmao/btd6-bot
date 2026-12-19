"""One place to start, watch and steer a session, for the menu and for MCP.

The session plays on a worker thread. Whoever holds the Controller (the
terminal menu, an MCP client, or both at once) can read its state and
change it without touching the session directly.
"""

import contextlib
import ctypes
import threading
from ctypes import wintypes

from ..core import settings, ui
from ..game import reader
from ..human import inputs
from ..play import sandbox, session, strategy
from ..play.actions import Actions
from ..play.runner import Runner
from ..rules import maps, records, towers

# One named mutex for the whole PC: whoever holds it owns the mouse. It keeps
# a session and a live tool apart even when they run in different processes,
# and Windows releases it if its owner dies.
MUTEX_NAME = "btd6-bot-driver"
STOP_TIMEOUT = 15  # seconds to wait for a stopped session to let go of the mouse
WAIT_STEP = 0.2  # seconds between checks while waiting for a session, so Ctrl+C gets through
WAIT_OBJECT_0, WAIT_ABANDONED = 0x0, 0x80
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
driver_mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)  # opened at import; Windows closes it at exit


class ControlError(Exception):
    """A request that cannot be carried out, with a message for the user."""


@contextlib.contextmanager
def driving():
    """Hold the mouse for the calling thread, or raise ControlError if it is taken."""
    if kernel32.WaitForSingleObject(driver_mutex, 0) not in (WAIT_OBJECT_0, WAIT_ABANDONED):
        raise ControlError("The bot is already driving the game, here or in another window. Stop that first.")
    try:
        yield
    finally:
        kernel32.ReleaseMutex(driver_mutex)


class Controller:
    """Owns the config, the game reader and at most one running session."""

    def __init__(self, cfg, live_input=False):
        """Take the loaded config; the game is attached on first use.

        `live_input` lets MCP clients drive the game for this run only (the
        --live flag); it is never written to the config.
        """
        self.cfg = cfg
        self.live_input_override = live_input
        self.game = None
        self.session = None
        self.thread = None
        self.outcome = None  # how the last session ended
        self.lock = threading.Lock()

    # -- the game -------------------------------------------------------------

    def attach(self):
        """Return the game reader, attaching to BTD6 if that has not happened yet."""
        if self.game is None:
            try:
                self.game = reader.Game()
            except (OSError, LookupError, RuntimeError) as problem:
                raise ControlError(f"Cannot read the game: {problem}") from None
        return self.game

    def live_input(self):
        """Tell whether MCP clients may send input: the user's config switch, or --live for this run."""
        return bool(self.cfg.get("mcp_live_input") or self.live_input_override)

    def running(self):
        """Return True while a session is playing."""
        return bool(self.thread and self.thread.is_alive())

    # -- the session ----------------------------------------------------------

    def start(self, runs=None, hours=None, plan=None, medals=False):
        """Start a session on a worker thread. Raise ControlError if it cannot start.

        With `medals`, the session plays strategies for missing medals.
        """
        with self.lock:
            if self.running():
                raise ControlError("A session is already running.")
            try:
                chosen = strategy.load(self.cfg["strategy"])
            except strategy.Invalid as problem:
                raise ControlError(f"Strategy problem: {problem}") from None
            gaps = settings.missing(self.cfg, chosen)
            if gaps:
                raise ControlError("Record positions first. Missing: " + ", ".join(gaps))
            if not self.cfg["probes"].get("home"):
                # Without it the bot cannot tell the home screen from a popup on top of it.
                raise ControlError("Record the home screen probe first: Screen probes, then 'home'.")
            game = self.attach()
            if game.state() is not None:
                raise ControlError("A match is loaded. Go to the BTD6 home screen first.")
            self.session = session.Session(self.cfg, game, plan, medals=medals)
            self.outcome = None
            self.thread = threading.Thread(target=self.play, args=(runs, hours), name="session", daemon=True)
            self.thread.start()
            return chosen

    def play(self, runs, hours):
        """Run the session to its end; the body of the worker thread."""
        try:
            with driving():
                self.session.farm(runs, hours)
            self.outcome = "finished"
        except ControlError as problem:
            self.outcome = f"not started: {problem}"
            ui.error(str(problem))
            return
        except inputs.Stop:
            self.outcome = "stopped by you"
            ui.warn("Stopped by you.")
        except RuntimeError as problem:
            self.outcome = f"stopped: {problem}"
            ui.error(f"Stopped: {problem}")
        except Exception as problem:  # a bug must not kill the menu or the MCP server with it
            self.outcome = f"crashed: {problem!r}"
            ui.error(f"Session crashed: {problem!r}")
        ui.info(
            f"Session: {self.session.summary()}. Bot time today: {ui.hours(records.seconds_today(settings.history()))}"
        )

    def test(self, name, first, last, most_leaks=None, fresh=False):
        """Test strategy `name` in Sandbox on rounds `first` to `last`, in the calling thread (see play.sandbox).

        Uses the Sandbox match that is loaded if it is empty and on the
        right map, or starts one from the home screen; with `fresh` it
        leaves the loaded one first. Raise ControlError if it cannot start.
        """
        try:
            plan = strategy.load(name)
        except strategy.Invalid as problem:
            raise ControlError(f"Strategy problem: {problem}") from None
        gaps = settings.missing(self.cfg, plan)
        if gaps:
            raise ControlError("Record positions first. Missing: " + ", ".join(gaps))
        if not 1 <= first <= last:
            raise ControlError("Give the rounds as FIRST-LAST, such as 20-40.")
        if self.running():
            raise ControlError("A session is running.")
        game, place = self.attach(), settings.map_entry(self.cfg, plan.map)
        with driving():
            unusable = self.open_sandbox(plan.map, plan.difficulty, fresh)
            unbound = {tower["type"]: unusable[tower["type"]] for tower in plan.towers.values()
                       if tower["type"] in unusable}  # fmt: skip
            if unbound:
                listed = "; ".join(f"{kind}: {why}" for kind, why in unbound.items())
                raise ControlError(f"Towers the strategy needs cannot be picked up ({listed}).")
            moves = Runner(Actions(game, place["spots"]["safe"]), game, plan, place["spots"], place["lists"])
            found = sandbox.test(game, moves, first, last, most_leaks)
        tested_on = (game.match_info() or {}).get("difficulty")
        if tested_on and not maps.is_named(plan.difficulty, tested_on):
            found["notes"].append(f"tested on {tested_on}: bloons move at another speed on {plan.difficulty}")
        return found

    def open_sandbox(self, map_name, difficulty, fresh=False):
        """Have a Sandbox match loaded on a map; the caller holds driving(). Return the keys that cannot be pressed.

        On the strategy's difficulty where the place of its Sandbox button
        is known, else on Easy. Only a Sandbox match is ever left for it.
        """
        game, place = self.attach(), settings.map_entry(self.cfg, map_name)
        if place is None:
            raise ControlError(f"The menu location of {map_name} is not known.")
        tester = session.Session(self.cfg, game)
        unusable = tester.load_keys()
        info = game.match_info()
        if info and info["mode"] != sandbox.SANDBOX:
            raise ControlError("A match is loaded that is not Sandbox. Leave it first.")
        if info and fresh:
            sandbox.Sandbox(game).close_page()
            tester.navigator.reach_home(leave_match=True)
            info = None
        if info is None:
            tester.navigator.reach_home()
            on = difficulty if "sandbox" in maps.MODES[difficulty] else "easy"
            tester.navigator.enter_match(map_name, place, on, "sandbox")
        elif not maps.is_map(map_name, info["map"], place.get("game_name")):
            raise ControlError(f"The match that is loaded is on {info['map']}, not on {map_name}.")
        return unusable

    def wait(self):
        """Block until the session ends, staying responsive to Ctrl+C."""
        while self.running():
            self.thread.join(WAIT_STEP)

    def pause(self, value=True):
        """Pause or resume the running session."""
        self.need_session()
        inputs.set_paused(value)

    def finish(self):
        """End the session once the current match is over."""
        self.need_session()
        inputs.request_finish()

    def stop(self):
        """End the session now and wait for it to let go of the mouse.

        Raise ControlError if it has not stopped after STOP_TIMEOUT seconds.
        """
        if self.running():
            inputs.request_stop()
            self.thread.join(STOP_TIMEOUT)
            if self.running():
                raise ControlError("The session has not stopped yet; it will at its next wait.")

    def need_session(self):
        """Raise ControlError unless a session is running."""
        if not self.running():
            raise ControlError("No session is running.")

    # -- state ----------------------------------------------------------------

    def status(self):
        """Return a plain dict describing the bot, the session and the match."""
        run = self.session
        status = {
            "running": self.running(),
            "paused": inputs.state.paused,
            "finishing": inputs.state.finish_requested,
            "strategy": self.cfg["strategy"],
            "rotation": towers.format_plan(self.cfg["rotation"]),
            "xp_targets": self.cfg["xp_targets"],
            "limits": self.cfg["session"],
            "hours_today": round(records.hours(records.seconds_today(settings.history())), 2),
            "last_outcome": self.outcome,
        }
        if run:
            status["session"] = {
                "phase": run.phase,
                "matches_started": run.count,
                "results": dict(run.results),
                "farming": run.farmed["tower"] if run.farmed else None,
                "summary": run.summary(),
            }
        if self.game:
            status["match"] = self.game.state()
        return status

    def describe(self):
        """Return one line on what the bot is doing, for the menu header."""
        if not self.running():
            return f"idle{f' (last session {self.outcome})' if self.outcome else ''}"
        run = self.session
        state = self.game.state() if self.game else None
        text = f"match {run.count}, {run.phase}"
        if run.farmed:
            text += f", farming {run.farmed['tower']}"
        if state:
            text += f", round {state['round']}, ${state['cash']:,}"
        if inputs.state.paused:
            text += ", PAUSED"
        if inputs.state.finish_requested:
            text += ", stopping after this match"
        return text

    # -- settings -------------------------------------------------------------

    def save(self):
        """Write the config; a running session picks the change up at its next match."""
        settings.save(self.cfg)

    def set_rotation(self, text):
        """Set the towers to farm from text such as 'druid:2-0-5 ace:2-0-5'."""
        try:
            self.cfg["rotation"] = towers.parse_plan(text)
        except ValueError as problem:
            raise ControlError(str(problem)) from None
        self.save()

    def set_targets(self, targets):
        """Set the XP targets from {tower: xp or "paragon"}; an empty dict clears them."""
        try:
            chosen = {
                towers.normalize(name): "paragon" if str(xp).lower() == "paragon" else int(xp)
                for name, xp in targets.items()
            }
            if any(xp != "paragon" and xp <= 0 for xp in chosen.values()):
                raise ValueError("XP targets are positive numbers, or 'paragon'")
        except ValueError as problem:
            raise ControlError(str(problem)) from None
        self.cfg["xp_targets"] = chosen
        self.save()

    def set_limits(self, hours=None, daily_hours=None, tighten_only=False):
        """Set the session and daily limits in hours; None leaves one as it is, 0 means no limit.

        With `tighten_only` (MCP clients), a limit may only be lowered or
        added, never raised or removed: only the user loosens limits.
        """
        changes = {name: value for name, value in (("hours", hours), ("daily_hours", daily_hours)) if value is not None}
        for name, value in changes.items():
            if value < 0:
                raise ControlError("limits are 0 (none) or more")
            current = self.cfg["session"].get(name) or 0
            if tighten_only and (value == 0 or (current and value > current)):
                raise ControlError(f"Only the user can raise or remove the {name} limit (now {current or 'none'}).")
        with self.lock:
            self.cfg["session"] = {**self.cfg["session"], **{name: float(v) for name, v in changes.items()}}
        self.save()
