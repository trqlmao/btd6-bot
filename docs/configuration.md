# Configuration

Everything can be set from the menu, and changes are saved at once. The same
settings live in `%APPDATA%\btd6-bot\config.json` if you prefer to edit a
file. `btd6-bot config` prints the path. Set `BTD6_BOT_HOME` to keep all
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
| `keys` | Fallback key bindings, used only where the game's own cannot be read. |
| `session` | `hours` per session and `daily_hours` per day. 0 means no limit. |
| `overwrite_saves` | Replace a save on the strategy's map that has another difficulty or mode without asking. Off by default: the bot asks you. A save of the run the bot plays is always replaced. |
| `sound` | Beep when the bot needs you. Off is silent; the taskbar still flashes. On by default. |
| `idle_moves` | Let the cursor move now and then while the rounds run. On by default. The bot leaves the mouse alone while you are tabbed out or using it, and takes it up again once it has lain still for 15 seconds in the game. |
| `collect_bananas` | Pick up bananas with the cursor while the rounds run, before they run out. On by default, on the same terms as `idle_moves`: never while you are tabbed out or using the mouse. |
| `tab_out` | Alt+tab back to your previous window once the round is running. Off by default, so the game stays focused and matches follow on while you are away. Also menu **t**; applies from the next match. |
| `screenshots` | Keep a picture of the game window when something goes wrong. Off by default. |
| `delay_scale` | Multiplies every wait. Raise it on a slow machine. |
| `mcp_port` | Serve MCP on this port whenever the menu or `run` starts. 0 is off. |
| `mcp_live_input` | Let an MCP client click and type in the game. Off by default. |

## Towers and upgrades

Towers are written `name:top-mid-bottom`, for example `druid:2-0-5`. The names
are in `src/btd6_bot/rules/towers.py`; a single character is taken as a raw hotkey.

The bot reads your key bindings from the game, so a rebound key just works.
A session refuses to start when a key its strategy needs is unbound or needs
a modifier (Mermonkey has no default binding); bind it in the game's
settings. `keys` in config.json only fills in when the game's bindings cannot
be read.

The bot reads which upgrades your account has unlocked and never presses the
others. Set paths you own, or cash meant for them goes elsewhere.

## XP targets

A tower leaves the rotation once it has its target in unspent tower XP.
Enter a number, or `paragon` for the XP that unlocks the tower's paragon,
read from the game:

```
druid:paragon engineer:paragon ace:1000000
```

A `paragon` target counts as reached once the paragon is unlocked. The
Paragons page of the account view (menu 9, then r) lists each paragon's
unlock XP and how much is still missing.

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
first. The daily limit moves by up to 20% from day to day. Limits live in the
config, not in strategies, so a strategy file cannot switch them off.

The `safety` block adds more; anything left out keeps its default:

```json
"safety": {
  "stop_if_flagged": true,
  "weekly_hours": 30,
  "daily_jitter": 0.2,
  "quiet_hours": [2, 9],
  "rest_after": [60, 100],
  "rest_for": [8, 20],
  "daily_matches": 0,
  "tempo": [0.9, 1.15],
  "fatigue": 0.15
}
```

| Key | Meaning |
|-----|---------|
| `stop_if_flagged` | Never play on an account the game marks as flagged |
| `weekly_hours` | Hours over the last 7 days; 0 is no limit |
| `daily_jitter` | How far the daily limit moves each day (0.2 is 20%) |
| `quiet_hours` | `[from, to]` local hours when no match starts; `[]` is off (the default) |
| `rest_after`, `rest_for` | Minutes of play before a rest, and the rest's length |
| `daily_matches` | Matches per day; 0 is no limit |
| `tempo` | Each session's speed, as a multiplier on every wait |
| `fatigue` | How much slower waits get by two hours into a session |

The Account safety page (menu 9, then s) shows the flag, today's and this
week's play against the limits, and whether a match may start now.

## Files

| File | What it holds |
|------|---------------|
| `config.json` | The settings above |
| `history.jsonl` | One line per finished match |
| `strategies\` | Your own strategy files |
| `screenshots\` | Screens the bot could not place |
| `game_data.json` | Game data read from memory (maps, rounds, where classes are); kept per game build |

All of these stay on your PC. None of them belongs in the repo.
