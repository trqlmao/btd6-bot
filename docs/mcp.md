# MCP server

An agent can watch and steer the bot through a local
[MCP](https://modelcontextprotocol.io) server that runs inside the bot.

## Starting it

```powershell
pip install -e ".[mcp]"
btd6-bot --mcp            # menu, plus MCP on http://127.0.0.1:8765/mcp
btd6-bot mcp              # MCP on stdin/stdout, started by the agent's client
```

For Claude Code, with the menu running:

```powershell
claude mcp add --transport http btd6 http://127.0.0.1:8765/mcp
```

Set `mcp_port` in the config to start the server with every menu or `run`.

## Tools

| Tools | What they do |
|-------|--------------|
| `status`, `game_state`, `tower_xp`, `prices`, `account`, `paragons`, `paragon_degree`, `safety_status`, `round_income`, `round_needs`, `hero_levels`, `tower_costs`, `tower_damage`, `spend_plan`, `strategy_results`, `strategy_budget`, `make_strategy`, `live_match`, `match_towers`, `match_abilities`, `map_ground`, `farm_spots`, `check_spot`, `screenshot` | Read only; never send input |
| `start_session`, `pause_session`, `resume_session`, `finish_after_match`, `stop_session` | Run the farming loop |
| `set_rotation`, `set_xp_targets`, `set_limits` | Change what is farmed |
| `list_strategies`, `read_strategy`, `write_strategy`, `use_strategy` | Manage strategies |
| `call_user` | Beep and flash until you tab into the game |
| `place_tower`, `upgrade_tower`, `sell_tower`, `set_targeting`, `use_ability`, `remove_obstacle`, `click`, `press_key` | Act in the game directly |

`prices` gives the match's price list before monkey knowledge. `account`
gives monkey money, rank, game settings, owned and missing heroes with prices,
medal progress, solo achievements (ready to claim and nearest, with rewards),
insta monkeys, powers, insta goals left, each knowledge effect, and the
account flag. `paragons` gives unlock progress per tower and the game's
degree rules; `paragon_degree` computes a paragon's power and degree;
`safety_status` gives the flag, the safety rules and whether a match may
start now.

In a match, `map_ground` lists the obstacles with their prices, `farm_spots`
gives positions for a grid of farms, and `check_spot` says whether a tower fits
somewhere and how much track it sees. `match_abilities` gives the tower ids and
names that `use_ability` takes.

## Live input is off by default

The last group of tools sends input to the game. An agent that clicks while
you play by hand ruins your match, so you switch it on yourself, with
`--live` or `"mcp_live_input": true`. Even then those tools:

- only press game keys,
- only click inside the game window,
- only act while the game is focused,
- never act while a session is driving, in this terminal or another.

## Security

The server listens on 127.0.0.1 only and has no password. Any program on this
PC can reach it while it runs. Do not forward the port.
