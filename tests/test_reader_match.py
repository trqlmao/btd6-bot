"""reader.MatchReader on a fake heap: state, towers, selection, placement, abilities."""

import pytest

from btd6_bot.game import process as process_module
from btd6_bot.game import reader

INSTANCE_ADDRESS = 0x10
FIELD_STEP = 8


class Heap(process_module.Process):
    """A Process whose memory is a dict of typed values and whose objects are made-up classes."""

    def __init__(self):
        """Start with an empty heap; nothing is opened."""
        self.memory = {}  # address -> value
        self.objects = {}  # address -> (class name, {field: offset})
        self.lists = {}  # list address -> [pointers]
        self.statics = {}  # static field name -> address
        self.next = 0x1000
        self.handle = None

    def new(self, class_name, **values):
        """Place an object with the given fields and return its address."""
        address = self.next
        self.next += 0x1000
        offsets = {}
        for index, (name, value) in enumerate(values.items()):
            offsets[name] = FIELD_STEP * (index + 2)
            self.memory[address + offsets[name]] = value
        self.objects[address] = (class_name, offsets)
        self.memory[address] = class_name  # stands in for the class pointer
        return address

    def new_list(self, pointers, class_name="List"):
        """Place a list (or array) of pointers and return its address."""
        address = self.new(class_name)
        self.lists[address] = list(pointers)
        return address

    def new_ints(self, values):
        """Place an Int32 array and return its address."""
        address = self.new_list([None] * len(values), "Int32[]")
        for index, value in enumerate(values):
            self.memory[address + process_module.ARRAY_ITEMS + index * 4] = value
        return address

    def unpack(self, address, fmt):
        """Return the value stored at `address`, whatever its format."""
        return self.memory.get(address)

    def u64(self, address):
        """Return the pointer stored at `address`."""
        return self.memory.get(address)

    i32 = f64 = boolean = u64

    def object_fields(self, obj):
        """Return the fields of a made-up object."""
        return self.objects.get(obj, ("", {}))[1]

    def values(self, obj, *names, optional=False):
        """Return the named fields of a made-up object."""
        fields = self.object_fields(obj)
        if not fields:
            raise ValueError("object unreadable")
        return {name: self.memory[obj + fields[name]] for name in names if not optional or name in fields}

    def class_name(self, obj):
        """Return the class of a made-up object."""
        return self.objects.get(obj, (None,))[0]

    def string(self, obj):
        """Strings are stored as Python strings at their address."""
        return obj if isinstance(obj, str) else None

    def items(self, obj):
        """Return a made-up list."""
        return self.lists.get(obj, [])

    pointers = items

    def array_count(self, managed_array):
        """Return the length of a made-up array."""
        return len(self.lists.get(managed_array, []))

    def first_value(self, obj):
        """A cash dictionary is a list of managers here."""
        return next(iter(self.lists.get(obj, [])), None)


def target_types(heap, names):
    """Build an array of TargetType: the names lie 24 bytes apart, with other values between them."""
    array = heap.new_ints([0] * len(names))
    for index, name in enumerate(names):
        heap.memory[array + reader.match.ARRAY_ITEMS + index * reader.match.TARGET_TYPE_SIZE] = name
    return array


