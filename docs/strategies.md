# Strategies

A strategy is a TOML file that says which match to open and what to do in it.
The bot plays it from the home screen, waits for the result, returns home,
and repeats.

## Using one

```powershell
btd6-bot strategies                              # list them
btd6-bot strategies --copy meadow-deflation-xp   # copy one to edit
btd6-bot run --strategy my-strategy
```

Your own files live in `%APPDATA%\btd6-bot\strategies` and win over a
bundled file with the same name. Pick the active one with menu **4 Strategy**.

## Recording one

Menu **r** records a match you play yourself. Open the match first, before
its first round, then start the recorder and play as usual with hotkeys:

- a tower hotkey and a click, confirmed by cash going down, is a placement;
- clicking a placed tower selects it, and an upgrade key that costs cash
  upgrades it;
- the sell key sells the selected tower, and the first start key starts
  the match;
- after the start, each action waits for the round it happened in.

When the match ends (or you hold F10), the strategy is saved to your folder
and each tower's position becomes a named spot on the map. The recorder never
sends input. Abilities, targeting and obstacle removal are not recorded; add
them by hand.

## Medal runs

Menu **m** plays your strategies for medals your profile does not have yet:
each match picks the next strategy whose map, difficulty and mode is missing
a medal, once per session. Strategies that farm (`$farm`) are left out, and
so are strategies whose positions are not recorded. The session ends when no
missing medal has a strategy left.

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
are in `src/btd6_bot/rules/towers.py`.

## Steps

| Step | Keys | Meaning |
|------|------|---------|
| `place` | `tower`, `exact` (optional) | Put a declared tower on its spot; `exact = true` leaves out the scatter, for farms side by side |
| `upgrade` | `tower`, `to` | Raise it to a target such as `0-3-2`; only the difference is bought |
| `buy` | `tower` | Place, then upgrade to the tower's own `upgrades` |
| `spend` | `type`, `spots`, `upgrades` | Buy copies on a spot list until the cash runs out, then put what is left into any upgrade it still pays for |
| `free` | `type`, `spots`, `chance` | Place a tower that costs nothing, on some matches |
| `start` | | Start the round on fast-forward |
| `wait` | `round`, `cash`, `seconds` or `until = "end"` | Wait inside the match |
| `target` | `tower`, `mode` or `presses` | Set a tower's targeting by name, such as `"Strong"`, or cycle it |
| `wait` | `bloon`, `count` | Wait until `count` bloons (1 if left out) of that name, such as `LeadCamo`, are on the track, or the round is over |
| `ability` | `tower`, `name`, `repeat` | Wait until the tower's ability is ready in a running round, then use it. `name` is the name in the game, such as `Turbo Charge`. With `repeat = true` the bot carries on with the next step and uses the ability whenever it is ready and the game has focus |
| `ability` | `tower`, `name`, `stop` | With `stop = true`, no longer use an ability that repeats, so it is ready when it is needed |
| `ability` | `key` | Press an ability key |
| `sell` | `tower` | Sell a tower |
| `shuffle` | `steps` | Run the listed steps in a random order |
| `remove` | `obstacle`, `cash` | Wait for the obstacle's price (and for `cash`, if given), then remove it. `obstacle` is its name in the game, such as `RemovableCarA` on Quiet Street |
| `remove` | `spot`, `confirm`, `cash` | The same by recorded spots: wait for `cash`, click the obstacle at `spot`, then the removal button at `confirm` |

Every purchase is confirmed by the cash dropping. `spend` may not sit inside a
`shuffle` with other steps that cost money, because it empties the wallet.

## New maps

The bot reads the game's map list, which gives every map's category in menu
order, and works out each map's tab, page and slot from it. Name a map in a
strategy by the game's id in snake case: `InTheLoop` is `in_the_loop`,
`EndOfTheRoad` is `end_of_the_road` (Monkey Meadow stays `monkey_meadow`).
This is a best guess at the menu; the loaded match is checked by name before
anything is played, and a wrong guess can be fixed in the map's config block
(`category`, `page`, `slot`).

## Letting the bot propose one

```powershell
btd6-bot make --strategy my-plan --difficulty hard --mode standard
```

Open the map first; Sandbox will do. The bot compares the health each round
sends with what towers can take off along the track, buys what holds the most
rounds per dollar, and puts spare cash into farms that pay back. It saves the
strategy and its spots under the name you give.

This is an estimate. Slows, buffs, abilities and heroes are left out, and so
are towers that need aiming or have no hotkey in the game. Test the result in Sandbox before playing it.

`solve` does the rounds of making, testing and improving by itself:

```powershell
btd6-bot solve --strategy my-plan --map end_of_the_road --difficulty hard
```

After each test it plans more strength for the rounds that leaked, up to
`--passes` times (5 by default), and keeps the best attempt. It leaves a
Sandbox match that is open, but no other. On Hard one pass can take half an
hour or more.

## Testing a strategy in Sandbox

```powershell
btd6-bot test --strategy my-strategy --rounds 20-40
```

The bot opens the strategy's map in Sandbox, builds what the strategy has by
each round, sends the round and reports the lives lost. Sandbox must be
unlocked for the map on that difficulty.

Only the defence is tested. Sandbox has cash to spare, so the test does not
say whether the strategy could afford its towers in time. `wait` for a round
decides what stands when; what follows a `wait` for cash is built at once.
`spend` and `free` are left out.

`btd6-bot budget --strategy my-strategy` checks the other half. It walks
through the steps with the cash each round pays and names what the strategy
could not buy when its turn came. Starting cash, rounds, prices and sell value
of the mode are the game's own. Banana farms count with every banana picked
up, villages with the towers in their reach, sold towers with what they bring
back, and obstacles once their map was open. What a bank holds is not counted.
BTD6 has to be running.

## What is tested

Only the bundled strategy has been played in the game. The `wait` and
`target` steps have run in real matches of a test strategy. `remove` and
`ability` have been tried one step at a time in the game, `ability` in Sandbox
and without `repeat`. The `sell` step is only covered by tests against a fake
game.
