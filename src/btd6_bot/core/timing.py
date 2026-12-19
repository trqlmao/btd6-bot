"""Where a match's time goes, and what the bot costs the PC while it plays.

Code that wants to be timed wraps itself in `match.span(group, name)`. The
session empties `match` before each match and keeps its `summary()` in the
history. Spans may lie inside each other: phases add up to the match, and
menu steps, strategy steps and waits are parts of a phase.
"""

import contextlib
import ctypes
import threading
import time
from ctypes import wintypes

PHASE = "phase"  # entering the match, playing, returning home
MENU = "menu"  # one checked menu click, until its screen has settled
STEP = "step"  # one kind of strategy step
WAIT = "wait"  # waiting for the user, and idling on purpose
TABBED_OUT = "tabbed out"  # the game was not focused while the rounds ran
MEGABYTE = 1024 * 1024
DECIMALS = 2


class MemoryCounters(ctypes.Structure):
    """The Win32 PROCESS_MEMORY_COUNTERS structure."""

    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        *(
            (name, ctypes.c_size_t)
            for name in (
                "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
            )
        ),
    ]  # fmt: skip


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.GetCurrentProcess.restype = wintypes.HANDLE
_kernel32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD]


def memory_mb():
    """Return the memory this process uses now, in megabytes, or None if Windows does not say."""
    counters = MemoryCounters(cb=ctypes.sizeof(MemoryCounters))
    if not _kernel32.K32GetProcessMemoryInfo(_kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    return round(counters.WorkingSetSize / MEGABYTE, 1)


class Timings:
    """The times of one match. The session's thread writes them; any thread may read."""

    def __init__(self):
        """Start empty."""
        self._lock = threading.Lock()
        self.reset()

    def reset(self):
        """Forget everything and start the clock of a new match."""
        with self._lock:
            self._spans = {}  # group -> {name: [times, seconds, longest]}
            self._rounds = []  # [round, seconds] of every round seen from start to end
            self._round = None  # (round or None, when it started) of the round being played
            self._away = None  # when the user tabbed out, while they are
            self._started, self._cpu = time.perf_counter(), time.process_time()

    @contextlib.contextmanager
    def span(self, group, name):
        """Time the block under `group` and `name`, also when it raises."""
        start = time.perf_counter()
        try:
            yield
        finally:
            self.add(group, name, time.perf_counter() - start)

    def add(self, group, name, seconds):
        """Count `seconds` spent on `name`."""
        with self._lock:
            entry = self._spans.setdefault(group, {}).setdefault(name, [0, 0.0, 0.0])
            entry[0] += 1
            entry[1] += seconds
            entry[2] = max(entry[2], seconds)

    def start_round(self):
        """Note that the bot started the first round just now; mark_round says which it is."""
        with self._lock:
            self._round = (None, time.perf_counter())

    def mark_round(self, number):
        """Note the round the match shows. A change ends the one before.

        Rounds that went by between two looks are left out, as nobody saw
        when each ended.
        """
        now = time.perf_counter()
        with self._lock:
            shown, since = self._round or (number, now)
            if shown is None or shown == number:
                self._round = (number, since)
                return
            if number == shown + 1:
                self._rounds.append([shown, round(now - since, DECIMALS)])
            self._round = (number, now)

    def mark_focus(self, focused):
        """Note whether the game has the focus. Coming back ends a stretch of being tabbed out."""
        now = time.perf_counter()
        if not focused:
            self._away = self._away or now
        elif self._away is not None:
            self.add(WAIT, TABBED_OUT, now - self._away)
            self._away = None

    def end_round(self):
        """Note that the match ended during the round being played."""
        self.mark_focus(True)
        with self._lock:
            if self._round and self._round[0] is not None:
                self._rounds.append([self._round[0], round(time.perf_counter() - self._round[1], DECIMALS)])
            self._round = None

    def summary(self):
        """Return the match so far as plain data.

        {group: {name: [times, seconds, longest]}} for each group timed,
        with "rounds" [[round, seconds]], "seconds", "cpu" (processor
        seconds the bot used) and "memory_mb".
        """
        with self._lock:
            return {
                **{
                    group: {
                        name: [times, round(seconds, DECIMALS), round(longest, DECIMALS)]
                        for name, (times, seconds, longest) in names.items()
                    }
                    for group, names in self._spans.items()
                },
                "rounds": [list(entry) for entry in self._rounds],
                "seconds": round(time.perf_counter() - self._started, DECIMALS),
                "cpu": round(time.process_time() - self._cpu, DECIMALS),
                "memory_mb": memory_mb(),
            }


match = Timings()
