"""Account safety: when the bot may play, for how long, and when it must stop.

The bot only plays solo matches and never writes game memory. On top of
that, this module keeps its play looking like a person's and stops at the
first sign of trouble:

- The account's flag (`Player.IsFlagged`) is read before the
  session and after every match. A flagged account is never played on,
  and a flag that appears mid-session stops the bot at once.
- Play time has session, daily and weekly caps. The daily cap moves by up
  to "daily_jitter" either way from day to day (so it can exceed the set
  hours by that share), the same way all day, so a restart does not reroll it.
- Quiet hours forbid starting a match at night.
- After a stretch of play the bot rests, like a person stepping away.
- Each session gets its own tempo, and waits slowly lengthen as a
  session goes on.

Everything here is pure except `Guard`, which reads the game, the
config and (through settings) the history. Settings live under "safety"
in config.json.
"""

import random
import time

from ..core import settings
from ..rules import records

WEEK_DAYS = 7
FATIGUE_SPAN = 2 * 3600  # seconds of play over which waits slow down by the full "fatigue"

DEFAULTS = {
    # Never play on an account the game marks as flagged.
    "stop_if_flagged": True,
    # Hours over the last 7 days; 0 means no limit.
    "weekly_hours": 30.0,
    # The daily cap moves by up to this share each day (0.2 = 20%).
    "daily_jitter": 0.2,
    # [from, to] local hours when no match starts, e.g. [2, 9]; [] is off.
    "quiet_hours": [],
    # Rest after this many minutes of play, for this many minutes.
    "rest_after": [60, 100],
    "rest_for": [8, 20],
    # Matches per day; 0 means no limit.
    "daily_matches": 0,
    # A session's speed: waits are multiplied by a value from this range.
    "tempo": [0.9, 1.15],
    # How much slower waits get by the end of two hours of play.
    "fatigue": 0.15,
}


def policy(cfg):
    """Return the safety settings, with defaults for anything not set."""
    return {**DEFAULTS, **cfg.get("safety", {})}


def day_cap(hours, jitter, day):
    """Return the daily cap in hours for `day` ("YYYY-MM-DD").

    The day seeds the draw, so every check on the same day agrees.
    """
    if not hours:
        return 0
    return hours * random.Random(day).uniform(1 - jitter, 1 + jitter)


def in_quiet_hours(window, hour):
    """Tell whether local `hour` falls in a [from, to) window, which may wrap midnight."""
    if not window:
        return False
    start, end = window
    return start <= hour < end if start <= end else hour >= start or hour < end


def fatigue_factor(fatigue, seconds):
    """Return how much slower waits are after `seconds` of play (1.0 at the start, 1 + fatigue after FATIGUE_SPAN)."""
    return 1 + fatigue * min(seconds / FATIGUE_SPAN, 1)


class Guard:
    """Decides, before every match, whether the bot may play it.

    The limits are read from the config at every check, so a limit lowered
    while a session runs applies to its next match. The session's tempo and
    the length of its first stretch before a rest are drawn once, here.
    """

    def __init__(self, cfg, game, history=None, now=None):
        """Take the live config and the game; `history` and `now` are for tests."""
        self.cfg = cfg
        self.game = game
        self.history = history
        self.now = now or time.localtime
        rules = self.rules
        self.tempo = random.uniform(*rules["tempo"])
        self.played = 0.0  # seconds of play since the last rest
        self.rest_at = random.uniform(*rules["rest_after"]) * 60

    @property
    def rules(self):
        """The safety settings as they are now."""
        return policy(self.cfg)

    def flagged(self):
        """Return True or False from the game, or None if it cannot be read."""
        reader = getattr(self.game, "is_flagged", None)
        return reader() if reader else None

    def blocked(self):
        """Return why no match may start now, or None to go ahead."""
        rules = self.rules
        if rules["stop_if_flagged"] and self.flagged():
            return "the game marks this account as flagged; the bot will not play on it"
        now = self.now()
        if in_quiet_hours(rules["quiet_hours"], now.tm_hour):
            start, end = rules["quiet_hours"]
            return f"quiet hours ({start}:00 to {end}:00)"
        history = settings.history() if self.history is None else self.history
        today = records.today(now)
        seconds, matches = records.played(history, {today})
        cap = day_cap(self.cfg["session"].get("daily_hours", 0), rules["daily_jitter"], today)
        if cap and seconds >= cap * records.SECONDS_PER_HOUR:
            return f"today's limit of {cap:.1f} h reached"
        if rules["daily_matches"] and matches >= rules["daily_matches"]:
            return f"today's limit of {rules['daily_matches']} matches reached"
        week, _ = records.played(history, records.recent_days(today, WEEK_DAYS))
        if rules["weekly_hours"] and week >= rules["weekly_hours"] * records.SECONDS_PER_HOUR:
            return f"weekly limit of {rules['weekly_hours']:g} h reached"
        return None

    def add_play(self, seconds):
        """Count a finished match towards the next rest."""
        self.played += seconds

    def rest_due(self):
        """Return how many seconds to rest now, or 0; resets the play counter."""
        if self.played < self.rest_at:
            return 0
        self.played = 0.0
        rules = self.rules
        self.rest_at = random.uniform(*rules["rest_after"]) * 60
        return random.uniform(*rules["rest_for"]) * 60

    def speed(self, seconds_played):
        """Return the factor every wait is multiplied by at this point in the session."""
        return self.tempo * fatigue_factor(self.rules["fatigue"], seconds_played)
