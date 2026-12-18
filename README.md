# btd6-bot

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

Requires Windows, Python 3.11+, and BTD6 in a 16:9 window with auto start on.

```powershell
git clone https://github.com/trqlmao/btd6-bot.git
cd btd6-bot
pip install -e .
btd6-bot
```

Record the map positions and the `home` screen probe from the menu, then
choose **Start**. [Getting started](docs/getting-started.md) walks through it.

| Key | Effect |
|-----|--------|
| F10, or the mouse in the top-left screen corner | Stop now |
| F9 | Stop when this match is over |
| F8 | Pause and resume |

## Features

- **Plays the match you asked for.** Opens it from the home screen, checks
  the map, difficulty and mode in memory before playing, returns home, and
  repeats.
- **Spends like you would.** Reads real prices from the game, applies your
  monkey knowledge discounts, skips upgrades you have not unlocked, and puts
  leftover cash into whatever upgrade it still pays for.
- **Tracks progress.** Tower XP and monkey money per match and per hour,
  forecasts to XP and monkey money goals (such as every hero you do not own),
  heroes still to buy, medal progress per map, achievements nearest to done
  with their rewards, insta monkeys and powers.
- **Paragons.** Unlock progress per tower, XP targets of `tower:paragon`,
  and a degree calculator that takes its rules from the game.
- **Strategy recorder.** Play a match yourself; the bot writes it down as a
  strategy, confirmed by your cash, without sending any input.
- **Medal runs.** Plays your strategies for the medals your profile is
  missing, on any map: map locations come from the game's map list.
- **Calculators.** Round income and hero levels from the game's own rounds,
  income steps and level costs.
- **Watchdogs.** Uses your key bindings from the game and refuses to start
  on an unbound one; stops on a stuck match or repeated defeats.
- **Account safety.** Never plays on a flagged account; session, daily and
  weekly caps, optional quiet hours, rests, and a pace that varies by
  session.
- **Shares your PC.** Never takes focus; it beeps and flashes when it needs
  the game, and the menu stays usable while it runs.
- **Strategies are data.** TOML files that cannot run code, checked before a
  click is made.
- **Agent control.** A local MCP server for watching and steering the bot.

## Documentation

| Guide | Covers |
|-------|--------|
| [Getting started](docs/getting-started.md) | Install, first use, keys, commands, troubleshooting |
| [Strategies](docs/strategies.md) | The bundled strategy, writing your own, every step |
| [Configuration](docs/configuration.md) | Every setting, towers and keys, XP targets, limits, files |
| [How it works](docs/how-it-works.md) | Memory reading, prices and monkey knowledge, match checks, probes, input |
| [MCP server](docs/mcp.md) | Starting it, tools, live input, security |
| [Safety](docs/safety.md) | Terms of service, what the bot does to keep risk down |

## Structure

```
src/btd6_bot/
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
  knowledge.py  monkey knowledge effects on prices
  progress.py   heroes, medals, achievements, insta monkeys, goals
  pages.py      the account pages of the menu
  paragon.py    paragon degree rules and unlock progress
  safety.py     account flag check, caps, quiet hours, rests, tempo
  rounds.py     round income and hero levels
  recorder.py   records a strategy while you play
  mem.py        read-only game memory reader (IL2CPP classes by name)
  settings.py   config and run history in %APPDATA%\btd6-bot
  towers.py     tower names, key bindings, upgrade notation
  ui.py         terminal output and prompts (rich)
  window.py     game window position, focus, point scatter
tests/          pytest; whole matches run against a fake game
docs/           user guides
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
