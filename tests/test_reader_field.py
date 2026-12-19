"""reader.FieldReader on a fake heap: bloons, bananas, tower totals and buffs."""

from types import SimpleNamespace

import pytest
from test_reader_match import Heap

from btd6_bot.game import reader

NOW = 1000  # frames


def transform(heap, x, y):
    """Place a Transform at (x, y)."""
    boxed = heap.new("Vector3Boxed", data=x)
    heap.memory[boxed + heap.objects[boxed][1]["data"] + 4] = y
    return heap.new("TransformBehavior", position=boxed)


def locked(heap, pointers):
    """Place a LockList of `pointers`."""
    return heap.new("LockList", list=heap.new_list(pointers))


def add_bloon(heap, name, distance):
    """Place a bloon `distance` along the track."""
    model = heap.new(
        "BloonModel", id=name, isCamo=True, isGrow=False, isFortified=False, isMoab=False, isBoss=False,
        bloonProperties=1,
    )  # fmt: skip
    return heap.new(
        "Bloon", health=3, bloonModel=model, distanceTraveled=distance, nonTargetable=False, spawnRound=4,
        **{"<Id>k__BackingField": 9, "<Transform>k__BackingField": transform(heap, 1.0, 2.0)},
    )  # fmt: skip


@pytest.fixture
def field():
    """Return a match with a camo bloon, a farm's banana kind, a dart and one buffed tower."""
    heap = Heap()
    buff = heap.new("RateSupportMutator", id="Village:Rate", multiplier=0.85)
    boost = heap.new("Boost", id="Boost")
    ultra = heap.new("OverclockPermanentMutator", id="Ultraboost", stacks=10)
    timed = [
        heap.new("TimedMutator", mutator=buff, removeAt=-1),
        heap.new("TimedMutator", mutator=boost, removeAt=120),
        heap.new("TimedMutator", mutator=ultra, removeAt=-1),
    ]
    discount = heap.new(
        "DiscountZoneModel", discountMultiplier=0.05, stackName="DiscountZoneMinor", stackLimit=3, tierCap=3
    )
    zone = heap.new("DiscountZone", discountZoneModel=discount)
    bank = heap.new("Bank", cash=500.0, bankModel=heap.new("BankModel", capacity=9500.0))
    farm = heap.new(
        "Tower", damageDealt=7, pops=5, cashEarned=80.0, canTargetCamo=True, mutators=heap.new_list(timed),
        towerBehaviors=locked(heap, [heap.new("Display"), bank, zone]), towerModel=heap.new("TowerModel", range=44.0),
        rootModel=heap.new("TowerModel", range=40.0),
        **{"<IsStunned>k__BackingField": False, "<Id>k__BackingField": 546,
           "<Transform>k__BackingField": transform(heap, 5.0, 6.0)},
    )  # fmt: skip
    kind = heap.new("ProjectileModel", behaviors=heap.new_list([heap.new("CashModel")]))
    dart_kind = heap.new("ProjectileModel", behaviors=heap.new_list([heap.new("DamageModel")]))
    projectiles = heap.new_list([heap.new("Projectile", projectileModel=dart_kind)])
    bloons = heap.new_list([add_bloon(heap, "LeadCamo", 60.0)])
    path = heap.new("Path", leakDist=100.0, bloonsList=heap.new("LockList", list=bloons))
    paths = heap.new("PathManager", paths=heap.new_list([path]))
    simulation = heap.new(
        "Simulation",
        map=heap.new("Map", pathManager=paths),
        time=heap.new("Time", elapsed=NOW + 1000),  # runs on between rounds, unlike roundTime
        roundTime=heap.new("Time", elapsed=NOW),
        collisionChecker=heap.new("CollisionChecker", projectiles=heap.new("LockList", list=projectiles)),
    )
    game = object.__new__(reader.Game)
    game.process, game.failures = heap, {}
    game._simulation = lambda: simulation
    game._tower_entries = lambda: [heap.new("TowerToSimulation", tower=farm, Id=546)]

    def banana(cashed_in=False, expired=False):
        cash = heap.new("Cash", cashedIn=cashed_in, cashMinimum=40.0)
        age = heap.new("Age", createdAt=NOW - 300, lifespanFrames=900)
        return heap.new(
            "Projectile", projectileModel=kind, projectileBehaviors=locked(heap, [] if expired else [cash, age]),
            emittedBy=farm,
            **{"<Id>k__BackingField": 77, "<Transform>k__BackingField": transform(heap, 3.0, 4.0)},
        )  # fmt: skip

    return SimpleNamespace(
        game=game, heap=heap, bloons=heap.lists[bloons], projectiles=heap.lists[projectiles], banana=banana
    )


