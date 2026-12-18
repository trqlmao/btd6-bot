"""Buying logic, driven by a fake game instead of real input."""

import pytest

from btd6_farm import bot, inputs, towers

PRICES = {"g": 400, "a": 300}  # druid, wizard
UPGRADE_COST = 250


class FakeGame:
    """Applies purchases the way BTD6 would, from the bot's key presses and clicks."""

    def __init__(self, cash, blocked=()):
        self.cash = cash
        self.blocked = list(blocked)  # spots where nothing can be placed
        self.held = None  # tower picked up by a hotkey, not yet placed
        self.placed = []  # (hotkey, point)
        self.upgrades = []  # upgrade keys that went through
        self.locked = set()  # upgrade keys that never go through

    def state(self):
        return {"cash": self.cash}

    def press(self, key):
        if key in PRICES:
            self.held = key if self.cash >= PRICES[key] else None
        elif key in towers.UPGRADE_KEYS and key not in self.locked and self.cash >= UPGRADE_COST:
            self.cash -= UPGRADE_COST
            self.upgrades.append(key)

    def click(self, point, delay=0.0, spread=None):
        if self.held and not any(is_near(point, spot) for spot in self.blocked):
            self.cash -= PRICES[self.held]
            self.placed.append((self.held, point))
        self.held = None

    def tap(self, button="left"):
        self.held = None


def is_near(a, b):
    return abs(a["fx"] - b["fx"]) < 0.05 and abs(a["fy"] - b["fy"]) < 0.05


def spot(index):
    return {"fx": 0.1 + 0.1 * index, "fy": 0.5}


@pytest.fixture
def make_bot(monkeypatch, game_window):
    monkeypatch.setattr(bot, "SETTLE_SECONDS", 0)

    def build(cash, **kwargs):
        game = FakeGame(cash, **kwargs)
        monkeypatch.setattr(inputs, "press", game.press)
        monkeypatch.setattr(inputs, "click", game.click)
        monkeypatch.setattr(inputs, "tap", game.tap)
        monkeypatch.setattr(inputs, "sleep", lambda *args, **kwargs: None)
        cfg = {"safe": {"fx": 0.9, "fy": 0.1}, "farm_spots": [spot(i) for i in range(6)], "support": [], "extras": []}
        return bot.Bot(cfg, game), game

    return build


def test_place_reports_the_cost(make_bot):
    farmer, game = make_bot(1000)
    target, cost = farmer.place("druid", spot(0))
    assert cost == 400
    assert is_near(target, spot(0))
    assert game.cash == 600


def test_place_gives_up_on_a_blocked_spot_after_three_tries(make_bot):
    farmer, game = make_bot(1000, blocked=[spot(0)])
    assert farmer.place("druid", spot(0)) == (None, 0)
    assert game.cash == 1000


def test_place_does_not_retry_when_the_tower_is_unaffordable(make_bot, monkeypatch):
    farmer, game = make_bot(100)
    pressed = []
    monkeypatch.setattr(inputs, "press", pressed.append)
    assert farmer.place("druid", spot(0), price=400) == (None, 0)
    assert pressed == []


def test_upgrade_buys_exactly_the_target(make_bot):
    farmer, game = make_bot(10_000)
    farmer.upgrade("2-0-3")
    assert sorted(game.upgrades) == sorted([","] * 2 + ["/"] * 3)


def test_upgrade_skips_a_locked_path_and_finishes_the_other(make_bot):
    farmer, game = make_bot(10_000)
    game.locked = {"/"}
    farmer.upgrade("2-0-5")
    assert game.upgrades == [",", ","]


def test_upgrade_stops_when_the_cash_runs_out(make_bot):
    farmer, game = make_bot(600)
    farmer.upgrade("2-0-5")
    assert len(game.upgrades) == 2
    assert game.cash == 100


def test_farm_towers_spend_until_nothing_is_affordable(make_bot):
    farmer, game = make_bot(2000)
    farmer.buy_farm_towers("druid", "2-0-5", farmer.cfg["farm_spots"])
    assert game.cash < UPGRADE_COST
    assert all(key == "g" for key, _ in game.placed)


def test_farm_towers_skip_a_blocked_spot(make_bot):
    farmer, game = make_bot(1700, blocked=[spot(0)])
    farmer.buy_farm_towers("druid", "0-0-0", [spot(0), spot(1), spot(2), spot(3), spot(4)])
    assert len(game.placed) == 4
    assert not any(is_near(point, spot(0)) for _, point in game.placed)


def test_setup_buys_support_and_farm_towers(make_bot):
    farmer, game = make_bot(1500)
    farmer.cfg["support"] = [{"tower": "wizard", "upgrades": "0-0-0", "spot": {"fx": 0.5, "fy": 0.8}}]
    farmer.set_up_towers({"tower": "druid", "upgrades": "0-0-0"})
    assert [key for key, _ in game.placed].count("a") == 1
    assert [key for key, _ in game.placed].count("g") == 3
