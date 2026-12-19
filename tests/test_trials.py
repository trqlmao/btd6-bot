"""Measuring a match and comparing strategies."""

import pytest

from btd6_bot.app import cli, control, views
from btd6_bot.core import settings
from btd6_bot.rules import trials


def look(number, lives, cash=100):
    """Return the part of game.state() a trial uses."""
    return {"round": number, "lives": lives, "cash": cash}


def entry(strategy, result="victory", leaks=(), spent=1000, seconds=300, last_round=40):
    """Return a measured history record."""
    return {
        "day": "2026-01-01", "strategy": strategy, "result": result, "seconds": seconds, "spent": {"dart": spent},
        "trial": {"lives_lost": sum(lost for _, lost in leaks), "lowest_lives": 1, "leaks": [list(x) for x in leaks],
                  "last_round": last_round, "cash": [], "damage": {"DartMonkey": 300, "NinjaMonkey": 100}},
    }  # fmt: skip


def test_lives_lost_go_to_the_round_they_were_lost_in():
    trial = trials.Trial()
    for seen in (look(1, 200), look(1, 190), look(2, 187), look(2, 212), look(3, 210, cash=50)):
        trial.look(seen)
    found = trial.report()
    assert found["leaks"] == [[1, 13], [2, 2]]  # 3 of them went between two looks, the 25 gained are no repair
    assert found["lives_lost"] == 15 and found["lowest_lives"] == 187 and found["last_round"] == 3
    assert found["cash"] == [[1, 100], [2, 100], [3, 50]]


def test_the_damage_of_a_sold_tower_still_counts():
    trial = trials.Trial()
    trial.look(look(1, 200))
    dart, ninja = {"id": 1, "base": "DartMonkey"}, {"id": 2, "base": "NinjaMonkey"}
    trial.look_at_towers([dart, ninja], {1: {"damage": 10.4}, 2: {"damage": 99.0}})
    trial.look_at_towers([dart], {1: {"damage": 30.0}})
    trial.look_at_towers(None, None)
    assert trial.report()["damage"] == {"NinjaMonkey": 99, "DartMonkey": 30}


def test_nothing_seen_is_no_report():
    assert trials.Trial().report() is None


def test_the_best_strategy_wins_most_then_leaks_least_then_costs_least():
    history = [
        entry("loses", "defeat", [(30, 200)], last_round=30), entry("loses"),
        entry("leaks", leaks=[(22, 5)]),
        entry("dear", spent=9000), entry("cheap", spent=500),
        entry("stuck", "stuck"),
        {"strategy": "unmeasured", "result": "victory"},
    ]  # fmt: skip
    found = trials.compare(history)
    assert [key for key, _ in found] == ["cheap", "dear", "leaks", "loses", "stuck"]
    loses = dict(found)["loses"]
    assert loses["win_rate"] == 0.5 and loses["lost_at"] == [30]
    assert loses["leaks"] == [{"round": 30, "matches": 1, "lives": 200}]
    assert loses["damage"] == {"DartMonkey": 0.75, "NinjaMonkey": 0.25}
    assert dict(found)["stuck"]["win_rate"] is None and dict(found)["stuck"]["unfinished"] == 1


def test_the_results_command_compares_what_was_recorded(capsys):
    cli.main(["results"])
    assert "No measured match" in capsys.readouterr().out
    with pytest.raises(control.ControlError):
        views.strategy_results()
    settings.record_run(entry(settings.DEFAULTS["strategy"], leaks=[(22, 5)]))
    cli.main(["results"])
    shown = capsys.readouterr().out
    assert "1/1" in shown and "22" in shown
    assert views.strategy_results()[0]["plays"].startswith("monkey_meadow")
