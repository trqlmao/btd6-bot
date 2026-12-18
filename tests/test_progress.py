"""Heroes to buy, the monkey money goal, and medals."""

import pytest

from btd6_farm import progress

HEROES = {"owned": {"Quincy", "Psi", "Sheriff"}, "prices": {"Quincy": 0, "Psi": 5000, "Adora": 5000, "Ezili": 3000},
          "selected": "Psi"}  # fmt: skip


def test_missing_heroes_are_listed_cheapest_first():
    assert progress.missing_heroes(HEROES) == [("Ezili", 3000), ("Adora", 5000)]
    assert progress.heroes_cost(HEROES) == 8000
    assert progress.missing_heroes(None) == []


def test_the_money_goal_can_follow_the_heroes():
    assert progress.money_goal("heroes", HEROES) == 8000
    assert progress.money_goal("heroes", {**HEROES, "owned": set(HEROES["prices"])}) is None
    assert progress.money_goal(12000, None) == 12000
    assert progress.money_goal(0, HEROES) is None


def test_typed_goals_are_parsed():
    assert progress.parse_goal("Heroes") == "heroes"
    assert progress.parse_goal("37,000") == 37000
    assert progress.parse_goal("0") == 0
    with pytest.raises(ValueError):
        progress.parse_goal("lots")


def test_matches_left_rounds_up():
    assert progress.matches_left(2652, 37000, 176) == 196
    assert progress.matches_left(40000, 37000, 176) == 0
    assert progress.matches_left(2652, 37000, None) is None


def test_medals_count_single_player_modes_completed_once():
    everything = {difficulty: {mode: 1 for mode in modes} for difficulty, modes in progress.MEDAL_MODES.items()}
    nearly = {**everything, "Hard": {**everything["Hard"], "Clicks": 0, "Sandbox": 5}}
    summary = progress.medal_summary({"Done": everything, "Tutorial": nearly})
    assert summary["maps"] == 2 and summary["complete"] == 1
    assert summary["earned"] == 2 * progress.MEDALS_PER_MAP - 1
    assert summary["closest"] == [("Tutorial", progress.MEDALS_PER_MAP - 1, ["Hard CHIMPS"])]


def test_game_names_are_shown_as_on_screen():
    assert progress.shown("Tutorial") == "Monkey Meadow"
    assert progress.shown("InTheLoop") == "In The Loop"
