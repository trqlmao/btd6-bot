# btd6-farm

> A Windows bot that farms tower XP in Bloons TD 6 by looping Monkey Meadow on
> Deflation. Pure Python; it drives the real mouse and keyboard and reads match
> state (cash, round, win/loss) from the game's memory, read-only.

**Unofficial.** Not affiliated with or endorsed by Ninja Kiwi. Automating play
breaks the game's terms of service and can get an account flagged or banned.
Read [DISCLAIMER.md](DISCLAIMER.md) before using it.

## What this is

Tower XP in BTD6 is shared out by the cash spent on each tower type. On
Deflation you start with a fixed pile of cash and no income, so one match is:
buy the towers that win the map, spend everything else on the tower you want
XP for, start the round, wait. This bot repeats that:

1. From the home screen, opens Monkey Meadow, Easy, Deflation.
2. Buys your support towers at the spots you recorded.
3. Spends the remaining cash on the farmed tower, across your farm spots.
4. Starts the round on fast-forward and gives you the PC back.
5. When the match ends, returns to the home screen and starts again with the
   next tower in the rotation.

It needs the mouse and the game window only while it is buying and resetting.
It never takes focus: it beeps and flashes
the taskbar button when it needs you to tab into the game, and it tabs back
out when the round is running.

## What this is not

- Not a mod. Nothing is injected into the game and nothing is written to its
  memory; the memory access is read-only.
- Not a background bot. Windows input goes to the focused window, so the game
  must be focused whenever the bot clicks.
- Not general. It plays one map and mode. Other maps need new menu positions
  in `layout.py`.
- Not undetectable. Input timing, cursor paths and click positions are
  randomised, but nobody outside Ninja Kiwi knows what they look at.

## Quickstart

Requires Windows, Python 3.11+, and BTD6 in a 16:9 window with default hotkeys.

```powershell
git clone https://github.com/trqlmao/btd6-farm.git
cd btd6-farm
pip install -e .
btd6-farm
```

`.\farm.ps1` does the same as `btd6-farm` without installing the command.

First use, from the menu:

1. Start any Monkey Meadow match yourself.
2. Choose **Record positions** and follow the prompts: hover a spot in the
   game, press F8. Press F9 to end the list of farm spots.
3. Leave the match, go to the BTD6 home screen.
4. Choose **Start farming**.

Hold **F10**, or push the mouse into the top-left corner of the screen, to stop.
Hold **F9** to stop once the current match is over, which leaves no saved game behind.

The first start after each game launch scans the game's memory for about two
minutes. After that it is instant until the game restarts.

## Configuration

Everything is set from the menu and saved at once. The same settings live in
`%APPDATA%\btd6-farm\config.json` if you prefer to edit a file
(`btd6-farm config` prints the path). Set `BTD6_FARM_HOME` to keep them
somewhere else.

| Setting | Meaning |
|---------|---------|
| `rotation` | Towers to farm, one per match in turn. `tower` + `upgrades`. |
| `support` | Towers bought every match, each with its own `spot`. |
| `extras` | Free towers (such as a free glue gunner) placed on some matches. `chance` is 0-1. |
| `farm_spots` | Where farmed towers may go. Used in random order. |
| `safe` | Empty map, clicked to deselect and dismiss popups. |
| `session` | `hours` per session and `daily_hours` per day. 0 means no limit. |

Towers are written `name:top-mid-bottom`, for example `druid:2-0-5`. The names
are in `towers.py`; a single character is taken as a raw hotkey, for rebound
keys or towers the list does not know.

Upgrades the account has not unlocked are skipped by the game, so set paths
you actually own or the cash stays unspent.

Without the menu:

```powershell
btd6-farm run --hours 1
btd6-farm run --runs 10 --towers "druid:2-0-5 ace:2-0-5"
btd6-farm calibrate
```

## Structure

```
src/btd6_farm/
  cli.py        menu and commands
  bot.py        buying, match flow, session limits
  calibrate.py  recording map positions
  inputs.py     mouse and keyboard motion, tab-in alert, idle cursor behaviour
  layout.py     menu button positions and the route through the menus
  mem.py        read-only game memory reader (IL2CPP classes by name)
  settings.py   config and run history in %APPDATA%\btd6-farm
  towers.py     tower names, hotkeys, upgrade notation
  ui.py         coloured output and prompts
  window.py     game window position, focus, point scatter
tests/          pytest; the buying logic runs against a fake game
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

The menu button positions in `layout.py` were taken, as numbers, from the
layout data in [AutoBTD6](https://github.com/ANRAR4/AutoBTD6). No code from
that project is used.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). This project follows the
[Contributor Covenant 2.1](CODE_OF_CONDUCT.md).

## Security

See [SECURITY.md](SECURITY.md) — please report vulnerabilities privately.

## License

MIT — see [LICENSE](LICENSE).
