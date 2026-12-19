"""Command line: an interactive menu, plus direct commands for scripts.

btd6-bot                    interactive menu
btd6-bot run                start with the saved settings
btd6-bot run --runs 10 --hours 1 --towers "druid:2-0-5 ace:2-0-5"
btd6-bot run --strategy NAME
btd6-bot calibrate          record the map positions of the current strategy
btd6-bot screens            record screen probes
btd6-bot strategies         list strategies; --copy NAME to get one to edit
btd6-bot stats              what the bot has done so far
btd6-bot timings            where the time of the last matches went
btd6-bot results            how well each strategy did: wins, leaks, cost
btd6-bot test --rounds 1-40 send rounds at a strategy in Sandbox and see what leaks
btd6-bot make --strategy N  propose a strategy for the open map and save it as N
btd6-bot engine --map M --difficulty D  play real matches, learn from each and keep the best strategy
btd6-bot solves                         what the engine has solved so far
btd6-bot solve --strategy N --map M  make, test in Sandbox and improve until nothing leaks
btd6-bot budget             whether the strategy can pay for its steps in time
btd6-bot live               damage, income and XP of the match you are playing
btd6-bot account            the account overview and every account page
btd6-bot config             show the settings and where they are stored
btd6-bot mcp [--live]       serve MCP on stdin/stdout, for an agent's client to start
btd6-bot --mcp [PORT]       menu or run, plus MCP on 127.0.0.1 (default port 8765)

--live lets an MCP client click and type in a loaded match; it is never saved.
"""

import argparse

from ..core import settings, ui
from ..human import inputs
from ..rules import maps, towers
from . import editors, engine, mcp_server, pages, reports, solving
from .control import ControlError, Controller
from .menu import menu, start

MCP_MISSING = 'The MCP server needs an extra package: pip install "btd6-bot[mcp]"'
COMMANDS = [
    "menu",
    "run",
    "calibrate",
    "screens",
    "strategies",
    "stats",
    "timings",
    "results",
    "test",
    "budget",
    "make",
    "solve",
    "engine",
    "solves",
    "live",
    "account",
    "config",
    "mcp",
]


def run_to_the_end(controller, runs, hours, plan):
    """Play a session in the foreground, for the `run` command."""
    if start(controller, runs, hours, plan):
        try:
            controller.wait()
        except KeyboardInterrupt:
            controller.stop()


def watch_match(controller):
    """Show the match being played until a key is pressed, for the `live` command."""
    try:
        pages.live_page(controller.attach())
    except ControlError as problem:
        ui.error(str(problem))


def test_strategy(controller, rounds):
    """Test the strategy in Sandbox on `rounds`, such as "20-40", for the `test` command."""
    first, _, last = rounds.partition("-")
    try:
        if not (first.isdigit() and (last or first).isdigit()):
            raise ControlError("Give the rounds as FIRST-LAST, such as 20-40.")
        reports.show_test(controller.test(controller.cfg["strategy"], int(first), int(last or first)))
    except inputs.Stop:
        ui.warn("Stopped by you.")
    except (ControlError, RuntimeError) as problem:
        ui.error(str(problem))


def solve(controller, args):
    """Make, test and improve a strategy for the `solve` command."""

    def report(attempt, made, found):
        ui.heading(f"Attempt {attempt}: {len(made['buys'])} buys")
        reports.show_test(found)

    try:
        if not args.strategy or not args.map:
            raise ControlError("Give --strategy NAME and --map MAP.")
        found = solving.solve(
            controller, args.strategy, args.map, args.difficulty, args.mode, max(args.passes, 1), report
        )
        held = found["best"]["holds_to"]
        how = f"holds to round {held}" if held else "leaks at once"
        (ui.ok if found["solved"] else ui.warn)(f"{len(found['attempts'])} attempts; the best one {how}")
    except inputs.Stop:
        ui.warn("Stopped by you. The best attempt so far is kept.")
    except (ControlError, RuntimeError) as problem:
        ui.error(str(problem))


