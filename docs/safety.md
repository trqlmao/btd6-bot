# Safety

## The rules

Automating play breaks Ninja Kiwi's terms of service. An account that runs a
bot can be flagged or banned, and nobody outside Ninja Kiwi knows what they
check. Using this bot is your decision and your risk. See
[DISCLAIMER.md](../DISCLAIMER.md).

## What the bot does to keep risk down

- **Read-only memory.** The bot never writes to the game or injects into it.
  It is not a mod.
- **Single-player only.** There is no route into multiplayer, races, bosses,
  or any competitive mode, and none should be added.
- **Human-like input.** Mouse paths, click points, timing and order all vary.
  This hides nothing from someone who looks at the account's statistics.
- **Account flag check.** The game keeps a hacker flag on the player
  (`Player.IsFlagged`; on screen, two leaves on the settings button). The bot
  reads it before every match. It never plays on a flagged account, and a
  flag that appears mid-session stops it.
- **Limits.** Session, daily and weekly hour caps, an optional match cap and
  optional quiet hours. The daily cap moves a little each day. See
  [configuration.md](configuration.md#limits).
- **Rests and pace.** A rest of 8 to 20 minutes after every 60 to 100
  minutes of play, short breaks between some matches, a different tempo each
  session, and waits that lengthen as a session goes on.
- **No blind clicks.** On a screen it cannot account for, the bot stops and
  asks you, instead of guessing.

## What a flag means

From community sources, not Ninja Kiwi directly: a flagged account is kept
out of competitive events and leaderboards and matched only with other
flagged players in co-op. It is not a ban, and Ninja Kiwi support can remove
it on request. Ninja Kiwi has published no list of what triggers a flag, and
nothing about automation in single-player.

## What the bot will not do

It does not hide from or interfere with the game's checks. No memory
writes, no patches, no anticheat bypasses, no spoofed input drivers. Those
would make a bot more detectable and more against the terms, not less, and
they are the tools used to cheat online.

## What lowers risk most

Volume and repetition stand out more than cursor paths. Short sessions,
manual play in between, and stopping once you have the XP you need matter
more than any randomisation.

## Your PC

- The bot needs the game focused to click, and never takes focus itself.
- Before every click it checks the cursor is still where it put it. If you
  moved the mouse, it waits for your hand to rest and aims again.
- F7 (do not disturb) keeps it quiet and hands-off while you use the PC.
- F10, or the mouse in the top-left screen corner, stops it at once.
- The MCP server listens on 127.0.0.1 only, without a password. See
  [mcp.md](mcp.md).
