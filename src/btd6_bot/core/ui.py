"""Terminal output and prompts, drawn with rich.

Every screen of the CLI goes through these functions, so the look is
decided here: log lines with a time and a symbol, panels for status, and
tables for numbers. Text passed in is never read as rich markup; only
`paint` adds style, so a "[F8]" in a message prints as written.
"""

import contextlib
import msvcrt
import os
import sys
import threading
import time
from collections import deque

from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.patch_stdout import patch_stdout
from prompt_toolkit.styles import Style
from rich.box import ROUNDED, SIMPLE_HEAD
from rich.console import Console, Group
from rich.live import Live
from rich.markup import escape
from rich.padding import Padding
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

# One accent hue, one soft neutral ramp, and three signal colours. Truecolor;
# rich falls back to the nearest colour on older terminals.
ACCENT = "#7dd3fc"
THEME = Theme({
    "time": "#5b6472",
    "dim": "#7c8594",
    "faint": "#3a414d",
    "label": "#9aa3b2",
    "title": f"bold {ACCENT}",
    "accent": f"bold {ACCENT}",
    "key": f"bold #0b1220 on {ACCENT}",
    "good": "#86efac",
    "bad": "bold #fca5a5",
    "warn": "#fcd34d",
    "ask": f"bold {ACCENT}",
    "brand": f"bold {ACCENT}",
    "chip.on": "bold #0b1220 on #86efac",
    "chip.off": "#c3cad6 on #2a303b",
    "bar.done": ACCENT,
    "bar.left": "#2a303b",
})  # fmt: skip
BORDER = "#3a414d"
PROMPT = "❯"
BAR_WIDTH = 16
MAX_WIDTH = 100  # panels and menus share this width, so screens line up


def layout_width():
    """Return the width every panel and menu is drawn at: the terminal's, up to MAX_WIDTH."""
    return min(console.width, MAX_WIDTH)


# The file is looked up on every print, so a test capturing stdout sees the output.
console = Console(theme=THEME, highlight=False, no_color="NO_COLOR" in os.environ)


