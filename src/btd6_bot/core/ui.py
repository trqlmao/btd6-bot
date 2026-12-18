"""Terminal output and prompts, drawn with rich.

Every screen of the CLI goes through these functions, so the look is
decided here: log lines with a time and a symbol, panels for status, and
tables for numbers. Text passed in is never read as rich markup; only
`paint` adds style, so a "[F8]" in a message prints as written.
"""

import os
import time

from rich.box import ROUNDED, SIMPLE_HEAD
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

THEME = Theme({
    "time": "grey50",
    "dim": "grey58",
    "accent": "bold cyan",
    "key": "bold cyan",
    "good": "green",
    "bad": "bold red",
    "warn": "yellow",
    "ask": "bold magenta",
    "label": "grey70",
    "title": "bold white",
})  # fmt: skip

# The file is looked up on every print, so a test capturing stdout sees the output.
console = Console(theme=THEME, highlight=False, no_color="NO_COLOR" in os.environ)


def log_to_stderr():
    """Send log lines to stderr, for when stdout carries a protocol."""
    global console
    console = Console(theme=THEME, highlight=False, stderr=True, no_color="NO_COLOR" in os.environ)


def paint(text, *styles):
    """Return `text` as markup in the given styles, for building up a line."""
    text = escape(str(text))
    style = " ".join(styles)
    return f"[{style}]{text}[/]" if style else text


def say(text="", indent=2):
    """Print a plain line (markup from `paint` allowed), indented under a heading."""
    console.print(" " * indent + text if text else "")


# -- log lines ------------------------------------------------------------------

MARKS = {
    "info": ("•", "dim", ""),
    "detail": (" ", "dim", "dim"),
    "ok": ("✓", "good", "good"),
    "warn": ("!", "warn", "warn"),
    "error": ("✗", "bad", "bad"),
    "alert": ("›", "ask", "ask"),
}


def log(text, kind="info"):
    """Print a line with the time, a symbol for `kind`, and the text."""
    mark, mark_style, text_style = MARKS[kind]
    line = Text.assemble((time.strftime("%H:%M:%S"), "time"), " ", (mark, mark_style), " ", (str(text), text_style))
    console.print(line)


def info(text):
    """Log a neutral progress line."""
    log(text, "info")


def detail(text):
    """Log a low-importance line."""
    log(text, "detail")


def ok(text):
    """Log a success."""
    log(text, "ok")


def warn(text):
    """Log something the user should know about."""
    log(text, "warn")


def error(text):
    """Log a failure."""
    log(text, "error")


def alert(text):
    """Log a request for the user to act."""
    log(text, "alert")


# -- blocks -----------------------------------------------------------------------


def hours(seconds, of=None):
    """Return seconds as "1.5 h", or "1.5 h of 6.0 h" with a limit `of` in hours."""
    text = f"{seconds / 3600:.1f} h"
    return f"{text} of {of:g} h" if of else text


def heading(text):
    """Print a section heading with a rule under it."""
    console.print()
    console.rule(Text(str(text), "accent"), align="left", style="grey30")


def _grid(pairs):
    """Return a two-column label/value grid; values may hold `paint` markup."""
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="label", no_wrap=True)
    grid.add_column()
    for label, value in pairs:
        grid.add_row(escape(str(label)), str(value))
    return grid


def rows(pairs):
    """Print aligned label/value lines."""
    if pairs:
        console.print(_grid(pairs))


def panel(title, pairs, subtitle=None):
    """Print label/value lines inside a rounded box with a title."""
    console.print(
        Panel(
            _grid(pairs),
            title=Text(f" {title} ", "title"),
            title_align="left",
            subtitle=Text(f" {subtitle} ", "dim") if subtitle else None,
            subtitle_align="right",
            border_style="grey35",
            box=ROUNDED,
            padding=(0, 1),
            expand=False,
        )
    )


def table(columns, body, title=None):
    """Print a table. `columns` are headers; a header ending in '>' is right-aligned."""
    shown = Table(title=title, title_style="accent", title_justify="left", box=SIMPLE_HEAD, header_style="label")
    for header in columns:
        right = header.endswith(">")
        shown.add_column(header.rstrip(">"), justify="right" if right else "left")
    for line in body:
        shown.add_row(*(str(cell) for cell in line))
    console.print(shown)


# -- prompts ----------------------------------------------------------------------


def clear():
    """Clear the terminal, so a page starts at the top. Does nothing when output is not a terminal."""
    console.clear()


def back():
    """Wait for Enter, so a page stays readable until the user is done with it."""
    try:
        console.input("\n[dim]Enter to go back[/] [dim]›[/] ")
    except EOFError:
        raise SystemExit from None


def ask(prompt, default=None, check=None):
    """Ask for a line of text.

    `check` takes the answer and returns an error message, or None if it is
    acceptable. An empty answer takes `default` when one is given.
    """
    hint = f" [dim]({escape(str(default))})[/]" if default not in (None, "") else ""
    while True:
        try:
            answer = console.input(f"[ask]?[/] {escape(prompt)}{hint} [dim]›[/] ").strip()
        except EOFError:
            raise SystemExit from None
        if not answer and default is not None:
            answer = str(default)
        problem = check(answer) if check else None
        if not problem:
            return answer
        say(paint(problem, "bad"))


def problem_of(parse):
    """Turn a parser that raises ValueError into a `check` for ask: the error text, or None."""

    def check(answer):
        try:
            parse(answer)
        except ValueError as problem:
            return str(problem)
        return None

    return check


def ask_parsed(prompt, default, parse):
    """Ask until `parse` accepts the answer, then return what it parsed to."""
    return parse(ask(prompt, default, problem_of(parse)))


def ask_choice(prompt, default, choices):
    """Ask for one of `choices` (case ignored) and return it in lowercase."""
    allowed = [choice.lower() for choice in choices]
    text = ", ".join(allowed[:-1]) + f" or {allowed[-1]}" if len(allowed) > 1 else allowed[0]
    return ask(prompt, default, lambda answer: None if answer.lower() in allowed else text).lower()


def ask_switch(prompt, current):
    """Ask on or off, showing `current`; return True for on."""
    return ask_choice(f"{prompt} (on/off)", "on" if current else "off", ("on", "off")) == "on"


def ask_number(prompt, default):
    """Ask for a number that is zero or more."""

    def check(answer):
        try:
            return None if float(answer) >= 0 else "must be 0 or more"
        except ValueError:
            return "enter a number"

    return float(ask(prompt, default, check))


def choose(options):
    """Show options and return the chosen key.

    `options` holds (key, label) pairs, and a plain string starts a new
    group with that title, so a long menu reads in sections.
    """
    keys = []
    for option in options:
        if isinstance(option, str):
            console.print(f"  [dim]{escape(option.upper())}[/]")
            continue
        key, label = option
        keys.append(key)
        console.print(f"   [key]{escape(key)}[/]  {escape(label)}")
    console.print()
    return ask("Choice", check=lambda answer: None if answer in keys else f"one of: {' '.join(keys)}")
