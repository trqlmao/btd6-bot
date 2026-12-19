# Getting started

This guide takes you from nothing to a running session.

## What you need

- Windows 10 or 11.
- Python 3.11 or newer.
- Bloons TD 6 from Steam, in a **16:9 window**. Windowed or borderless both
  work; minimised does not.
- In the game's escape menu (inside any match), **auto start** must be on.
  The bot checks this and refuses to start without it.

## Install

```powershell
git clone https://github.com/trqlmao/btd6-bot.git
cd btd6-bot
pip install -e .
btd6-bot
```

`.\bot.ps1` does the same as `btd6-bot` without installing the command.
Add the MCP server with `pip install -e ".[mcp]"` (see [mcp.md](mcp.md)).

If BTD6 runs as administrator, run the terminal as administrator as well, or
the memory reader cannot open the game.

## First use

The menu opens with a status panel. Anything missing shows in yellow.

1. In BTD6, start a match yourself on the strategy's map. For the bundled
   strategy that is Monkey Meadow.
2. In the menu, choose **5 Positions** and follow the prompts. Hover a spot
   in the game and press **F8** to record it. Press **F9** to end a list of
   spots.
   - Record the support tower spots exactly where you want them.
   - Farm spots are used in random order. Leave room between them so any
     tower size fits; 6 to 10 is enough.
   - The safe spot is empty map the bot clicks to deselect. Pick an area with
     room around it.
3. Leave the match and go to the BTD6 home screen.
4. Choose **6 Screen probes**, then `home`. Point at the Play button and one
   other fixed button. A session does not start without this probe.
5. Choose **2 Towers to farm** and **3 XP targets** if the defaults do not
   suit you.
6. Choose **1 Start**.

The first start after each game launch looks up the game's classes, which
takes about a second.

## While it runs

The bot beeps and flashes the BTD6 taskbar button when it needs the game
window: at the start of a match and when a match ends. Tab in; it does the
rest. Leave the game focused and you can walk away: matches follow on by
themselves. To use the PC meanwhile, turn on **Tab out** (menu **t**): the bot
then switches back to your previous window once the round is running, and
calls you for the next match. It never takes focus by itself and never moves
the mouse while you are in another window.

| Key | Effect |
|-----|--------|
| F10, or the mouse in the top-left screen corner | Stop now |
| F9 | Stop when this match is over; no saved game is left behind |
| F8 | Pause and resume |

The menu stays usable while a session runs. You can pause, finish after the
match, stop, and change the towers, XP targets and limits. Changes apply from
the next match. Recording positions and probes is hidden while running,
because F8 and F9 would pause or end the session.

At session start the bot prints each tower's XP, what a match has been
yielding, how many matches remain to the target, and your monkey money with
its goal.

Menu **9** opens your account: an overview, then one page each for heroes
(owned, and the rest with prices), medals (the maps closest to every medal),
achievements (ready to claim, and the nearest with their rewards), insta
monkeys, powers, and the monkey knowledge the bot accounts for. Each page
stays until you press Enter. Menu **8** shows
statistics, including monkey money and tower XP per hour.

## Commands without the menu

```powershell
btd6-bot run --hours 1
btd6-bot run --runs 10 --towers "druid:2-0-5 ace:2-0-5"
btd6-bot calibrate      # record positions
btd6-bot screens        # record screen probes
btd6-bot stats          # what the bot has done
btd6-bot live           # damage, income and XP of the match you are playing
btd6-bot timings        # where the time of the last matches went
btd6-bot results        # how well each strategy did
btd6-bot make --strategy my-plan  # propose a strategy for the open map
btd6-bot solve --strategy my-plan --map quiet_street  # make, test and improve it
btd6-bot budget         # whether it can pay for its steps in time
btd6-bot test --rounds 20-40   # send these rounds at your strategy in Sandbox
btd6-bot account        # every account page in a row
btd6-bot config         # settings and where they are stored
```

## When something goes wrong

| What you see | What to do |
|--------------|------------|
| `Cannot read the game` | Start BTD6 first. If it runs as administrator, run the terminal as administrator too. |
| `Auto start is off` | Turn it on in a match's escape menu. |
| `Record positions first` | Do step 2 of First use. |
| `wrong match` and a screenshot path | A menu click was swallowed. Go back to the home screen when the bot asks. A second failure ends the session. |
| The bot asks you to tab in on a screen it does not know | Look at the screenshot in `%APPDATA%\btd6-bot\screenshots`, get the game back to the home screen, and tab in. |
| Towers land in the wrong place | Record positions again. The window must stay 16:9; its size may change. |
