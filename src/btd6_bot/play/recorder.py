"""Record a strategy while the user plays a match.

The recorder never sends input. It watches what the user does and what it
costs:

- A tower hotkey, then a left click in the game window, then cash going
  down, is a placement at the clicked point.
- A left click near a recorded tower selects it; an upgrade key followed
  by cash going down is an upgrade of the selected tower.
- The sell key followed by cash going up is a sale.
- The first press of the start key starts the match; after that, each
  action records the round it happened in, so the strategy waits for it.

Cash is the only proof that something happened, the same rule the bot
plays by. When the match ends (or F10 is held), the recording becomes a
strategy file in the user's folder, and each tower's position becomes a
named spot on the map.

The pure part (`Recording`) takes events and turns them into steps, so it
can be tested without the game.
"""

import ctypes
import math
import time
from collections import deque

from ..core import settings, ui
from ..game import window
from ..play import strategy
from ..rules import maps, towers

POLL = 0.03  # seconds between looks at the mouse, keys and cash
CONFIRM = 1.5  # seconds an action has to show up in cash
SELECT_RADIUS = 0.035  # how near a click must be to a tower to select it (share of window height)
STOP_KEY = "f10"
VK_LBUTTON = 0x01


class Recording:
    """Turns the user's actions into strategy steps."""

    def __init__(self):
        """Start with no towers and no steps."""
        self.towers = {}  # id -> {"type", "spot", "upgrades", "point"}
        self.steps = []
        self.levels = {}  # id -> [top, middle, bottom]
        self.selected = None
        self.started = False
        self.waited = 0  # the last round a wait step was recorded for

    def at_round(self, number):
        """Record a wait for round `number` before the next step, once the match has started."""
        if self.started and number and number > self.waited:
            self.steps.append({"do": "wait", "round": number})
            self.waited = number

    def placed(self, kind, point, number=None):
        """Record a placement of tower `kind` at window point `point`. Return its id."""
        self.at_round(number)
        count = sum(1 for tower in self.towers.values() if tower["type"] == kind) + 1
        name = f"{kind}{count}"
        self.towers[name] = {"type": kind, "spot": name, "upgrades": "0-0-0", "point": point}
        self.levels[name] = [0, 0, 0]
        self.steps.append({"do": "place", "tower": name})
        self.selected = name
        return name

    def select(self, point, aspect=16 / 9):
        """Select the recorded tower nearest `point`, or nothing if none is near."""
        best, distance = None, SELECT_RADIUS
        for name, tower in self.towers.items():
            gap = math.hypot((tower["point"]["fx"] - point["fx"]) * aspect, tower["point"]["fy"] - point["fy"])
            if gap <= distance:
                best, distance = name, gap
        self.selected = best
        return best

    def upgraded(self, path, number=None):
        """Record one tier on `path` (0-2) for the selected tower."""
        name = self.selected
        if name is None:
            return
        self.levels[name][path] += 1
        target = "-".join(str(level) for level in self.levels[name])
        self.towers[name]["upgrades"] = target
        last = self.steps[-1] if self.steps else None
        if last and last["do"] == "upgrade" and last["tower"] == name and (not number or number <= self.waited):
            last["to"] = target  # keep tiers bought in one go as one step
            return
        self.at_round(number)
        self.steps.append({"do": "upgrade", "tower": name, "to": target})

    def sold(self, number=None):
        """Record selling the selected tower."""
        if self.selected is None:
            return
        self.at_round(number)
        self.steps.append({"do": "sell", "tower": self.selected})
        self.selected = None

    def start(self):
        """Record the first start of the match."""
        if not self.started:
            self.started = True
            self.steps.append({"do": "start"})

    def strategy_data(self, name, map_name, difficulty, mode):
        """Return the strategy as data that strategy.parse accepts."""
        steps = list(self.steps)
        if not self.started:
            steps.append({"do": "start"})
        steps.append({"do": "wait", "until": "end"})
        return {
            "name": name,
            "map": map_name,
            "difficulty": difficulty,
            "mode": mode,
            "towers": {key: {k: tower[k] for k in ("type", "spot", "upgrades")} for key, tower in self.towers.items()},
            "steps": steps,
        }


