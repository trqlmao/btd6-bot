"""Planning a defence on a made-up map with made-up towers."""

import itertools
import math
import tomllib

import pytest

from btd6_bot.play import strategy
from btd6_bot.rules import maker, modes

SQUARE = [(-150, -110), (145, -110), (145, 110), (-150, 110)]
MAP = {
    "map": "Test",
    "areas": [
        {"id": 1, "type": "land", "points": SQUARE, "holes": [], "blocks_sight": False, "disabled": False},
        {"id": 2, "type": "track", "points": [(-150, -8), (145, -8), (145, 8), (-150, 8)], "holes": [],
         "blocks_sight": False, "disabled": False},
    ],
    "sight_blockers": [],
    "removables": [],
    "tracks": [[(x, 0) for x in range(-150, 146, 5)]],
}  # fmt: skip
PLAIN = {"health": 10, "speed": 25.0, "camo": False, "properties": 0, "moab": False, "children": []}
BLOONS = {"Red": PLAIN, "Camo": {**PLAIN, "camo": True}, "Lead": {**PLAIN, "properties": 1},
          "Box": {**PLAIN, "health": 5, "children": ["Red", "Red"]}}  # fmt: skip
NAMES = [[f"{path}{tier}" for tier in range(1, 6)] for path in "abc"]
PATHS = [[100, 200, 400, 2000, 9000], [None] * 5, [None] * 5]
TABLES = {"DartMonkey": {"tower": 200, "paths": PATHS, "names": NAMES},
          "NinjaMonkey": {"tower": 500, "paths": PATHS, "names": NAMES}}  # fmt: skip


class Maker(maker.Maker):
    """Darts hit 1 per second and tier and see no camo; ninjas do. Neither pops lead before tier 3."""

    def _build(self, kind, tiers):
        hit = {"damage": 1 + sum(tiers), "pierce": 1, "count": 1, "times": 1, "every": 0, "bonus": {},
               "immune": 0 if tiers[0] >= 3 else 1}  # fmt: skip
        return {
            "weapons": [{"shots_per_second": 2.0, "sees_camo": kind == "ninja", "hits": [hit]}],
            "rates": {}, "footprint": {"radius": 6.0}, "on": ("land",), "reach": 40.0, "through_walls": False,
        }  # fmt: skip


def plan(rounds, cash=650, pay=200, margins=None, **setup):
    setup = {**modes.START, "cash": cash, "last": len(rounds), "locked": ["BananaFarm"], **setup}
    income = dict.fromkeys(range(1, len(rounds) + 1), pay)
    rounds = [[(*group, 0.0, 8.0) for group in groups] for groups in rounds]
    return Maker((setup, [], income, TABLES, set()), rounds, BLOONS, MAP, lambda name: None, None, margins,
                 ("dart", "ninja"))  # fmt: skip


def test_a_round_is_counted_with_everything_inside_its_bloons():
    need = maker.demand([("Box", 3)], BLOONS)
    assert need == {(False, 0, False): {"health": 3 * (5 + 20), "travel": 75 * 25.0, "toughest": 10}}


def test_an_easy_round_gets_the_cheapest_tower_and_camo_one_that_sees_it():
    assert [(buy["tower"], buy["cost"]) for buy in plan([[("Red", 1)]], cash=300).make()["buys"]][0] == ("dart1", 200)
    assert plan([[("Camo", 1)]]).make()["buys"][0]["tower"] == "ninja1"


def test_lead_waits_for_the_tier_that_pops_it():
    found = plan([[("Red", 1)], [("Red", 1)], [("Lead", 1)]], cash=400, pay=300).make()
    assert found["gaps"] == [] and found["towers"]["dart1"]["upgrades"][0] >= "3"


def test_a_round_without_an_answer_is_named():
    assert plan([[("Red", 5000)]]).make()["gaps"] == [1]


def test_a_margin_for_a_round_makes_it_stronger():
    rounds = [[("Red", 4)]] * 3
    normal, careful = plan(rounds), plan(rounds, margins={2: 3.0})
    assert careful.margin(1) == normal.margin(1) and careful.margin(2) == 3 * normal.margin(2)


