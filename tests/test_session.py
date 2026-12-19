"""Session rules: rotation, XP targets, limits and the record kept."""

import pytest
from conftest import SAFE, spot

from btd6_bot.core import settings
from btd6_bot.human import inputs
from btd6_bot.play import session
from btd6_bot.rules import trials

ROTATION = [{"tower": "druid", "upgrades": "0-0-0"}, {"tower": "ace", "upgrades": "0-0-0"}]


def config(**changes):
    cfg = settings.load()
    cfg["rotation"] = [dict(entry) for entry in ROTATION]
    cfg["session"] = {"hours": 0, "daily_hours": 0}
    cfg["maps"]["monkey_meadow"]["spots"] = {"wizard": spot(7), "ninja": spot(8), "safe": SAFE}
    cfg["maps"]["monkey_meadow"]["lists"] = {"farm": [spot(i) for i in range(6)]}
    return {**cfg, **changes}


class XpGame:
    """Only what the session asks a game for outside a match."""

    def __init__(self, xp):
        self.xp = xp

    def tower_xp(self, tower):
        return self.xp.get(tower)


def play_fake_matches(run, monkeypatch):
    played = []
    monkeypatch.setattr(run, "run_once", lambda farmed: played.append(farmed["tower"]) or "victory")
    monkeypatch.setattr(run, "take_break", lambda: None)
    return played


def test_the_rotation_takes_turns(monkeypatch):
    run = session.Session(config(), XpGame({}))
    played = play_fake_matches(run, monkeypatch)
    run.farm(runs=5)
    assert played == ["druid", "ace", "druid", "ace", "druid"]


def test_a_tower_at_its_target_leaves_the_rotation(monkeypatch):
    game = XpGame({"druid": 50, "ace": 10})
    run = session.Session(config(xp_targets={"druid": 100, "ace": 100}), game)
    played = play_fake_matches(run, monkeypatch)
    game.xp["druid"] = 100
    run.farm(runs=3)
    assert played == ["ace", "ace", "ace"]


def test_the_session_ends_when_every_target_is_reached(monkeypatch):
    run = session.Session(config(xp_targets={"druid": 100, "ace": 100}), XpGame({"druid": 100, "ace": 250}))
    played = play_fake_matches(run, monkeypatch)
    run.farm()
    assert played == []


def test_targets_are_ignored_when_xp_cannot_be_read(monkeypatch):
    run = session.Session(config(xp_targets={"druid": 100}), XpGame({}))
    played = play_fake_matches(run, monkeypatch)
    run.farm(runs=2)
    assert played == ["druid", "ace"]


def test_the_finish_key_ends_the_session_before_the_next_match(monkeypatch):
    run = session.Session(config(), XpGame({}))
    played = play_fake_matches(run, monkeypatch)
    inputs.state.finish_requested = True
    run.farm()
    assert played == []


def test_the_daily_limit_counts_earlier_sessions():
    settings.record_run({"result": "victory", "seconds": 3 * 3600})
    cfg = config()
    cfg["session"]["daily_hours"] = 2
    assert "today's limit" in session.Session(cfg, XpGame({})).limit_reached(0, None, 0)


def test_keys_and_delay_scale_come_from_the_config():
    cfg = config(keys={"druid": "p"}, delay_scale=1.5)
    cfg["safety"] = {"tempo": [1, 1]}
    session.Session(cfg, XpGame({}))
    assert session.towers.key("druid") == "p"
    assert inputs.state.delay_scale == 1.5


def test_a_whole_match_is_played_and_recorded(make_game, monkeypatch):
    game = make_game(6000)
    game.end_after = 200
    monkeypatch.setattr(inputs, "tab_out", lambda: None)
    run = session.Session(config(), game)
    monkeypatch.setattr(run.navigator, "reach_home", lambda: None)
    monkeypatch.setattr(run.navigator, "enter_match", lambda *args: None)
    monkeypatch.setattr(run.navigator, "go_home", lambda result: None)
    assert run.run_once(ROTATION[0]) == "victory"
    keys = [key for key, _ in game.placed]
    assert keys.count("a") == 1 and keys.count("d") == 1 and keys.count("g") >= 1
    entry = settings.history()[-1]
    assert entry["strategy"] == "meadow-deflation-xp"
    assert entry["tower"] == "druid"
    assert entry["spent"]["druid"] >= 400
    assert "druid $" in run.summary()


