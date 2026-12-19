"""Measure what each reader costs: time per call, and memory reads per call.

Every memory read is a system call, so the read count explains the time and,
unlike the time, is the same on every machine.
"""

import statistics
import time
from typing import NamedTuple

REPEATS = 50
# Readers called while playing or navigating, the ones whose cost matters.
LIVE_READERS = (
    "state", "match_info", "towers", "selected_tower", "bloon_panel", "placement",
    "abilities", "ability_keys", "target_modes",
    "bloons", "bananas", "tower_stats", "discount_zones", "match_seconds", "terrain",
    "menu", "popups", "selection", "map_page",
)  # fmt: skip


class Cost(NamedTuple):
    """What one reader costs. Times are in milliseconds; `reads` is per call once caches are warm."""

    name: str
    first: float
    median: float
    slowest: float
    reads: float
    answered: bool
    failure: str | None = None


class CountedReads:
    """Counts the memory reads of a Process while active."""

    def __init__(self, process):
        """Prepare to count reads of `process`."""
        self.process = process
        self.count = 0

    def __enter__(self):
        """Put a counting `read` in front of the process's own."""
        read = self.process.read

        def counted(address, size):
            """Count one read and pass it on."""
            self.count += 1
            return read(address, size)

        self.process.read = counted
        return self

    def __exit__(self, *_):
        """Take the counting `read` away again."""
        del self.process.read


def measure(game, name, repeats=REPEATS):
    """Return the Cost of calling reader `name` of `game`: a first call, then `repeats` more."""
    reader = getattr(game, name)

    def timed():
        """Return (milliseconds, result) of one call."""
        start = time.perf_counter()
        result = reader()
        return (time.perf_counter() - start) * 1000, result

    first, _ = timed()
    with CountedReads(game.process) as reads:
        runs = [timed() for _ in range(repeats)]
    times = [taken for taken, _ in runs]
    return Cost(
        name,
        first,
        statistics.median(times),
        max(times),
        reads.count / repeats,
        runs[-1][1] is not None,
        getattr(game, "failures", {}).get(name),
    )


def report(costs):
    """Return lines of a table of `costs`, the dearest first."""
    lines = [f"{'reader':<16}{'first ms':>10}{'median ms':>11}{'slowest ms':>12}{'reads':>8}"]
    for cost in sorted(costs, key=lambda cost: -cost.median):
        note = "" if cost.answered else f"  ({cost.failure or 'nothing to read now'})"
        lines.append(
            f"{cost.name:<16}{cost.first:>10.2f}{cost.median:>11.2f}{cost.slowest:>12.2f}{cost.reads:>8.0f}{note}"
        )
    return lines
