"""Turning a played match into a strategy."""

import tomllib

from btd6_bot.play import recorder, strategy


def point(fx, fy):
    return {"fx": fx, "fy": fy}


def test_a_recording_becomes_a_valid_strategy():
    rec = recorder.Recording()
    rec.placed("ninja", point(0.3, 0.4))
    rec.upgraded(0)
    rec.upgraded(0)
    rec.placed("wizard", point(0.6, 0.4))
    rec.start()
    rec.select(point(0.301, 0.401))
    rec.upgraded(2, number=7)
    rec.upgraded(2, number=7)
    data = rec.strategy_data("Test", "monkey_meadow", "easy", "standard")
    assert data["towers"]["ninja1"]["upgrades"] == "2-0-2"
    assert [step["do"] for step in data["steps"]] == ["place", "upgrade", "place", "start", "wait", "upgrade", "wait"]
    assert data["steps"][1]["to"] == "2-0-0"
    assert data["steps"][4] == {"do": "wait", "round": 7}
    assert data["steps"][5]["to"] == "2-0-2"
    parsed = strategy.parse("test", tomllib.loads(recorder.to_toml(data)))
    assert parsed.towers["wizard1"]["type"] == "wizard"


def test_a_click_away_from_towers_selects_nothing():
    rec = recorder.Recording()
    rec.placed("dart", point(0.2, 0.2))
    assert rec.select(point(0.8, 0.8)) is None
    rec.upgraded(0)
    assert rec.levels["dart1"] == [0, 0, 0]


def test_selling_is_recorded_for_the_selected_tower():
    rec = recorder.Recording()
    rec.placed("dart", point(0.2, 0.2))
    rec.start()
    rec.sold(number=12)
    assert rec.steps[-2:] == [{"do": "wait", "round": 12}, {"do": "sell", "tower": "dart1"}]


def test_game_mode_names_map_to_the_bots():
    assert recorder.mode_name("Clicks") == "chimps"
    assert recorder.mode_name("Deflation") == "deflation"
    assert recorder.mode_name("Sandbox") is None
