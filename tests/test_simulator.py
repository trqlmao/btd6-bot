"""What is sent to the simulator, and, where it has been built, what it makes of it."""

import subprocess
from pathlib import Path

import pytest
from test_maker import BLOONS, MAP

from btd6_bot.rules import simulator

PROGRAM = Path(__file__).parent.parent / "sim" / "target" / "release" / "btd6-sim.exe"
built = pytest.mark.skipif(not PROGRAM.exists(), reason="the simulator is not built")


def node(kind, values=None, **children):
    return {"class": kind, "values": values or {}, "children": children}


def tower(damage=1.0, pierce=1, camo=False, immune=0, shots=10.0, extra=()):
    """A tower that shoots straight, as a Maker's team has it."""
    blind = [] if camo else [node("FilterInvisibleModel", {"isActive": True})]
    dart = node("ProjectileModel", {"pierce": pierce, "radius": 2.0}, behaviors=[
        node("DamageModel", {"damage": damage, "immuneBloonProperties": immune}),
        node("TravelStraitModel", {"speed": 300.0, "lifespan": 0.3}), *extra], filters=blind)  # fmt: skip
    weapon = node("WeaponModel", {"rate": 1 / shots}, emission=[node("SingleEmissionModel")], projectile=[dart])
    tree = node("TowerModel", {"range": 40.0}, behaviors=[node("AttackModel", {"range": 40.0}, weapons=[weapon])])
    build = {"tree": tree, "weapons": [], "reach": 40.0, "through_walls": False}
    return {"id": "dart1", "type": "dart", "position": (0, 20), "build": build}


def simulate(rounds, *plans):
    world = simulator.world_lines(MAP["tracks"], rounds, BLOONS, 1.0, 1, len(rounds))
    arsenal, last = simulator.Arsenal(), len(rounds) + 1
    plans = [simulator.plan_line(MAP, dict.fromkeys(range(1, last), team), {}, arsenal) for team in plans]
    lines = [*world, *arsenal.lines(), *plans]
    out = subprocess.run([PROGRAM], input="\n".join(lines), capture_output=True, text=True, check=True)
    return simulator.results(out.stdout)


def test_a_tower_sees_one_stretch_of_a_straight_track():
    ((path, begin, end),) = simulator.sight(MAP, (0, 20), 40.0, False)
    assert path == 0 and 60 < end - begin < 80


def test_a_tower_that_stays_the_same_is_one_unit():
    same, better = tower(), tower(damage=2.0)
    arsenal = simulator.Arsenal()
    assert simulator.plan_line(MAP, {1: [same], 2: [same], 3: [better]}, {}, arsenal) == "plan 0 1"
    assert [unit[0] for unit in arsenal.units] == ["unit 1 2 0 20 40.0", "unit 3 3 0 20 40.0"]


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


@built
def test_a_tower_that_strips_camo_lets_the_blind_ones_shoot():
    rounds = [[("Camo", 1, 0.0, 0.0)]]
    stripper = tower(damage=0.0, camo=True, extra=[node("RemoveBloonModifiersModel", {"cleanseCamo": True})])
    helped = [{**stripper, "id": "dart2"}, tower()]
    assert simulate(rounds, [tower()], helped) == [{1: 10}, {1: 0}]


def test_a_projectile_is_kept_once_with_what_it_makes():
    boom = node(
        "CreateProjectileOnContactModel",
        projectile=[
            node("ProjectileModel", {"radius": 12.0, "pierce": 22.0}, behaviors=[node("DamageModel", {"damage": 1.0})])
        ],
    )
    arsenal, bomb = simulator.Arsenal(), tower(damage=0.0, extra=[boom])["build"]["tree"]
    arsenal.of(bomb)
    arsenal.of(tower(damage=0.0, extra=[boom])["build"]["tree"])
    assert len(arsenal.shots) == 2 and arsenal.shots[1][-1].startswith(f"makes {simulator.TOUCH} 0 1")


@built
def test_a_chill_outlasts_a_freeze_and_a_frozen_bloon_shrugs_off_darts():
    freeze = node("FreezeModel", {"lifespan": 1.0, "layers": 1})
    chill = node("SlowModel", {"multiplier": 0.5, "lifespan": 99.0, "layers": 1})
    rounds = [[("Red", 1, 0.0, 0.0)]]
    ice = tower(damage=0.0, shots=0.01, extra=[freeze, chill])
    assert simulate(rounds, [ice]) == [{1: 10}]  # it is not frozen for good
    always = {**tower(damage=0.0, shots=10.0, extra=[freeze]), "id": "ice1"}
    with pytest.raises(AssertionError):  # frozen for good, so the round never ends and nothing gets through
        assert simulate(rounds, [always, tower(immune=16)]) == [{1: 10}]


