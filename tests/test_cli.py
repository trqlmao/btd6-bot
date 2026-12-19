"""Command line parsing and the commands that need no game."""

import pytest

from btd6_bot.app import cli, editors, menu
from btd6_bot.core import settings, ui


def test_xp_targets_are_parsed():
    assert editors.parse_targets("druid:1500000 ace:900_000") == {"druid": 1500000, "ace": 900000}
    assert editors.parse_targets("-") == {}
    assert editors.parse_targets("druid:paragon ace:Paragon") == {"druid": "paragon", "ace": "paragon"}
    assert ui.problem_of(editors.parse_targets)("druid") and ui.problem_of(editors.parse_targets)("banana:5")
    assert ui.problem_of(editors.parse_targets)("druid:5") is None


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
    monkeypatch.setattr(ui.console, "input", lambda prompt="": events.append("input") or next(answers))
    monkeypatch.setattr(cli.ui, "clear", lambda: events.append("clear"))
    monkeypatch.setattr(menu.pages, "account_menu", lambda controller: events.append("account"))
    menu.menu(cli.Controller(settings.load()))
    assert "Statistics" in capsys.readouterr().out
    expected = ["clear", "input", "clear", "input", "clear", "input", "clear", "account", "clear", "input"]
    assert events == expected


def test_every_menu_choice_has_an_action_and_no_hidden_ones():
    for shown, actions in ((menu.IDLE_MENU, menu.IDLE_ACTIONS), (menu.RUNNING_MENU, menu.RUNNING_ACTIONS)):
        keys = {option[0] for option in shown if not isinstance(option, str)}
        assert keys - {"q"} == set(actions)


def test_controls_on_an_ended_session_warn_instead_of_crashing():
    class Ended:
        def finish(self):
            raise menu.ControlError("No session is running.")

    assert menu.RUNNING_ACTIONS["f"](Ended()) == ("warn", "No session is running.")


def test_the_tab_out_toggle_is_off_by_default_and_saves():
    holder = type("Holder", (), {"cfg": settings.load()})()
    assert holder.cfg["tab_out"] is False
    menu.toggle_tab_out(holder)
    assert settings.load()["tab_out"] is True
    menu.toggle_tab_out(holder)
    assert settings.load()["tab_out"] is False


def test_the_beeps_toggle_saves_and_silences(monkeypatch):
    from btd6_bot.human import inputs

    class Holder:
        cfg = settings.load()

    holder = Holder()
    holder.cfg["sound"] = True
    assert menu.toggle_beeps(holder) == ("ok", "Beeps off.")
    assert settings.load()["sound"] is False and inputs.state.sound is False


def test_the_log_survives_a_redraw(capsys):
    ui.ok("match 1 won")
    ui.recent_log()
    assert capsys.readouterr().out.count("match 1 won") == 2


def test_utf8_streams_survive_a_cp1252_redirect(monkeypatch):
    """A stream redirected with the ANSI code page is switched to UTF-8, so log symbols print."""
    import io

    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr("sys.stdout", stream)
    monkeypatch.setattr("sys.stderr", stream)
    ui.use_utf8_streams()
    stream.write("\u25cf done")
    stream.flush()
    assert raw.getvalue() == "\u25cf done".encode()


def test_the_menu_shows_how_its_switches_stand():
    entries = menu.with_states(menu.IDLE_MENU, {"sound": False, "tab_out": True})
    labels = [entry[1] for entry in entries if not isinstance(entry, str)]
    assert {"Beeps: off", "Tab out: on", "Do not disturb: off"} <= set(labels)
    assert len(entries) == len(menu.IDLE_MENU)
