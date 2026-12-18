# btd6-farm

> A Windows bot that replays a strategy in Bloons TD 6 single-player matches,
> built for farming tower XP. Pure Python; it drives the real mouse and
> keyboard and reads match state (cash, round, win/loss) from the game's
> memory, read-only.

**Unofficial.** Not affiliated with or endorsed by Ninja Kiwi. Automating play
breaks the game's terms of service and can get an account flagged or banned.
Read [DISCLAIMER.md](DISCLAIMER.md) before using it.

## What this is

A strategy is a small TOML file: a map, a difficulty, a mode, and the steps to
take in the match. The bot opens that match from the home screen, runs the
steps, waits for the result, returns to the home screen, and repeats.

The bundled strategy farms tower XP on Monkey Meadow, Easy, Deflation. Tower
XP is shared out by the cash spent on each tower type, and Deflation gives a
fixed pile of cash with no income. So one match is: buy two towers that win
the map, spend everything else on the tower you want XP for, start the round.
The farmed tower changes every match, in turn through a rotation, and a tower
can leave the rotation once it reaches an XP target.

It needs the mouse and the game window only while it is buying and resetting.
It never takes focus: it beeps and flashes the taskbar button when it needs
you to tab into the game, and it tabs back out when the round is running.

## What this is not

- Not a mod. Nothing is injected into the game and nothing is written to its
  memory; the memory access is read-only.
- Not a background bot. Windows input goes to the focused window, so the game
  must be focused whenever the bot clicks.
- Not for multiplayer or competitive modes. It only knows the way into
  single-player matches.
- Not a player. It repeats steps you wrote; it does not decide anything.
- Not undetectable. Input timing, cursor paths and click positions are
  randomised, but nobody outside Ninja Kiwi knows what they look at.

## Quickstart

Requires Windows, Python 3.11+, and BTD6 in a 16:9 window. In the game's
escape menu, auto start must be on.

```powershell
git clone https://github.com/trqlmao/btd6-farm.git
cd btd6-farm
pip install -e .
btd6-farm
```

`.\farm.ps1` does the same as `btd6-farm` without installing the command.

First use, from the menu:

1. Start a match yourself on the strategy's map (Monkey Meadow by default).
2. Choose **Record positions** and follow the prompts: hover a spot in the
   game, press F8. Press F9 to end a list of spots.
3. Leave the match, go to the BTD6 home screen.
4. Choose **Record screen probes**, then `home`, and point at the Play button
   and one other fixed button. A session will not start without this probe.
5. Choose **Start**.

The menu stays usable while a session runs: pause, finish after the match,
stop, and change the rotation, XP targets and limits, which apply from the
next match. At the start of a session the bot prints each tower's XP, what a
match has been yielding, and how many matches are left to its target.

| Key | Effect |
|-----|--------|
| F10, or mouse in the top-left screen corner | Stop now |
| F9 | Stop once the current match is over, which leaves no saved game behind |
| F8 | Pause, and resume |

The first start after each game launch scans the game's memory for under a
minute. After that it is instant until the game restarts.

## Strategies

```powershell
btd6-farm strategies                              # list them
btd6-farm strategies --copy meadow-deflation-xp   # get a copy to edit
btd6-farm run --strategy my-strategy
```

Your own strategy files live in `%APPDATA%\btd6-farm\strategies` and win over
a bundled one of the same name. Loading a strategy only reads data, so a file
from someone else cannot run code. A strategy with a mistake is refused with
the reason before anything is clicked.

```toml
name = "Meadow deflation XP"
map = "monkey_meadow"
difficulty = "easy"
mode = "deflation"

[towers.wizard]
type = "wizard"
spot = "wizard"        # a position you record on the map
upgrades = "0-3-2"

[[steps]]
do = "buy"
tower = "wizard"

[[steps]]
do = "spend"
type = "$farm"         # the tower from the rotation
spots = "farm"         # a list of positions you record

[[steps]]
do = "start"
```

