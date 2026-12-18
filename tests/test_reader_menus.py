"""Menu readers on fake memory: menu stack, selection, map page, popups and end screens."""

import struct

from test_process import Memory, make_list

from btd6_bot.game.reader import menus
from btd6_bot.game.reader.menus import MenuReader


class Reader(MenuReader):
    """A MenuReader whose statics come from a dict instead of the type table."""

    def __init__(self, memory, statics):
        """Read `memory`; `statics` maps (class, field) to a static's address."""
        self.process = memory
        self.statics = statics

    def _menu_static_address(self, class_name, field):
        """Return the fake address of a static field."""
        return self.statics.get((class_name, field))


def static(memory, value):
    """Store one 8-byte static holding `value`; return its address."""
    return memory.put(struct.pack("<Q", value))


MANAGER_FIELDS = {
    "currMenu": 0x10,
    "menuStack": 0x18,
    "<CurrentWorldScene>k__BackingField": 0x20,
    "isIngame": 0x28,
    "transitionLockCount": 0x30,
    "isClosingOrOpeningMenu": 0x38,
}


def manager(memory, name, stack, lock=0, closing=0):
    """Store a MenuManager on `name` with menuStack `stack` [(name, data)]; return a Reader."""
    klass = memory.klass("MenuManager", "Assets.Scripts.Unity.Menu", MANAGER_FIELDS)
    payload = b"".join(struct.pack("<QQ", memory.managed_string(text), data) for text, data in stack)
    values = {
        0x10: memory.managed_string(name) if name else 0,
        0x18: make_list(memory, payload, len(stack), len(stack)),
        0x20: memory.managed_string("MainMenuWorld"),
        0x30: lock,
        0x38: closing,
    }
    address = static(memory, memory.obj(klass, values))
    return Reader(memory, {("MenuManager", "<instance>k__BackingField"): address})


def test_menu_reads_name_stack_and_flags():
    memory = Memory()
    reader = manager(memory, "MainMenuUi", [("MainMenuUi", 0)])
    assert reader.menu() == {
        "name": "MainMenuUi",
        "stack": [("MainMenuUi", 0)],
        "transitioning": False,
        "lock": 0,
        "in_game": False,
        "scene": "MainMenuWorld",
    }
    assert reader.settled()


def test_a_transition_lock_is_not_settled():
    memory = Memory()
    reader = manager(memory, "ModeSelectUI", [], lock=1)
    assert reader.menu()["transitioning"]
    assert not reader.settled()


def test_no_manager_reads_as_none():
    reader = Reader(Memory(), {})
    assert reader.menu() is None
    assert not reader.settled()
    assert reader.selection() is None and reader.map_page() is None and reader.popups() is None


def test_selection_reads_the_picked_strings():
    memory = Memory()
    klass = memory.klass("InGameData", "", {"selectedMap": 0x10, "selectedDifficulty": 0x18, "selectedMode": 0x20})
    data = memory.obj(klass, {0x10: memory.managed_string("Tutorial"), 0x18: memory.managed_string("Easy")})
    reader = Reader(memory, {("InGameData", "_editableInstance"): static(memory, data)})
    assert reader.selection() == {"map": "Tutorial", "difficulty": "Easy", "mode": None}


def test_map_page_reads_tab_and_page():
    memory = Memory()
    statics = {
        ("MapSelectTransition", "selectedMapDifficultyIndex"): static(memory, 3),
        ("MapSelectTransition", "startingIndex"): static(memory, 2),
    }
    assert Reader(memory, statics).map_page() == {"tab": 3, "page": 2}


