"""Watching a match: rates, bananas, XP against real matches, and warnings."""

import pytest

from btd6_bot.app import cli, pages, watch
from btd6_bot.app.control import ControlError, Controller
from btd6_bot.rules import abilities, live

PERKS = [
    {"knowledge": "MonkeyEducation", "kind": "TowerXp", "multiplier": 0.08},
    {"knowledge": "EliteMilitaryTraining", "kind": "TowerXp", "multiplier": 0.05},
    {"knowledge": "SelfTaughtHeroes", "kind": "TowerXp", "multiplier": 0.1},
]


def placed(tower_id, base, worth, is_hero=False):
    """Return a tower as towers() lists it."""
    return {"id": tower_id, "base": base, "tiers": [0, 0, 0], "worth": worth, "is_hero": is_hero}


def look(seconds, number=1, cash=100, towers=(), stats=None, bananas=(), end_round=39):
    """Return one look at a match."""
    state = {"round": number, "cash": cash, "lives": 100, "end_round": end_round}
    return {"seconds": seconds, "state": state, "towers": list(towers), "stats": stats or {}, "bananas": bananas}


@pytest.mark.parametrize(
    ("base", "spent", "real"), [("EngineerMonkey", 13835, 34023), ("Druid", 13625, 33858), ("MonkeyAce", 13575, 35510)]
)
def test_tower_xp_matches_real_deflation_matches(base, spent, real):
    team = [placed(1, "WizardMonkey", 4435), placed(2, "NinjaMonkey", 1910), placed(3, base, spent),
            placed(4, "Quincy", 5000, is_hero=True)]  # fmt: skip
    meter = live.Meter("beginner", PERKS)
    for number in range(31, 61):
        meter.add(look(number * 10, number, towers=team, end_round=59))
    meter.win()
    meter.win()  # the victory screen is seen more than once
    assert meter.xp[base] == pytest.approx(real, abs=1)
    assert "Quincy" not in meter.xp


def test_damage_rates_use_match_time_and_the_recent_looks():
    dart = [placed(1, "DartMonkey", 200)]
    meter = live.Meter()
    for seconds, damage in ((0, 0), (10, 0), (20, 100), (25, 200), (30, 300)):
        meter.add(look(seconds, towers=dart, stats={1: {"damage": damage, "cash_earned": 0}}))
    row = meter.report()["towers"][0]
    assert row["dps"] == 20 and row["average_dps"] == 10 and row["damage"] == 300


def test_a_tower_placed_later_is_averaged_from_then_on():
    meter = live.Meter()
    meter.add(look(0))
    for seconds in (20, 30, 40):
        stats = {7: {"damage": (seconds - 20) * 3, "cash_earned": 0}}
        meter.add(look(seconds, towers=[placed(7, "TackShooter", 280)], stats=stats))
    row = meter.report()["towers"][0]
    assert row["average_dps"] == 3 and row["dps"] == 3


def test_income_ignores_spending():
    meter = live.Meter()
    for seconds, cash in ((0, 500), (10, 600), (20, 200), (30, 250)):
        meter.add(look(seconds, cash=cash))
    found = meter.report()
    assert found["earned"] == 150 and found["income"] == 300


def test_bananas_are_made_collected_or_lost():
    def banana(banana_id, left):
        return {"id": banana_id, "cash": 20, "seconds_left": left}

    meter = live.Meter()
    meter.add(look(0, bananas=[banana(1, 14)]))
    meter.add(look(10, bananas=[banana(1, 4), banana(2, 0.5), banana(3, 9)]))
    meter.add(look(11, bananas=None))  # could not be read: nothing changes
    meter.add(look(12, bananas=[banana(1, 2)]))  # 2 ran out, 3 was collected
    found = meter.report()
    assert found["lost"] == 20 and found["ground"] == {"count": 1, "cash": 20}
    assert found["bananas_made"] == 40 * 60 / 12


def test_another_match_is_noticed():
    meter = live.Meter()
    assert meter.same_match(look(5)) and meter.report() is None
    meter.add(look(50, number=9))
    assert not meter.same_match(look(2, number=1)) and meter.same_match(look(60, number=9))


