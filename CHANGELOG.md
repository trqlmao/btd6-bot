# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- A simulator in Rust (`sim/`) that plays rounds against a defence without the
  game, with heroes, abilities and targeting. `docs/simulator.md` says how far
  it can be trusted.
- A strategy can name its `hero`. The bot picks it on the hero screen if you
  own it, and never buys one.
- Strategies can wait for a number of one bloon (`wait` with `bloon`), and stop
  an ability that repeats (`ability` with `stop`).
- `btd6-bot engine --map M --difficulty D` plays real matches by itself,
  learns how strong a defence each round needs, and keeps the best strategy.
  What it learned is saved after every match, and `btd6-bot solves` lists it.
- Made strategies buy the selected hero, a village between the farms and
  villages next to the towers that shoot.
- The cursor rests between the farms while bananas are collected.
- The ground of the loaded map is read: land, water, what blocks sight,
  obstacles with their price, and the track. From it the bot can work out
  where a tower fits, how much track it sees, and where farms go in a grid.
  Only the `remove` step uses it so far.
- The bot picks up bananas with the cursor while the rounds run
  (`collect_bananas`, on by default).
- Tower and bloon models are read in full: attacks, projectiles, damage,
  buffs, banana output, abilities and bloon traits.
- `btd6-bot live` (menu **v**) follows a match you play yourself: damage per
  second of every tower, income, bananas, tower XP, and camo, lead or purple
  bloons coming soon that no tower handles. It only reads.
- Calculators on the Account page and over MCP: the cost and damage of every
  upgrade permutation, the rounds that need camo detection or lead popping,
  and the upgrades that would leave the least cash in the open match.
- Match timings: time per phase, menu step, strategy step and round, and
  the bot's own processor and memory use. See them with `btd6-bot timings`,
  on the statistics page or with the MCP tool `timings`. Time spent tabbed
  out during a match is listed too.
- Live bloons, uncollected bananas, and every tower's damage, pops, income,
  range, bank balance and buffs (time left and stacks) are read during a match. The bot does not act on them yet.
- A placed tower's real stats with its buffs applied, next to its base
  stats, and the discounts villages give.
- The price of a tower or upgrade near villages can be worked out
  (`rules/discounts.py`).
- Strategies can set targeting by name: `do = "target"` with
  `mode = "Strong"`.
- `btd6-bot make` and the MCP tool `make_strategy` propose a strategy for the
  open map, with towers, spots and the round to buy each in.
- `btd6-bot solve` makes a strategy, tests it in Sandbox and improves it
  where it leaked. Hard strategies are tested in Hard Sandbox, as bloons
  move faster there.
- `btd6-bot budget` and the MCP tool `strategy_budget` check whether a
  strategy can pay for its steps in time, farm income, village discounts, sold
  towers and obstacles included.
- `btd6-bot test` sends rounds at a strategy in Sandbox and shows which ones
  leak, without playing the rounds before them.
- Every match is measured: lives lost per round, cash per round and damage
  per tower type. `btd6-bot results` and the MCP tool `strategy_results`
  compare strategies.
- MCP tools for the map and abilities: `map_ground`, `farm_spots`,
  `check_spot`, `match_abilities`, and, with live input on, `use_ability`,
  `remove_obstacle` and `set_targeting`. `place_tower` can be exact.
- MCP live tools click open ground of the loaded map to deselect, not the
  spot recorded for the chosen strategy's map.
- The `ability` step takes a tower and the name of its ability, finds the key,
  waits until it is ready and checks that it was used. `repeat = true` uses it
  whenever it is ready.
- The `remove` step takes an obstacle by its name in the game, waits for its
  price and checks that it is gone. No recorded spots needed.
- A level-up no longer holds a match up for a minute: the bot sees its
  screens (level, knowledge point, monkey money) at once and clicks them
  away.
- Bananas show the time they really have left; the live view counted
  collected ones as lost.
- The live view shows which abilities are ready and how long the others take.
- Debug commands `snapshot` and `replay`: record what the readers see and
  run them on it later, without the game. The tests replay recordings.
- `game.failures` keeps why a reader last returned nothing, and `bench`
  shows it.
- Debug commands `look`, `watch`, `tower` and `bench` in
  `python -m btd6_bot.game`: browse any game object by path, and measure what
  each reader costs. `look` replaces `obj`.

### Changed

- Leftover cash goes into the upgrades that together leave the least, instead
  of the dearest first. Village discounts count in every price the bot plans
  with.
- Knowledge discounts are rounded to the nearest $5, as the game does.
- The click that deselects lands on a different empty spot each time, near
  the recorded safe one and clear of every tower.
