"""Command line parsing and the commands that need no game."""

import pytest

from btd6_bot.app import cli
from btd6_bot.core import settings


def test_xp_targets_are_parsed():
    assert cli.parse_targets("druid:1500000 ace:900_000") == {"druid": 1500000, "ace": 900000}
    assert cli.parse_targets("-") == {}
    assert cli.parse_targets("druid:paragon ace:Paragon") == {"druid": "paragon", "ace": "paragon"}
    assert cli.targets_problem("druid") and cli.targets_problem("banana:5")
    assert cli.targets_problem("druid:5") is None


def test_status_stats_and_strategies_print_without_a_game(capsys):
    settings.record_run({"result": "victory", "seconds": 600, "spent": {"druid": 12000}, "level_ups": 2})
    for command in ("config", "stats", "strategies"):
        cli.main([command])
    shown = capsys.readouterr().out
    assert "meadow-deflation-xp" in shown
    assert "missing" in shown
    assert "Cash on druid" in shown and "$12,000" in shown


def test_copying_a_strategy_gives_a_file_to_edit(capsys):
    cli.main(["strategies", "--copy", "meadow-deflation-xp"])
    assert (settings.home() / "strategies" / "meadow-deflation-xp.toml").exists()


def test_run_refuses_to_start_without_positions(capsys):
    cli.main(["run"])
    assert "Record positions first" in capsys.readouterr().out


def test_an_unknown_strategy_is_reported_not_raised(capsys):
    cli.main(["run", "--strategy", "nope"])
    assert "no strategy 'nope'" in capsys.readouterr().out


def test_unknown_commands_are_rejected():
    with pytest.raises(SystemExit):
        cli.main(["dance"])


def test_statistics_is_a_page_and_account_opens_its_own_menu(monkeypatch, capsys):
    """Statistics is cleared to and held until Enter; the account has its own menu."""
    answers = iter(["8", "", "9", "q"])
    events = []
    monkeypatch.setattr(cli.ui.console, "input", lambda prompt="": events.append("input") or next(answers))
    monkeypatch.setattr(cli.ui, "clear", lambda: events.append("clear"))
    monkeypatch.setattr(cli.pages, "account_menu", lambda controller: events.append("account"))
    cli.menu(cli.Controller(settings.load()))
    assert "Statistics" in capsys.readouterr().out
    expected = ["clear", "input", "clear", "input", "clear", "input", "clear", "account", "clear", "input"]
    assert events == expected
