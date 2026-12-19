# Contributing to btd6-bot

Thanks for considering a contribution. Bug reports, feature requests, docs
improvements, and pull requests are welcome.

## Quick start

Windows and Python 3.11+ are required; the package uses Win32 APIs.

```powershell
git clone https://github.com/trqlmao/btd6-bot.git
cd btd6-bot
pip install -e ".[dev]"
ruff format --check .
ruff check .
pytest
```

The tests do not need the game: the buying logic runs against a fake one.

## Ways to contribute

| Kind | Process |
|------|---------|
| Bug report | Open an issue using the *Bug report* template. |
| Feature request | Open a *Feature request* issue describing the problem + approach. |
| Security vulnerability | **Do not open a public issue.** See [SECURITY.md](SECURITY.md). |
| Pull request | Fork, branch off the default branch, open a PR. See below. |

## Pull request workflow

1. **Discuss first** for anything beyond a typo or one-line fix — open an issue
   describing the problem and your proposed approach.
2. **Fork** and create a branch: `feat/short-description` or `fix/short-description`.
3. **Write or update tests** for any behavior change. A new feature or bug fix
   lands with its test in the same PR. `tests/test_runner.py` shows how to test
   bot behavior without the game.
4. **Format + lint** with `ruff format .` and `ruff check .`. CI rejects
   misformatted code.
5. **Green CI locally** before pushing.
6. **Commit messages** follow [Conventional Commits](https://www.conventionalcommits.org/)
   (see below).
7. **PR description**: explain *why*, not just *what*. Link the issue (`Fixes #123`).
8. **One concern per PR** when reasonable.

### Checking in the game

The tests cannot press a real button. After a change to input, navigation or
a step, play one match with the bundled strategy and confirm:

- the match loads from the home screen, also with a leftover save;
- every tower lands on its spot and the cash ends near zero;
- the round starts on fast-forward, and the bot tabs out only with `tab_out` on;
- the bot returns to the home screen after the win and starts the next match;
- F9 ends the session after the match, F8 pauses, F10 stops at once.

Say in the PR which of these you checked.

## Commit messages

Every commit subject **must** follow Conventional Commits:

```
<type>(<optional scope>): <imperative summary, lowercase, no period>

<optional body — wrap at ~72 chars — explain the why>

<optional Fixes #123 or BREAKING CHANGE: ... footer>
```

### Accepted types

`feat`, `fix`, `docs`, `style`, `fmt`, `refactor`, `perf`, `test`, `build`,
`ci`, `chore`, `revert`.

### Hard rules

- Subject under ~72 chars; body wrapped at ~72 chars per line.
- Lowercase after the colon (`feat: add foo`, not `feat: Add foo`).
- No trailing period in the subject; imperative mood (`add`, not `added`).
- One logical change per commit; split if multiple types fit.
- Breaking changes add `!` after the type/scope and a `BREAKING CHANGE:` footer.
- **You own every commit, including code an AI wrote.** Do **not** add a
  `Co-Authored-By: Claude …` (or any AI-attribution) trailer. AI assistance is a
  tool, not a co-author — you are accountable for the code you ship.

## Coding conventions

Ruff enforces formatting, import order and docstrings (config in
`pyproject.toml`). Beyond that:

- Every public module, class and function has a docstring that says what it
  does; comments explain why, not what.
- Tunable numbers are named constants at the top of their module.
- All game input goes through `human/inputs.py`, which refuses to act unless the
  game is focused. See [CLAUDE.md](CLAUDE.md) for the rest of the patterns.

## Code of Conduct

This project follows the [Contributor Covenant 2.1](CODE_OF_CONDUCT.md). By
participating, you agree to abide by it.

## License

By contributing, you agree that your contributions are licensed under the
project's [LICENSE](LICENSE).