- The cursor moves now and then while the rounds run, unless you are tabbed
  out or using the mouse. Turn it off with `idle_moves`.
- The menu shows whether beeps and tabbing out are on.
- The bot no longer tabs out of the game once the round runs, so it keeps
  going unattended. The new `tab_out` setting (menu **t**) brings it back.
- **Breaking for anyone importing the package:** modules moved into
  layered subpackages: `app`, `play`, `human`, `game`, `core` and `rules`.
  The command is now `btd6_bot.app.cli:main`; `btd6-bot` and
  `python -m btd6_bot` work as before. `mem.py` is split into
  `game/process.py` (raw reads) and `game/reader.py` (game data), and
  `inputs.py` into `human/state.py`, `motion.py`, `alerts.py` and
  `habits.py` behind `human/inputs.py`.
- The command line is split into `menu.py`, `editors.py` and `reports.py`;
  menu pages and MCP tools share their data through `app/views.py`.
- The memory class cache moved from `mem_cache.json` into `game_data.json`.
- Classes are found in the IL2CPP type-definition table in about a second
  instead of a memory scan of up to several minutes; the scan stays as a
  fallback. Round and income sets are read from GameData directly.
- `game_data.json` is kept per game build, not per launch.
- `game/reader.py` is now the `game/reader/` package; `reader.Game` is
  unchanged.

### Fixed

- A tower picked up while the cursor was over the shop was placed without
  checking its spot first, and sometimes not at all.
- In a match, upgrade discounts from monkey knowledge were taken off twice
  when planning purchases.
- The history recorded matches as ending on round 1.
- Match prices are no longer reused when a new match's model lands at the
  last one's address.
- Dictionary, list and set reads check their array and its length;
  `first_value` skips removed entries; strings up to 4096 characters read.

- The idle cursor and mouse paths stop at once when the game loses focus,
  instead of finishing the move.
- Waits in menus were scaled by the delay scale twice.
- MCP: starting a session needs live input; clicks and keys need a loaded
  match; limits can only be tightened; `--live` is never saved; the HTTP
  server refuses requests from other sites (DNS rebinding).
- A daily limit lowered during a session applies from the next match.
- A history line cut short by a crash no longer swallows the next match.
- Config saves from the menu or MCP no longer race the session thread,
  and are written atomically.
- The game window is found by class and title, a minimised window gives a
  clear message instead of a divide by zero, the bot is per-monitor DPI
  aware, and screen capture frees its resources on every path.
- Paragon, round, knowledge and progress maths refuse or fall back on
  values that read wrong, instead of dividing by zero or raising.
- A menu page whose data cannot be read warns and goes back.

### Added

- Menu navigation is checked by memory: every click waits for the screen,
  map page or pick it should bring, a click that did nothing is retried
  once, and the bot finds its own way home from the map, difficulty, mode,
  pause, victory and defeat screens. Timed clicks remain only when the menu
  reader fails.
- `overwrite_saves` setting, off by default: a save on the strategy's map
  of another difficulty or mode is not replaced without asking you.
- Placements and upgrades are confirmed by the game's tower list and
  upgrade panel; blocked spots are skipped before a click.
- A match ends on the victory or defeat screen, not the won flag, which
  stays on in freeplay. The pause menu no longer counts as a stall. The
  history records the end screen's monkey money, final round and freeplay.
- Account pages for saved games, progress, lifetime statistics and events;
  a medal details table; a game screen row in the status panel.
- Read-only MCP tools: `game_screen`, `saved_games`, `account_progress`,
  `lifetime_stats`, `events`, `medal_details`, `match_towers`.
- `sound` setting (menu 7): off makes the bot silent.
- Menu clicks head for the next button while the screen changes, and
  menu waits are shorter.
- `screenshots` setting, off by default.
- Key bindings are read from the game; a session refuses to start when a
  key it needs is unbound or needs a modifier.
- Watchdogs: a stuck match or two defeats in a row stop the session with a
  screenshot.
- Round income and hero level calculators from the game's own rounds,
  income steps, bloon values and level costs (account view, MCP tools
  `round_income` and `hero_levels`).
- Every map's menu location is worked out from the game's map list.
- Medal run (menu m): plays the user's strategies for missing medals.
- Strategy recorder (menu r): records a match the user plays.
- `remove` step for obstacles.
- Hand shake on cursor paths, occasional re-aiming before clicks, and
  fidget, panel-reading and parking idle habits.

### Fixed

- A mouse moved by hand while the bot aimed could make it click the wrong
  button (Hard instead of Easy). Every click now checks the cursor first.
