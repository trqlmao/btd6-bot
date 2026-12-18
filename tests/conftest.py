"""Shared fixtures: an isolated settings folder, a fake window and a fake game."""

import pytest

from btd6_bot.app import control
from btd6_bot.game import window
from btd6_bot.human import inputs
from btd6_bot.human import state as human_state
from btd6_bot.play import actions
from btd6_bot.rules import towers

PRICES = {"g": 400, "a": 300, "d": 350}  # druid, wizard, ninja
UPGRADE_COST = 250
SAFE = {"fx": 0.9, "fy": 0.1}


def is_near(a, b):
    return abs(a["fx"] - b["fx"]) < 0.05 and abs(a["fy"] - b["fy"]) < 0.05


def spot(index):
    return {"fx": 0.1 + 0.1 * index, "fy": 0.5}


class FakeGame:
    """Applies purchases the way BTD6 would, from the bot's key presses and clicks."""

    def __init__(self, cash, blocked=()):
        self.cash = cash
        self.blocked = list(blocked)  # spots where nothing can be placed
        self.held = None  # tower picked up by a hotkey, not yet placed
        self.placed = []  # (hotkey, point)
        self.upgrades = []  # upgrade keys that went through
        self.locked = set()  # upgrade keys that never go through
        self.costs = {}  # upgrade key -> price, where it differs from UPGRADE_COST
        self.listed = None  # price table the game reports: {"tower": .., "paths": ..}
        self.knowledge_info = None  # what game.knowledge() returns
        self.unlocked = None  # upgrade names the player has unlocked, None if unknown
        self.keys = []  # every key pressed
        self.clicks = []  # every point clicked
        self.round, self.won, self.lost, self.popup = 1, False, False, False
        self.end_after = None  # number of state() calls after which the match is won

    def state(self):
        if self.end_after is not None:
            self.end_after -= 1
            self.won = self.end_after <= 0
        fields = ("cash", "round", "won", "lost", "popup")
        return {name: getattr(self, name) for name in fields}

    def fast_forward(self):
        """Unknown, like a game whose fast-forward flag cannot be read."""
        return None

    def match_info(self):
        """Unknown, like a game whose match names cannot be read."""
        return None

    def prices(self, tower_id):
        return self.listed

    def knowledge(self):
        return self.knowledge_info

    def unlocked_upgrades(self):
        return self.unlocked

    def press(self, key):
        self.keys.append(key)
        if key in PRICES:
            self.held = key if self.cash >= PRICES[key] else None
        elif key in towers.UPGRADE_KEYS and key not in self.locked:
            cost = self.costs.get(key, UPGRADE_COST)
            if self.cash >= cost:
                self.cash -= cost
                self.upgrades.append(key)

    def click(self, point, delay=0.0, spread=None):
        self.clicks.append(point)
        if self.held and not any(is_near(point, blocked) for blocked in self.blocked):
            self.cash -= PRICES[self.held]
            self.placed.append((self.held, point))
        self.held = None

    def tap(self, button="left"):
        self.held = None


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Keep settings and history out of the real user folder, and keys at their defaults."""
    monkeypatch.setenv("BTD6_BOT_HOME", str(tmp_path))
    # A lock of the tests' own, so that a bot really running on this PC cannot block them.
    monkeypatch.setattr(control, "driver_mutex", control.kernel32.CreateMutexW(None, False, None))
    towers.configure({})
    reset_input_state(monkeypatch)


def reset_input_state(monkeypatch):
    """Start every test with no requests, default input settings and no real key reads."""
    inputs.state.reset()
    inputs.state.configure(sound=True, screenshots=False, delay_scale=1.0)
    inputs.state.quiet = False
    monkeypatch.setattr(human_state.keyboard, "is_pressed", lambda key: False)


@pytest.fixture
def game_window(monkeypatch):
    """A 1600x900 game window at (100, 50), without a running game."""
    monkeypatch.setattr(window, "rect", lambda: (100, 50, 1600, 900))


@pytest.fixture
def make_game(monkeypatch, game_window):
    """Build a FakeGame that receives everything the bot sends through `inputs`."""
    monkeypatch.setattr(actions, "SETTLE_SECONDS", 0)

    def build(cash, **kwargs):
        game = FakeGame(cash, **kwargs)
        monkeypatch.setattr(inputs, "press", game.press)
        monkeypatch.setattr(inputs, "click", game.click)
        monkeypatch.setattr(inputs, "tap", game.tap)
        monkeypatch.setattr(inputs, "sleep", lambda *args, **kwargs: None)
        monkeypatch.setattr(inputs, "idle", lambda *args, **kwargs: None)
        monkeypatch.setattr(inputs, "call_user", lambda *args, **kwargs: None)
        monkeypatch.setattr(inputs, "release_user", lambda *args, **kwargs: None)
        monkeypatch.setattr(inputs, "pick_mood", lambda: None)
        return game

    return build
