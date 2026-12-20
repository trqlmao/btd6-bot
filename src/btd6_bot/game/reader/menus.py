"""Readers of the game's menus: which screen is open, what is picked, popups and end screens.

All of it is read from managed statics (MenuManager, InGameData,
MapSelectTransition, PopupScreen), so no heap scan is needed. During a
scene switch the objects behind those statics are torn down and rebuilt;
the readers then return None, which callers take as "still changing".
"""

import contextlib
import struct

from ..process import UNREADABLE, or_none

# Classes the menu readers start from, with their namespaces. Looked up on
# first use, so a Game that never reads menus pays nothing for them.
MENU_CLASSES = {
    "MenuManager": "Assets.Scripts.Unity.Menu",
    "InGameData": "Assets.Scripts.Unity.UI_New.InGame",
    "MapSelectTransition": "Assets.Scripts.Unity.UI_New.Transitions",
    "PopupScreen": "Assets.Scripts.Unity.UI_New.Popups",
}

# The menus that show a SummaryScreenData in their menuStack entry.
END_MENUS = ("VictoryUI", "DefeatUI")
MONKEY_MONEY_LOOT = "MonkeyMoneyLoot"

HERO_SCREEN_CLASS = "HeroUpgradeDetails"

# The managed component that carries a popup's texts.
POPUP_CLASS = "Popup"
POPUP_TEXTS = {"title": "title", "body": "body", "ok": "okText", "cancel": "cancelText"}
TEXT_FIELDS = ("m_text", "text")  # TextMeshPro keeps its string in m_text

# Native Unity layout behind a managed GameObject (see the menus research).
# These offsets change with the Unity version: every step is checked, and a
# mismatch only drops the texts.
NATIVE_POINTER = "m_CachedPtr"  # UnityEngine.Object: the native object
NATIVE_COMPONENTS = 0x20  # native GameObject: array of component pairs
NATIVE_COMPONENT_COUNT = 0x30  # native GameObject: number of components
COMPONENT_PAIR = 16  # (type id, native component)
COMPONENT_IN_PAIR = 8
MANAGED_SLOT = 0x18  # native component: slot whose first qword is the managed object
MAX_COMPONENTS = 64


