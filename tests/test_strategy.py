"""Strategy files: loading, validation and where they are looked up."""

import pytest

from btd6_bot.play import strategy

BASE = {"map": "monkey_meadow", "difficulty": "easy", "mode": "deflation"}
WIZARD = {"wizard": {"type": "wizard", "spot": "wizard", "upgrades": "0-3-2"}}


def build(steps, towers=WIZARD, **changes):
    return strategy.parse("test", {**BASE, "towers": towers, "steps": steps, **changes})


def test_every_bundled_strategy_is_valid():
    assert "meadow-deflation-xp" in strategy.available()
    for key in strategy.available():
        strategy.load(key)


def test_the_bundled_xp_strategy_reads_as_written():
    plan = strategy.load("meadow-deflation-xp")
    assert (plan.map, plan.difficulty, plan.mode) == ("monkey_meadow", "easy", "deflation")
    assert plan.farms
    assert plan.spots == ["ninja", "wizard"]
    assert plan.lists == ["farm"]
    assert plan.towers["wizard"]["upgrades"] == "0-3-2"


def test_a_strategy_without_farm_steps_needs_no_rotation():
    assert not build([{"do": "buy", "tower": "wizard"}]).farms


@pytest.mark.parametrize(
    ("steps", "message"),
    [
        ([{"do": "dance"}], "unknown step"),
        ([{"do": "place"}], "missing tower"),
        ([{"do": "place", "tower": "wizard", "speed": 2}], "unknown speed"),
        ([{"do": "place", "tower": "ninja"}], "not in the"),
        ([{"do": "upgrade", "tower": "wizard"}], "not placed yet"),
        ([{"do": "buy", "tower": "wizard"}, {"do": "upgrade", "tower": "wizard", "to": "5-5-5"}], "two paths"),
        ([{"do": "spend", "type": "banana", "spots": "farm"}], "unknown tower"),
        ([{"do": "wait"}], "exactly one"),
        ([{"do": "target", "tower": "wizard", "mode": "Strong", "presses": 1}], "not both"),
        ([{"do": "wait", "round": 3, "cash": 100}], "exactly one"),
        ([{"do": "wait", "until": "tuesday"}], "end"),
        ([{"do": "shuffle", "steps": [{"do": "shuffle", "steps": []}]}], "another shuffle"),
        ([{"do": "shuffle", "steps": [{"do": "buy", "tower": "wizard"}, {"do": "sell", "tower": "wizard"}]}], "before"),
        (
            [
                {
                    "do": "shuffle",
                    "steps": [{"do": "buy", "tower": "wizard"}, {"do": "spend", "type": "druid", "spots": "f"}],
                }
            ],
            "cannot also",
        ),
    ],
)
def test_mistakes_are_refused_with_a_reason(steps, message):
    with pytest.raises(strategy.Invalid, match=message):
        build(steps)


def test_unknown_mode_and_missing_keys_are_refused():
    with pytest.raises(strategy.Invalid, match="no mode"):
        build([], mode="chimps")
    with pytest.raises(strategy.Invalid, match="missing 'map'"):
        strategy.parse("test", {"steps": []})


def test_the_users_strategy_wins_over_a_bundled_one():
    path = strategy.copy_to_user("meadow-deflation-xp")
    path.write_text(path.read_text(encoding="utf-8").replace("Meadow deflation XP", "Mine"), encoding="utf-8")
    assert strategy.load("meadow-deflation-xp").name == "Mine"


def test_broken_toml_and_unknown_names_are_reported():
    strategy.user_folder().mkdir(parents=True)
    (strategy.user_folder() / "broken.toml").write_text("map = ", encoding="utf-8")
    with pytest.raises(strategy.Invalid, match="not valid TOML"):
        strategy.load("broken")
    with pytest.raises(strategy.Invalid, match="no strategy"):
        strategy.load("nope")


def test_remove_steps_name_their_spots():
    data = {
        "map": "monkey_meadow",
        "difficulty": "easy",
        "mode": "standard",
        "steps": [{"do": "remove", "spot": "rock", "confirm": "remove_ok", "cash": 900}],
    }
    assert strategy.parse("t", data).spots == ["remove_ok", "rock"]


def test_remove_takes_an_obstacle_or_both_spots():
    assert build([{"do": "remove", "obstacle": "RemovableCarA", "cash": 900}]).spots == ["wizard"]
    for step in ({}, {"spot": "rock"}, {"obstacle": "RemovableCarA", "spot": "rock", "confirm": "ok"}):
        with pytest.raises(strategy.Invalid, match="either obstacle"):
            build([{"do": "remove", **step}])


def test_an_ability_takes_a_key_or_a_tower_and_name():
    build([{"do": "ability", "key": "1"}])
    build([{"do": "ability", "tower": "wizard", "name": "Phoenix", "repeat": True}])
    for step in ({}, {"tower": "wizard"}, {"key": "1", "repeat": True}, {"key": "1", "tower": "wizard", "name": "x"}):
        with pytest.raises(strategy.Invalid, match="either key"):
            build([{"do": "ability", **step}])


def test_a_strategy_can_name_its_hero():
    data = {"map": "monkey_meadow", "difficulty": "easy", "mode": "deflation", "steps": [{"do": "start"}]}
    assert strategy.parse("one", data).hero is None
    assert strategy.parse("one", {**data, "hero": "Gwendolin"}).hero == "Gwendolin"
    with pytest.raises(strategy.Invalid, match="hero"):
        strategy.parse("one", {**data, "hero": 3})
