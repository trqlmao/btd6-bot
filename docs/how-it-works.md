# How it works

The bot has two halves. Input goes through the real mouse and keyboard, like
a player. Knowledge comes from reading the game's memory, without writing to
it. Neither half trusts the other blindly: every click is checked against
what memory says happened.

## Reading the game

BTD6 is a Unity game built with IL2CPP. Its classes and fields keep their
names at runtime, so the reader (`game/process.py` for raw memory,
`game/reader/` for what it means) finds everything by name: `InGame`, then
`bridge`, `simulation`, `cashManagers`, and so on. There are no hardcoded
offsets and no byte patterns. A game update that moves fields around changes
nothing; only a renamed field breaks a read, and every read has a fallback.

The process is opened with read and query rights only. Nothing is written
and nothing is injected.

| Read | From | Used for |
|------|------|----------|
| Cash, lives, round, won, lost | The match simulation | Confirming purchases, knowing when a match ends |
| Map, difficulty, mode | The match model | Refusing to play a wrong match |
| Tower and upgrade prices | The match model | Planning purchases |
| Tower XP | The player profile | Forecasts and XP targets |
| Monkey money, rank | The player profile | Per-match gains, the money goal, the account view |
| Heroes owned, hero prices, selected hero | The profile and the game model | The `heroes` money goal, the account view |
| Medals per map, difficulty and mode | The player profile | The account view |
| Double cash, drop and lock, hints | In-game settings | The account view |
| Achievements: progress, goal, claimed, rewards | The game's achievement manager | The account view |
| Insta monkeys per tower and tier | The player profile | Insta goals, the account view |
| Powers owned | The player profile | The account view |
| Monkey knowledge | The profile and the game model | Real prices, free towers |
| Unlocked upgrades | The player profile | Never pressing an upgrade you do not own |
| Auto start, fast-forward | Settings and the time manager | Start checks, not toggling fast-forward off |
| Account flag | The player | Refusing to play on a flagged account |
| Paragon prices, unlock XP, unlocked paragons | The game model and the profile | `paragon` XP targets, the Paragons page |
| Paragon degree rules and power table | The game model | The degree calculator |
| Key bindings | The player profile | Pressing your keys, refusing unbound ones |
| Map list, in menu order | GameData's map set | Finding any map in the menu |
| Open menu screen, transitions, popups and their text | The menu manager and popup screen | Checking every menu click, finding the way home |
| Map, difficulty and mode picked, map list tab and page | Map select statics and in-game data | Shortest route to a map page, checking each pick |
| Saved games per map | The player profile | Deciding about the overwrite prompt, the Saved games page |
| Placed towers, tiers, the selected tower's upgrade panel, placement validity | The match simulation and its UI | Confirming placements and upgrades |
| End screen: result, final round, monkey money | The victory and defeat screens | Ending a match, the history line |
| Veteran rank, trophies, lifetime statistics, events | The player profile | The account pages |
| Round sets, income steps | GameData's round and income sets, cached per game build | The round income calculator |
| Bloon children | The game model | Cash per bloon |
| Tower and bloon models: attacks, damage, buffs, banana output, abilities, bloon traits | The match model, or the game model outside a match | The `tower` debug command |
| Hero XP per level | Hero upgrade chains in the game model | The hero level calculator |

### Looking around yourself

With the game open:

```powershell
python -m btd6_bot.game look model.towers[0]
python -m btd6_bot.game watch sim.bloonManager
python -m btd6_bot.game tower DartMonkey-204
python -m btd6_bot.game bench
python -m btd6_bot.game snapshot my-match
```

`look` shows an object's fields, `watch` prints them as they change, `tower`
shows what a tower is built from, and `bench` times the readers. `sim` only
exists during a match. `snapshot` records the memory the readers use, so
`replay` can run them on it later without the game.

## Watchdogs

- A match whose round stays put through three popup recoveries is stuck:
  the session stops with a screenshot.
- Two defeats in a row mean the strategy is not winning: the session stops.
- A match that never ends stops the session after 30 minutes.

## Calculators

Round income counts $1 per layer popped (a bloon is worth 1 plus its
children), scaled by the game's income steps, plus $100 and the round number
at the end of each round. Hero levels add each round's XP (20r+20 to round
20, then 40 per round to 50, then 90 per round), multiplied by the map's
category (beginner 1.0 to expert 1.3) and any knowledge bonus, with freeplay
at 30% and from round 101 at 10%. The level costs are the game's own.

## Paragon degrees

A paragon's power has four parts: extra tier 5s of its type, cash spent on
other towers of its type, pops (plus cash earned, for support towers) and
Geraldo's totems. Each part but totems has a cap, and a table gives the
power each of the 100 degrees needs. The game keeps the caps, the divisors
and the table in `GameModel.paragonDegreeDataModel`, so the calculator reads
them and follows balance patches by itself. Without the game it falls back
to the version 57 values. Totems give 2,000 power each, which the model does
not hold.