def use_utf8_streams():
    """Make stdout and stderr write UTF-8, so symbols survive a redirect to a file.

    A redirected stream on Windows uses the ANSI code page (cp1252), which
    cannot encode the log symbols and crashes the first print.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8", errors="replace")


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
    "info": ("●", "faint", ""),
    "detail": ("·", "faint", "dim"),
    "ok": ("●", "good", "good"),
    "warn": ("●", "warn", "warn"),
    "error": ("●", "bad", "bad"),
    "alert": ("◆", "ask", "ask"),
}


LOG_KEPT = 12  # log lines the menu shows again after it redraws
_recent = deque(maxlen=LOG_KEPT)
_recent_lock = threading.Lock()  # the session logs from its own thread


def log(text, kind="info"):
    """Print a line with the time, a symbol for `kind`, and the text, and keep it for `recent_log`."""
    mark, mark_style, text_style = MARKS[kind]
    line = Text.assemble((time.strftime("%H:%M"), "time"), "  ", (mark, mark_style), "  ", (str(text), text_style))
    with _recent_lock:
        _recent.append(line)
    console.print(line)


def recent_log():
    """Print the last LOG_KEPT log lines under a faint rule, for a screen that was just cleared."""
    with _recent_lock:
        lines = list(_recent)
    if not lines:
        return
    console.print(Rule(Text("log", "dim"), align="left", style="faint"), width=layout_width())
    for line in lines:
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


def bar(done, total, width=BAR_WIDTH):
    """Return a thin progress bar as markup: `done` of `total`, full when total is 0 or less."""
    share = 1.0 if total <= 0 else max(0.0, min(done / total, 1.0))
    filled = round(share * width)
    return f"[bar.done]{'━' * filled}[/][bar.left]{'━' * (width - filled)}[/]"


def chip(text, style="key"):
    """Return `text` as a small filled label, e.g. a menu key or a state."""
    return f"[{style}] {escape(str(text))} [/]"


def heading(text):
    """Print a section heading: an accent bar, the title, and a faint rule."""
    console.print()
    title = Text.assemble(("▍", "accent"), (str(text), "title"))
    console.print(Rule(title, align="left", style="faint"), width=layout_width())


INDENT = 2  # what rows, tables and notes sit in from a heading
LABEL_WIDTH = 13  # label column of panels and rows, so values start at one place


def _grid(pairs):
    """Return a two-column label/value grid; values may hold `paint` markup."""
    grid = Table.grid(padding=(0, 3))
    grid.add_column(style="label", no_wrap=True, min_width=LABEL_WIDTH)
    grid.add_column()
    for label, value in pairs:
        grid.add_row(escape(str(label)), str(value))
    return grid


def rows(pairs):
    """Print aligned label/value lines."""
    if pairs:
        console.print(Padding(_grid(pairs), (0, 0, 0, INDENT)), width=layout_width())


def panel(title, pairs, subtitle=None, badge=None):
    """Print label/value lines inside a rounded box with a title; `badge` is chip markup after it."""
    console.print(
        Panel(
            _grid(pairs),
            title=Text.assemble(" ", ("◆ ", "brand"), (str(title), "title"), " ")
            + (Text.from_markup(badge) if badge else Text("")),
            title_align="left",
            subtitle=Text(f" {subtitle} ", "dim") if subtitle else None,
            subtitle_align="right",
            border_style=BORDER,
            box=ROUNDED,
            padding=(1, 2),
            width=layout_width(),
        )
    )


def table(columns, body, title=None):
    """Print a table. `columns` are headers; a header ending in '>' is right-aligned."""
    shown = Table(title=title, title_style="accent", title_justify="left", box=SIMPLE_HEAD, header_style="label",
                  border_style=BORDER, show_edge=False, pad_edge=False, padding=(0, 2, 0, 0))  # fmt: skip
    for header in columns:
        right = header.endswith(">")
        shown.add_column(header.rstrip(">"), justify="right" if right else "left")
    for line in body:
        shown.add_row(*(str(cell) for cell in line))
    console.print(Padding(shown, (0, 0, 1, INDENT)), width=layout_width())  # a blank line before any note


def live(draw, seconds):
    """Show what `draw()` prints, again every `seconds`, until a key is pressed or Ctrl+C.

    `draw` prints with the functions of this module. Shown once when output
    is not a terminal.
    """
    if not console.is_terminal:
        draw()
        return
    screen = Console(theme=THEME, highlight=False, no_color=console.no_color)
    with contextlib.suppress(KeyboardInterrupt), Live(console=screen, screen=True, auto_refresh=False) as shown:
        while not msvcrt.kbhit():
            with console.capture() as drawn:
                draw()
            shown.update(Text.from_ansi(drawn.get()), refresh=True)
            time.sleep(seconds)
        msvcrt.getwch()  # the key was only meant to end this


# -- prompts ----------------------------------------------------------------------


def clear():
    """Clear the terminal, so a page starts at the top. Does nothing when output is not a terminal."""
    console.clear()


# The input line, drawn by prompt_toolkit so it stays pinned to the bottom of
# the terminal while the session thread logs above it.
PROMPT_STYLE = Style.from_dict({
    "caret": f"bold {ACCENT}",
    "label": "bold #e6eaf0",
    "hint": "#7c8594",
    "placeholder": "#5b6472 italic",
    "bottom-toolbar": "noreverse #7c8594 bg:#141821",
})  # fmt: skip
_session = None


def _interactive():
    """Return whether input comes from a person at a terminal (not a test or a pipe)."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def read_line(label, hint="", placeholder=""):
    """Read one line with a pinned, styled prompt; plain console input when not interactive.

    While it waits, anything printed (the session's log) appears above the
    prompt instead of breaking it. Ctrl+D or Ctrl+C ends the program.
    """
    global _session
    if not _interactive():
        text = f"  [ask]{PROMPT}[/] {escape(label)}" + (f" [dim]({escape(hint)})[/]" if hint else "") + " "
        try:
            return console.input(text)
        except EOFError:
            raise SystemExit from None
    if _session is None:
        _session = PromptSession(style=PROMPT_STYLE)
    message = FormattedText([("class:caret", f"  {PROMPT} "), ("class:label", label)]
                            + ([("class:hint", f" ({hint})")] if hint else []) + [("", "  ")])  # fmt: skip
    try:
        with patch_stdout(raw=True):
            return _session.prompt(
                message,
                placeholder=FormattedText([("class:placeholder", placeholder)]) if placeholder else None,
                bottom_toolbar=FormattedText([("class:bottom-toolbar", f"  {TOOLBAR}")]),
            )
    except (EOFError, KeyboardInterrupt):
        raise SystemExit from None