class MenuReader:
    """Reads the open menu, the map/difficulty/mode picked, popups and the end screen."""

    # -- roots ----------------------------------------------------------------

    def _menu_class(self, class_name):
        """Return the address of a class in MENU_CLASSES, or None.

        Found once per Game through the type table.
        """
        found = self.__dict__.setdefault("_menu_classes", {})
        if class_name not in found:
            matches = self.process.find_classes(class_name, MENU_CLASSES[class_name])
            if len(matches) != 1:
                return None  # unknown here, or ambiguous: do not guess
            found[class_name] = matches[0][0]
        return found[class_name]

    def _menu_static_address(self, class_name, field):
        """Return the address of static `field` of a class in MENU_CLASSES, or None."""
        klass = self._menu_class(class_name)
        return self.process.static_field(klass, field) if klass else None

    def _menu_static(self, class_name, field):
        """Return the object held by static `field` of a class in MENU_CLASSES, or 0."""
        address = self._menu_static_address(class_name, field)
        return self.process.u64(address) if address else 0

    def _menu_manager(self):
        """Return the MenuManager singleton, or 0."""
        return self._menu_static("MenuManager", "<instance>k__BackingField")

    # -- menus ----------------------------------------------------------------

    @or_none
    def menu(self):
        """Return the menu state, or None while it cannot be read (mid scene switch).

        {name, stack: [(name, data pointer)], transitioning, lock, in_game,
        scene}. `name` is None in a match and while one loads.
        """
        process = self.process
        manager = self._menu_manager()
        if not manager:
            return None
        name = process.string_field(manager, "currMenu")
        stack = process.tuple_items(process.follow(manager, "menuStack"))
        lock = process.i32(process.field(manager, "transitionLockCount"))
        closing = process.boolean(process.field(manager, "isClosingOrOpeningMenu"))
        in_game = process.boolean(process.field(manager, "isIngame"))
        scene = process.string_field(manager, "<CurrentWorldScene>k__BackingField")
        # A second read of currMenu that disagrees means it changed under us.
        if process.string_field(manager, "currMenu") != name or None in (lock, closing, in_game):
            return None
        return {
            "name": name,
            "stack": stack,
            "transitioning": bool(closing) or lock > 0,
            "lock": lock,
            "in_game": bool(in_game),
            "scene": scene,
        }

    def settled(self):
        """Return True when the menus are readable and not between screens."""
        state = self.menu()
        return state is not None and not state["transitioning"]

    @or_none
    def selection(self):
        """Return {map, difficulty, mode} picked on the menus (strings or None), or None."""
        data = self._menu_static("InGameData", "_editableInstance")
        if not data:
            return None
        process = self.process
        return {
            "map": process.string_field(data, "selectedMap"),
            "difficulty": process.string_field(data, "selectedDifficulty"),
            "mode": process.string_field(data, "selectedMode"),
        }

    @or_none
    def map_page(self):
        """Return {tab, page} of the map select screen, or None.

        `tab` is 0 beginner to 3 expert; `page` counts pages of six maps
        inside the tab. Both survive leaving the screen.
        """
        tab = self._menu_static_address("MapSelectTransition", "selectedMapDifficultyIndex")
        page = self._menu_static_address("MapSelectTransition", "startingIndex")
        if not tab or not page:
            return None
        tab, page = self.process.i32(tab), self.process.i32(page)
        return None if tab is None or page is None else {"tab": tab, "page": page}

    @or_none
    def hero_shown(self):
        """Return the id of the hero the hero screen shows, or None when it is not open.

        Shown is not picked: heroes()["selected"] is the one a match gets. The
        hero in the screen's menuStack entry is the one it opened with.
        """
        process = self.process
        screen = process.follow(self._menu_manager(), "OnTransitioningChanged", "m_target", "gameMenu")
        if not screen or process.class_name(screen) != HERO_SCREEN_CLASS:
            return None
        return process.string_field(screen, "<LastHeroShown>k__BackingField")

    # -- popups ---------------------------------------------------------------

    @or_none
    def popups(self):
        """Return the open popups as [{handle, title, body, ok, cancel}], or None.

        The list is reliable; the texts are None when they cannot be found
        (still opening, or a Unity layout this reader does not know).
        """
        screen = self._menu_static("PopupScreen", "instance")
        if not screen:
            return None
        process = self.process
        return [
            {"handle": handle, **self._popup_texts(handle)}
            for handle in process.items(process.follow(screen, "activePopupHandles"))
        ]

    def _popup_texts(self, handle):
        """Return {title, body, ok, cancel} of the popup behind an open handle, all None if unknown."""
        texts = dict.fromkeys(POPUP_TEXTS)
        try:
            popup = self._popup_component(self.process.follow(handle, "<Result>k__BackingField"))
        except UNREADABLE:
            popup = None
        if not popup:
            return texts
        for key, field in POPUP_TEXTS.items():
            with contextlib.suppress(*UNREADABLE):
                texts[key] = self._text(self.process.follow(popup, field))
        return texts

    def _popup_component(self, game_object):
        """Return the managed Popup component of a managed GameObject, or None."""
        process = self.process
        if not game_object:
            return None
        native = process.u64(process.field(game_object, NATIVE_POINTER))
        if not native:
            return None
        components = process.u64(native + NATIVE_COMPONENTS)
        count = process.i32(native + NATIVE_COMPONENT_COUNT)
        if not components or count is None or not 0 < count <= MAX_COMPONENTS:
            return None
        raw = process.read(components, count * COMPONENT_PAIR)
        for index in range(count if raw else 0):
            component = struct.unpack_from("<Q", raw, index * COMPONENT_PAIR + COMPONENT_IN_PAIR)[0]
            slot = process.u64(component + MANAGED_SLOT) if component else 0
            managed = process.u64(slot) if slot else 0
            if process.class_name(managed) == POPUP_CLASS:
                return managed
        return None

    def _text(self, label):
        """Return the string of a text component (TextMeshPro or Text), or None."""
        fields = self.process.object_fields(label) if label else {}
        name = next((name for name in TEXT_FIELDS if name in fields), None)
        return self.process.string(self.process.u64(label + fields[name])) if name else None

    # -- end screens ----------------------------------------------------------

    @or_none
    def end_summary(self):
        """Return the result shown on the victory or defeat screen, or None elsewhere.

        {screen, won, final_round (0-based), difficulty, freeplay,
        monkey_money, cause_of_defeat: [(bloon, damage)]}.
        """
        state = self.menu()
        if not state or state["name"] not in END_MENUS:
            return None
        data = next((value for name, value in reversed(state["stack"]) if name == state["name"]), 0)
        return self._summary(state["name"], data) if data else None

    def _summary(self, screen, data):
        """Decode a SummaryScreenData object."""
        process = self.process
        if process.class_name(data) != "SummaryScreenData":
            return None
        return {
            "screen": screen,
            "won": screen == "VictoryUI",
            "final_round": process.i32(process.field(data, "finalRound")),
            "difficulty": process.string_field(data, "victoryDifficulty"),
            "freeplay": bool(process.boolean(process.field(data, "isFreeplay"))),
            "monkey_money": self._monkey_money(process.follow(data, "lootSet")),
            "cause_of_defeat": self._cause_of_defeat(process.follow(data, "causeOfDefeat")),
        }

    def _monkey_money(self, loot_set):
        """Return the monkey money in a LootSet (a List of loot), or None if it holds none."""
        process = self.process
        total = None
        for loot in process.items(loot_set) if loot_set else []:
            if process.class_name(loot) == MONKEY_MONEY_LOOT:
                total = (total or 0) + process.i32(process.field(loot, "quantity"))
        return total

    def _cause_of_defeat(self, damages):
        """Return [(bloon id, damage)] from a List<BloonCoDData>."""
        process = self.process
        found = []
        for entry in process.items(damages) if damages else []:
            if entry:
                damage = process.unpack(process.field(entry, "damage"), "<f")
                found.append((process.string_field(entry, "id"), damage))
        return found