def to_toml(data):
    """Write recorded strategy data as TOML, in the bundled strategies' layout."""

    def value(item):
        if isinstance(item, str):
            return '"' + item.replace("\\", "\\\\").replace('"', '\\"') + '"'
        return str(item).lower() if isinstance(item, bool) else str(item)

    lines = ["# Recorded by btd6-bot while you played.", ""]
    lines += [f"{key} = {value(data[key])}" for key in ("name", "map", "difficulty", "mode")]
    for key, tower in data["towers"].items():
        lines += ["", f"[towers.{key}]"] + [
            f"{field} = {value(tower[field])}" for field in ("type", "spot", "upgrades")
        ]
    for step in data["steps"]:
        lines += ["", "[[steps]]"] + [f"{field} = {value(item)}" for field, item in step.items()]
    return "\n".join(lines) + "\n"


def mode_name(game_mode):
    """Return the bot's name for a game mode id, or None."""
    return next((name for name, game in maps.MEDAL_IDS.items() if maps.plain(game) == maps.plain(game_mode)), None)


def left_button_down():
    """Return whether the left mouse button is held."""
    return bool(ctypes.windll.user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)


def cursor_point():
    """Return the cursor as a window point, or None outside the game window."""
    point = ctypes.wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
    found = window.to_fraction(point.x, point.y)
    return found if 0 <= found["fx"] <= 1 and 0 <= found["fy"] <= 1 else None


def record(game, cfg, key):
    """Watch a match the user plays and save it as strategy `key`. Return the saved path.

    The user must be in a match that has not started yet. Nothing is sent
    to the game.
    """
    import keyboard  # imported here: it hooks the keyboard as soon as it is used

    info = game.match_info()
    state = game.state()
    if info is None or state is None:
        raise RuntimeError("Open the match you want to record first, before its first round.")
    mode = mode_name(info["mode"])
    map_name = maps.key_for(info["map"])
    if mode is None:
        raise RuntimeError(f"The mode {info['mode']} is not one the bot can play.")
    tower_keys = {towers.key(name): name for name in (*towers.HOTKEYS, "hero")}
    upgrade_keys = {key_name: path for path, key_name in enumerate(towers.UPGRADE_KEYS)}
    events = deque()
    hook = keyboard.on_press(lambda event: events.append((event.name or "").lower()))
    recording = Recording()
    pending = None  # (kind, details, cash before, deadline)
    held_tower = None
    was_down = False
    ui.info(f"Recording {info['map']} {info['difficulty']} {info['mode']}. Play the match; hold F10 to stop early.")
    try:
        while True:
            state = game.state()
            if state is None or state["won"] or state["lost"] or keyboard.is_pressed(STOP_KEY):
                break
            cash, number = state["cash"], state["round"]
            while events:
                pressed = events.popleft()
                if pressed in tower_keys:
                    held_tower = (tower_keys[pressed], time.perf_counter() + 10)
                elif pressed in upgrade_keys and recording.selected:
                    pending = ("upgrade", upgrade_keys[pressed], cash, time.perf_counter() + CONFIRM)
                elif pressed == towers.key("sell") and recording.selected:
                    pending = ("sell", None, cash, time.perf_counter() + CONFIRM)
                elif pressed == towers.key("start"):
                    recording.start()
                elif pressed == "esc":
                    held_tower = None
            down = left_button_down()
            if down and not was_down and window.is_focused():
                point = cursor_point()
                if point and held_tower and time.perf_counter() < held_tower[1]:
                    pending = ("place", (held_tower[0], point), cash, time.perf_counter() + CONFIRM)
                    held_tower = None
                elif point:
                    recording.select(point)
            was_down = down
            if pending:
                kind, details, before, deadline = pending
                if kind in ("place", "upgrade") and cash < before:
                    if kind == "place":
                        name = recording.placed(details[0], details[1], number)
                        ui.detail(f"placed {name}")
                    else:
                        recording.upgraded(details, number)
                        ui.detail(f"{recording.selected} -> {recording.towers[recording.selected]['upgrades']}")
                    pending = None
                elif kind == "sell" and cash > before:
                    ui.detail(f"sold {recording.selected}")
                    recording.sold(number)
                    pending = None
                elif time.perf_counter() > deadline:
                    pending = None
            time.sleep(POLL)
    finally:
        keyboard.unhook(hook)
    if not recording.towers:
        raise RuntimeError("Nothing was placed, so there is nothing to save.")
    data = recording.strategy_data(key.replace("-", " ").title(), map_name, info["difficulty"].lower(), mode)
    path = strategy.save_user(key, to_toml(data))
    entry = settings.map_entry(cfg, map_name)
    if entry is None:
        entry = cfg["maps"][map_name] = {"spots": {}, "lists": {}}
    for name, tower in recording.towers.items():
        entry["spots"][name] = tower["point"]
    settings.save(cfg)
    return path