def test_there_is_one_tower_of_each_tier_five():
    found = plan([[("Red", 1)]], cash=100_000).make()
    tops = [tower["type"] for tower in found["towers"].values() if tower["upgrades"].startswith("5")]
    assert len(tops) == len(set(tops))


def test_towers_stand_apart_and_off_the_track():
    places = list(plan([[("Red", 60)]], cash=5000).make()["places"].values())
    assert len(places) > 1 and len(set(places)) == len(places)
    assert all(abs(y) >= 14 for _, y in places)


def test_towers_keep_room_for_the_scatter_of_their_clicks():
    places = list(plan([[("Red", 60)]], cash=5000).make()["places"].values())
    apart = min(math.dist(a, b) for a, b in itertools.combinations(places, 2))
    assert apart >= 6 + 6 + maker.SCATTER


def test_what_it_makes_is_a_valid_strategy():
    found = plan([[("Red", 2)], [("Red", 20)], [("Camo", 20)]]).make()
    towers = {name: {**tower, "spot": name} for name, tower in found["towers"].items()}
    data = {"map": "monkey_meadow", "difficulty": "easy", "mode": "standard", "towers": towers,
            "steps": found["steps"]}  # fmt: skip
    read = strategy.parse("made", tomllib.loads(strategy.to_toml(data)))
    assert read.steps == found["steps"] and read.towers == towers


@pytest.mark.parametrize("name", maker.SHOOTERS)
def test_every_shooter_is_a_tower_the_bot_knows(name):
    from btd6_bot.rules import towers

    assert name in towers.GAME_IDS


def test_a_round_is_judged_by_its_hardest_stretch():
    groups = [("Red", 10, 0.0, 60.0), ("Red", 10, 30.0, 30.0)]
    found = maker.stretches(groups, BLOONS)
    seconds, need = found[0]
    assert seconds == 0.0 and need[False, 0, False]["health"] == 100  # the bunch, not the trickle around it
    assert found[-1][0] == 60.0 and found[-1][1][False, 0, False]["health"] == 200


def test_a_bunch_is_harder_than_the_same_bloons_spread_out():
    team = [{"type": "dart", "position": (0, 20), "build": plan([[("Red", 1)]]).build("dart", (0, 0, 0))}]
    setup = {**modes.START, "cash": 0, "last": 2, "locked": []}
    rounds = [[("Red", 20, 0.0, 1.0)], [("Red", 20, 0.0, 60.0)]]
    both = Maker((setup, [], {1: 0, 2: 0}, TABLES, set()), rounds, BLOONS, MAP, lambda name: None, None)
    assert both.strength(1, team) < both.strength(2, team)


def village(position, speed=1.25, camo=False, pops_all=False):
    support = {"range": 48.0, "speed": speed, "camo": camo, "pops_all": pops_all}
    return {
        "id": "village1",
        "type": "village",
        "tiers": (2, 0, 0),
        "position": position,
        "build": {"support": support},
    }


def test_a_village_helps_only_the_towers_in_its_range():
    planned = plan([[("Red", 20)], [("Camo", 1)], [("Lead", 1)]])
    dart = {"type": "dart", "position": (0, 20), "build": planned.build("dart", (0, 0, 0))}
    alone = planned.strength(1, [dart])
    assert planned.strength(1, [dart, village((0, 40))]) == pytest.approx(1.25 * alone)
    assert planned.strength(1, [dart, village((100, 100))]) == alone
    assert planned.strength(2, [dart]) == planned.strength(3, [dart]) == 0
    assert planned.strength(2, [dart, village((0, 40), camo=True)]) > 0
    assert planned.strength(3, [dart, village((0, 40), pops_all=True)]) > 0


def test_a_submerged_sub_is_not_planned():
    planned = plan([[("Red", 1)]])
    assert maker.Maker._build(planned, "sub", (3, 0, 0)) is None


def test_damage_beyond_what_a_bloon_has_does_not_count():
    hit = {"damage": 3000, "pierce": 1, "count": 1, "times": 1, "every": None, "bonus": {}, "immune": 0}
    entry = {"shots_per_second": 2.0, "sees_camo": True, "hits": [hit]}
    assert maker.weapon_rate(entry, False, 0, False, toughest=10) == 20
