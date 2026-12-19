"""A local MCP server, so that an agent can watch and steer the bot.

It runs inside the bot process and shares its Controller, so an agent sees
the same session the terminal menu does. Two ways to reach it:

    btd6-bot mcp           stdio: the agent's client starts the bot itself
    btd6-bot --mcp 8765    HTTP on 127.0.0.1 only, next to the menu

The tools come in three groups. Reading tools (status, game state, tower
XP, screenshot) never send input. Session tools start, pause and stop the
farming loop and change its settings. Live tools act in the game directly
(place, upgrade, sell, click, key press). Live tools, and starting a
session (which drives the game too), are off until the user sets
"mcp_live_input" in the config or passes --live, because an agent that
clicks while the user is playing by hand ruins their match. Live tools are
also refused while anything else is driving, in this process or another,
and click and press_key only work inside a loaded match, so an agent cannot
steer the menus (and never into online modes). Limits may be tightened but
not loosened from here. Over HTTP the server listens on 127.0.0.1 only and
refuses requests whose Host or Origin header is not local.

Everything the bot's own rules forbid stays forbidden here: input goes only
to the BTD6 window, only while it is focused, and the bot never takes focus.
Needs the optional dependency: pip install "btd6-bot[mcp]".
"""

import functools
import io
import threading

from ..core import settings, ui
from ..game import screens, window
from ..human import inputs
from ..play import strategy
from ..play.actions import Actions, point_key
from ..rules import camera, knowledge, progress, towers
from . import views, watch
from .control import ControlError, driving

INSTRUCTIONS = (
    "Controls a Bloons TD 6 bot on the user's own PC with real mouse and keyboard input. "
    "Call status first. Reading tools (status, game_state, game_screen, match_towers, match_abilities, map_ground, "
    "farm_spots, check_spot, saved_games, tower_xp, screenshot and the account tools) send no input. Session "
    "tools run the farming loop; starting one needs live input like the live tools. "
    "Live tools (place_tower, upgrade_tower, sell_tower, set_targeting, use_ability, remove_obstacle, click, "
    "press_key) "
    "work only if the user has switched live input on, nothing else is driving, and the BTD6 window is "
    "focused; never use them while the user is playing by hand. The bot never takes focus: if a tool "
    "says the game is not focused, use call_user and wait. Positions are fractions of the game window: "
    "fx 0 is the left edge, fy 0 the top. Automating play breaks the game's terms of service; the account "
    "risk is the user's."
)
# Keys an agent may press: game controls only, never a system shortcut.
ALLOWED_KEYS = {"space", "tab", "esc", "backspace", "enter", "up", "down", "left", "right", "pageup", "pagedown"}
SCREENSHOT_WIDTH = 1280
HOST = "127.0.0.1"
STARTUP_GRACE = 1.0  # seconds to wait for the HTTP server to fail to bind before reporting it up
DEFAULT_PORT = 8765
CLICK_DELAY = 0.3  # seconds after an agent's click
CALL_USER_MAX = 300  # longest call_user wait, in seconds
CALL_USER_TICK = 0.5
MOST_WATCHED = 30  # longest live_match, in seconds
CALL_USER_NAG_TICKS = 16  # beep and flash every this many ticks
LIVE_OFF = (
    'Live input is switched off. Only the user can switch it on: "mcp_live_input": true in the config, '
    "or --live on the command line."
)


def allowed_key(key):
    """Return True for a single character or a named game key."""
    return len(key) == 1 or key in ALLOWED_KEYS


