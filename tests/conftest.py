"""Shared fixtures: an isolated settings folder, a fake window and a fake game."""

import pytest

from btd6_bot.app import control
from btd6_bot.game import window
from btd6_bot.human import inputs
from btd6_bot.human import state as human_state
from btd6_bot.play import actions
from btd6_bot.rules import maps, towers

PRICES = {"g": 400, "a": 300, "d": 350}  # druid, wizard, ninja
UPGRADE_COST = 250
SAFE = {"fx": 0.9, "fy": 0.1}


def is_near(a, b):
    return abs(a["fx"] - b["fx"]) < 0.05 and abs(a["fy"] - b["fy"]) < 0.05


def spot(index):
    return {"fx": 0.1 + 0.1 * index, "fy": 0.5}


class FakeGame:
    """Applies purchases the way BTD6 would, from the bot's key presses and clicks."""

    def __init__(self, cash, blocked=()):
        self.cash = cash
        self.blocked = list(blocked)  # spots where nothing can be placed
        self.held = None  # tower picked up by a hotkey, not yet placed
        self.placed = []  # (hotkey, point)
        self.upgrades = []  # upgrade keys that went through
        self.locked = set()  # upgrade keys that never go through
        self.costs = {}  # upgrade key -> price, where it differs from UPGRADE_COST
        self.listed = None  # price table the game reports: {"tower": .., "paths": ..}
        self.knowledge_info = None  # what game.knowledge() returns
        self.unlocked = None  # upgrade names the player has unlocked, None if unknown
        self.keys = []  # every key pressed
        self.clicks = []  # every point clicked
        self.round, self.won, self.lost, self.popup = 1, False, False, False
        self.end_after = None  # number of state() calls after which the match is won

    def state(self):
        if self.end_after is not None:
            self.end_after -= 1
            self.won = self.end_after <= 0
        fields = ("cash", "round", "won", "lost", "popup")
        return {name: getattr(self, name) for name in fields}

    def fast_forward(self):
        """Unknown, like a game whose fast-forward flag cannot be read."""
        return None

    def match_info(self):
        """Unknown, like a game whose match names cannot be read."""
        return None

    def prices(self, tower_id):
        return self.listed

    def knowledge(self):
        return self.knowledge_info

    def unlocked_upgrades(self):
        return self.unlocked

    def press(self, key):
        self.keys.append(key)
        if key in PRICES:
            self.held = key if self.cash >= PRICES[key] else None
        elif key in towers.UPGRADE_KEYS and key not in self.locked:
            cost = self.costs.get(key, UPGRADE_COST)
            if self.cash >= cost:
                self.cash -= cost
                self.upgrades.append(key)

    def click(self, point, delay=0.0, spread=None):
        self.clicks.append(point)
        if self.held and not any(is_near(point, blocked) for blocked in self.blocked):
            self.cash -= PRICES[self.held]
            self.placed.append((self.held, point))
        self.held = None

    def tap(self, button="left"):
        self.held = None


class FakeClock:
    """Time that moves only when the bot waits, so menu timings are exact in tests."""

    def __init__(self):
        self.now = 0.0

    def perf_counter(self):
        return self.now

    def advance(self, seconds=0.0, *args, **kwargs):
        self.now += max(float(seconds or 0), 0.01)  # every wait takes a moment, so polls end


# Menu timings seen in the game (menus_watch.log), in seconds.
SLIDE = 0.3  # isClosingOrOpeningMenu after a screen change
SCENE_GAP = (0.6, 0.8)  # menu() unreadable this long into a scene switch (KeyError on menuStack)
LOADING = 8.0  # transitionLockCount held from the mode click to the loaded match
NOTICE_DELAY = 0.2  # first-time panel after the lock clears
POPUP_LINGER = 1.0  # a popup stays listed while it closes
PAGES = {0: 5, 1: 5, 2: 4, 3: 3}  # pages per map tab in this build


def tab_maps(tab):
    """Game ids of a tab's maps in menu order; Monkey Meadow ("Tutorial") is first in beginner."""
    count = PAGES[tab] * 6 - (tab % 2)  # a short last page on some tabs
    return ["Tutorial" if (tab, i) == (0, 0) else f"Map{tab}x{i}" for i in range(count)]


