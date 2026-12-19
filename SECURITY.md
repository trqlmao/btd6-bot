# Security Policy

## Reporting a vulnerability

**Do not open a public issue for a security vulnerability.** Report it privately
via [trqlmao's private security advisory](https://github.com/trqlmao/btd6-bot/security/advisories/new)
for this repository. Conduct reports go the same way; mark them as such.

## What counts as a vulnerability here

- A way for a crafted strategy file, `config.json`, history file, or
  command-line argument to make the bot run code or act outside the game window.
- A way to reach the local MCP server from another site or machine, or to make
  it send input without the user's opt-in.
- The bot sending clicks or key presses to a window other than the game.
- The memory reader writing to, or injecting into, the game process.
- A dependency CVE that affects users of this project at run time.

## What is *not* a security issue here

- The game detecting, flagging, or banning an account that uses the bot. That
  is a documented risk; see [DISCLAIMER.md](DISCLAIMER.md).
- The bot breaking after a game update. Open a regular issue.
- Issues in Bloons TD 6 itself. Report those to Ninja Kiwi.

## Disclosure handling

We aim to acknowledge a report within **7 days** and ship a fix within **30 days**
for confirmed vulnerabilities. Severe issues move faster. Once fixed, the
advisory is published with credit to the reporter unless they prefer otherwise.

## Supported versions

Only the latest minor release receives security fixes unless stated otherwise.

| Version | Supported |
|---------|-----------|
| latest  | :white_check_mark: |
| older   | :x: |