def test_the_summary_reports_xp_gained():
    game = XpGame({"druid": 1000, "ace": 500})
    run = session.Session(config(), game)
    game.xp["druid"] = 4500
    assert "druid +3,500 (now 4,500)" in run.summary()
    assert "ace" not in run.summary()


def test_an_unknown_strategy_is_refused():
    with pytest.raises(session.strategy.Invalid):
        session.Session(config(strategy="nope"), XpGame({}))


def test_a_session_does_not_start_with_auto_start_off(monkeypatch):
    game = XpGame({})
    game.auto_start = lambda: False
    run = session.Session(config(), game)
    played = play_fake_matches(run, monkeypatch)
    with pytest.raises(RuntimeError, match="Auto start is off"):
        run.farm(runs=1)
    assert played == []


def test_the_forecast_uses_the_xp_of_earlier_wins():
    for xp in (40_000, 60_000):
        settings.record_run(
            {"strategy": "meadow-deflation-xp", "tower": "druid", "result": "victory", "seconds": 1, "xp": xp}
        )
    settings.record_run(
        {"strategy": "meadow-deflation-xp", "tower": "druid", "result": "defeat", "seconds": 1, "xp": 5}
    )
    run = session.Session(config(xp_targets={"druid": 251_000}), XpGame({"druid": 1000, "ace": 7}))
    assert (
        run.forecast("druid")
        == "druid: 1,000 XP, about +50,000 per match, target 251,000 (250,000 to go, about 5 matches)"
    )
    assert "unknown until one is played" in run.forecast("ace")
    assert "cannot be read" in session.Session(config(), XpGame({})).forecast("druid")


class MoneyGame(XpGame):
    """A profile with monkey money and heroes to buy."""

    def __init__(self, money):
        super().__init__({})
        self.money = money

    def account(self):
        return {"monkey_money": self.money, "rank": 1, "xp": 0}

    def heroes(self):
        return {"owned": {"Quincy"}, "prices": {"Quincy": 0, "Adora": 5000}, "selected": "Quincy"}


def test_the_session_ends_once_the_heroes_are_affordable(monkeypatch):
    game = MoneyGame(4800)
    run = session.Session(config(money_goal="heroes"), game)
    played = []

    def match(farmed):
        played.append(farmed["tower"])
        game.money += 150
        return "victory"

    monkeypatch.setattr(run, "run_once", match)
    monkeypatch.setattr(run, "take_break", lambda: None)
    run.farm()
    assert len(played) == 2
    assert "goal 5,000 (200 to go" in run.money_forecast()


def test_no_money_goal_never_ends_the_session():
    assert session.Session(config(), MoneyGame(10**9)).limit_reached(0, None, 0) is None


class InstaGame(XpGame):
    """A profile with insta monkeys."""

    def __init__(self, instas):
        super().__init__({})
        self.instas = instas

    def insta_monkeys(self):
        return self.instas


def test_the_session_ends_when_every_insta_goal_is_reached():
    game = InstaGame({"Druid": {"0-0-0": 3}})
    run = session.Session(config(insta_goals={"total": 3, "druid": 3}), game)
    assert run.limit_reached(0, None, 0) == "every insta monkey goal reached"
    run.cfg["insta_goals"] = {"total": 4}
    assert run.limit_reached(0, None, 0) is None


class FlaggedGame(XpGame):
    """A game whose account is flagged."""

    def is_flagged(self):
        """The account is flagged."""
        return True


def test_a_flagged_account_is_never_played():
    assert "flagged" in session.Session(config(), FlaggedGame({})).limit_reached(0, None, 0)


class ParagonGame(XpGame):
    """A game that knows the druid paragon's unlock XP."""

    owned = False

    def paragons(self):
        """The druid paragon costs 750,000 XP to unlock."""
        return {"Druid": {"cost": 475000, "xp": 750000, "owned": self.owned}}


def test_a_paragon_target_reads_the_unlock_xp_from_the_game():
    cfg = config()
    cfg["xp_targets"] = {"druid": "paragon"}
    game = ParagonGame({"druid": 700000})
    run = session.Session(cfg, game)
    assert not run.reached_target("druid")
    game.xp["druid"] = 750000
    assert run.reached_target("druid")
    game.xp["druid"] = 0
    game.owned = True
    assert run.reached_target("druid")


def test_waits_slow_down_as_the_session_goes_on():
    cfg = config(delay_scale=1.0)
    cfg["safety"] = {"tempo": [1, 1], "fatigue": 0.2}
    run = session.Session(cfg, XpGame({}))
    assert inputs.state.delay_scale == 1.0
    run.seconds_played = 7200
    run.pace()
    assert inputs.state.delay_scale == pytest.approx(1.2)