| Step | Keys | Meaning |
|------|------|---------|
| `place` | `tower` | Put a declared tower on its spot |
| `upgrade` | `tower`, `to` | Raise it to a target such as `0-3-2`; only the difference is bought |
| `buy` | `tower` | Place, then upgrade to the tower's own `upgrades` |
| `spend` | `type`, `spots`, `upgrades` | Buy copies on a spot list until the cash runs out, then put what is left into any upgrade it still pays for, on any tower and path |
| `free` | `type`, `spots`, `chance` | Place a tower that costs nothing, on some matches |
| `start` | | Start the round on fast-forward |
| `wait` | `round`, `cash`, `seconds` or `until = "end"` | Wait inside the match |
| `target` | `tower`, `presses` | Cycle a tower's targeting |
| `ability` | `key` | Press an ability key |
| `sell` | `tower` | Sell a tower |
| `shuffle` | `steps` | Run the listed steps in a random order |

Every purchase is confirmed by the cash dropping. A map the bot does not know
is added the first time you record positions for it: you give its category,
page and slot in the map menu.

Only the bundled strategy has been played in the game. The steps for waiting
on rounds, targeting, abilities and selling are covered by tests against a
fake game, not yet by a real match.

## Screen probes

Memory tells the bot whether a match is loaded, won or lost. It does not tell
it which menu or popup is showing. **Record screen probes** teaches it a
screen from a few pixels you point at:

| Probe | What the bot does with it |
|-------|---------------------------|
| `home` | Required. Confirms it really is on the home screen before clicking Play |
| `level_up` | Sees a level-up popup at once instead of after a 60 second stall |
| `overwrite` | Confirms the save-overwrite prompt when it shows, instead of by timing |
| `collection` | Tells you a collection event reward is waiting, and waits for you |

The others are optional. None ships with the bot, because the game's look
changes with updates and events. Probes are read from the game window even when
another window covers it, but not while it is minimised. On a screen it
cannot place, the bot keeps a screenshot in `%APPDATA%\btd6-farm\screenshots`
and asks you to take the game back to the home screen.

## Prices

The bot reads each tower's and upgrade's price from the game's memory when a
match loads. Like every other value it finds them by field name, so they
follow game updates and balance changes without a price list in this repo.
They decide what is worth pressing. Whether a purchase happened is still
decided by the cash, and the list leaves out your own discounts, so the bot
tries a purchase from 85% of the listed price. If prices cannot be read, it
buys by trial, as before.

## Checking the match

The menus are clicked without being seen, so a popup that swallows one click
shifts every later click onto a wrong button. The bot therefore trusts
nothing until the match has loaded: it reads the map, difficulty and mode
from memory and only then plays. On a wrong match it keeps a screenshot,
asks you to leave it, and tries once more; a second failure ends the session.

If the game knows a map by another name than yours, the message shows that
name; put it in the map's config block as `"game_name"`.

## MCP server

