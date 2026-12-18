# CLAUDE.md — Working in btd6-farm

The AI-integration / AI-contribution guide for this repo. Goal: give an assistant
enough context to write correct code on the first try. For a structured index of
every file, also load [llms.txt](llms.txt).

## What this is

A Windows-only Python bot that farms tower XP in Bloons TD 6 by looping one
map and mode (Monkey Meadow, Easy, Deflation). It drives the real mouse and
keyboard through Win32, and reads match state from the game's memory without
writing to it. Entry point: `btd6_farm.cli:main` (the `btd6-farm` command, or
`python -m btd6_farm`).

## The 30-second mental model

```
cli.py ── menu / commands ──> settings.py  (config.json in %APPDATA%\btd6-farm)
   │
   └─> bot.Bot(cfg, game).farm(plan)
          per match:  enter_match -> set_up_towers -> start_round
                      -> wait_for_end -> go_home
          │
          ├─ inputs.py   every click / key press; refuses to act unless
          │              BTD6 is focused, and calls the user instead
          ├─ layout.py   where menu buttons are (fractions of the window)
          ├─ window.py   window rect, focus, point scatter
          └─ mem.Game    .state() -> {cash, health, round, won, lost, popup}
                         or None when no match is loaded
```

Positions are never pixels. A point is `{"fx", "fy"}`, fractions of the game
window's client area, optionally with `"spread"` (click scatter as a share of
window height). `window.to_screen` converts at the moment of use.

## The patterns that matter

- **Cash is the only feedback on a purchase.** `Bot.place` and `Bot.upgrade`
  read cash before and after; no change means the action did not happen
  (invalid spot, locked upgrade, or too little cash).

  ```python
  before = self.cash()
  inputs.press(towers.key(tower))
  inputs.click(target, CLICK_DELAY, spread=0)
  if self.cash_after(before) != before:
      ...  # placed
  ```

- **All input goes through `inputs`.** `click`, `press` and `tap` call
  `call_user` first, which blocks until BTD6 is focused. Never call
  `pyautogui` or `keyboard` directly from `bot.py`.
- **Never take focus, never move the mouse while unfocused.** The user works
  on the same PC. `inputs.idle` only moves the cursor when the game is focused,
  and `Bot.wait_for_end` does not move it at all.
- **Memory offsets are resolved by name.** `mem.Game._resolve` walks live
  objects and looks fields up in the IL2CPP runtime (`Process.fields`). Do not
  hardcode a field offset; add the field name to the walk.
- **`game.state() is None` means "not in a match".** It is how the bot knows a
  match has loaded and that it is back on the home screen.
- **Tunable numbers are module constants** at the top of `bot.py`, `inputs.py`
  and `layout.py`. User choices belong in `settings.DEFAULTS`, not constants.

## Pitfalls to avoid

- Don't write to the game process or inject into it. `mem.py` opens the
  process with read and query rights only; keep it that way.
- Don't add a fixed sleep where a `game.state()` check can tell you the same.
- Don't make clicks exact by default. Button clicks scatter by the button's
  `spread`; only tower placement retries fall back to the exact spot.
- Don't import Win32-only modules (`window`, `inputs`, `mem`) in code that
  must run elsewhere. The whole package is Windows-only and CI runs on
  `windows-latest`.
- Don't test against the real game. `tests/test_bot.py` shows the pattern: a
  `FakeGame` that reacts to patched `inputs.press` / `inputs.click`.
- Don't put user data in the repo. Config, history and the memory cache live
  under `settings.home()`.

## Conventions

- Format and lint: `ruff format .` and `ruff check .` (config in
  `pyproject.toml`; docstrings are required on everything public).
- Tests: `pytest`. Every behavior change ships with a test (see CONTRIBUTING.md).
- Commits: Conventional Commits. **You own your commits, including code an AI
  wrote — no AI-attribution trailers.**

## Pointers

- [README.md](README.md), [llms.txt](llms.txt), [CHANGELOG.md](CHANGELOG.md),
  [DISCLAIMER.md](DISCLAIMER.md)
