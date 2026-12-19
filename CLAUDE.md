# CLAUDE.md — Working in btd6-bot

The AI-integration / AI-contribution guide for this repo. Goal: give an assistant
enough context to write correct code on the first try. For a structured index of
every file, also load [llms.txt](llms.txt).

## What this is

A Windows-only Python bot that replays a strategy in Bloons TD 6 single-player
matches, built for farming tower XP. A strategy is a TOML file: a map, a
difficulty, a mode and the steps to take. The bot drives the real mouse and
keyboard through Win32, and reads match state from the game's memory without
writing to it. Entry point: `btd6_bot.app.cli:main` (the `btd6-bot` command, or
`python -m btd6_bot`).

## The 30-second mental model

The package is layered; a package imports only the ones below it
(`tests/test_layers.py` checks this):

```
app     cli.py (args) -> menu.py -> editors / reports / pages
        views.py: account data shared by pages.py and mcp_server.py
        control.Controller: runs a session on a worker thread
play    session.Session(cfg, game).farm()   rotation, goals, safety.Guard
          per match:
          ├─ navigator.Navigator   home -> map -> difficulty -> mode -> home,
          │                        each click a step checked by game.menu()
          └─ runner.Runner         runs strategy.Strategy.steps in the match,
               │                   ends on the VictoryUI / DefeatUI screen
               └─ actions.Actions  place / upgrade / sell, checked by the
                                   tower list and panel, cash as fallback
        sandbox.test(game, runner)   sends rounds at a strategy in Sandbox
human   inputs.py: the one entry point for input. state.py (stop, finish,
        pause), motion.py (cursor, clicks, keys), alerts.py,
        habits.py (idle cursor)
game    reader.Game: what the game knows (.state(), prices, profile...),
          one mixin per area in reader/: base (classes, cache, roots),
          data, models, account, menus, match, field,
          terrain
          on process.Process: read-only memory, IL2CPP classes by name
          from the type-definition table, fields by name
        window.py (position, focus), screens.py (probes)
core    settings.py (%APPDATA%\btd6-bot), ui.py (rich output), rand.py,
        timing.py (where a match's time goes)
rules   pure: abilities, bananas, terrain, towers, maps, camera, knowledge, discounts, costs, damage, needs, live,
        paragon, rounds, progress,
        records, trials, budget,
        modes, maker, solver
```

`reader.Game.state()` returns `{cash, health, lives, round, won, lost,
popup, round_running, started, between_rounds, paused, end_round}`, or None
when no match is loaded. Other reads used to steer: `menu()` (the open
screen's name, transitioning, load lock, in_game), `selection()`,
`map_page()`, `popups()`, `end_summary()`, `saved_games()`, `towers()`,
`selected_tower()` and `placement()`. Each returns None when it cannot
read, and every caller has a fallback for None.

What is on the map comes from `reader/field.py`: `bloons()`, `bananas()`,
`tower_stats()` and `discount_zones()`. `placed_model(id)` has a tower's real
stats: the game applies buffs to its model, so do not add them up yourself. An empty list means there is nothing there; None means it did
not read, and `game.failures[reader]` says why.

Positions are never pixels. A point is `{"fx", "fy"}`, fractions of the game
window's client area, optionally with `"spread"` (click scatter as a share of
window height). `window.to_screen` converts at the moment of use. Recorded
positions belong to a map: `cfg["maps"][name]["spots"]` and `["lists"]`.

## The patterns that matter

- **Memory confirms a purchase; cash is the fallback.** `Actions.place`
  hovers the held tower and skips a spot `placement().valid` marks blocked,
  then counts a placement when a new id shows in `towers()`. `upgrade`
  presses only a path the panel (`selected_tower()`) marks buyable, after
  checking the panel shows the clicked tower, and confirms by the tier
  rising. When those reads return None, cash before and after decides.
  Call optional readers through `actions.read_game`, so a fake game
  without one still works.

