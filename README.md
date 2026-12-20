# btd6-bot

Farms tower XP in Bloons TD 6 while you're away. You write a strategy as a
small TOML file, and the bot plays that match on repeat with your real mouse
and keyboard. Windows only.

**This can get your account flagged or banned.** Botting breaks Ninja Kiwi's
terms of service. This is a fan project with no connection to them. Read the
[disclaimer](DISCLAIMER.md) first.

![Repobeats analytics](https://repobeats.axiom.co/api/embed/f415a20b821ba9c6b6d8fbc4fbc62f86252d2cc8.svg "Repobeats analytics image")

## Quickstart

You need Windows 10 or 11, Python 3.11+, and BTD6 in a 16:9 window with auto
start on.

```powershell
git clone https://github.com/trqlmao/btd6-bot.git
cd btd6-bot
pip install -e .
btd6-bot
```

The first run needs a few positions recorded from the menu.
[Getting started](docs/getting-started.md) walks you through it.

| Key | Effect |
|-----|--------|
| F10, or the mouse in the top-left screen corner | Stop now |
| F9 | Stop after this match |
| F8 | Pause or resume |

## How it works

The bundled strategy plays Monkey Meadow on Easy, Deflation. It buys two
towers that win the map, spends the rest on the tower you're leveling, and
starts the round. The next match levels the next tower in your rotation.

The bot reads cash, prices, towers and menus from the game's memory to check
each click. It never writes to that memory.

The game has to stay focused for the bot to click. If you tab out, it beeps
and waits for you.

## What else it does

- Stops at XP, monkey money or insta monkey goals.
- Plays your strategies for the medals you're missing.
- Records a strategy while you play a match yourself.
- Shows your heroes, medals, achievements and paragon progress.
- Limits hours per session, day and week, and won't play on a flagged account.
- Lets an AI agent watch and steer it through a local [MCP server](docs/mcp.md).

It only plays single-player.

## Docs

[Getting started](docs/getting-started.md) ·
[Simulator](docs/simulator.md) ·
[Strategies](docs/strategies.md) ·
[Configuration](docs/configuration.md) ·
[How it works](docs/how-it-works.md) ·
[MCP server](docs/mcp.md) ·
[Safety](docs/safety.md) ·
[Changelog](CHANGELOG.md)

## For AI agents

Load [CLAUDE.md](CLAUDE.md) and [llms.txt](llms.txt) before writing code.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the
[code of conduct](CODE_OF_CONDUCT.md). Report security problems
[privately](SECURITY.md).

Menu button positions come from the layout data in
[AutoBTD6](https://github.com/ANRAR4/AutoBTD6). No code from it is used.

[MIT](LICENSE)
