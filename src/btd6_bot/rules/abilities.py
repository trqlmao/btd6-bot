"""What the abilities of a tower are and how often they can be used, from its model tree."""

from .damage import walk

ABILITY = "AbilityModel"
UNLIMITED = 9_999_999  # the game writes "no limit" as this or as -1


def limit(value):
    """Return a use limit, or None where the game means no limit."""
    return value if value and 0 < value < UNLIMITED else None


def timings(tree):
    """Return {ability name: {seconds, per_round, per_game, between_rounds}} of a tower model tree.

    `seconds` is the full cooldown in match time; a limit of None means as
    often as the cooldown allows. Names are those reader.Game.abilities() gives.
    """
    found = {}
    for node in walk(tree):
        values = node["values"]
        if node["class"] == ABILITY and values.get("displayName"):
            found[values["displayName"]] = {
                "seconds": values.get("cooldown", 0.0),
                "per_round": limit(values.get("maxActivationsPerRound")),
                "per_game": limit(values.get("maxActivationsPerGame")),
                "between_rounds": bool(values.get("canActivateBetweenRounds")),
            }
    return found