- A `paragon` XP target crashed the session-start forecast.
- Paragons unlocked later (sniper, ice, spike factory) showed as locked.

- Paragons: unlock XP, prices and unlocked paragons are read from the game.
  The account view lists them with the XP still missing, XP targets accept
  `tower:paragon`, and a degree calculator takes its rules and power table
  from the game. MCP tools `paragons` and `paragon_degree`.
- Account safety (`safety` in config.json): the account's hacker flag is
  checked before every match and a flagged account is never played; weekly
  hour cap, a daily cap that varies by day, optional match cap and quiet
  hours, rests after stretches of play, a tempo per session and slowly
  lengthening waits. An Account safety page and the `safety_status` MCP
  tool.
- Monkey knowledge is read from the profile and applied to prices: upgrade
  and tower discounts by name, limited-use discounts counted per match, and
  nothing when knowledge is switched off.
- Upgrades the account has not unlocked are never pressed.
- Monkey money earned per match is recorded, forecast at session start, and
  shown in the summary and statistics.
- Account view: menu 9, `btd6-bot account` and the `account` MCP tool show
  monkey money, rank and the knowledge the bot accounts for.
- Heroes, medals and game settings are read from the profile. The account
  view lists the heroes still to buy with a running total, medal progress
  with the maps closest to every medal, and the game settings.
- Monkey money goal (`money_goal`): a number, or `heroes` for the price of
  every hero not owned yet. The session ends once it is reached.
- Statistics show monkey money and tower XP per hour.
- Achievements (progress, goal, claimed, rewards), insta monkeys and powers
  are read. The account view is an overview with a page per subject.
- Insta goals (`insta_goals`), a total or per tower, end the session once
  reached.
- User guides in `docs/`: getting started, strategies, configuration, how it
  works, MCP server, safety.

### Changed

- The terminal UI is drawn with rich: a status panel, a menu in sections,
  and tables for statistics, strategies and knowledge.
- The README is an overview that links to the guides.

- Match loop for Monkey Meadow on Deflation: enter from the home screen, buy
  towers, start the round, return home, repeat.
- Read-only memory reader for cash, lives, round, win/loss and popups, with
  field offsets resolved by name at run time.
- Interactive menu and `run`, `calibrate`, `config` commands.
- Configurable farm rotation, support towers, free extras, and session and
  daily time limits.
- Randomised cursor paths, click positions, key timing, menu route, buy order
  and idle cursor behaviour.
- Tab-in alert instead of taking window focus; input is only ever sent while
  the game is focused.
- Strategy files: a match is described in TOML (map, difficulty, mode, steps)
  and validated before anything is clicked. Steps: place, upgrade, buy,
  spend, free, start, wait, target, ability, sell, shuffle.
- Any single-player map, difficulty and mode can be reached; unknown maps are
  added by category, page and slot.
- Positions are recorded per map. Earlier configs are migrated to Monkey
  Meadow without recording again.
- Optional screen probes for the home screen, level-up popups, the
  save-overwrite prompt and collection event rewards, read from the window
  even when it is covered.
- Tower XP read from the profile: XP targets take a tower out of the rotation,
  and the session summary shows the XP gained.
- Auto start is checked before a session, and fast-forward is only toggled
  when it is off.
- F9 stops after the current match, F8 pauses; `delay_scale` slows every wait.
- `keys` setting for key bindings that differ from the game's defaults.
- `stats`, `screens` and `strategies` commands; cash spent per tower type and
  level-ups are recorded per match.
- A screenshot is kept whenever the bot gives up on a screen, and the user is
  asked to take over instead of the bot clicking blind.

- The menu stays usable while a session runs: pause, finish, stop, and change
  the rotation, XP targets and limits for the next match.
- XP forecast at the start of a session: XP now, the average a match has
  yielded, and matches left to the target. XP gained is recorded per match.
- Local MCP server (`btd6-bot mcp`, `--mcp PORT`) with reading, session and
  live tools. Live input is off unless the user switches it on.
- The loaded match is checked against the strategy by map, difficulty and
  mode before any step runs.
- `spend` puts leftover cash into any upgrade it still pays for, also off the
  asked paths.
- Tower and upgrade prices are read from the game's memory and used to plan
  purchases; the MCP server has a `prices` tool.

### Changed

- A session needs the `home` screen probe.
- The save-overwrite prompt is only confirmed when its probe sees it; the
  timed click that stood in for the probe is gone.
- The memory scan at the first start after a game launch takes under a minute
  instead of about two.
- `bot.py` and `layout.py` are replaced by `session`, `navigator`, `runner`,
  `actions`, `strategy`, `maps` and `screens`.