TOOLBAR = "type an answer, then Enter"


def back():
    """Wait for Enter, so a page stays readable until the user is done with it."""
    console.print()
    read_line("Enter to go back")


def ask(prompt, default=None, check=None, placeholder=""):
    """Ask for a line of text.

    `check` takes the answer and returns an error message, or None if it is
    acceptable. An empty answer takes `default` when one is given.
    """
    hint = str(default) if default not in (None, "") else ""
    while True:
        answer = read_line(prompt, hint, placeholder).strip()
        if not answer and default is not None:
            answer = str(default)
        problem = check(answer) if check else None
        if not problem:
            return answer
        say(paint(f"  {problem}", "bad"))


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


CARDS_PER_ROW = 4
CARD_MIN_WIDTH = 46  # below this many columns per card, cards stack


def _groups(options):
    """Split menu options into [(title, [option])]; a plain string starts a group."""
    groups = []
    for option in options:
        if isinstance(option, str):
            groups.append((option, []))
        else:
            if not groups:
                groups.append(("", []))
            groups[-1][1].append(option)
    return groups


def _card(title, entries, height):
    """Return one menu group as a card padded to `height` entries, so cards in a row line up.

    Keys, labels and hints each get a column, so hints start at one place.
    """
    grid = Table.grid(padding=(0, 1), expand=True)
    grid.add_column(no_wrap=True, width=3)  # a chip is " k "
    grid.add_column(no_wrap=True, ratio=1)
    grid.add_column(style="dim", justify="right", no_wrap=True, overflow="ellipsis")
    for key, label, *hint in entries:
        grid.add_row(chip(key), escape(label), escape(hint[0]) if hint else "")
    for _ in range(height - len(entries)):
        grid.add_row("", "", "")
    title_text = Text.assemble(("▍", "accent"), (title.upper(), "label")) if title else Text("")
    return Panel(Group(title_text, grid), box=ROUNDED, border_style=BORDER, padding=(0, 1), expand=True)


def _cards(groups):
    """Return the menu cards in balanced rows of at most CARDS_PER_ROW, one per row on a narrow terminal."""
    width = layout_width()
    fits = max(1, min(CARDS_PER_ROW, width // CARD_MIN_WIDTH))
    rows_needed = -(-len(groups) // fits)
    per_row = -(-len(groups) // rows_needed)  # balanced rows: 4 groups in 3 places become 2 and 2
    layout = Table.grid(padding=(0, 1))
    layout.width = width
    for _ in range(per_row):
        layout.add_column(ratio=1)
    for start in range(0, len(groups), per_row):
        row = groups[start : start + per_row]
        height = max(len(entries) for _, entries in row)
        cards = [_card(title, entries, height) for title, entries in row]
        layout.add_row(*cards, *([""] * (per_row - len(cards))))
    return layout


def choose(options, before_prompt=None):
    """Show options and return the chosen key.

    `options` holds (key, label) or (key, label, hint) tuples, and a plain
    string starts a new group with that title. Groups are drawn as cards
    side by side when the terminal is wide enough, stacked otherwise.
    `before_prompt` is called between the cards and the prompt, e.g. to
    show the recent log, so the prompt is always the last line.
    """
    groups = _groups(options)
    keys = [entry[0] for _, entries in groups for entry in entries]
    console.print(_cards(groups))
    if before_prompt:
        before_prompt()
    console.print()
    return ask("Choice", check=lambda answer: None if answer in keys else f"one of: {' '.join(keys)}",
               placeholder="a key from the menu")  # fmt: skip