class Game:
    """A match with one dart monkey that sees no camo and pops no lead."""

    def __init__(self):
        self.clock, self.playing = 0.0, True

    def state(self):
        return {"cash": 650, "round": 5, "lives": 100, "end_round": 39} if self.playing else None

    def towers(self):
        return [placed(1, "DartMonkey", 200)]

    def match_seconds(self):
        self.clock += 1
        return self.clock

    def tower_stats(self):
        return {
            1: {"damage": self.clock * 2, "cash_earned": 0, "sees_camo": False, "buffs": [{"id": "b", "stacks": None}]}
        }

    def placed_model(self, tower_id):
        def node(name, values=None, **children):
            return {"class": name, "values": values or {}, "children": children}

        hit = node("DamageModel", {"damage": 1, "immuneBloonProperties": 1})
        shot = node("ProjectileModel", {"pierce": 2}, behaviors=[hit], filters=[
            node("FilterInvisibleModel", {"isActive": True})])  # fmt: skip
        attack = node("AttackModel", weapons=[node("WeaponModel", {"rate": 0.5}, projectile=[shot])])
        return {"now": node("TowerModel", behaviors=[attack]), "base": None}

    def abilities(self):
        return [{"tower": 1, "name": "Fan Club", "cooldown": 600.0, "ready": False},
                {"tower": 9, "name": "Sold", "cooldown": 0.0, "ready": True}]  # fmt: skip

    def match_info(self):
        return {"map": "Tutorial", "difficulty": "Easy", "mode": "Standard"}

    def bloon_models(self):
        traits = {"camo": False, "regrow": False, "fortified": False, "moab": False, "children": []}
        return {"Lead": {**traits, "properties": 1}, "RedCamo": {**traits, "camo": True, "properties": 0}}

    def round_sets(self):
        return {"DefaultRoundSet": [[]] * 6 + [[("Lead", 1)]] + [[]] * 22 + [[("RedCamo", 1)]]}

    def __getattr__(self, name):
        return lambda *args: None  # any other reader cannot read


def test_the_watcher_warns_about_what_comes_soon():
    found = watch.watch_for(Game(), 0)
    assert found["gaps"] == {"lead": 7}  # the camo round is more than AHEAD away
    assert found["towers"][0]["model_dps"] == 2 and not found["towers"][0]["partial"]
    with pytest.raises(ControlError):
        empty = Game()
        empty.playing = False
        watch.watch_for(empty, 0)


def test_the_victory_screen_ends_the_last_round():
    game = Game()
    assert watch.watch_for(game, 0)["xp"] == {}
    game.end_summary = lambda: {"won": True}
    assert watch.watch_for(game, 0)["xp"] == {"DartMonkey": 120}


def test_abilities_show_the_time_left_and_the_full_cooldown():
    game = Game()
    club = {"class": "AbilityModel", "values": {"displayName": "Fan Club", "cooldown": 50.0}, "children": {}}
    game.placed_model = lambda tower_id: {"now": club}
    assert watch.watch_for(game, 0)["abilities"] == [
        {"base": "DartMonkey", "name": "Fan Club", "ready": False, "seconds_left": 10.0, "seconds": 50.0}
    ]


def test_ability_limits_leave_out_the_games_no_limit():
    def ability(name, **values):
        return {"class": "AbilityModel", "values": {"displayName": name, **values}, "children": {}}

    found = abilities.timings({"class": "TowerModel", "values": {}, "children": {"behaviors": [
        ability("Drop", cooldown=90.0, maxActivationsPerRound=3, maxActivationsPerGame=-1),
        ability("Club", cooldown=50.0, maxActivationsPerRound=9999999, canActivateBetweenRounds=True)]}})  # fmt: skip
    assert found["Drop"] == {"seconds": 90.0, "per_round": 3, "per_game": None, "between_rounds": False}
    assert found["Club"]["per_round"] is None and found["Club"]["between_rounds"]


def test_the_games_own_word_on_camo_is_enough(monkeypatch):
    game = Game()
    monkeypatch.setattr(live, "AHEAD", 30)
    assert watch.watch_for(game, 0)["gaps"] == {"lead": 7, "camo": 30}
    stats = game.tower_stats()
    stats[1]["sees_camo"] = True
    game.tower_stats = lambda: stats
    assert watch.watch_for(game, 0)["gaps"] == {"lead": 7}


def test_the_live_command_prints_the_match(monkeypatch, capsys):
    monkeypatch.setattr(Controller, "attach", lambda self: Game())
    cli.main(["live"])
    shown = capsys.readouterr().out
    assert "2.0 to 4" in shown and "Round 5" in shown and "lead from round 7" in shown and "dart" in shown


def test_the_live_page_waits_for_a_match(capsys):
    game = Game()
    game.playing = False
    pages.live_page(game)
    assert "Waiting for a match" in capsys.readouterr().out


def test_the_live_screen_redraws_until_a_key_is_pressed(monkeypatch):
    import io

    from rich.console import Console

    from btd6_bot.core import ui

    out, presses, drawn = io.StringIO(), iter([False, False, True]), []
    monkeypatch.setattr(ui, "console", Console(theme=ui.THEME, file=io.StringIO(), force_terminal=True, width=90))
    real = ui.Console
    monkeypatch.setattr(ui, "Console", lambda **kwargs: real(file=out, force_terminal=True, width=90, **kwargs))
    monkeypatch.setattr(ui.msvcrt, "kbhit", lambda: next(presses))
    monkeypatch.setattr(ui.msvcrt, "getwch", lambda: "x")
    ui.live(lambda: (drawn.append(1), ui.say("look here")), 0)
    assert len(drawn) == 2 and "look here" in out.getvalue()
    assert ui.console.file.getvalue() == ""  # nothing leaks into the normal screen