class BoundGame(XpGame):
    """A game whose bindings leave the ace unbound and the druid on p."""

    def hotkeys(self):
        """The game's saved bindings."""
        return {"monkeys": {"MonkeyAce": (0, None), "Druid": (0, "<Keyboard>/p")}, "gameplay": {}}


def test_the_games_own_bindings_are_used():
    session.Session(config(), BoundGame({}))
    assert session.towers.key("druid") == "p"


def test_a_needed_key_that_is_unbound_stops_the_session():
    run = session.Session(config(), BoundGame({}))
    assert "ace" in run.key_problem()
    with pytest.raises(RuntimeError, match="Bind them"):
        run.farm(runs=1)


def test_defeats_in_a_row_stop_the_session(monkeypatch):
    run = session.Session(config(), XpGame({}))
    monkeypatch.setattr(run, "run_once", lambda farmed: "defeat")
    monkeypatch.setattr(run, "take_break", lambda: None)
    monkeypatch.setattr(session.inputs, "snapshot", lambda name, folder=None: None)
    run.farm(runs=5)
    assert run.count == session.DEFEATS_IN_A_ROW


def test_the_forecast_reads_a_paragon_target():
    cfg = config()
    cfg["xp_targets"] = {"druid": "paragon"}
    run = session.Session(cfg, ParagonGame({"druid": 700000}))
    assert "target 750,000 (50,000 to go" in run.forecast("druid")


def test_a_won_match_counts_when_the_user_stops_on_the_way_home(monkeypatch):
    recorded = []
    monkeypatch.setattr(settings, "record_run", recorded.append)
    for name in ("call_user", "pick_mood"):
        monkeypatch.setattr(inputs, name, lambda *args: None)

    class Won:
        level_ups = 0
        last_round = None
        trial = trials.Trial()

        def __init__(self, *args, **kwargs):
            pass

        def run(self):
            return "victory"

    def stopped(result):
        raise inputs.Stop

    monkeypatch.setattr(session, "Runner", Won)
    run = session.Session(config(), XpGame({}))
    monkeypatch.setattr(run.navigator, "reach_home", lambda: None)
    monkeypatch.setattr(run.navigator, "enter_match", lambda *args: None)
    monkeypatch.setattr(run.navigator, "go_home", stopped)
    with pytest.raises(inputs.Stop):
        run.run_once(None)
    assert run.results["victory"] == 1 and recorded[0]["result"] == "victory"


class FakeNavigator:
    """A navigator that records what the session asks of it."""

    def __init__(self, cfg, game):
        self.calls = []

    def reach_home(self):
        self.calls.append("reach_home")

    def enter_match(self, *args):
        self.calls.append("enter_match")

    def go_home(self, result):
        self.calls.append("go_home")


def test_the_end_screen_summary_is_recorded(monkeypatch):
    recorded, passed = [], []
    monkeypatch.setattr(settings, "record_run", recorded.append)
    for name in ("call_user", "pick_mood"):
        monkeypatch.setattr(inputs, name, lambda *args: None)

    class Won:
        level_ups = 0
        last_round = None
        trial = trials.Trial()
        summary = {"screen": "VictoryUI", "won": True, "final_round": 39, "freeplay": False, "monkey_money": 66}

        def __init__(self, *args, tab_out, idle_moves, collect):
            passed.append(tab_out)

        def run(self):
            return "victory"

    monkeypatch.setattr(session, "Navigator", FakeNavigator)
    monkeypatch.setattr(session, "Runner", Won)
    run = session.Session({**config(), "tab_out": True}, XpGame({}))
    assert run.run_once(None) == "victory"
    assert passed == [True]  # the tab_out setting reaches the match
    assert run.navigator.calls == ["reach_home", "enter_match", "go_home"]
    assert recorded[0]["monkey_money"] == 66
    assert recorded[0]["final_round"] == 40 and recorded[0]["freeplay"] is False
    assert list(recorded[0]["timing"]["phase"]) == ["entering the match", "playing", "returning home"]
    assert list(recorded[0]["timing"]["phase"]) == ["entering the match", "playing", "returning home"]


def test_the_round_seen_wins_over_a_summary_that_says_zero():
    assert session.end_details({"final_round": 0, "freeplay": False}, 60)["final_round"] == 60
    assert session.end_details({"final_round": 39, "freeplay": False}, 39)["final_round"] == 40
    assert session.end_details(None, 60) == {}