class FakeMenus:
    """BTD6's menus as memory shows them, driven by the bot's clicks and key presses.

    Screens, the map/difficulty/mode picked, the map tab and page (kept
    between visits), popups and saves behave as logged in the game: a tab
    click on the open tab flips its page, arrows cross tabs, each screen
    change is flagged as transitioning for a moment, scene switches leave
    menu() unreadable briefly, and the mode click holds a load lock. Set
    `swallow` to a number of clicks the game ignores (a popup animation, a
    slipped hand), `broken` to make every read None.
    """

    def __init__(self, clock, screen="MainMenuUi"):
        self.clock = clock
        self.screen = screen  # None: in a match, no menu
        self.loaded = screen in (None, "PauseScreenUI", "HotkeysUI", "VictoryUI", "DefeatUI")
        self.tab, self.page = 0, 0
        self.picked = {"map": None, "difficulty": None, "mode": None}
        self.popup_list = []  # [{"title", "ok", "cancel", "closes": time or None}]
        self.saves = []
        self.swallow = 0
        self.broken = False
        self.busy_until = self.gap_from = self.gap_until = -1.0
        self.lock_until = -1.0
        self.notice_at = None
        self.menu_clicks = []  # every click and key the menus received, by name

    # -- what memory shows ---------------------------------------------------

    def _now(self):
        return self.clock.now

    def _tick(self):
        """Advance scripted events: the load finishing, the notice opening, popups closing."""
        now = self._now()
        if self.lock_until >= 0 and now >= self.lock_until:
            self.lock_until = -1.0
            self.loaded = True
            if self.picked["mode"] == "Deflation":
                self.notice_at = now + NOTICE_DELAY
        if self.notice_at is not None and now >= self.notice_at:
            self.notice_at = None
            self.popup_list.append({"title": "Deflation", "ok": "OK", "cancel": None, "closes": None, "kind": "notice"})
        self.popup_list = [p for p in self.popup_list if p["closes"] is None or now < p["closes"]]

    def menu(self):
        self._tick()
        now = self._now()
        if self.broken or self.gap_from <= now < self.gap_until:
            return None
        stack = [(self.screen, 0)] if self.screen else []
        return {
            "name": self.screen,
            "stack": stack,
            "transitioning": now < self.busy_until or self.lock_until >= 0,
            "lock": 1 if self.lock_until >= 0 else 0,
            "in_game": self.loaded or self.lock_until >= 0,
            "scene": None if self.loaded else "MainMenuWorld",
        }

    def selection(self):
        return None if self.broken else dict(self.picked)

    def map_page(self):
        return None if self.broken else {"tab": self.tab, "page": self.page}

    def popups(self):
        self._tick()
        if self.broken:
            return None
        return [{"handle": i + 1, "title": p["title"], "body": None, "ok": p["ok"], "cancel": p["cancel"]}
                for i, p in enumerate(self.popup_list)]  # fmt: skip

    def saved_games(self):
        return None if self.broken else list(self.saves)

    def map_list(self):
        return [[game_id, tab, False] for tab in PAGES for game_id in tab_maps(tab)]

    def match_state(self):
        """What state() shows: None until a match has loaded."""
        self._tick()
        return {"cash": 0} if self.loaded else None

    def match_info(self):
        if not self.loaded:
            return None
        return dict(self.picked)

    # -- transitions ---------------------------------------------------------

    def _go(self, screen, scene_switch=False):
        now = self._now()
        self.screen = screen
        self.busy_until = now + SLIDE
        if scene_switch:
            self.gap_from, self.gap_until = now + SCENE_GAP[0], now + SCENE_GAP[1]

    def _home(self):
        self.loaded = False
        self.picked = {"map": None, "difficulty": None, "mode": None}
        self._go("MainMenuUi", scene_switch=True)

    def _start(self):
        """The mode click that starts a match: menus go, the load lock holds."""
        self.screen = None
        self.lock_until = self._now() + LOADING
        now = self._now()
        self.gap_from, self.gap_until = now + 1.0, now + 1.2

    def _close_popup(self, popup):
        popup["closes"] = self._now() + POPUP_LINGER

    def menu_press(self, key):
        """Escape: one menu back, pause in a match, back from pause."""
        self.menu_clicks.append(("key", key))
        if key != "esc" or self.swallowed():
            return
        back = {"MapSelectUI": "MainMenuUi", "DifficultySelectUI": "MapSelectUI", "ModeSelectUI": "DifficultySelectUI",
                "HotkeysUI": "PauseScreenUI", "PauseScreenUI": None, "HeroDetailsUI": "MainMenuUi"}  # fmt: skip
        if self.screen is None and self.loaded:
            self._go("PauseScreenUI")
        elif self.screen in back:
            if self.screen == "DifficultySelectUI":
                self.picked["map"] = self.picked["difficulty"] = None
            self._go(back[self.screen])

    def swallowed(self):
        if self.swallow:
            self.swallow -= 1
            return True
        return False

    def menu_click(self, point):
        """React to a click on a menu button, as the game would."""
        name = self.button_name(point)
        self.menu_clicks.append(name)
        if self.swallowed():
            return
        open_popups = [p for p in self.popup_list if p["closes"] is None]
        if open_popups:
            popup = open_popups[-1]
            if popup.get("kind") == "overwrite" and name == "overwrite_ok":
                self._close_popup(popup)
                self.picked["mode"] = popup["mode"]
                self._start()
            elif (
                popup.get("kind") == "overwrite"
                and name == "overwrite_cancel"
                or popup.get("kind") == "notice"
                and name == "first_time_ok"
            ):
                self._close_popup(popup)
            return  # a popup takes every click
        screen = self.screen
        if screen == "MainMenuUi" and name == "play":
            self._go("MapSelectUI")
        elif screen == "MapSelectUI" and name.startswith("tab"):
            tab = int(name[3:])
            self.tab, self.page = (tab, (self.page + 1) % PAGES[tab]) if tab == self.tab else (tab, 0)
        elif screen == "MapSelectUI" and name.startswith("arrow"):
            self.tab, self.page = maps.page_after(("arrow", name[5:]), self.tab, self.page, PAGES)
        elif screen == "MapSelectUI" and name.startswith("tile"):
            listed = tab_maps(self.tab)
            index = self.page * 6 + int(name[4:])
            if index < len(listed):
                self.picked["map"] = listed[index]
                self._go("DifficultySelectUI")
        elif screen == "DifficultySelectUI" and name in maps.DIFFICULTY_IDS:
            self.picked["difficulty"] = maps.DIFFICULTY_IDS[name]
            self._go("ModeSelectUI")
        elif screen == "ModeSelectUI" and name.startswith("mode_"):
            self.pick_mode(name[5:])
        elif (
            screen == "PauseScreenUI"
            and name == "pause_home"
            or screen == "VictoryUI"
            and name == "victory_home"
            or screen == "DefeatUI"
            and name == "defeat_home"
        ):
            self._home()

    def pick_mode(self, slot):
        difficulty = next(key for key, value in maps.DIFFICULTY_IDS.items() if value == self.picked["difficulty"])
        mode = next((m for m, s in maps.MODES[difficulty].items() if s == slot), None)
        if mode is None:
            return
        game_mode = maps.MEDAL_IDS[mode]
        if any(save["map"] == self.picked["map"] for save in self.saves):
            # Any save on the map asks first; selectedMode stays None meanwhile.
            self.popup_list.append({"title": "Overwrite save?", "ok": "OK", "cancel": "Cancel", "closes": None,
                                    "kind": "overwrite", "mode": game_mode})  # fmt: skip
            return
        self.picked["mode"] = game_mode
        self._start()

    @staticmethod
    def button_name(point):
        """Name the menu button a point is, by identity with the constants in rules.maps."""
        named = {id(maps.PLAY): "play", id(maps.OVERWRITE_OK): "overwrite_ok",
                 id(maps.OVERWRITE_CANCEL): "overwrite_cancel", id(maps.FIRST_TIME_OK): "first_time_ok",
                 id(maps.PAUSE_HOME): "pause_home", id(maps.VICTORY_HOME): "victory_home",
                 id(maps.VICTORY_NEXT): "victory_next", id(maps.DEFEAT_HOME): "defeat_home",
                 id(maps.LEFT_ARROW): "arrowleft", id(maps.RIGHT_ARROW): "arrowright"}  # fmt: skip
        named.update({id(point): f"tab{i}" for i, point in enumerate(maps.TABS.values())})
        named.update({id(point): f"tile{i}" for i, point in enumerate(maps.TILES)})
        named.update({id(point): name for name, point in maps.DIFFICULTIES.items()})
        named.update({id(point): f"mode_{slot}" for slot, point in maps.MODE_SLOTS.items()})
        return named.get(id(point), "elsewhere")


