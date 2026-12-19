"""What is sent to the simulator, and, where it has been built, what it makes of it."""

import subprocess
from pathlib import Path

import pytest
from test_maker import BLOONS, MAP

from btd6_bot.rules import simulator

PROGRAM = Path(__file__).parent.parent / "sim" / "target" / "release" / "btd6-sim.exe"
built = pytest.mark.skipif(not PROGRAM.exists(), reason="the simulator is not built")


def tower(damage=1.0, pierce=1, camo=False, immune=0, shots=10.0):
    hit = {"damage": damage, "pierce": pierce, "count": 1, "times": 1, "bonus": {}, "immune": immune, "every": None}
    build = {"weapons": [{"shots_per_second": shots, "sees_camo": camo, "hits": [hit]}], "reach": 40.0,
             "through_walls": False}  # fmt: skip
    return {"id": "dart1", "type": "dart", "position": (0, 20), "build": build}


def simulate(rounds, *plans):
    world = simulator.world_lines(MAP["tracks"], rounds, BLOONS, 1.0, 1, len(rounds))
    lines = [line for team in plans
             for line in simulator.plan_lines(MAP, dict.fromkeys(range(1, len(rounds) + 1), team), {})]  # fmt: skip
    out = subprocess.run([PROGRAM], input="\n".join([*world, *lines]), capture_output=True, text=True, check=True)
    return simulator.results(out.stdout)


def test_a_tower_sees_one_stretch_of_a_straight_track():
    ((path, begin, end),) = simulator.sight(MAP, (0, 20), 40.0, False)
    assert path == 0 and 60 < end - begin < 80


def test_a_tower_that_stays_the_same_is_one_unit():
    same, better = tower(), tower(damage=2.0)
    lines = simulator.plan_lines(MAP, {1: [same], 2: [same], 3: [better]}, {})
    assert [line for line in lines if line.startswith("unit")] == ["unit 1 2", "unit 3 3"]


def test_results_are_read_per_plan():
    assert simulator.results("1:0 2:3.5\n1:1 2:0\n") == [{1: 0.0, 2: 3.5}, {1: 1.0, 2: 0.0}]


@built
def test_without_towers_everything_leaks_with_what_is_inside_it():
    assert simulate([[("Box", 2, 0.0, 1.0)]], []) == [{1: 2 * (5 + 20)}]


@built
def test_towers_pop_what_they_can_see_and_hurt():
    rounds = [[("Red", 1, 0.0, 0.0)], [("Camo", 1, 0.0, 0.0)], [("Lead", 1, 0.0, 0.0)]]
    blunt, sharp = simulate(rounds, [tower(immune=1)], [tower(camo=True)])
    assert blunt == {1: 0, 2: 10, 3: 10} and sharp == {1: 0, 2: 0, 3: 0}


@built
def test_pierce_hits_a_bunch_at_once():
    rounds = [[("Red", 20, 0.0, 0.0)]]
    one, many = simulate(rounds, [tower(shots=5.0)], [tower(shots=5.0, pierce=20)])
    assert one[1] > 0 and many[1] == 0
