"""What a difficulty and a mode set: cash, rounds, prices, sell value and what is locked.

The game defines each as a list of changes to the match (reader.Game.modes()
gives them as {"kind": class name, its numbers}). A match applies those of
its difficulty first and those of its mode after them.
"""

from .maps import MEDAL_IDS

START = {"cash": 0.0, "first": 1, "last": 0, "price": 1.0, "sell": 0.0, "income": 1.0, "speed": 1.0,
         "knowledge": True, "locked": [], "round_set": "DefaultRoundSet"}  # fmt: skip


def apply(setup, change):
    """Apply one change to `setup` in place. Kinds that have nothing to do with cash are ignored."""
    kind = change["kind"]
    if kind == "StartingCashModModel":
        if change["changeBase"]:
            setup["cash"] = change["changeBase"]
        setup["cash"] = setup["cash"] * (change["multiplier"] or 1) + change["addition"]
    elif kind == "StartingRoundModModel":
        setup["first"] = change["round"]
    elif kind == "EndRoundModModel":
        setup["last"] = change["round"]
    elif kind == "GlobalCostModModel":  # these add up: Impoppable is Hard's 8% and 12% more
        setup["price"] = round(setup["price"] + change["multiplier"] - 1, 4)
    elif kind == "GlobalSpeedModModel":  # of the bloons
        setup["speed"] *= change["multiplier"]
    elif kind == "SellMultiplierModModel":
        setup["sell"] = round(setup["sell"] * change["multiplier"] + change["addition"], 4)
    elif kind == "ModifyAllCashModModel":
        setup["income"] *= change["multiplier"]
    elif kind == "DisableMonkeyKnowledgeModModel":
        setup["knowledge"] = False
    elif kind == "LockTowerModModel":
        setup["locked"].append(change["towerToLock"])
    elif kind == "RoundSetModModel":
        setup["round_set"] = change["roundsetName"]


def setup_of(modes, difficulty, mode):
    """Return what a match of `difficulty` and `mode` (the bot's names) starts with, as in START."""
    setup = {**START, "locked": []}
    for name in (difficulty.capitalize(), MEDAL_IDS.get(mode, "")):
        for change in modes.get(name, ()):
            apply(setup, change)
    return setup