- **Prices plan, cash decides.** `game.prices()` gives the match's price
  list with upgrade names; upgrade discounts from monkey knowledge are in it,
  tower discounts are not (outside a match neither is). `Actions.prices`
  applies `knowledge.py` to it (from `game.knowledge()`) and marks upgrades
  missing from `game.unlocked_upgrades()` as locked. `Actions` uses the
  result to skip presses that cannot go through and to plan the leftover
  upgrades that waste the least (`spend_by_plan`, village discounts
  included), with the panel sweep as fallback, and must keep working when any of these return None.
- **A step is a method.** `Runner.step_<name>` runs the step called `<name>`.
  A new step needs that method, an entry in `strategy.STEPS` (required and
  optional keys), and a test in `tests/test_runner.py`.
- **Strategies are data.** `strategy.parse` refuses anything it cannot play,
  with a reason, before a click is made. Never evaluate strategy content.
- **Limits live in the session**, not in strategies, so a strategy file
  cannot switch them off. `safety.Guard.blocked()` is the single check
  before every match: account flag, daily, weekly and match caps, quiet
  hours. Add new account-safety rules there, with a default in
  `safety.DEFAULTS`.
- **Keys and maps come from the game.** `Session.load_keys` uses the
  profile's bindings and `key_problem` refuses unbound ones;
  `settings.map_entry` falls back to `maps.from_game` for any map.
- **Game rules come from the game.** Paragon caps and the degree table are
  read from `paragonDegreeDataModel`; `paragon.DEFAULT_RULES` is only the
  fallback. Prefer reading a number over hardcoding it.
- **All input goes through `human.inputs`.** `click`, `press` and `tap` call
  `call_user` first, which blocks until BTD6 is focused. Never call
  `pyautogui` or `keyboard` directly from match code. Request flags (stop,
  finish, pause) live on `inputs.state` and are thread-safe.
- **Never take focus, never move the mouse while unfocused.** The user works
  on the same PC. `inputs.idle` only moves the cursor when the game is
  focused, and stops mid-path (`HandsOff`) when it loses focus. `Runner.rest` may move it between looks at a match, to
  idle or to collect bananas, but
  only while `inputs.mouse_is_ours()`: a hand on the mouse ends that until
  the cursor has lain still for `motion.HAND_GONE` with the game focused.
- **Only click on screens you can account for.** Menus and popups come
  from memory: `Navigator.step` clicks, then polls `look()` (menu,
  selection, map page, popups) until the expected screen settles. A click
  that changed nothing is retried once; any other screen or an unknown
  popup gets a screenshot and `inputs.summon`. `Navigator.recover` finds
  the way home from known screens (Escape, or the Home button on pause,
  victory and defeat). Only when `menu()` is None does the navigator fall
  back to timed clicks and the probes in `screens.py`, whose `seen`
  returns True, False or None (unknown).
- **Saves are the user's.** Picking a map with a save shows "Overwrite
  save?". A save of the very difficulty and mode the bot plays is
  replaced; any other goes to the user unless `overwrite_saves` is set.
  Never accept or cancel that prompt silently.
- **A match ends on its end screen.** `gameWon` stays set through
  freeplay, so `Runner.ended` waits for `menu()` to name VictoryUI or
  DefeatUI and keeps `end_summary()`. The flags decide only when the menu
  reader is missing or stays unreadable past `ENDING_GRACE`. The pause
  menu is not a stall.
- **A loaded match is verified before it is played.** One swallowed menu
  click once loaded Impoppable on another map.
  `Navigator.load` compares `game.match_info()` with the strategy and
  `enter_match` refuses to run steps on anything else.
- **One driver at a time.** `control.driving()` holds a named mutex while a
  session or an MCP live tool uses the mouse, across processes.
- **The session runs on a worker thread.** The menu and MCP steer it through
  `Controller` and the request flags on `inputs.state`; it reads the config
  again before every match. Save the shared config only with
  `settings.save`, which copies it under `settings.config_lock`.
- **Front ends share views.** A figure shown both in the menu and over MCP
  is computed once in `app/views.py` as plain data; `pages.py` paints it.
  A view that cannot be read raises `ControlError` with a user message.
- **Time what can be slow.** Wrap it in `timing.match.span(group, name)`;
  the session resets it per match and keeps the summary in the history.
