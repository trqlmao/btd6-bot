"""Testing a strategy in Sandbox, against a fake one that answers the panel's clicks and keys."""

import pytest
from conftest import SAFE, FakeGame, spot

from btd6_bot.app import cli, control
from btd6_bot.core import settings
from btd6_bot.human import inputs
from btd6_bot.play import sandbox, strategy
from btd6_bot.play.actions import Actions
from btd6_bot.play.runner import Runner
from btd6_bot.rules import maps

TOWERS = {
    "wizard": {"type": "wizard", "spot": "wizard", "upgrades": "0-0-0"},
    "ninja": {"type": "ninja", "spot": "ninja", "upgrades": "0-0-0"},
}
SPOTS = {"wizard": spot(7), "ninja": spot(8), "safe": SAFE}
STEPS = [
    {"do": "place", "tower": "wizard"},
    {"do": "start"},
    {"do": "wait", "round": 22},
    {"do": "place", "tower": "ninja"},
    {"do": "wait", "until": "end"},
]


def plan(steps):
    data = {"map": "monkey_meadow", "difficulty": "easy", "mode": "standard", "towers": TOWERS, "steps": steps}
    return strategy.parse("mine", data)


class FakeSandbox(FakeGame):
    """Sandbox as seen in the game: a round is set by typing, sent by a click, and over a few looks later."""

    def __init__(self, leaks=None, endless=(), swallow=0):
        super().__init__(10_000_000)
        self.panel = False
        self.typed = None
        self.field, self.round = 1, 0
        self.lives, self.left = 999_999, 0
        self.leaks = leaks or {}  # round -> lives lost
        self.endless = endless
        self.swallow = swallow  # clicks on the panel the game ignores
        self.sent = []  # (round, towers standing)
        self.page = None  # a screen over the match
        self.fast, self.toggles = True, 0

    def match_info(self):
        return {"map": "Tutorial", "difficulty": "Easy", "mode": "Sandbox"}

    def menu(self):
        return {"name": self.page, "transitioning": False, "lock": 0, "in_game": True}

    def fast_forward(self):
        return self.fast

    def bloon_panel(self):
        return self.panel

    def towers(self):
        bases = {"a": "WizardMonkey", "d": "NinjaMonkey"}
        return [{"id": number, "base": bases[key]} for number, (key, _) in enumerate(self.placed)]

    def state(self):
        running = self.left > 0
        if running and self.round not in self.endless:
            self.left -= 1
            if not self.left:
                self.lives -= self.leaks.get(self.round, 0)
        return {**super().state(), "lives": self.lives, "round_running": running, "between_rounds": False}

    def press(self, key):
        if key == "esc":
            self.page = None
        elif key == "space" and self.left:
            self.fast, self.toggles = not self.fast, self.toggles + 1
        elif self.typed is None:
            super().press(key)
        elif key == "enter":
            self.field, self.round, self.typed = int(self.typed), int(self.typed) - 1, None
        else:
            self.typed += key

    def click(self, point, delay=0.0, spread=None):
        if point in (maps.SANDBOX_PANEL, maps.SANDBOX_ROUND, maps.SANDBOX_SEND) and self.swallow:
            self.swallow -= 1
        elif point == maps.SANDBOX_PANEL:
            self.panel = not self.panel
        elif point == maps.SANDBOX_ROUND and self.panel:
            self.typed = ""
        elif point == maps.SANDBOX_SEND and self.panel:
            self.round, self.left = self.field, 6
            self.sent.append((self.round, len(self.placed)))
        else:
            assert not (self.held and self.panel), "towers are placed with the shop open"
            super().click(point, delay, spread)


@pytest.fixture
def test_it(make_game, monkeypatch):
    """Run a test of `steps` on a FakeSandbox; return what it found."""

    def run(game, first, last, steps=STEPS):
        make_game(0)  # patches the rest of inputs
        for name in ("press", "click", "tap"):
            monkeypatch.setattr(inputs, name, getattr(game, name))
        monkeypatch.setattr(sandbox, "POLL", 0)
        monkeypatch.setattr(sandbox, "REACT_SECONDS", 0.02)
        return sandbox.test(game, Runner(Actions(game, SAFE), game, plan(steps), SPOTS, {}), first, last)

    return run


