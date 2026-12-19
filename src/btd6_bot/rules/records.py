"""Pure maths over the match history: time played, average gains and totals.

A record is one dict per finished match, as `settings.record_run` writes it:
{"day": "YYYY-MM-DD", "strategy", "tower", "result", "seconds", "spent",
"level_ups", "xp", "monkey_money", "timing"}. Nothing here reads files.
"""

import datetime
import time
from collections import Counter

DAY_FORMAT = "%Y-%m-%d"
SECONDS_PER_HOUR = 3600
RECENT_MATCHES = 10  # matches averaged for "about +N per match"
TIMED_MATCHES = 20  # matches averaged for where the time goes
TIMED_GROUPS = ("phase", "menu", "step", "wait")  # as core/timing.py names them

# How a match can end.
VICTORY = "victory"
DEFEAT = "defeat"
TIMEOUT = "timeout"  # never ended in time
STUCK = "stuck"  # the round stopped moving
ABORTED = (TIMEOUT, STUCK)  # left as it was, not played to an end screen


def today(now=None):
    """Return today's date (or that of struct_time `now`) as "YYYY-MM-DD"."""
    return time.strftime(DAY_FORMAT, now or time.localtime())


def recent_days(day, count):
    """Return the `count` dates ending with `day`, as "YYYY-MM-DD" strings."""
    end = datetime.date.fromisoformat(day)
    return {(end - datetime.timedelta(days=back)).isoformat() for back in range(count)}


def played(records, days):
    """Return (seconds, matches) played on the given days."""
    entries = [entry for entry in records if entry.get("day") in days]
    return sum(entry.get("seconds", 0) for entry in entries), len(entries)


def seconds_on(records, day):
    """Return the seconds played on `day`."""
    return played(records, {day})[0]


def seconds_today(records):
    """Return the seconds played today."""
    return seconds_on(records, today())


def hours(seconds):
    """Return `seconds` as hours."""
    return seconds / SECONDS_PER_HOUR


def average_gain(records, field, recent=RECENT_MATCHES, **match):
    """Return the average `field` over the last `recent` won matches whose keys equal `match`, or None.

    Matches where `field` is missing or 0 are left out.
    """
    gains = [
        entry[field]
        for entry in records
        if entry.get("result") == VICTORY and entry.get(field) and all(entry.get(k) == v for k, v in match.items())
    ][-recent:]
    return sum(gains) / len(gains) if gains else None


def expected_xp(records, strategy_key, tower):
    """Return the average XP `tower` gained in its last won matches of a strategy, or None."""
    return average_gain(records, "xp", strategy=strategy_key, tower=tower)


def expected_money(records, strategy_key):
    """Return the average monkey money of a strategy's last won matches, or None."""
    return average_gain(records, "monkey_money", strategy=strategy_key)


def timings(entries, recent=TIMED_MATCHES):
    """Average the timings of the last `recent` finished matches that have them, or None.

    Returns {"matches", "seconds" (per match), "spans" ({group: [{"name",
    "times", "seconds", "average", "longest"}]}, times and seconds per
    match, most time first), "rounds" ([{"round", "average", "longest"}] by
    round), "cpu_share" (of one processor core) and "memory_mb" (the most
    seen, or None)}.
    """
    timed = [entry["timing"] for entry in entries if entry.get("timing") and entry.get("result") not in ABORTED]
    timed = timed[-recent:]
    if not timed:
        return None
    spans, rounds = {}, {}
    for timing in timed:
        for group in TIMED_GROUPS:
            for name, (times, seconds, longest) in timing.get(group, {}).items():
                spans.setdefault(group, {}).setdefault(name, []).append((times, seconds, longest))
        for number, seconds in timing.get("rounds", []):
            rounds.setdefault(number, []).append(seconds)
    total = sum(timing["seconds"] for timing in timed)
    return {
        "matches": len(timed),
        "seconds": total / len(timed),
        "spans": {
            group: sorted((span_average(name, seen, len(timed)) for name, seen in names.items()), key=_most_time)
            for group, names in spans.items()
        },
        "rounds": [
            {"round": number, "average": sum(seen) / len(seen), "longest": max(seen)}
            for number, seen in sorted(rounds.items())
        ],
        "cpu_share": sum(timing["cpu"] for timing in timed) / total if total else 0,
        "memory_mb": max((timing["memory_mb"] for timing in timed if timing.get("memory_mb")), default=None),
    }


def span_average(name, seen, matches):
    """Return one row of timings() from the (times, seconds, longest) of a span in each match."""
    times, seconds = sum(entry[0] for entry in seen), sum(entry[1] for entry in seen)
    return {
        "name": name,
        "times": times / matches,
        "seconds": seconds / matches,
        "average": seconds / times,
        "longest": max(entry[2] for entry in seen),
    }


def _most_time(row):
    """Sort key: the row that took the most time first."""
    return -row["seconds"]


def totals(entries):
    """Summarise matches.

    Returns {"matches", "results" ({result: count}), "seconds" (total),
    "average" (seconds per match), "level_ups", "spent" ({tower: cash},
    largest first), "monkey_money", "xp"}.
    """
    spent = Counter()
    for entry in entries:
        spent.update(entry.get("spent", {}))
    seconds = sum(entry.get("seconds", 0) for entry in entries)
    return {
        "matches": len(entries),
        "results": dict(Counter(entry.get("result") for entry in entries)),
        "seconds": seconds,
        "average": seconds / len(entries) if entries else 0,
        "level_ups": sum(entry.get("level_ups", 0) for entry in entries),
        "spent": dict(spent.most_common()),
        "monkey_money": sum(entry.get("monkey_money") or 0 for entry in entries),
        "xp": sum(entry.get("xp") or 0 for entry in entries),
    }