- **Randomness goes through `core.rand`** (`weighted_pick`, `shuffled`,
  `jittered`, `chance`), so humanised choices have one home.
- **Memory offsets are resolved by name.** `reader.Game` and
  `Process.follow` look fields up in the IL2CPP runtime. Do not hardcode a
  field offset; add the field name to the walk. Find classes with
  `Process.find_classes(name, namespace)` (type-table index, about a
  second per launch, scan fallback) and always pass the namespace: two
  classes are called `Game`.
- **Find fields with the inspector, then write a reader.** `python -m
  btd6_bot.game look sim.map` browses live objects by path. Read an object's
  fields together with `Process.values`, which is one memory read; check the
  cost with `python -m btd6_bot.game bench`.
- **Readers are checked against recordings.** `python -m btd6_bot.game
  snapshot NAME` saves the memory the readers touch; a copy in
  `tests/snapshots/` is replayed by the tests. Changed a reader on purpose?
  Record again, as a replay only has the bytes that were read then. Look at
  the text in a recording before committing it.
- **Tower models are plain trees.** `game.tower_model(name)` returns nested
  `{class, values, children}` dicts. Interpret them in `rules`, not in the
  reader.
- **game_data.json is keyed on the game build.** Model data (maps, round
  and income sets) stays until an update; class addresses are checked by
  name and namespace each launch. Write it with `Game._update`, which
  holds `settings.config_lock`.
- **`game.state() is None` means "not in a match".** It is how the bot knows a
  match has loaded and that it is back on the home screen.
- **All terminal output goes through `ui`.** It draws with rich and escapes
  text, so callers pass plain strings; `ui.paint` is the only way to style.
  Never `print` from package code outside `game/__main__.py`'s debug commands.
- **Tunable numbers are module constants** at the top of the module that uses
  them. User choices belong in `settings.DEFAULTS`, not constants.

## Pitfalls to avoid

- Don't write to the game process or inject into it. `game/process.py`
  opens the process with read and query rights only; keep it that way.
- Don't add a fixed sleep where a `game.state()` check can tell you the same.
- Don't make clicks exact by default. Button clicks scatter by the button's
  `spread`; only tower placement retries fall back to the exact spot.
- Don't put `spend` in a shuffle with steps that cost money; it empties the
  wallet. `strategy.check_step` refuses that, keep the rule.
- Don't add a blind click to recover from an unexpected screen. Ask the user
  through `inputs.summon`, or end the session.
- Don't let an MCP tool send input unless it is registered with `live_tool`,
  which checks the user's opt-in, the driver lock and focus.
- Don't run input-sending tools against the real game to test them. The game
  may be focused with a match in progress.
- Don't ship recorded probes. The game's look changes with updates and
  events; probes are recorded per machine and are always optional.
- Don't add a route into multiplayer or competitive menus.
- Don't add anything that hides from or interferes with the game's checks
  (memory writes, patches, anticheat bypasses, spoofed input drivers).
- Don't import Win32-only modules (`game`, `human`) from `rules`, and keep
  `rules` free of anything but other `rules` modules. Don't import them in
  code that must run elsewhere. The whole package is Windows-only and CI runs
  on `windows-latest`.
- Don't test against the real game. `tests/conftest.py` has a `FakeGame` that
  reacts to patched `inputs.press` / `inputs.click`; whole matches run on it.
- Don't put user data in the repo. Config, history, strategies of the user,
  screenshots and the memory cache live under `settings.home()`.

## Conventions

- Format and lint: `ruff format .` and `ruff check .` (config in
  `pyproject.toml`; docstrings are required on everything public).
- Tests: `pytest`. Every behavior change ships with a test (see CONTRIBUTING.md).
- Commits: Conventional Commits. **You own your commits, including code an AI
  wrote — no AI-attribution trailers.**

## Pointers

- [README.md](README.md), [llms.txt](llms.txt), [CHANGELOG.md](CHANGELOG.md),
  [DISCLAIMER.md](DISCLAIMER.md)
- User guides in [docs/](docs/); [docs/how-it-works.md](docs/how-it-works.md)
  explains memory reading, prices and knowledge in prose.
