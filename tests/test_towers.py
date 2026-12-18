"""Tower names, upgrade notation, game ids and key bindings."""

import pytest

from btd6_bot.rules import towers


def test_normalize_names_aliases_and_raw_hotkeys():
    assert towers.normalize(" Druid ") == "druid"
    assert towers.normalize("boat") == "buccaneer"
    assert towers.normalize("p") == "p"
    with pytest.raises(ValueError, match="unknown tower"):
        towers.normalize("nonsense")


def test_key_lookup_both_ways():
    assert towers.key("ace") == "v"
    assert towers.key("p") == "p"
    assert towers.name_for_key("g") == "druid"
    assert towers.name_for_key("p") == "p"


@pytest.mark.parametrize("upgrades", ["0-0-0", "2-0-5", "0-3-2", "5-2-0"])
def test_legal_upgrades(upgrades):
    assert towers.upgrade_problem(upgrades) is None


@pytest.mark.parametrize("upgrades", ["205", "2-0-6", "1-1-1", "3-3-0", "5-0-3"])
def test_illegal_upgrades(upgrades):
    assert towers.upgrade_problem(upgrades)


def test_plan_round_trip():
    plan = towers.parse_plan("druid:2-0-5, boat:0-2-4 ace")
    assert plan == [
        {"tower": "druid", "upgrades": "2-0-5"},
        {"tower": "buccaneer", "upgrades": "0-2-4"},
        {"tower": "ace", "upgrades": "0-0-0"},
    ]
    assert towers.parse_plan(towers.format_plan(plan)) == plan


@pytest.mark.parametrize("text", ["", "druid:9-9-9", "nonsense:2-0-5"])
def test_bad_plans(text):
    with pytest.raises(ValueError):
        towers.parse_plan(text)


def test_user_key_bindings_replace_the_defaults():
    towers.configure({"Mermonkey": "p", "desperado": "9", "upgrade_top": "1", "sell": "delete"})
    assert towers.key("mermonkey") == "p"
    assert towers.normalize("desperado") == "desperado"
    assert towers.UPGRADE_KEYS == ["1", ".", "/"]
    assert towers.key("sell") == "delete"
    towers.configure({})
    assert towers.key("mermonkey") == "o"
    assert towers.UPGRADE_KEYS == [",", ".", "/"]


def test_action_names_are_not_towers():
    with pytest.raises(ValueError, match="unknown tower"):
        towers.normalize("sell")


def test_game_key_paths_become_key_names():
    assert towers.key_name("<Keyboard>/q") == "q"
    assert towers.key_name("<Keyboard>/Comma") == ","
    assert towers.key_name("<Keyboard>/PageDown") == "page down"
    assert towers.key_name("<Mouse>/leftButton") is None
    assert towers.key_name(None) is None


def test_bindings_are_read_from_the_game():
    bindings = {
        "monkeys": {
            "Druid": (0, "<Keyboard>/p"),
            "Mermonkey": (0, None),
            "MonkeyAce": (1, "<Keyboard>/v"),
            "Upgrade Path 1": (0, "<Keyboard>/Comma"),
        },
        "gameplay": {"PlayFastForward": (0, "<Keyboard>/Space")},
    }
    found, unusable = towers.from_game(bindings)
    assert found["druid"] == "p"
    assert found["upgrade_top"] == ","
    assert found["start"] == "space"
    assert "no hotkey" in unusable["mermonkey"]
    assert "modifier" in unusable["ace"]