def test_filters_say_what_a_projectile_touches():
    assert simulator.meets([node("FilterOutTagModel", {"tag": "Moabs"})]) == simulator.NO_BLIMPS
    assert simulator.meets([node("ProjectileFilterModel", filters=[node("FilterAllModel")])]) == simulator.NOTHING
    assert simulator.meets([node("DamageModel")]) == simulator.ALL


@built
def test_a_plan_out_of_lives_is_dropped_and_one_that_holds_is_played_out():
    rounds = [[("Red", 30, 0.0, 10.0)], [("Red", 1, 0.0, 0.0)]]
    world = simulator.world_lines(MAP["tracks"], rounds, BLOONS, 1.0, 1, 2)
    arsenal = simulator.Arsenal()
    plans = [simulator.plan_line(MAP, dict.fromkeys((1, 2), team), {}, arsenal) for team in ([], [tower(damage=100.0)])]
    text = "\n".join([*world, *arsenal.lines(), "lives 5", *plans])
    out = subprocess.run([PROGRAM], input=text, capture_output=True, text=True, check=True)
    dead, held = simulator.results(out.stdout)
    assert sum(dead.values()) >= 5 and 2 not in dead
    assert held == {1: 0, 2: 0}


def test_a_wall_of_fire_stays_and_a_shuriken_turns():
    fire = {"InstantModel": {}, "AgeModel": {"lifespan": 5.4}}
    assert simulator.flight(fire, 50) == (simulator.INSTANT, 0, 5.4, 0)
    shuriken = {
        "TravelStraitModel": {"speed": 300.0, "lifespan": 0.6},
        "TrackTargetWithinTimeModel": {"turnRate": 999.0},
    }
    assert simulator.flight(shuriken, 50) == (simulator.HOMING, 300.0, 0.6, 999.0)


@built
def test_fire_that_refills_burns_on_after_its_pierce_is_spent():
    refills = [node("ClearHitBloonsModel", {"interval": 0.1}), node("RefreshPierceModel", {"interval": 0.1})]
    lasting = [node("InstantModel"), node("AgeModel", {"lifespan": 9.0})]
    rounds = [[("Red", 1, 0.0, 0.0)]]
    once = tower(damage=5.0, shots=0.01, extra=lasting)
    assert simulate(rounds, [once], [tower(damage=5.0, shots=0.01, extra=[*lasting, *refills])]) == [{1: 10}, {1: 0}]


@built
def test_an_ability_fires_once_and_heat_helps_the_towers_around():
    bolt = tower(damage=1.0)["build"]["tree"]["children"]["behaviors"][0]
    ability = node("AbilityModel", {"cooldown": 99.0}, behaviors=[
        node("ActivateAttackModel", {"isOneShot": True}, behaviors=[bolt])])  # fmt: skip
    tree = node("TowerModel", {"range": 40.0}, behaviors=[ability])
    arsenal = simulator.Arsenal()
    (one,), turbos = arsenal.of(tree)
    assert one["ability"] == 99.0 and one["span"] < simulator.ONE_STEP and not turbos
    heat = node("PierceUpTowersModel", {"increase": 1.0, "lifespan": 8.0})
    arsenal.of(tower(extra=[heat, node("HeatItUpDamageBuffModel")])["build"]["tree"])
    assert "heat 1.0 1 8.0" in arsenal.lines()


@built
def test_an_ability_is_held_back_until_its_time():
    bolt = tower(damage=10.0, pierce=99)["build"]["tree"]["children"]["behaviors"][0]
    ability = node("AbilityModel", {"cooldown": 99.0, "displayName": "Bolt"}, behaviors=[
        node("ActivateAttackModel", {"isOneShot": True}, behaviors=[bolt])])  # fmt: skip
    tree = node("TowerModel", {"range": 40.0}, behaviors=[ability])
    one = {**tower(), "build": {**tower()["build"], "tree": tree}}
    rounds = [[("Red", 1, 0.0, 0.0)]]
    assert simulate(rounds, [one], [{**one, "holds": {1: {"Bolt": 300.0}}}]) == [{1: 0}, {1: 10}]


def test_the_nearest_point_of_the_track():
    assert simulator.nearest_track({"tracks": [[(0, 0), (10, 0), (10, 10)]]}, (4, 3)) == (4, 0)
