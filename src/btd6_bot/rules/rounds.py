"""Round income and hero levels, from data read out of the game.

Income: popping a bloon pays $1 per layer, so a bloon is worth 1 plus its
children (`reader.Game.bloon_cash`). A round's pops are scaled by the income
set (`reader.Game.income_sets`: full pay to round 50, half to 60, and so on),
and every round adds an end-of-round bonus of $100 plus the round number.

Hero XP: each round gives XP by a piecewise formula, multiplied by the
map's difficulty category and any knowledge bonus. After the match's last
round (freeplay) it drops to 30%, and from round 101 to 10%. Each hero's
XP per level comes from the game (`reader.Game.hero_levels`).

Sources: bloonswiki.com "Tower XP", "Experience" and "Map difficulty"
(December 2026). The round compositions, bloon values, income steps and
level costs are the game's own.

Everything here is pure.
"""

# XP multiplier by the map's difficulty category.
MAP_XP = {"beginner": 1.0, "intermediate": 1.1, "advanced": 1.2, "expert": 1.3}
# The last round of a normal match per difficulty; later rounds are freeplay.
LAST_ROUND = {"easy": 40, "medium": 60, "hard": 80, "impoppable": 100}
FREEPLAY_XP = 0.3  # share of round XP in freeplay up to round 100
LATE_FREEPLAY_XP = 0.1  # share from round 101 on


def income_multiplier(number, income):
    """Return the pop income multiplier for round `number` under an income set."""
    steps, final = income
    for last, multiplier in steps:
        if number <= last:
            return multiplier
    return final


def round_income(number, groups, bloon_cash, income):
    """Return {"pops", "bonus", "total"} cash for round `number` (counted from 1).

    `groups` is the round's [(bloon id, count)].
    """
    pops = sum(bloon_cash.get(bloon, 0) * count for bloon, count in groups)
    pops = round(pops * income_multiplier(number, income))
    bonus = 100 + number
    return {"pops": pops, "bonus": bonus, "total": pops + bonus}


def income_table(round_set, bloon_cash, income, first=1, last=None, cash_factor=1.0):
    """Return a row per round from `first` to `last`: income, and the running total.

    `cash_factor` scales everything, e.g. 0.5 for Half Cash.
    """
    last = min(last or len(round_set), len(round_set))
    rows, total = [], 0
    for number in range(first, last + 1):
        cash = round_income(number, round_set[number - 1], bloon_cash, income)
        cash = {key: round(value * cash_factor) for key, value in cash.items()}
        total += cash["total"]
        rows.append({"round": number, **cash, "running": total})
    return rows


def round_xp(number):
    """Return the base XP round `number` gives, before multipliers."""
    if number <= 20:
        return 20 * number + 20
    if number <= 50:
        return 40 * (number - 20) + 420
    return 90 * (number - 50) + 1620


def xp_for_round(number, last_round, map_category="beginner", bonus=0.0):
    """Return the XP a hero gets at the end of round `number`.

    `last_round` is the match's final round; later rounds are freeplay.
    `bonus` is knowledge, e.g. 0.1 for +10%.
    """
    xp = round_xp(number) * MAP_XP[map_category] * (1 + bonus)
    if number > last_round:
        xp *= LATE_FREEPLAY_XP if number > 100 else FREEPLAY_XP
    return xp


def hero_progress(levels, placed, last, last_round, map_category="beginner", bonus=0.0):
    """Return [(round, level, total XP)] from the round a hero is placed to `last`.

    `levels` is the hero's XP per level, [to level 2, to level 3, ...].
    A hero placed in round `placed` earns that round's XP at its end.
    """
    needed, total, level, rows = 0, 0.0, 1, []
    thresholds = []
    for cost in levels:
        needed += cost
        thresholds.append(needed)
    for number in range(placed, last + 1):
        total += xp_for_round(number, last_round, map_category, bonus)
        while level <= len(thresholds) and total >= thresholds[level - 1]:
            level += 1
        rows.append((number, level, int(total)))
    return rows


def level_rounds(progress):
    """Return {level: first round it is reached} from hero_progress rows."""
    reached = {}
    for number, level, _ in progress:
        reached.setdefault(level, number)
    return reached