def heap_game():
    """Return (Game, heap) with a match on Monkey Meadow, one dart monkey and a hero."""
    heap = Heap()
    honey = lambda value: heap.new("KonFuze", honey=value)  # noqa: E731
    manager = heap.new("CashManager", cash=honey(650.0))
    spawner = heap.new("Spawner", spawnedRound=4, roundsActive=True, endRound=39)
    dart_model = heap.new(
        "TowerModel",
        _name="DartMonkey-210",
        baseId="DartMonkey",
        tiers=heap.new_ints([2, 1, 0]),
        tier=2,
        targetTypes=target_types(heap, ["First", "Last", "Close", "Strong"]),
    )
    hero_model = heap.new("TowerModel", _name="Psi", baseId="Psi", tiers=heap.new_ints([0, 0, 0]), tier=7)

    def tower(model, at, worth, abilities=()):
        position = heap.new("Vector3Boxed", data=at[0])
        heap.memory[position + heap.objects[position][1]["data"] + 4] = at[1]
        behaviors = heap.new("LockList", list=heap.new_list(abilities))
        return heap.new(
            "Tower",
            towerModel=model,
            worth=worth,
            **{"<TargetType>k__BackingField": "First", "<Transform>k__BackingField": heap.new("T", position=position)},
            abilityBehaviorsInDependants=behaviors,
        )

    ability = heap.new(
        "Ability", cooldownTimeRemaining=0.0, abilityModel=heap.new("AbilityModel", displayName="Psionic Scream")
    )
    behavior = heap.new("ActivateAbility", ability=ability)
    dart = heap.new("TowerToSimulation", tower=tower(dart_model, (23.16, 0.16), 375.0), Id=1, hero=0, destroyed=False)
    psi = heap.new(
        "TowerToSimulation",
        tower=tower(hero_model, (-29.8, -40.1), 0.0, [behavior, behavior]),
        Id=2,
        hero=heap.new("HeroToSimulation"),
        destroyed=False,
    )
    gone = heap.new("TowerToSimulation", tower=0, Id=3, hero=0, destroyed=True)
    simulation = heap.new(
        "Simulation",
        cashManagers=heap.new_list([manager]),
        health=honey(150.0),
        map=heap.new("Map", spawner=spawner),
        gameLost=False,
        gameStarted=True,
        **{"<gameWon>k__BackingField": False},
    )
    button = heap.new("UpgradeButton", title="Sharper Shots", upgradeCost=120.0, upgradeStatus=5)
    menu = heap.new(
        "TowerSelectionMenu",
        selectedTower=dart,
        showing=True,
        upgradeButtons=heap.new_list([heap.new("UpgradeObject", upgradeButton=button)]),
        sellText=heap.new("Text", m_text="$281"),
    )
    mesh = heap.new("Mesh", isValid=True)
    manager_ui = heap.new(
        "InputManager", inTowerMode=True, towerModel=dart_model, placementMeshes=heap.new_list([mesh])
    )
    context = heap.new("Context", towerSelectionMenu=menu, inputManager=manager_ui)
    instance = heap.new(
        "InGame",
        bridge=heap.new("UnityToSimulation", simulation=simulation, ttss=heap.new_list([dart, psi, gone])),
        popupShowing=False,
        playerContexts=heap.new_list([heap.new("PlayerContext", context=context)]),
    )
    heap.memory[INSTANCE_ADDRESS] = instance
    for name, value in {
        "inBetweenRounds": False,
        "gamePaused": False,
        "<FastForwardActive>k__BackingField": True,
    }.items():
        heap.statics[name] = heap.next
        heap.memory[heap.next] = value
        heap.next += FIELD_STEP

    game = object.__new__(reader.Game)
    game.process = heap
    game.instance_address = INSTANCE_ADDRESS
    game._static = lambda klass, field: heap.statics.get(field)
    return game, heap


def test_state_reads_every_value():
    game, _ = heap_game()
    assert game.state() == {
        "cash": 650,
        "health": 150,
        "lives": 150,
        "round": 5,
        "won": False,
        "lost": False,
        "popup": False,
        "round_running": True,
        "started": True,
        "between_rounds": False,
        "paused": False,
        "end_round": 39,
    }
    assert game.fast_forward() is True


def test_state_is_none_outside_a_match():
    game, heap = heap_game()
    heap.memory[INSTANCE_ADDRESS] = 0
    assert game.state() is None and game.towers() is None and game.placement() is None


@pytest.mark.parametrize("victim", ["Simulation", "CashManager"])
def test_state_is_none_while_a_match_is_torn_down(victim):
    game, heap = heap_game()
    for address, (name, offsets) in list(heap.objects.items()):
        if name == victim:
            heap.objects[address] = ("SomethingElse", offsets)  # the memory was reused
    assert game.state() is None


def test_state_is_none_when_won_does_not_read():
    game, heap = heap_game()
    simulation = next(a for a, (name, _) in heap.objects.items() if name == "Simulation")
    heap.memory[simulation + heap.objects[simulation][1]["<gameWon>k__BackingField"]] = None
    assert game.state() is None


def test_towers_lists_live_towers_with_hero_level():
    game, _ = heap_game()
    dart, psi = game.towers()
    assert dart == {
        "id": 1,
        "name": "DartMonkey-210",
        "base": "DartMonkey",
        "tiers": [2, 1, 0],
        "worth": 375.0,
        "target": "First",
        "position": (23.16, 0.16),
        "is_hero": False,
        "hero_level": None,
    }
    assert psi["is_hero"] and psi["hero_level"] == 7


def test_target_modes_are_listed_in_menu_order():
    game, _ = heap_game()
    assert game.target_modes() == {1: ["First", "Last", "Close", "Strong"], 2: []}


def test_selected_tower_and_its_panel():
    game, _ = heap_game()
    assert game.selected_tower() == {
        "id": 1,
        "panel": {
            "showing": True,
            "paths": [{"title": "Sharper Shots", "cost": 120.0, "status": reader.match.STATUS_BUYABLE}],
            "sell_text": "$281",
        },
    }


def test_nothing_selected():
    game, heap = heap_game()
    menu = next(a for a, (name, _) in heap.objects.items() if name == "TowerSelectionMenu")
    heap.memory[menu + heap.objects[menu][1]["selectedTower"]] = 0
    assert game.selected_tower()["id"] is None


def test_placement_while_holding_and_not():
    game, heap = heap_game()
    assert game.placement() == {"holding": True, "tower": "DartMonkey-210", "valid": True}
    manager = next(a for a, (name, _) in heap.objects.items() if name == "InputManager")
    heap.memory[manager + heap.objects[manager][1]["inTowerMode"]] = False
    assert game.placement() == {"holding": False, "tower": None, "valid": None}


def test_abilities_are_listed_once_per_ability():
    game, _ = heap_game()
    assert game.abilities() == [{"tower": 2, "name": "Psionic Scream", "cooldown": 0.0, "ready": True}]
