"""What the engine has learned about one map, difficulty and mode: how strong a defence each round needs.

The maker rates how strong a plan is in a round (Maker.strength), but its
rating is an estimate. Every match played tells more: a round that leaked
needed more than the plan had, a round that was held needed no more. The
book keeps the strongest plan that failed and the weakest that held for
each round, and targets() aims between them. Pure: plain dicts that can be
saved as JSON.
"""

VERSION = 1  # raise it when Maker.strength changes: what was learned with another scale is dropped
FIRST_TARGET = 1.0  # strength to plan a round with that nothing is known about
STRONGER = 1.5  # times the strength that failed to plan with next
SAFER = 1.15  # times the strength that failed to stay above when a plan is made cheaper
CHEAPER = 0.85  # times the strength that held to plan with once there is a win


def new():
    """Return an empty book."""
    return {"version": VERSION, "rounds": {}, "attempts": [], "best": None}


def opened(saved):
    """Return a saved book fit for use: with another version, only its best plan and attempts are kept."""
    if saved.get("version") == VERSION:
        return saved
    return {**new(), "attempts": saved.get("attempts", []), "best": saved.get("best")}


def target(known, won):
    """Return the strength to plan a round with, given {"failed", "held"} (either may be missing)."""
    failed, held = known.get("failed"), known.get("held")
    if failed is None:
        return min(FIRST_TARGET, held * CHEAPER) if won and held else FIRST_TARGET
    if not won:
        return failed * STRONGER
    if held is None or held <= failed:  # the two do not agree: matches differ a little
        return failed * STRONGER
    return max(failed * SAFER, min(held, (failed + held) / 2))


def targets(book):
    """Return {round: strength to plan with}, for every round something is known about."""
    won = bool(book["best"] and book["best"]["won"])
    return {int(number): round(target(known, won), 3) for number, known in book["rounds"].items()}


def score(attempt):
    """Return what to compare attempts by, larger is better: a win, the last round, then what a win cost."""
    return attempt["won"], attempt["last_round"], -attempt["cost"] if attempt["won"] else 0


def learn(book, strengths, trial, won, cost, plan):
    """Take in a finished match. Return whether it is the best so far.

    strengths  {round: Maker.strength of the plan, without a margin}
    trial      the match as trials.Trial reports it
    plan       anything to keep with the best attempt, to play it again
    """
    leaked = {number for number, lost in trial["leaks"] if lost > 0}
    if not won:
        leaked.add(trial["last_round"])
    for number, strength in strengths.items():
        if number > trial["last_round"]:
            continue
        known = book["rounds"].setdefault(str(number), {})
        if number in leaked:
            known["failed"] = round(max(known.get("failed", 0.0), strength), 3)
        else:
            known["held"] = round(min(known.get("held", strength), strength), 3)
    attempt = {"won": won, "last_round": trial["last_round"], "lives_lost": trial["lives_lost"], "cost": cost,
               "leaks": trial["leaks"]}  # fmt: skip
    book["attempts"].append(attempt)
    better = book["best"] is None or score(attempt) > score(book["best"])
    if better:
        book["best"] = {**attempt, "plan": plan}
    return better