class FakeMenuGame(FakeMenus):
    """A game on its menus for Navigator tests: FakeMenus plus state()."""

    def state(self):
        return self.match_state()


@pytest.fixture
def menu_game(monkeypatch, game_window):
    """Build a FakeMenuGame on a fake clock that receives the bot's clicks, keys and waits."""
    from btd6_bot.play import navigator

    clock = FakeClock()
    monkeypatch.setattr(navigator, "time", clock)

    def build(screen="MainMenuUi"):
        game = FakeMenuGame(clock, screen)
        monkeypatch.setattr(inputs, "click", lambda point, delay=0.0, spread=None: game.menu_click(point))
        monkeypatch.setattr(inputs, "press", game.menu_press)
        for name in ("sleep", "idle"):
            monkeypatch.setattr(inputs, name, clock.advance)
        monkeypatch.setattr(inputs, "approach", lambda point, seconds: clock.advance(seconds))
        monkeypatch.setattr(inputs, "call_user", lambda *args, **kwargs: None)
        monkeypatch.setattr(inputs, "snapshot", lambda name, folder=None: None)
        return game

    return build


def no_window():
    """Stand in for window.handle on a PC where the game is not running."""
    raise RuntimeError("tests run without the game")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Keep settings and history out of the real user folder, and keys at their defaults."""
    monkeypatch.setenv("BTD6_BOT_HOME", str(tmp_path))
    # A lock of the tests' own, so that a bot really running on this PC cannot block them.
    monkeypatch.setattr(control, "driver_mutex", control.kernel32.CreateMutexW(None, False, None))
    monkeypatch.setattr(window, "handle", no_window)  # nor may a game that is open change a result
    towers.configure({})
    reset_input_state(monkeypatch)


def reset_input_state(monkeypatch):
    """Start every test with no requests, default input settings and no real key reads."""
    inputs.state.reset()
    inputs.state.configure(sound=True, screenshots=False, delay_scale=1.0)
    monkeypatch.setattr(human_state.keyboard, "is_pressed", lambda key: False)


@pytest.fixture
def game_window(monkeypatch):
    """A 1600x900 game window at (100, 50), without a running game."""
    monkeypatch.setattr(window, "rect", lambda: (100, 50, 1600, 900))
    monkeypatch.setattr(window, "cursor_point", lambda: {"fx": 0.5, "fy": 0.5})


@pytest.fixture
def make_game(monkeypatch, game_window):
    """Build a FakeGame that receives everything the bot sends through `inputs`."""
    monkeypatch.setattr(actions, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(window, "is_focused", lambda: True)

    def build(cash, **kwargs):
        game = FakeGame(cash, **kwargs)
        monkeypatch.setattr(inputs, "press", game.press)
        monkeypatch.setattr(inputs, "click", game.click)
        monkeypatch.setattr(inputs, "tap", game.tap)
        monkeypatch.setattr(inputs, "sleep", lambda *args, **kwargs: None)
        monkeypatch.setattr(inputs, "idle", lambda *args, **kwargs: None)
        monkeypatch.setattr(inputs, "call_user", lambda *args, **kwargs: None)
        monkeypatch.setattr(inputs, "release_user", lambda *args, **kwargs: None)
        monkeypatch.setattr(inputs, "pick_mood", lambda: None)
        return game

    return build
