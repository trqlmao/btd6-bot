# The simulator

`sim/` is a Rust program that plays rounds against a defence without the game.
`btd6_bot.rules.simulator` writes its input from the game's own tower, bloon,
round and map data. It sends nothing to the game.

Build it with `cargo build --release` in `sim/`. It runs on every processor
thread and reaches roughly 2,000 plans per second for 30 rounds of Deflation.

## How accurate it is

It is good enough to rank cheap defences on Monkey Meadow, Easy, Deflation
(rounds 31 to 60). It has not been checked widely enough to trust on other
maps or modes without a real match.

| Defence | Simulator | Real matches |
|---|---|---|
| Gwendolin + dart 0-1-4, final spots | survives 300 of 300 | 3 wins of 3, no lives lost |
| Gwendolin + dart 0-1-4, no abilities | dies in round 59 | died in round 59 |
| The same, abilities used too early | dies in round 59 once late casts are included | died in round 59 |
| The same, abilities saved from round 31 on | rarely leaks in round 49, 103 lives at worst | died in round 49 |
| Gwendolin + dart 0-3-2 | dies | died in round 47 |
| Dart 0-2-4 + dart 4-0-2 | survives 95 of 100 | 1 win of 1 |
| Dart 0-2-4 + ice 2-0-1 | survives 61 of 100 | died in round 50 |

Where it is wrong, it is wrong about close calls. Accept a defence only if it
survives every run with nudged positions and late casts, then play it for real.
On End of the Road, Hard, it was too harsh: it lost a defence well before the
round 75 in which the real one died.

## What it does not know

- Alternate projectiles (the dart's every fourth shot at 0-3-x), knockback,
  wind, lightning, acid pools and bonus damage to bloons in some states.
- Alchemist buffs, and abilities other than extra attacks and turbo.
- Cooldowns that carry over between rounds. Abilities start every round ready
  unless the plan holds them back.
- The heroes Benjamin, Etienne and Sheriff.

## What the matches taught

- Gwendolin's Heat It Up gives one pierce and lets towers pop everything. It
  adds no damage.
- Round 59 sends 50 camo leads. Firestorm after the last one has spawned pops
  them; used earlier it is wasted.
- A cast that comes a few seconds late can lose the round, so the bot looks at
  the match more often while an ability is due. It casts only while the game
  has focus.

## Next

1. Carry cooldowns over from round to round.
2. Add the missing projectiles, then check defences that use them.
3. Record lives per round in real matches and compare them automatically.
4. Move the solver scripts into the engine and keep the simulator running
   between searches.
