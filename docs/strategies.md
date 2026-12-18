# Strategies

A strategy is a TOML file that says which match to open and what to do in it.
The bot plays it from the home screen, waits for the result, returns home,
and repeats.

## Using one

```powershell
btd6-farm strategies                              # list them
btd6-farm strategies --copy meadow-deflation-xp   # copy one to edit
btd6-farm run --strategy my-strategy
```

Your own files live in `%APPDATA%\btd6-farm\strategies` and win over a
bundled file with the same name. Pick the active one with menu **4 Strategy**.

Loading a strategy only reads data, so a file from someone else cannot run
code. A strategy with a mistake is refused with the reason before anything is
clicked.

## The bundled strategy

`meadow-deflation-xp` farms tower XP on Monkey Meadow, Easy, Deflation.

Tower XP is shared out by the cash spent on each tower type, and Deflation
gives a fixed pile of cash with no income. So one match is:

1. Buy a 0-3-2 wizard and a 3-0-1 ninja, which win the map alone.
2. Spend everything else on the tower being farmed.
3. Sometimes place the free glue gunner from monkey knowledge.
4. Start the round on fast-forward.

The farmed tower changes every match, in turn through the rotation. A tower
leaves the rotation once it reaches its XP target.

## Writing one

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

Towers are written `name:top-mid-bottom`, for example `druid:2-0-5`. The names
are in `src/btd6_farm/towers.py`.

## Steps

| Step | Keys | Meaning |
|------|------|---------|
| `place` | `tower` | Put a declared tower on its spot |
| `upgrade` | `tower`, `to` | Raise it to a target such as `0-3-2`; only the difference is bought |
| `buy` | `tower` | Place, then upgrade to the tower's own `upgrades` |
| `spend` | `type`, `spots`, `upgrades` | Buy copies on a spot list until the cash runs out, then put what is left into any upgrade it still pays for |
| `free` | `type`, `spots`, `chance` | Place a tower that costs nothing, on some matches |
| `start` | | Start the round on fast-forward |
| `wait` | `round`, `cash`, `seconds` or `until = "end"` | Wait inside the match |
| `target` | `tower`, `presses` | Cycle a tower's targeting |
| `ability` | `key` | Press an ability key |
| `sell` | `tower` | Sell a tower |
| `shuffle` | `steps` | Run the listed steps in a random order |

Every purchase is confirmed by the cash dropping. `spend` may not sit inside a
`shuffle` with other steps that cost money, because it empties the wallet.

## New maps

A map the bot does not know is added the first time you record positions for
it. You give its category, page and slot in the map menu. If the game names
the map differently, the wrong-match message shows the game's name; put it in
the map's config block as `"game_name"`.

## What is tested

Only the bundled strategy has been played in the game. The `wait`, `target`,
`ability` and `sell` steps are covered by tests against a fake game, not yet
by a real match.