Classes are found in IL2CPP's type-definition table, the array of every
class the runtime holds, reached from a pointer in GameAssembly.dll. Indexing
it by name takes about a second per game launch; if the table cannot be
found, the reader falls back to scanning memory (under a minute). What only
changes with a game update (maps, round and income sets, where the table
sits) is cached in `%APPDATA%\btd6-bot\game_data.json` by game build.

## Buying: prices plan, cash decides

When a match loads, the bot reads every tower's and upgrade's price for that
match. The difficulty and the upgrade discounts from monkey knowledge are
already in those numbers. The bot handles the rest itself:

- **Upgrade discounts** are applied by the bot only when it reads prices
  outside a match. `MagicTricks` takes 25 off Guided Magic; `CheaperDoubles`
  takes 50 off Double Shot.
- **Tower discounts** apply to listed tower types. Some have a limited
  number of uses per match: `MilitaryConscription` takes 33% off the first
  military tower only. The bot counts those uses.
- **Switched off.** If knowledge is switched off in the game, or a
  knowledge item is disabled, it is left out.
- **Not unlocked.** Upgrades the account has not unlocked are marked locked
  before anything is pressed.

The price list decides what is worth pressing. Whether a purchase happened is
read from memory: a placed tower shows up in the tower list, and an upgrade
raises the tower's tier. Before placing, the bot hovers the held tower and
skips a spot the game marks as blocked. Before upgrading, it checks that the
panel shows the tower it clicked and presses only paths the panel marks as
buyable. Where those reads fail, the cash dropping decides. The bot tries a purchase from 85% of the
expected price, so a discount it does not know about still gets used. If
prices cannot be read at all, the bot buys by trial.

After the planned towers, leftover cash goes into any upgrade it still pays
for, on any tower and path, dearest first. Tower XP is shared by cash spent,
so a cheap tier on another path earns the same XP per cash.

Run `btd6-bot account` to see which knowledge the bot accounts for.

## Checking the match

Every menu click is a step with an expected result in memory: the next
screen, the map page, or the map, difficulty or mode picked. The bot waits
for that screen to settle before the next click. A click that changed
nothing is tried once more; any other screen, or a popup it did not expect,
gets a screenshot and you. From the map, difficulty and mode screens, pause,
victory and defeat it finds its own way home.

A map with a save makes the game ask before replacing it. A save of the
very difficulty and mode the bot plays is replaced. Any other save is
yours: the bot asks you first, unless `overwrite_saves` is on.

Still, a swallowed click once loaded Impoppable on another map, so the bot
trusts nothing until the match has loaded: it reads the map, difficulty and
mode from memory and only then plays.

A match ends when the game shows its victory or defeat screen. The won flag
alone is not enough, because it stays on in freeplay. The end screen's
monkey money and final round go into the history.
On a wrong match it keeps a screenshot, asks you to leave it, and tries once
more. A second failure ends the session.

## Screen probes

Memory names the menu and popups on screen, so probes are only a fallback
for when the menu reader fails, and for screens memory does not cover (the
level-up popup in a match, collection rewards). A screen probe is a few
pixels you point at, which identify one screen:

| Probe | What the bot does with it |
|-------|---------------------------|
| `home` | Confirms the home screen before clicking Play when the menu reader fails |
| `level_up` | Sees a level-up popup if the game's menus cannot be read. Otherwise the bot needs no probe for it |
| `overwrite` | Confirms the save-overwrite prompt only when it shows |
| `collection` | Tells you a collection event reward is waiting, and waits for you |

None ships with the bot, because the game's look changes with updates and
events. Probes are read from the window even when another window covers it,
but not while it is minimised.

## Input

All input goes through `inputs.py`, which refuses to act unless BTD6 is
focused. When it needs the game, it calls you instead: a beep, a flashing
taskbar button, and a line in the terminal.

- **Mouse paths** are curved and timed like a hand: they speed up and slow
  down, sometimes overshoot, and are updated about 220 times a second.
- **Clicks** land at a random point on the button, not its centre.
- **Tower placement** lands near the recorded spot and retries closer if the
  cash says the spot was invalid.
- **Timing** of every wait and key press varies.
- **Idle behaviour** varies per match: still, wandering, or doodling shapes.
- **Order** varies: farm spots, upgrade order, menu routes and the support
  towers.

None of this makes the bot undetectable. See [safety.md](safety.md).

## The session

The session runs on a worker thread, so the menu and the MCP server stay
usable. It reads the config again before every match. A named Windows mutex
makes sure only one thing drives the mouse at a time, across processes.

Each finished match is appended to `%APPDATA%\btd6-bot\history.jsonl`: the
result, time taken, cash spent per tower, tower XP gained, monkey money
gained, level-ups and timings. Forecasts and statistics come from that file.

`btd6-bot timings` averages the last 20 matches of your strategy: time per
phase, menu step, strategy step and round, and the processor time and memory
the bot itself used.

`btd6-bot results` shows how well each strategy did in its last 20 measured
matches: wins, lives lost, the rounds that leak, cash spent and time. The
history also keeps the cash at each round and the damage per tower type.
