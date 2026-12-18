# Configuration

Everything can be set from the menu, and changes are saved at once. The same
settings live in `%APPDATA%\btd6-farm\config.json` if you prefer to edit a
file. `btd6-farm config` prints the path. Set `BTD6_FARM_HOME` to keep all
user data somewhere else.

## Settings

| Setting | Meaning |
|---------|---------|
| `strategy` | Which strategy file to play. |
| `rotation` | Towers to farm, one per match in turn. Each has `tower` and `upgrades`. |
| `xp_targets` | Unspent tower XP at which a tower leaves the rotation, e.g. `{"druid": 1500000}`. |
| `money_goal` | Monkey money balance at which the session ends: `0` for none, a number, or `"heroes"`. |
| `insta_goals` | Insta monkey counts at which the session ends, e.g. `{"total": 200, "druid": 10}`. |
| `maps` | Per map: its place in the map menu, and the `spots` and `lists` recorded on it. |
| `probes` | Recorded screen probes. |
| `keys` | Key bindings that differ from BTD6's defaults, e.g. `{"mermonkey": "o"}`. |
| `session` | `hours` per session and `daily_hours` per day. 0 means no limit. |
| `delay_scale` | Multiplies every wait. Raise it on a slow machine. |
| `mcp_port` | Serve MCP on this port whenever the menu or `run` starts. 0 is off. |
| `mcp_live_input` | Let an MCP client click and type in the game. Off by default. |

## Towers and upgrades

Towers are written `name:top-mid-bottom`, for example `druid:2-0-5`. The names
are in `src/btd6_farm/towers.py`; a single character is taken as a raw hotkey.

`keys` also takes the actions `upgrade_top`, `upgrade_middle`,
`upgrade_bottom`, `sell`, `target` and `start`. Mermonkey and Desperado have
no default hotkey in the game; bind one there and here.

The bot reads which upgrades your account has unlocked and never presses the
others. Set paths you own, or cash meant for them goes elsewhere.

## XP targets

A paragon needs a set amount of unspent tower XP. The bot cannot read what a
paragon costs, so enter the number yourself. `python -m btd6_farm.mem profile`
prints every tower's current XP, as does the forecast at session start.

## Monkey money goal

Set from menu **3**. A number ends the session once your balance reaches it.
`heroes` ends it once you can afford every hero you do not own yet; the
bot reads which heroes you own and what the others cost, so the goal shrinks
as you buy them. The bot never buys anything with monkey money itself.

The session start shows your balance, the average a match has earned, and
the matches left to the goal. The average comes from earlier won matches of
the same strategy.

## Insta monkey goals

Also set from menu **3**, as `total:200` for all insta monkeys or a tower
name and count such as `druid:10`. The session ends once every goal is met.
Insta monkeys come from collection events and achievement rewards, not from
plain wins, so this goal suits a session during a collection event. When a
reward screen appears, the bot calls you to claim it.

## Limits

Sessions stop at the session limit and at the daily limit, whichever comes
first. The bot also takes short breaks between some matches and a longer one
now and then. Limits live in the config, not in strategies, so a strategy
file cannot switch them off.

## Files

| File | What it holds |
|------|---------------|
| `config.json` | The settings above |
| `history.jsonl` | One line per finished match |
| `strategies\` | Your own strategy files |
| `screenshots\` | Screens the bot could not place |
| `mem_cache.json` | Where the game's classes were found; rebuilt after a game restart |

All of these stay on your PC. None of them belongs in the repo.
