"""Watching a match you play yourself: samples the readers and gives rules.live what they saw. Never sends input."""

import time

from ..rules import abilities, damage, live, maps, needs
from .control import ControlError

LOOK_SECONDS = 0.5  # real time between two looks
FRAMES_PER_SECOND = 60  # of match time
NO_MATCH = "No match is loaded."


class Watcher:
    """Follows whatever match is loaded, starting over when another one is."""

    def __init__(self, game):
        """Take a reader.Game."""
        self.game = game
        self.meter = None
        self.rows = []  # what each round brings, for this match's rounds
        self.profiles = {}  # (tower id, tiers, buffs) -> its damage.profile, or None
        self.timings = {}  # (tower id, tiers) -> its abilities.timings

    def look(self):
        """Read the match once. Return False when none is loaded or it did not read cleanly."""
        game = self.game
        state, towers, seconds = game.state(), game.towers(), game.match_seconds()
        if state is None or towers is None or seconds is None:
            return False
        seen = {"seconds": seconds, "state": state, "towers": towers,
                "stats": game.tower_stats(), "bananas": game.bananas()}  # fmt: skip
        if self.meter is None or not self.meter.same_match(seen):
            self.start()
        self.meter.add(seen)
        summary = game.end_summary()
        if summary and summary["won"]:
            self.meter.win()
        return True

    def start(self):
        """Begin a new match: its map, rounds and knowledge."""
        game, info = self.game, self.game.match_info() or {}
        category = next((maps.CATEGORIES[index] for name, index, _ in game.map_list() or [] if name == info.get("map")),
                        maps.CATEGORIES[0])  # fmt: skip
        self.meter = live.Meter(category, live.active_xp_effects(game.knowledge()))
        self.profiles, self.timings = {}, {}
        which = "AlternateRoundSet" if "Alternate" in (info.get("mode") or "") else "DefaultRoundSet"
        sets, bloons = game.round_sets() or {}, game.bloon_models()
        self.rows = needs.by_round(sets[which], bloons) if which in sets and bloons else []

    def profile(self, tower, stats):
        """Return the damage.profile of a placed tower as it is now, buffs included, or None."""
        key = (tower["id"], tuple(tower["tiers"]), tuple(sorted((b["id"], b["stacks"] or 0) for b in stats["buffs"])))
        if key not in self.profiles:
            trees = self.game.placed_model(tower["id"])
            self.profiles[key] = damage.profile(trees["now"]) if trees else None
        return self.profiles[key]

    def ready(self):
        """Return [{base, name, ready, seconds_left, seconds}] of the placed towers' abilities, [] if unread."""
        placed = {tower["id"]: tower for tower in self.meter.looks[-1]["towers"]}
        found = []
        for ability in self.game.abilities() or []:
            tower = placed.get(ability["tower"])
            if not tower:
                continue
            key = (tower["id"], tuple(tower["tiers"]))
            if key not in self.timings:
                trees = self.game.placed_model(tower["id"])
                self.timings[key] = abilities.timings(trees["now"]) if trees else {}
            full = self.timings[key].get(ability["name"])
            found.append({"base": tower["base"], "name": ability["name"], "ready": ability["ready"],
                          "seconds_left": max(ability["cooldown"], 0) / FRAMES_PER_SECOND,
                          "seconds": full and full["seconds"]})  # fmt: skip
        return found

    def report(self):
        """Return live.Meter.report() with each tower's "model_dps" and "partial", "gaps" and "abilities"; or None.

        "model_dps" is what the tower's stats promise against one bloon,
        "model_most" with every projectile used up (None: no limit), and
        "partial" says that some of its attacks are not in that. "gaps" is
        {trait: round} of what comes soon and no placed tower handles,
        abilities and effects left aside.
        """
        if self.meter is None:
            return None
        found, last = self.meter.report(), self.meter.looks[-1]
        handled = set()
        for tower in found["towers"]:
            stats = (last["stats"] or {}).get(tower["id"])
            profile = self.profile(tower, stats) if stats else None
            tower["model_dps"] = profile and profile["single"]
            tower["model_most"] = profile and profile["most"]
            tower["partial"] = bool(profile and profile["unmodelled"])
            if profile:
                handled |= {name for name, can in profile["pops"].items() if can}
            if stats and stats["sees_camo"] and (stats["damage"] or (profile and profile["weapons"])):
                handled.add("camo")  # the game's own word, so it holds for attacks the profile does not know
        first, final = found["round"], last["state"]["end_round"] + 1
        soon = [row for row in self.rows if first <= row["round"] <= min(first + live.AHEAD, max(final, first))]
        return {**found, "gaps": live.gaps(soon, handled), "abilities": self.ready()}


def watch_for(game, seconds):
    """Watch the loaded match for `seconds` of real time and return the report, or raise."""
    watcher, end = Watcher(game), time.perf_counter() + seconds
    while True:
        watcher.look()
        if time.perf_counter() >= end:
            break
        time.sleep(LOOK_SECONDS)
    found = watcher.report()
    if found is None:
        raise ControlError(NO_MATCH)
    return found
