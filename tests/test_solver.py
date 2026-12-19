"""Making, testing and improving a strategy in turn, with both ends made up."""

import contextlib

import pytest

from btd6_bot.app import solving
from btd6_bot.rules import solver


def result(lost, last=10):
    """A test of rounds 1 to `last` that lost {round: lives}."""
    rows = [{"round": n, "lives_lost": lost.get(n, 0), "finished": True} for n in range(1, last + 1)]
    return {"rounds": rows, "leaks": sorted(lost), "holds_to": min(lost) - 1 or None if lost else last, "notes": []}


def test_a_leak_raises_its_round_and_a_little_those_beside_it():
    margins = solver.learn({}, result({5: 3}))
    assert margins == {4: solver.NEIGHBOURS, 5: solver.STRONGER, 6: solver.NEIGHBOURS}
    assert solver.learn(margins, result({5: 1}))[5] > margins[5]


def test_the_better_attempt_holds_longer_or_loses_less():
    assert solver.score(result({8: 50})) > solver.score(result({5: 1}))
    assert solver.score(result({5: 1})) > solver.score(result({5: 2}))
    assert solver.solved(result({}), 10) and not solver.solved(result({9: 1}), 10)


@pytest.fixture
def solve(monkeypatch):
    """Run solving.solve on tests that come out as `outcomes`; return (found, margins of each plan, what was kept)."""
    monkeypatch.setattr(solving, "driving", contextlib.nullcontext)

    def run(outcomes, passes=5):
        planned, kept, left = [], [], list(outcomes)

        class Controller:
            cfg = None

            def open_sandbox(self, *_, fresh):
                assert fresh

            def attach(self):
                return None

            def test(self, *_):
                return left.pop(0)

        def make(game, cfg, name, difficulty, mode, margins):
            planned.append(margins)
            return {"rounds": [1, 10], "buys": []}

        monkeypatch.setattr(solving.views, "make_strategy", make)
        monkeypatch.setattr(solving.views, "copy_made", lambda *_: len(planned))
        monkeypatch.setattr(solving.views, "put_back", lambda cfg, name, map_name, copied: kept.append(copied))
        return solving.solve(Controller(), "mine", "quiet_street", "hard", "standard", passes), planned, kept

    return run


def test_it_stops_once_nothing_leaks(solve):
    found, planned, kept = solve([result({5: 3}), result({}), result({})])
    assert found["solved"] and len(planned) == 2 and kept == [2]
    assert planned[0] == {} and planned[1][5] == solver.STRONGER


def test_the_best_attempt_is_kept_when_none_holds(solve):
    found, _, kept = solve([result({5: 3}), result({9: 3}), result({7: 3})], passes=3)
    assert not found["solved"] and kept == [2] and found["best"]["holds_to"] == 8
