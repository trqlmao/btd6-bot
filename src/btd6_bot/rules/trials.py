"""How well a strategy did: what leaked in a match and what each tower was worth, and strategies side by side.

Every match is measured, farmed or tested, in Sandbox or not. A Trial is fed
the looks the runner takes anyway; compare() reads the results back from the
match history. Pure: no game, no files.
"""

from collections import Counter

from .records import ABORTED, VICTORY

RECENT_TRIALS = 20  # matches of a strategy that count


class Trial:
    """Measures one match from looks at its state and its towers' totals."""

    def __init__(self):
        """Start with nothing seen."""
        self.lives = None  # at the last look
        self.lowest = None
        self.round = None
        self.leaks = Counter()  # round -> lives lost in it
        self.cash = {}  # round -> cash when it was first seen
        self.damage = {}  # tower id -> (tower type, damage done), kept once the tower is sold

    def look(self, state):
        """Take in a game.state(). Lives gained are not set off against lives lost."""
        lives, number = state.get("lives"), state.get("round")
        if number is not None:
            self.cash.setdefault(number, state.get("cash"))
        if lives is not None:
            if self.lives is not None and lives < self.lives:
                # A round can end between two looks. What was lost since then
                # is put down to the round that was running at the first.
                self.leaks[self.round] += self.lives - lives
            self.lowest = lives if self.lowest is None else min(lives, self.lowest)
            self.lives = lives
        self.round = number

    def look_at_towers(self, towers, stats):
        """Take in game.towers() and game.tower_stats(); either may be None."""
        for tower in towers or []:
            if tower["id"] in (stats or {}):
                self.damage[tower["id"]] = (tower["base"], stats[tower["id"]]["damage"] or 0)

    def report(self):
        """Return the match as it goes into the history.

        {"lives_lost", "lowest_lives", "leaks" ([[round, lives]]), "last_round",
        "cash" ([[round, cash when first seen]]), "damage" ({type: total},
        most first)}, or None when nothing was seen.
        """
        if self.round is None:
            return None
        damage = Counter()
        for base, done in self.damage.values():
            damage[base] += round(done)
        return {
            "lives_lost": sum(self.leaks.values()),
            "lowest_lives": self.lowest,
            "leaks": sorted([number, lost] for number, lost in self.leaks.items()),
            "last_round": self.round,
            "cash": sorted([number, cash] for number, cash in self.cash.items()),
            "damage": dict(damage.most_common()),
        }


def summary(entries):
    """Average one strategy's measured matches, given as history records.

    Returns {"matches", "wins", "unfinished", "win_rate" (of the finished,
    None if none is), "lives_lost", "cash_spent", "seconds", "lost_at"
    (rounds of the defeats), "leaks" ([{"round", "matches", "lives"}],
    the round that leaks most often first) and "damage" ({type: share})}.
    Averages are over the finished matches.
    """
    finished = [entry for entry in entries if entry["result"] not in ABORTED]
    wins = [entry for entry in finished if entry["result"] == VICTORY]
    leaked, damage = {}, Counter()
    for entry in finished:
        damage.update(entry["trial"]["damage"])
        for number, lost in entry["trial"]["leaks"]:
            leaked.setdefault(number, []).append(lost)

    def average(values):
        values = list(values)
        return sum(values) / len(values) if values else None

    total = sum(damage.values())
    return {
        "matches": len(entries),
        "wins": len(wins),
        "unfinished": len(entries) - len(finished),
        "win_rate": len(wins) / len(finished) if finished else None,
        "lives_lost": average(entry["trial"]["lives_lost"] for entry in finished),
        "cash_spent": average(sum(entry.get("spent", {}).values()) for entry in finished),
        "seconds": average(entry.get("seconds", 0) for entry in finished),
        "lost_at": sorted(entry["trial"]["last_round"] for entry in finished if entry["result"] != VICTORY),
        "leaks": sorted(
            (
                {"round": number, "matches": len(lost), "lives": sum(lost) / len(lost)}
                for number, lost in leaked.items()
            ),
            key=lambda row: (-row["matches"], -row["lives"], row["round"]),
        ),
        "damage": {base: done / total for base, done in damage.most_common()} if total else {},
    }


def better(found):
    """Sort key of a summary(): wins first, then fewer lives lost, then less cash spent, then less time."""
    worst = float("inf")
    win_rate = -1 if found["win_rate"] is None else found["win_rate"]
    rest = (found[name] for name in ("lives_lost", "cash_spent", "seconds"))
    return (-win_rate, *(worst if value is None else value for value in rest))


def compare(entries, recent=RECENT_TRIALS):
    """Return [(strategy key, summary)] of the strategies with measured matches, best first."""
    by_strategy = {}
    for entry in entries:
        if entry.get("trial"):
            by_strategy.setdefault(entry["strategy"], []).append(entry)
    found = [(key, summary(matches[-recent:])) for key, matches in by_strategy.items()]
    return sorted(found, key=lambda row: better(row[1]))
