"""Config defaults, migration of older layouts, and the run history."""

import json

from btd6_bot.core import settings
from btd6_bot.play import strategy
from btd6_bot.rules import records

FIRST_CONFIG = {
    "towers": [
        {"key": "a", "upgrades": "0-3-2", "fx": 0.25, "fy": 0.35},
        {"key": "d", "upgrades": "3-0-1", "fx": 0.34, "fy": 0.49},
    ],
    "farm": {"spots": [{"fx": 0.1, "fy": 0.2}], "towers": "g:2-0-5 v:2-0-5"},
    "safe": {"fx": 0.4, "fy": 0.05},
}
SECOND_CONFIG = {
    "support": [
        {"tower": "wizard", "upgrades": "0-3-2", "spot": {"fx": 0.25, "fy": 0.35}},
        {"tower": "ninja", "upgrades": "3-0-1", "spot": {"fx": 0.34, "fy": 0.49}},
    ],
    "rotation": [{"tower": "druid", "upgrades": "0-2-5"}],
    "extras": [{"tower": "glue", "chance": 0.5}],
    "farm_spots": [{"fx": 0.1, "fy": 0.2}],
    "safe": {"fx": 0.4, "fy": 0.05},
    "session": {"hours": 1.0, "daily_hours": 3.0},
}


def plan():
    return strategy.load("meadow-deflation-xp")


def test_defaults_when_nothing_saved():
    cfg = settings.load()
    assert cfg["rotation"][0]["tower"] == "druid"
    assert settings.missing(cfg, plan()) == ["spot 'ninja'", "spot 'wizard'", "spot 'safe'", "spot list 'farm'"]


def test_save_and_load_round_trip():
    cfg = settings.load()
    cfg["session"]["hours"] = 1.5
    settings.save(cfg)
    assert settings.load() == cfg


def test_loading_does_not_change_the_defaults():
    settings.load()["rotation"].clear()
    assert settings.DEFAULTS["rotation"]


def test_the_first_config_layout_is_migrated():
    settings.config_path().write_text(json.dumps(FIRST_CONFIG))
    cfg = settings.load()
    meadow = cfg["maps"]["monkey_meadow"]
    assert meadow["spots"]["wizard"] == {"fx": 0.25, "fy": 0.35}
    assert meadow["lists"]["farm"] == [{"fx": 0.1, "fy": 0.2}]
    assert cfg["rotation"] == [{"tower": "druid", "upgrades": "2-0-5"}, {"tower": "ace", "upgrades": "2-0-5"}]
    assert cfg["session"] == settings.DEFAULTS["session"]
    assert settings.missing(cfg, plan()) == []


def test_the_second_config_layout_is_migrated():
    settings.config_path().write_text(json.dumps(SECOND_CONFIG))
    cfg = settings.load()
    meadow = cfg["maps"]["monkey_meadow"]
    assert meadow["category"] == "beginner"
    assert meadow["spots"] == {
        "wizard": {"fx": 0.25, "fy": 0.35},
        "ninja": {"fx": 0.34, "fy": 0.49},
        "safe": {"fx": 0.4, "fy": 0.05},
    }
    assert cfg["rotation"] == [{"tower": "druid", "upgrades": "0-2-5"}]
    assert cfg["session"] == {"hours": 1.0, "daily_hours": 3.0}
    assert cfg["version"] == settings.VERSION
    assert "support" not in cfg
    assert settings.missing(cfg, plan()) == []


def test_an_unknown_map_is_reported_as_missing():
    other = strategy.parse("x", {"map": "dark_castle", "difficulty": "easy", "mode": "standard", "steps": []})
    assert settings.missing(settings.load(), other) == ["menu location of map 'dark_castle'"]


def test_history_counts_only_today():
    assert records.seconds_today(settings.history()) == 0
    settings.record_run({"tower": "druid", "result": "victory", "seconds": 300})
    settings.record_run({"tower": "ace", "result": "defeat", "seconds": 200})
    with settings.history_path().open("a") as history:
        history.write(json.dumps({"day": "2000-01-01", "tower": "ace", "result": "victory", "seconds": 999}) + "\n")
    assert records.seconds_today(settings.history()) == 500


def test_totals_add_up_matches_time_and_spending():
    entries = [
        {"result": "victory", "seconds": 300, "spent": {"druid": 1000, "wizard": 200}, "level_ups": 1},
        {"result": "defeat", "seconds": 100, "spent": {"druid": 500}},
        {"result": "victory", "seconds": 200},  # an entry from before spending was recorded
    ]
    totals = records.totals(entries)
    assert totals["matches"] == 3
    assert totals["results"] == {"victory": 2, "defeat": 1}
    assert totals["average"] == 200
    assert totals["level_ups"] == 1
    assert totals["spent"] == {"druid": 1500, "wizard": 200}
    assert records.totals([])["average"] == 0


def test_the_old_settings_folder_is_copied_once(tmp_path, monkeypatch):
    monkeypatch.delenv("BTD6_BOT_HOME")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    old = tmp_path / settings.OLD_FOLDER
    old.mkdir()
    (old / "config.json").write_text("{}")
    assert (settings.home() / "config.json").read_text() == "{}"
    assert (old / "config.json").exists()
    (old / "history.jsonl").write_text("")
    assert not (settings.home() / "history.jsonl").exists()


def test_a_torn_history_line_is_skipped_not_fatal():
    settings.record_run({"result": "victory", "seconds": 100})
    with settings.history_path().open("a", encoding="utf-8") as history:
        history.write('{"result": "vict')
    settings.record_run({"result": "defeat", "seconds": 50})
    assert [entry["result"] for entry in settings.history()] == ["victory", "defeat"]


def test_a_config_write_leaves_no_temporary_file():
    cfg = settings.load()
    settings.save(cfg)
    assert [path.name for path in settings.home().iterdir() if path.suffix == ".tmp"] == []
    assert settings.load()["strategy"] == cfg["strategy"]
