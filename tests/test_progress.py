"""Heroes to buy, the monkey money goal, and medals."""

import pytest

from btd6_bot.rules import progress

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


INSTAS = {"Druid": {"0-0-0": 2, "1-2-0": 1}, "GlueGunner": {"2-0-2": 4}}


def test_insta_monkeys_are_counted_per_tower_and_in_total():
    assert progress.insta_total(INSTAS) == 7
    assert progress.insta_total(INSTAS, "Druid") == 3
    assert progress.insta_total(None) == 0


def test_insta_goals_report_what_is_missing():
    assert progress.insta_goals_left({"total": 10, "druid": 3, "glue": 5}, INSTAS) == {"total": 3, "glue": 1}
    assert progress.insta_goals_left({}, INSTAS) == {}


def test_typed_insta_goals_are_parsed():
    def game_id(name):
        if name not in ("druid", "glue"):
            raise ValueError(f"unknown tower '{name}'")
        return name

    assert progress.parse_insta_goals("total:200 druid:10", game_id) == {"total": 200, "druid": 10}
    assert progress.parse_insta_goals("-", game_id) == {}
    with pytest.raises(ValueError):
        progress.parse_insta_goals("druid", game_id)
    with pytest.raises(ValueError):
        progress.parse_insta_goals("banana:3", game_id)


def test_achievements_list_solo_ones_ready_and_nearest():
    def item(name, progress_, goal, claimed=False, coop=False):
        return {"name": name, "progress": progress_, "goal": goal, "claimed": claimed, "coop": coop,
                "hidden": False, "loot": ""}  # fmt: skip

    summary = progress.achievement_summary([
        item("Done", 5, 5, claimed=True), item("Ready", 10, 10), item("Far", 1, 10),
        item("Near", 9, 10), item("Together", 9, 10, coop=True),
    ])  # fmt: skip
    assert summary["solo"] == 4 and summary["claimed"] == 1
    assert [a["name"] for a in summary["ready"]] == ["Ready"]
    assert [a["name"] for a in summary["closest"]] == ["Near", "Far"]


def test_rewards_are_made_readable():
    loot = "MonkeyMoney:1000#Power:SuperMonkeyStorm ,5#InstaMonkey:SuperMonkey,302#KnowledgePoints:1"
    assert progress.parse_loot(loot) == ["1,000 MM", "5 Super Monkey Storm", "Super Monkey 3-0-2 insta",
                                         "1 knowledge point"]  # fmt: skip


def test_the_medal_queue_keeps_strategies_for_missing_medals():
    medals = {"Tutorial": {"Easy": {"Standard": 1, "Deflation": 0}}, "Logs": {"Hard": {"Clicks": 0}}}
    plays = [
        ("meadow-easy", "monkey_meadow", "easy", "standard"),
        ("meadow-defl", "monkey_meadow", "easy", "deflation"),
        ("meadow-defl-2", "monkey_meadow", "easy", "deflation"),
        ("logs-chimps", "logs", "hard", "chimps"),
        ("unknown-map", "nowhere", "easy", "standard"),
    ]
    assert progress.medal_queue(medals, plays) == ["meadow-defl", "logs-chimps", "unknown-map"]


def test_achievement_summary_counts_unreadable_progress_as_none():
    rows = [{"name": "a", "progress": None, "goal": 5, "claimed": False, "coop": False, "hidden": False, "loot": []}]
    summary = progress.achievement_summary(rows)
    assert summary["ready"] == [] and summary["closest"][0]["progress"] == 0
