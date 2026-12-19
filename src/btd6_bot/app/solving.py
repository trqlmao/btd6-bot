"""Makes a strategy, tests it in Sandbox and improves it where it leaked, again and again."""

from ..rules import solver
from . import views
from .control import driving

LEAKS_PER_PASS = 4  # rounds that leak before a test is stopped to plan again


def solve(controller, name, map_name, difficulty, mode, passes, report=None):
    """Make a strategy, test it in Sandbox, make it stronger where it leaked, and again, up to `passes` times.

    The best attempt is what is kept as `name`. `report(attempt, made,
    found)` is called after each. Returns {"solved", "best" (the test of
    the best attempt), "attempts": [{"made", "found"}]}.
    """
    margins, attempts, best = {}, [], None
    try:
        for _ in range(passes):
            with driving():
                controller.open_sandbox(map_name, difficulty, fresh=True)
            made = views.make_strategy(controller.attach(), controller.cfg, name, difficulty, mode, margins)
            first, last = made["rounds"]
            found = controller.test(name, first, last, LEAKS_PER_PASS)
            attempts.append({"made": made, "found": found})
            kept = (solver.score(found), views.copy_made(controller.cfg, name, map_name), found)
            best = kept if best is None or kept[0] > best[0] else best
            if report:
                report(len(attempts), made, found)
            if not found["leaks"]:
                break  # solved, or stopped by something a stronger plan does not change
            margins = solver.learn(margins, found)
    finally:
        if best:
            views.put_back(controller.cfg, name, map_name, best[1])
    return {"solved": solver.solved(best[2], last), "best": best[2], "attempts": attempts}
