"""Coloured terminal output and prompts."""

import os
import sys
import time

os.system("")  # switches on ANSI escape handling in older Windows consoles

COLOR = sys.stdout.isatty() and "NO_COLOR" not in os.environ
stream = None  # where log lines go; None is whatever stdout is at the time


def log_to_stderr():
    """Send log lines to stderr, for when stdout carries a protocol."""
    global stream, COLOR
    stream = sys.stderr
    COLOR = sys.stderr.isatty() and "NO_COLOR" not in os.environ


CODES = {"dim": 90, "red": 91, "green": 92, "yellow": 93, "magenta": 95, "cyan": 96, "bold": 1}


def paint(text, *styles):
    """Wrap `text` in ANSI colour codes, unless colour is switched off."""
    if not COLOR or not styles:
        return str(text)
    return "".join(f"\033[{CODES[style]}m" for style in styles) + str(text) + "\033[0m"


def log(text, style=None, mark=" "):
    """Print a timestamped line, optionally coloured and marked."""
    stamp = paint(time.strftime("%H:%M:%S"), "dim")
    styles = (style,) if style else ()
    print(f"{stamp} {paint(mark, *styles)} {paint(text, *styles)}", file=stream or sys.stdout, flush=True)


def info(text):
    """Log a neutral progress line."""
    log(text)


def detail(text):
    """Log a low-importance line."""
    log(text, "dim")


def ok(text):
    """Log a success."""
    log(text, "green", "+")


def warn(text):
    """Log something the user should know about."""
    log(text, "yellow", "!")


def error(text):
    """Log a failure."""
    log(text, "red", "x")


def alert(text):
    """Log a request for the user to act."""
    log(text, "magenta", ">")


def heading(text):
    """Print a section heading."""
    print("\n" + paint(f"== {text} ==", "cyan", "bold"))


def rows(pairs):
    """Print aligned label/value lines."""
    width = max(len(label) for label, _ in pairs)
    for label, value in pairs:
        print(f"  {paint(label.ljust(width), 'dim')}  {value}")


def ask(prompt, default=None, check=None):
    """Ask for a line of text.

    `check` takes the answer and returns an error message, or None if it is
    acceptable. An empty answer takes `default` when one is given.
    """
    hint = paint(f" [{default}]", "dim") if default not in (None, "") else ""
    while True:
        try:
            answer = input(f"{paint('?', 'cyan')} {prompt}{hint}: ").strip()
        except EOFError:
            raise SystemExit from None
        if not answer and default is not None:
            answer = str(default)
        problem = check(answer) if check else None
        if not problem:
            return answer
        print(f"  {paint(problem, 'red')}")


def ask_number(prompt, default):
    """Ask for a number that is zero or more."""

    def check(answer):
        try:
            return None if float(answer) >= 0 else "must be 0 or more"
        except ValueError:
            return "enter a number"

    return float(ask(prompt, default, check))


def choose(options):
    """Show (key, label) options and return the chosen key."""
    for key, label in options:
        print(f"  {paint(key, 'cyan', 'bold')}  {label}")
    keys = [key for key, _ in options]
    return ask("Choice", check=lambda answer: None if answer in keys else f"one of: {' '.join(keys)}")