def test_each_round_meets_what_the_strategy_has_by_then(test_it):
    game = FakeSandbox(leaks={23: 40})
    found = test_it(game, 20, 23)
    assert game.sent == [(20, 1), (21, 1), (22, 2), (23, 2)]
    assert found["leaks"] == [23] and found["holds_to"] == 22
    assert [row["lives_lost"] for row in found["rounds"]] == [0, 0, 0, 40]


def test_a_first_round_that_leaks_holds_to_nothing(test_it):
    assert test_it(FakeSandbox(leaks={20: 1}), 20, 21)["holds_to"] is None


def test_a_swallowed_click_on_the_panel_is_tried_again(test_it):
    game = FakeSandbox(swallow=1)
    assert test_it(game, 20, 20)["holds_to"] == 20


def test_a_round_that_never_ends_stops_the_test(test_it, monkeypatch):
    monkeypatch.setattr(sandbox, "ROUND_SECONDS", 0.02)
    found = test_it(FakeSandbox(endless=(21,)), 20, 25)
    assert [row["round"] for row in found["rounds"]] == [20, 21]
    assert found["holds_to"] == 20 and "did not end" in found["notes"][-1]  # what was found before is kept


def test_fast_forward_is_turned_on_once(test_it):
    game = FakeSandbox()
    game.fast = False
    assert test_it(game, 20, 22)["holds_to"] == 22
    assert game.fast is True and game.toggles == 1


def test_enough_leaks_end_the_test_early(test_it, monkeypatch):
    game = FakeSandbox(leaks=dict.fromkeys(range(20, 30), 5))
    make = sandbox.test
    monkeypatch.setattr(sandbox, "test", lambda *args: make(*args, most_leaks=2))
    assert test_it(game, 20, 29)["leaks"] == [20, 21]


def test_a_tower_page_over_the_match_is_closed(test_it):
    game = FakeSandbox()
    game.page = "TowerUpgradesUI"
    assert test_it(game, 20, 20)["holds_to"] == 20 and game.page is None


def test_a_tower_page_that_opens_while_a_round_is_set_is_closed_too(test_it):
    game = FakeSandbox()
    press = game.press

    def interrupted(key):
        if key == "enter" and not game.sent and not game.interrupted:
            game.interrupted, game.page, game.typed = True, "TowerUpgradesUI", None
        elif not game.page or key == "esc":
            press(key)

    game.interrupted, game.press = False, interrupted
    assert test_it(game, 20, 20)["holds_to"] == 20 and game.interrupted and game.page is None


def test_any_other_screen_is_left_alone(test_it):
    game = FakeSandbox()
    game.page = "SomethingElseUI"
    with pytest.raises(RuntimeError, match="SomethingElseUI"):
        test_it(game, 20, 20)
    assert game.sent == [] and game.page == "SomethingElseUI"


def test_steps_that_cannot_be_tested_are_named():
    steps = [
        {"do": "wait", "cash": 500},
        {"do": "place", "tower": "wizard"},
        {"do": "spend", "type": "farm", "spots": "farm"},
        {"do": "wait", "round": 10},
        {"do": "place", "tower": "ninja"},
    ]
    parts, notes = sandbox.plan_rounds(plan(steps), 20, 21)
    assert [(len(building), rounds) for building, rounds in parts] == [(2, [20, 21])]  # round 10 is past already
    assert len(notes) == 2 and "$500" in notes[0] and "spend" in notes[1]


def test_nothing_is_sent_outside_an_empty_sandbox(test_it):
    game = FakeSandbox()
    game.match_info = lambda: {"map": "Tutorial", "difficulty": "Easy", "mode": "Standard"}
    with pytest.raises(RuntimeError, match="Sandbox match"):
        test_it(game, 1, 2)
    game = FakeSandbox()
    game.towers = lambda: [{"id": 1}]
    with pytest.raises(RuntimeError, match="towers on the map"):
        test_it(game, 1, 2)
    assert game.sent == [] and game.clicks == []


def test_the_command_refuses_what_it_cannot_test(capsys):
    with pytest.raises(control.ControlError):
        control.Controller(settings.load()).test("no-such-strategy", 1, 2)
    cli.main(["test", "--rounds", "soon"])
    assert "FIRST-LAST" in capsys.readouterr().out