An agent can watch and steer the bot through a local
[MCP](https://modelcontextprotocol.io) server that runs inside the bot.

```powershell
pip install -e ".[mcp]"
btd6-farm --mcp            # menu plus MCP on http://127.0.0.1:8765/mcp
btd6-farm mcp              # MCP on stdin/stdout, started by the agent's client
```

| Tools | What they do |
|-------|--------------|
| `status`, `game_state`, `tower_xp`, `prices`, `screenshot` | Read only; never send input |
| `start_session`, `pause_session`, `resume_session`, `finish_after_match`, `stop_session` | Run the farming loop |
| `set_rotation`, `set_xp_targets`, `set_limits`, `list_strategies`, `read_strategy`, `write_strategy`, `use_strategy` | Change what is played |
| `call_user` | Beep and flash until you tab into the game |
| `place_tower`, `upgrade_tower`, `sell_tower`, `click`, `press_key` | Act in the game directly |

The last group is **off by default**. An agent that clicks while you play by
hand ruins your match, so you switch it on yourself with `--live` or
`"mcp_live_input": true`. Even then those tools only press game keys, only
click inside the game window, only while it is focused, and never while a
session is driving, in this terminal or another. The server listens on
127.0.0.1 only and has no password: any program on this PC can reach it
while it runs.

## Configuration

Everything is set from the menu and saved at once. The same settings live in
`%APPDATA%\btd6-farm\config.json` if you prefer to edit a file
(`btd6-farm config` prints the path). Set `BTD6_FARM_HOME` to keep them
somewhere else.

| Setting | Meaning |
|---------|---------|
| `strategy` | Which strategy file to play. |
| `rotation` | Towers to farm, one per match in turn. `tower` + `upgrades`. |
| `xp_targets` | Unspent tower XP at which a tower leaves the rotation, e.g. `{"druid": 1500000}`. `python -m btd6_farm.mem profile` prints the current values. |
| `maps` | Per map: its place in the map menu, and the `spots` and `lists` recorded on it. |
| `probes` | Recorded screen probes. |
| `keys` | Key bindings that differ from BTD6's defaults, e.g. `{"mermonkey": "o"}`. |
| `session` | `hours` per session and `daily_hours` per day. 0 means no limit. |
| `delay_scale` | Multiplies every wait. Raise it on a slow machine. |
| `mcp_port` | Serve MCP on this port whenever the menu or `run` starts. 0 is off. |
| `mcp_live_input` | Let an MCP client click and type in the game. Off by default. |

Towers are written `name:top-mid-bottom`, for example `druid:2-0-5`. The names
are in `towers.py`; a single character is taken as a raw hotkey. `keys` also
takes the actions `upgrade_top`, `upgrade_middle`, `upgrade_bottom`, `sell`,
`target` and `start`.

Upgrades the account has not unlocked are skipped by the game, so set paths
you actually own or the cash stays unspent.

Without the menu:

```powershell
btd6-farm run --hours 1
btd6-farm run --runs 10 --towers "druid:2-0-5 ace:2-0-5"
btd6-farm calibrate
btd6-farm screens
btd6-farm stats
```

## Structure

```
src/btd6_farm/
  cli.py        menu and commands
  control.py    runs the session on a worker thread; one driver at a time
  mcp_server.py local MCP server for agents
  session.py    rotation, XP targets, limits, breaks, the match loop
  navigator.py  home screen to match and back
  runner.py     runs a strategy's steps inside a match
  actions.py    place, upgrade, sell, retarget; each purchase checked by cash
  strategy.py   loads and validates strategy files
  strategies/   bundled strategy files
  maps.py       menu button positions and the route to a map
  screens.py    screen probes, read from the window even when covered
  calibrate.py  recording map positions and screen probes
  inputs.py     mouse and keyboard motion, tab-in alert, idle cursor behaviour
  mem.py        read-only game memory reader (IL2CPP classes by name)
  settings.py   config and run history in %APPDATA%\btd6-farm
  towers.py     tower names, key bindings, upgrade notation
  ui.py         coloured output and prompts
  window.py     game window position, focus, point scatter
tests/          pytest; whole matches run against a fake game
```

[CLAUDE.md](CLAUDE.md) explains how the pieces fit.

## For AI agents

This repo is structured so AI coding assistants (Claude Code, Copilot, Cursor,
Cline, etc.) can work in it in a single pass:

- **[CLAUDE.md](CLAUDE.md)** — the integration/contribution guide: the mental
  model, the patterns that matter, and the pitfalls to avoid.
- **[llms.txt](llms.txt)** — a structured, link-per-file index of the whole repo.

If you're an agent: load CLAUDE.md and llms.txt before writing code. Follow the
commit policy in [CONTRIBUTING.md](CONTRIBUTING.md) — Conventional Commits, and
you own your commits (no AI-attribution trailers).

## Acknowledgements

The menu button positions in `maps.py` were taken, as numbers, from the
layout data in [AutoBTD6](https://github.com/ANRAR4/AutoBTD6). No code from
that project is used.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). This project follows the
[Contributor Covenant 2.1](CODE_OF_CONDUCT.md).

## Security

See [SECURITY.md](SECURITY.md) — please report vulnerabilities privately.

## License

MIT — see [LICENSE](LICENSE).