def test_a_bloon_is_described_with_its_traits(field):
    assert field.game.bloons() == [
        {
            "id": 9, "name": "LeadCamo", "health": 3, "camo": True, "regrow": False, "fortified": False,
            "moab": False, "boss": False, "properties": 1, "distance": 60.0, "to_leak": 40.0, "targetable": True,
            "round": 5, "position": (1.0, 2.0),
        }
    ]  # fmt: skip


def test_a_bloon_popped_while_being_read_is_left_out(field):
    field.bloons.append(0xDEAD)
    assert len(field.game.bloons()) == 1


def test_bloons_that_never_read_are_a_failure_not_an_empty_track(field):
    field.bloons[:] = [field.heap.new("Bloon", renamed=1)]
    assert field.game.bloons() is None
    assert "bloons" in field.game.failures


def test_an_empty_track_is_an_empty_list(field):
    field.bloons.clear()
    assert field.game.bloons() == []


def test_a_banana_has_its_farm_cash_and_time_left(field):
    field.projectiles.append(field.banana())
    assert field.game.bananas() == [
        {"id": 77, "tower": 546, "cash": 40.0, "seconds_left": 10.0, "position": (3.0, 4.0)}
    ]


def test_an_expiring_banana_does_not_hide_the_others(field):
    field.projectiles.extend([field.banana(expired=True), field.banana(), field.banana()])
    assert len(field.game.bananas()) == 2


def test_a_collected_banana_is_not_listed(field):
    field.projectiles.append(field.banana(cashed_in=True))
    assert field.game.bananas() == []


def test_tower_stats_lists_totals_and_buffs(field):
    assert field.game.tower_stats() == {
        546: {
            "damage": 7, "pops": 5, "cash_earned": 80.0, "sees_camo": True, "stunned": False,
            "range": 44.0, "base_range": 40.0,
            "buffs": [
                {"id": "Village:Rate", "stacks": None, "multiplier": 0.85, "additive": None, "seconds_left": None},
                {"id": "Boost", "stacks": None, "multiplier": None, "additive": None, "seconds_left": 2.0},
                {"id": "Ultraboost", "stacks": 10, "multiplier": None, "additive": None, "seconds_left": None},
            ],
            "bank": {"cash": 500.0, "capacity": 9500.0},
        }
    }  # fmt: skip


def test_discount_zones_say_where_and_how_much(field):
    assert field.game.discount_zones() == [
        {
            "tower": 546, "position": (5.0, 6.0), "range": 44.0, "discount": 0.05, "stack": "DiscountZoneMinor",
            "stack_limit": 3, "highest_tier": 3,
        }
    ]  # fmt: skip


def test_placed_model_gives_the_tower_with_and_without_its_buffs(field):
    field.game._node = lambda model: field.game._float(model, "range")
    assert field.game.placed_model(546) == {"now": 44.0, "base": 40.0}
    assert field.game.placed_model(1) is None


def test_stacks_are_read_under_either_name(field):
    poplust = field.heap.new("PoplustMutator", id="Poplust", stackCount=5)
    assert field.game._buff(field.heap.new("TimedMutator", mutator=poplust, removeAt=-1))["stacks"] == 5


def test_everything_is_none_outside_a_match(field):
    field.game._simulation = field.game._tower_entries = lambda: None
    readers = (field.game.bloons, field.game.bananas, field.game.tower_stats, field.game.discount_zones)
    assert [read() for read in readers] == [None] * 4
    assert field.game.failures == {}
