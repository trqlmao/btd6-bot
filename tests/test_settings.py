import json

from btd6_farm import settings

OLD_CONFIG = {
    "towers": [
        {"key": "a", "upgrades": "0-3-2", "fx": 0.25, "fy": 0.35},
        {"key": "d", "upgrades": "3-0-1", "fx": 0.34, "fy": 0.49},
    ],
    "farm": {"spots": [{"fx": 0.1, "fy": 0.2}], "towers": "g:2-0-5 v:2-0-5"},
    "safe": {"fx": 0.4, "fy": 0.05},
}


def test_defaults_when_nothing_saved():
    cfg = settings.load()
    assert cfg["rotation"][0]["tower"] == "druid"
    assert settings.missing(cfg) == ["spot for wizard", "spot for ninja", "farm spots", "safe spot"]


def test_save_and_load_round_trip():
    cfg = settings.load()
    cfg["session"]["hours"] = 1.5
    settings.save(cfg)
    assert settings.load() == cfg


def test_loading_does_not_change_the_defaults():
    settings.load()["rotation"].clear()
    assert settings.DEFAULTS["rotation"]


def test_first_config_layout_is_migrated():
    settings.config_path().write_text(json.dumps(OLD_CONFIG))
    cfg = settings.load()
    assert cfg["support"][0] == {"tower": "wizard", "upgrades": "0-3-2", "spot": {"fx": 0.25, "fy": 0.35}}
    assert cfg["rotation"] == [{"tower": "druid", "upgrades": "2-0-5"}, {"tower": "ace", "upgrades": "2-0-5"}]
    assert cfg["farm_spots"] == [{"fx": 0.1, "fy": 0.2}]
    assert cfg["session"] == settings.DEFAULTS["session"]
    assert settings.missing(cfg) == []


def test_history_counts_only_today():
    assert settings.seconds_today() == 0
    settings.record_run("druid", "victory", 300.4)
    settings.record_run("ace", "defeat", 200)
    with settings.history_path().open("a") as history:
        history.write(json.dumps({"day": "2000-01-01", "tower": "ace", "result": "victory", "seconds": 999}) + "\n")
    assert settings.seconds_today() == 500