def run_engine(controller, args):
    """Play and learn for the `engine` command, until a limit or Ctrl+C."""
    try:
        engine.check(args.map, args.difficulty, args.mode)
        engine.run(controller, args.map, args.difficulty, args.mode, args.hours or 0, args.runs or 0)
    except (inputs.Stop, KeyboardInterrupt):
        ui.warn("Stopped by you. What was learned is saved.")
    except (ControlError, RuntimeError) as problem:
        ui.error(str(problem))
    reports.show_solves(engine.solves())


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


def calibrate_and_save(cfg):
    """Record the current strategy's positions and save them, for the `calibrate` command."""
    editors.record_positions(cfg)
    settings.save(cfg)
    ui.ok("Saved.")


def show_config(cfg):
    """Print the status panel and where the settings live, for the `config` command."""
    reports.show_status(cfg)
    ui.say(ui.paint(f"Settings file: {settings.config_path()}", "dim"))


def parser():
    """Return the argument parser of the btd6-bot command."""
    found = argparse.ArgumentParser(prog="btd6-bot", description=__doc__.splitlines()[0])
    found.add_argument("command", nargs="?", default="menu", choices=COMMANDS)
    found.add_argument("--runs", type=int, help="run: stop after this many matches")
    found.add_argument("--hours", type=float, help="run: stop after this many hours (overrides the saved limit)")
    found.add_argument("--towers", type=towers.parse_plan, help='run: towers to farm, e.g. "druid:2-0-5 ace:2-0-5"')
    found.add_argument("--strategy", help="run, calibrate, test, budget: use this strategy instead of the saved one")
    found.add_argument("--difficulty", default="easy", choices=list(maps.MODES), help="make, solve: the difficulty")
    found.add_argument("--map", help="solve: the map, such as end_of_the_road")
    found.add_argument("--passes", type=int, default=5, help="solve: attempts at most")
    found.add_argument("--mode", default="standard", help="make, solve: the mode, such as deflation")
    found.add_argument("--rounds", default="1-40", metavar="FIRST-LAST", help="test: the rounds to send")
    found.add_argument("--copy", metavar="NAME", help="strategies: copy NAME into your folder to edit it")
    found.add_argument("--mcp", metavar="PORT", type=int, nargs="?", const=mcp_server.DEFAULT_PORT,
                       help="menu, run: also serve MCP on 127.0.0.1:PORT")  # fmt: skip
    found.add_argument("--live", action="store_true", help="mcp: let the MCP client click and type in the game")
    return found


def main(argv=None):
    """Entry point of the btd6-bot command."""
    ui.use_utf8_streams()
    args = parser().parse_args(argv)
    cfg = settings.load()
    towers.configure(cfg["keys"])
    if args.strategy and args.command in ("run", "calibrate", "test", "budget"):
        cfg["strategy"] = args.strategy  # for this run only; saved only if the command saves anyway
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
    commands = {
        "menu": lambda: menu(controller),
        "run": lambda: run_to_the_end(controller, args.runs, args.hours, args.towers),
        "calibrate": lambda: calibrate_and_save(cfg),
        "screens": lambda: editors.record_screens(cfg),
        "strategies": lambda: reports.show_strategies(args.copy),
        "stats": reports.show_stats,
        "timings": lambda: reports.show_timings(cfg),
        "results": reports.show_results,
        "engine": lambda: run_engine(controller, args),
        "solves": lambda: reports.show_solves(engine.solves()),
        "solve": lambda: solve(controller, args),
        "make": lambda: reports.make_strategy(controller, args.strategy, args.difficulty, args.mode),
        "budget": lambda: reports.show_budget(controller),
        "test": lambda: test_strategy(controller, args.rounds),
        "live": lambda: watch_match(controller),
        "account": lambda: pages.show_everything(controller),
        "config": lambda: show_config(cfg),
    }
    commands[args.command]()