def build(controller):
    """Return an MCP server whose tools act on `controller`."""
    from mcp.server.mcpserver import Image, MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    server = MCPServer("btd6-bot", instructions=INSTRUCTIONS, log_level="WARNING")

    def register(function):
        """Register a tool, turning the bot's own refusals into tool errors."""

        @functools.wraps(function)
        def wrapper(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except (ControlError, strategy.Invalid, ValueError, RuntimeError) as problem:
                raise ToolError(str(problem)) from None
            except inputs.Stop:
                raise ToolError("Stopped by the user (stop key or mouse corner).") from None

        return server.tool()(wrapper)

    def tool(function):
        """Register a tool that sends no input of its own."""
        return register(function)

    def live_tool(function):
        """Register a tool that clicks or types in the game.

        It runs only if the user has switched live input on, nothing else
        is driving, and BTD6 is focused. The mouse is held for the call.
        """

        @functools.wraps(function)
        def checked(*args, **kwargs):
            require_live()
            with driving():
                if not window.is_focused():
                    raise ControlError("BTD6 is not focused. The bot never takes focus: use call_user and try again.")
                return function(*args, **kwargs)

        return register(checked)

    def require_live():
        """Raise ControlError unless the user has switched live input on."""
        if not controller.live_input():
            raise ControlError(LIVE_OFF)

    def require_match():
        """Raise ControlError unless a match is loaded."""
        if controller.attach().state() is None:
            raise ControlError("No match is loaded.")

    def point(fx, fy):
        """Validate window fractions and return them as a point."""
        if not (0 <= fx <= 1 and 0 <= fy <= 1):
            raise ValueError("fx and fy are fractions of the game window, from 0 to 1")
        return {"fx": fx, "fy": fy}

    def actions():
        """Return match actions, with open ground on the loaded map as the safe spot.

        Where the map does not read, it is the one recorded for the
        strategy's map, which may not be the map that is loaded.
        """
        require_match()
        game = controller.attach()
        safe = views.empty_spot(game)
        if safe:
            return Actions(game, safe)
        try:
            entry = controller.cfg["maps"].get(strategy.load(controller.cfg["strategy"]).map, {})
            safe = entry.get("spots", {}).get("safe")
        except strategy.Invalid:
            pass
        return Actions(game, safe)

    # -- session tools --------------------------------------------------------

    @tool
    def status() -> dict:
        """Report what the bot is doing: session, match state, game screen, settings and today's bot time."""
        found = controller.status()
        if controller.game is not None:
            found["screen"] = views.screen_name(controller.game)
        return found

    @tool
    def start_session(runs: int = 0, hours: float | None = None, rotation: str = "", medals: bool = False) -> str:
        """Start the farming loop. BTD6 must be on its home screen.

        runs: stop after this many matches, 0 for no match limit.
        hours: session limit for this run; omit to use the saved limit.
        rotation: towers to farm this session, e.g. "druid:2-0-5 ace:2-0-5"; empty uses the saved rotation.
        medals: play the user's strategies for medals the profile is missing, one match each.
        """
        require_live()
        plan = towers.parse_plan(rotation) if rotation else None
        chosen = controller.start(runs or None, hours, plan, medals=medals)
        return f"Started {chosen.name}. The user may be asked to tab into the game."

    @tool
    def pause_session() -> str:
        """Pause the running session at its next wait."""
        controller.pause(True)
        return "Paused."

    @tool
    def resume_session() -> str:
        """Resume a paused session."""
        controller.pause(False)
        return "Resumed."

    @tool
    def finish_after_match() -> str:
        """End the session once the current match is over, leaving no saved game behind."""
        controller.finish()
        return "The session will end after this match."

    @tool
    def stop_session() -> str:
        """Stop the session now. A match in progress is left as it is."""
        controller.stop()
        return f"Stopped. Last outcome: {controller.outcome}"

    @tool
    def set_rotation(rotation: str) -> str:
        """Set the towers to farm, one per match in turn, e.g. "druid:2-0-5 engineer:2-0-5"."""
        controller.set_rotation(rotation)
        return f"Rotation: {towers.format_plan(controller.cfg['rotation'])}. Applies from the next match."

    @tool
    def set_xp_targets(targets: dict[str, int | str]) -> str:
        """Set the unspent tower XP at which a tower leaves the rotation, e.g. {"druid": 1500000}. {} clears."""
        controller.set_targets(targets)
        return f"XP targets: {controller.cfg['xp_targets'] or 'none'}."

    @tool
    def set_limits(hours: float | None = None, daily_hours: float | None = None) -> str:
        """Lower or add the session and daily bot-time limits, in hours. Only the user can raise or remove them."""
        controller.set_limits(hours, daily_hours, tighten_only=True)
        return f"Limits: {controller.cfg['session']}."

    @tool
    def tower_xp() -> dict:
        """Return the unspent XP of every tower type, by the game's own tower names."""
        return controller.attach().all_tower_xp()

    @tool
    def account() -> dict:
        """Return money, rank, settings, heroes, medals, achievements, insta monkeys, powers and knowledge."""
        game = controller.attach()
        info = game.knowledge() or {}
        effects = [{**effect, "does": knowledge.describe(effect)} for effect in knowledge.active(info)]
        heroes = game.heroes()
        instas = game.insta_monkeys()
        return {
            "account": game.account(),
            "account_flagged": game.is_flagged(),
            "game_settings": game.game_settings(),
            "selected_hero": heroes and heroes["selected"],
            "heroes_owned": sorted(heroes["owned"]) if heroes else [],
            "heroes_missing": dict(progress.missing_heroes(heroes)),
            "monkey_money_for_missing_heroes": progress.heroes_cost(heroes),
            "medals": views.medals(game),
            "insta_monkeys": instas,
            "insta_goals_left": progress.insta_goals_left(controller.cfg.get("insta_goals"), instas),
            "powers": game.powers(),
            "achievements": views.achievements(game),
            "knowledge_enabled": info.get("enabled"),
            "knowledge_owned": info.get("owned", []),
            "knowledge_disabled": info.get("disabled", []),
            "effects": effects,
        }

    @tool
    def list_strategies() -> dict:
        """List the strategies by name, with what each plays or why it is invalid."""
        return views.strategies()

    @tool
    def read_strategy(name: str) -> str:
        """Return the TOML text of a strategy."""
        found = strategy.available()
        if name not in found:
            raise ValueError(f"no strategy '{name}'")
        return found[name].read_text(encoding="utf-8")

    @tool
    def write_strategy(name: str, toml: str) -> str:
        """Save a strategy to the user's folder after validating it. Nothing is saved if it is invalid."""
        return str(strategy.save_user(name, toml))

    @tool
    def use_strategy(name: str) -> str:
        """Choose the strategy the next session plays."""
        if controller.running():
            raise ControlError("Stop the session before changing its strategy.")
        chosen = strategy.load(name)
        controller.cfg["strategy"] = name
        controller.save()
        gaps = settings.missing(controller.cfg, chosen)
        return f"Strategy: {name}." + (f" Positions still to record by the user: {', '.join(gaps)}." if gaps else "")

    # -- live tools -----------------------------------------------------------

    @tool
    def screenshot() -> Image:
        """Return a picture of the game window. Works while another window covers it, not while minimised."""
        image = screens.grab()
        if image is None:
            raise ControlError("The game window cannot be read. Is it minimised?")
        image.thumbnail((SCREENSHOT_WIDTH, SCREENSHOT_WIDTH))
        data = io.BytesIO()
        image.save(data, format="PNG")
        return Image(data=data.getvalue(), format="png")

    @tool
    def paragons() -> dict:
        """Return paragon unlock progress per tower and the game's paragon degree rules."""
        game = controller.attach()
        rules, source = views.paragon_rules(game)
        return {"towers": views.paragon_rows(game), "rules_source": source,
                "rules": {k: v for k, v in rules.items() if k != "degrees"},
                "power_per_degree": rules["degrees"]}  # fmt: skip

    @tool
    def paragon_degree(
        tower: str,
        difficulty: str = "hard",
        extra_tier5s: int = 0,
        cash_spent: int = 0,
        pops: int = 0,
        cash_earned: int = 0,
        totems: int = 0,
    ) -> dict:
        """Return a paragon's power and degree from its inputs; prices and rules come from the game."""
        return views.paragon_degree(controller.attach(), tower, difficulty, tier5s=extra_tier5s, spent=cash_spent,
                                    pops=pops, earned=cash_earned, totems=totems)  # fmt: skip

    @tool
    def round_income(first: int = 1, last: int = 40, alternate: bool = False, half_cash: bool = False) -> list:
        """Return the cash each round pays (pops, end-of-round bonus, running total), from the game's rounds."""
        return views.round_income(controller.attach(), "abr" if alternate else "default", first, last, half_cash)

    @tool
    def round_needs(first: int = 1, last: int = 100, alternate: bool = False) -> dict:
        """Return the rounds that have camo, lead, camo_lead, purple, black, white, regrow, fortified or moab bloons."""
        return views.round_needs(controller.attach(), "abr" if alternate else "default", first, last)

    @tool
    def tower_costs(tower: str, difficulty: str = "hard", village_share: float = 0.0) -> dict:
        """Return the cost of every upgrade permutation, knowledge included; village_share e.g. 0.15 for 15% off."""
        return views.tower_costs(controller.attach(), tower, difficulty, village_share)

    @tool
    def tower_damage(tower: str, difficulty: str = "hard") -> dict:
        """Return cost and damage per second of every permutation, from the models; "unmodelled" is not counted."""
        return views.tower_damage(controller.attach(), tower, difficulty)

    @tool
    def spend_plan(tower: str = "") -> dict:
        """Return the upgrades that would leave the least cash in the loaded match. Buys nothing."""
        return views.spend_plan(controller.attach(), tower or None)

    @tool
    def hero_levels(
        hero: str, map_category: str = "beginner", difficulty: str = "hard", placed: int = 1, xp_bonus: float = 0.0
    ) -> dict:
        """Return the round each level of a hero is reached; xp_bonus is knowledge, e.g. 0.1 for +10%."""
        return views.hero_levels(controller.attach(), hero, map_category, difficulty, placed, xp_bonus)

    @tool
    def safety_status() -> dict:
        """Return the account flag, the safety rules, today's and this week's play, and whether a match may start."""
        return views.safety_view(controller.attach(), controller.cfg)

    @tool
    def prices(tower: str) -> dict:
        """Return what a tower and each of its upgrades cost in the loaded match, before monkey knowledge."""
        game = controller.attach()
        table = game.prices(towers.game_id(tower))
        if not table:
            raise ControlError("No prices: a match must be loaded, and the tower name known.")
        return table

    @tool
    def game_state() -> dict:
        """Return cash, lives (health), round, won, lost and popup for the loaded match."""
        state = controller.attach().state()
        if state is None:
            raise ControlError("No match is loaded.")
        return state

    @tool
    def game_screen() -> dict:
        """Return the menu the game shows (None in a match), whether one is loading, and the map picked."""
        return views.screen(controller.attach())

    @tool
    def saved_games() -> list:
        """Return the saved games (map, difficulty, mode, round, won); "overwritten" marks what the bot replaces."""
        return views.saved_games(controller.attach(), controller.cfg)

    @tool
    def account_progress() -> dict:
        """Return veteran rank and XP, knowledge points, trophies, towers being unlocked and paragons bought."""
        return views.account_progress(controller.attach())

    @tool
    def timings() -> dict:
        """Return where the time of the strategy's last matches went, by round and menu step, and the bot's CPU use."""
        return views.timings(controller.cfg)

    @tool
    def strategy_budget(name: str) -> dict:
        """Return whether a strategy can pay for its steps in time, from what rounds pay.

        "problems" lists what it could not buy when its turn came, and the round it could afford it in.
        """
        return views.strategy_budget(controller.attach(), name)

    @tool
    def make_strategy(name: str, difficulty: str, mode: str = "standard") -> dict:
        """Propose a strategy for the map that is open and save it as `name`. Sends no input.

        An estimate from bloon health, tower damage and cash: test it in Sandbox before playing it. "gaps" are
        rounds it found no answer to.
        """
        return views.make_strategy(controller.attach(), controller.cfg, name, difficulty, mode)

    @tool
    def strategy_results(strategy_names: list[str] | None = None) -> list:
        """Return how strategies did: win rate, lives lost, rounds that leak, cash spent and each tower's damage share.

        Best first among those for the same map, difficulty and mode.
        """
        return views.strategy_results(strategy_names or ())

    @tool
    def lifetime_stats() -> dict:
        """Return the game's lifetime counters (games played, bloons popped, cash earned...)."""
        return views.lifetime_stats(controller.attach())

    @tool
    def events() -> dict:
        """Return collection event amounts and when the next daily reward is due. Read only."""
        return views.events(controller.attach())

    @tool
    def medal_details() -> list:
        """Return wins, best round and whether a no-save win exists, per map, difficulty and mode."""
        return views.medal_details(controller.attach())

    @tool
    def live_match(seconds: float = 5.0) -> dict:
        """Watch the loaded match for up to 30 seconds: damage per second per tower, income, bananas, XP, gaps."""
        return watch.watch_for(controller.attach(), min(max(seconds, 0), MOST_WATCHED))

    @tool
    def match_towers() -> dict:
        """Return the towers in the loaded match, the selected tower's upgrade panel and any tower being placed."""
        return views.match_view(controller.attach())

    @tool
    def match_abilities() -> list:
        """Return the abilities of the placed towers: tower id, name, ready, seconds left and the key that uses it."""
        return views.match_abilities(controller.attach())

    @tool
    def map_ground() -> dict:
        """Return the loaded map's kinds of ground and its obstacles: name, price, position and what lies below."""
        return views.map_ground(controller.attach())

    @tool
    def farm_spots() -> dict:
        """Return exact positions for a 3x3 grid of farms on the loaded map, or the largest that fits.

        Place with exact=true. A village in the centre needs 1-0-0 to reach
        the corners. Takes a second or two.
        """
        return views.farm_spots(controller.attach())

    @tool
    def check_spot(tower: str, fx: float, fy: float) -> dict:
        """Return whether a tower ("dart", or "dart 0-2-4" for its range) fits at a position and how much track it sees.

        Given for now and with every obstacle removed.
        """
        return views.check_spot(controller.attach(), tower, point(fx, fy))

    @tool
    def call_user(reason: str, wait_seconds: int = 60) -> str:
        """Beep and flash the taskbar so the user tabs into BTD6. Returns whether the game got focus."""
        if not window.is_focused():
            ui.alert(f"TAB INTO BTD6: {reason}")
        ticks = int(max(1, min(wait_seconds, CALL_USER_MAX)) / CALL_USER_TICK)
        for tick in range(ticks):
            if window.is_focused():
                return "BTD6 is focused."
            if tick % CALL_USER_NAG_TICKS == 0:
                window.flash()
                inputs.beep(*inputs.ALERT_TONES[:1])
            inputs.sleep(CALL_USER_TICK, exact=True, scaled=False)
        return "BTD6 is still not focused."

    @live_tool
    def place_tower(tower: str, fx: float, fy: float, exact: bool = False) -> dict:
        """Place a tower near a window position, or exactly on it. "placed" says whether it stands."""
        act = actions()
        target, cost = act.place(towers.normalize(tower), point(fx, fy), exact=exact)
        tower_id = act.ids.get(point_key(target)) if target else None
        return {"placed": bool(target), "cost": cost, "at": target, "id": tower_id}

    @live_tool
    def upgrade_tower(fx: float, fy: float, top: int = 0, middle: int = 0, bottom: int = 0, tower: str = "") -> dict:
        """Buy upgrades for the tower standing at a position: how many to add on each path.

        Returns how many went through per path; fewer than asked means locked or too expensive.
        """
        act = actions()
        act.select(point(fx, fy))
        bought = act.upgrade(tower or "tower", [top, middle, bottom])
        if act.safe:
            act.deselect()
        return {"bought": {"top": bought[0], "middle": bought[1], "bottom": bought[2]}}

    @live_tool
    def sell_tower(fx: float, fy: float) -> str:
        """Sell the tower standing at a position."""
        act = actions()
        act.select(point(fx, fy))
        inputs.press(towers.key("sell"))
        return "Sell key pressed."

    @live_tool
    def set_targeting(tower_id: int, mode: str) -> str:
        """Set a tower's targeting by name, such as "Strong"; match_towers has the tower ids."""
        act = actions()
        tower = (act.standing() or {}).get(tower_id)
        if not tower:
            raise ControlError(f"There is no tower with id {tower_id} in the match.")
        at = camera.to_point(*tower["position"])
        act.ids[point_key(at)] = tower_id
        if not act.set_target(at, mode):
            modes = (act.read("target_modes") or {}).get(tower_id) or []
            raise ControlError(f"Targeting was not set to {mode}. It can be: {', '.join(modes) or 'unknown'}.")
        return f"Targeting: {mode}."

    @live_tool
    def use_ability(tower_id: int, name: str) -> str:
        """Use a ready ability by tower id and name, as match_abilities lists them."""
        act = actions()
        slot = act.ability_slot(tower_id, name)
        if slot is None or slot["key"] is None:
            raise ControlError(f"Tower {tower_id} has no ability '{name}' the bot can use.")
        if not slot["ready"]:
            raise ControlError(f"{name} is not ready.")
        if not act.use_ability(tower_id, name):
            raise ControlError(f"{name} was not used.")
        return f"Used {name}."

    @live_tool
    def remove_obstacle(name: str) -> str:
        """Pay to remove an obstacle by name, as map_ground lists them. It is checked to be gone."""
        act = actions()
        found = act.obstacle(name)
        if found is None:
            raise ControlError(f"There is no obstacle {name} on this map.")
        if not found["active"]:
            return f"{name} is gone already."
        if act.cash() < found["cost"]:
            raise ControlError(f"{name} costs ${found['cost']:,}, more than the cash there is.")
        if not act.remove_named(name):
            raise ControlError(f"{name} was not removed.")
        return f"Removed {name} for ${found['cost']:,}."

    @live_tool
    def click(fx: float, fy: float) -> str:
        """Click a position in the game window, inside a loaded match only."""
        require_match()
        inputs.click(point(fx, fy), CLICK_DELAY)
        return "Clicked."

    @live_tool
    def press_key(key: str) -> str:
        """Press one game key: a single character, or space, tab, esc, backspace, enter, an arrow or a page key."""
        require_match()
        key = key.lower()
        if not allowed_key(key):
            raise ValueError(f"key not allowed. Use one character or one of: {', '.join(sorted(ALLOWED_KEYS))}")
        inputs.press(key)
        return "Pressed."

    return server


def serve_stdio(controller):
    """Serve MCP on stdin/stdout until the client goes away. Log lines move to stderr."""
    import anyio

    ui.log_to_stderr()
    anyio.run(build(controller).run_stdio_async)


def serve_http(controller, port):
    """Serve MCP on http://127.0.0.1:<port>/mcp from a background thread. Return the URL."""
    import anyio
    from mcp.server.transport_security import TransportSecuritySettings

    if not 0 < port < 65536:
        raise ValueError(f"port {port} is not a TCP port")
    local = [f"{HOST}:{port}", f"localhost:{port}"]
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=local,
        allowed_origins=[f"http://{host}" for host in local],
    )
    server = build(controller)
    run = functools.partial(server.run_streamable_http_async, host=HOST, port=port, transport_security=security)
    failed = []

    def serve():
        """Run the server; keep the error if it cannot start, such as a port in use."""
        try:
            anyio.run(run)
        except Exception as problem:
            failed.append(problem)
            ui.error(f"MCP server stopped: {problem}")

    thread = threading.Thread(target=serve, name="mcp", daemon=True)
    thread.start()
    thread.join(STARTUP_GRACE)
    if failed:
        raise OSError(f"MCP server could not start: {failed[0]}")
    return f"http://{HOST}:{port}/mcp"