def popup_handle(memory, popup_class="Popup"):
    """Store an open popup handle whose GameObject carries a `popup_class` component."""
    label_class = memory.klass("TextMeshProUGUI", "TMPro", {"m_text": 0x10})
    popup = memory.obj(
        memory.klass(popup_class, "", {"title": 0x10, "body": 0x18, "okText": 0x20, "cancelText": 0x28}),
        {
            0x10: memory.obj(label_class, {0x10: memory.managed_string("Overwrite save?")}),
            0x20: memory.obj(label_class, {0x10: memory.managed_string("OK")}),
        },
    )
    transform = memory.obj(memory.klass("RectTransform", "UnityEngine", {}), {})
    slots = [memory.put(struct.pack("<Q", managed)) for managed in (transform, popup)]
    natives = [memory.put(bytes(menus.MANAGED_SLOT) + struct.pack("<Q", slot)) for slot in slots]
    pairs = memory.put(b"".join(struct.pack("<QQ", 0, native) for native in natives))
    native_go = bytearray(0x40)
    struct.pack_into("<Q", native_go, menus.NATIVE_COMPONENTS, pairs)
    struct.pack_into("<i", native_go, menus.NATIVE_COMPONENT_COUNT, len(natives))
    game_object = memory.obj(
        memory.klass("GameObject", "UnityEngine", {"m_CachedPtr": 0x10}), {0x10: memory.put(native_go)}
    )
    handle_class = memory.klass("InstanceOperation", "", {"<Result>k__BackingField": 0x10})
    return memory.obj(handle_class, {0x10: game_object})


def popup_reader(memory, handles):
    """Return a Reader whose PopupScreen holds `handles`."""
    klass = memory.klass("PopupScreen", "", {"activePopupHandles": 0x10})
    payload = b"".join(struct.pack("<Q", handle) for handle in handles)
    screen = memory.obj(klass, {0x10: make_list(memory, payload, len(handles), len(handles))})
    return Reader(memory, {("PopupScreen", "instance"): static(memory, screen)})


def test_popups_decode_the_popup_component():
    memory = Memory()
    handle = popup_handle(memory)
    assert popup_reader(memory, [handle]).popups() == [
        {"handle": handle, "title": "Overwrite save?", "body": None, "ok": "OK", "cancel": None}
    ]


def test_an_unknown_component_layout_keeps_the_handle_without_texts():
    memory = Memory()
    handle = popup_handle(memory, popup_class="SomethingElse")
    unresolved = memory.obj(memory.klass("InstanceOperation", "", {"<Result>k__BackingField": 0x10}), {})
    assert popup_reader(memory, [handle, unresolved]).popups() == [
        {"handle": handle, "title": None, "body": None, "ok": None, "cancel": None},
        {"handle": unresolved, "title": None, "body": None, "ok": None, "cancel": None},
    ]


def test_no_popups_is_an_empty_list():
    assert popup_reader(Memory(), []).popups() == []


def summary(memory):
    """Store a victory SummaryScreenData with 16 monkey money and one cause of defeat."""
    loot_class = memory.klass("MonkeyMoneyLoot", "", {"quantity": 0x20})
    other_class = memory.klass("InstaMonkeyLoot", "", {"quantity": 0x20})
    loot = [memory.obj(loot_class, {0x20: 16}), memory.obj(other_class, {0x20: 1})]
    loot_set = make_list(memory, struct.pack("<2Q", *loot), 2, 2)
    cause_class = memory.klass("BloonCoDData", "", {"id": 0x10, "damage": 0x18})
    cause = memory.obj(
        cause_class, {0x10: memory.managed_string("Red"), 0x18: struct.unpack("<I", struct.pack("<f", 1.5))[0]}
    )
    causes = make_list(memory, struct.pack("<Q", cause), 1, 1)
    fields = {"finalRound": 0x10, "victoryDifficulty": 0x18, "isFreeplay": 0x20, "lootSet": 0x28, "causeOfDefeat": 0x30}
    klass = memory.klass("SummaryScreenData", "", fields)
    return memory.obj(klass, {0x10: 59, 0x18: memory.managed_string("Easy"), 0x28: loot_set, 0x30: causes})


def test_end_summary_decodes_the_victory_screen():
    memory = Memory()
    reader = manager(memory, "VictoryUI", [("VictoryUI", summary(memory))])
    assert reader.end_summary() == {
        "screen": "VictoryUI",
        "won": True,
        "final_round": 59,
        "difficulty": "Easy",
        "freeplay": False,
        "monkey_money": 16,
        "cause_of_defeat": [("Red", 1.5)],
    }


def test_end_summary_is_none_off_the_end_screens():
    memory = Memory()
    assert manager(memory, "MainMenuUi", [("MainMenuUi", 0)]).end_summary() is None
