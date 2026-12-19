"""What the front ends show, gathered once: plain data for the menu pages and the MCP server alike.

Each view reads the game (and the config or history where needed) and
returns dicts and lists with no styling. `pages.py` paints them for the
terminal; `mcp_server.py` returns them as they are. A view that cannot be
built raises ControlError with a message for the user.
"""

import json

from ..core import settings
from ..play import safety, strategy
from ..play.actions import read_game
from ..rules import (
    budget,
    camera,
    costs,
    damage,
    discounts,
    knowledge,
    maker,
    maps,
    modes,
    needs,
    paragon,
    progress,
    records,
    rounds,
    terrain,
    towers,
    trials,
)
from .control import ControlError

ROUND_SETS = {"default": "DefaultRoundSet", "abr": "AlternateRoundSet"}
INCOME_SET = "DefaultIncomeSet"
HALF_CASH = 0.5
MADE_BY = "# Made by `btd6-bot make`, which replaces this file. Copy it under another name to change it."
FARM = "BananaFarm"
MATCH_FRAMES = 60  # per second of match time, which ability cooldowns count in
NO_TOWERS = ("track", "unplaceable", "removable", None)  # ground nothing can be built on; None is off the map
OVERHANG = 0.8  # share of a round tower's radius that has to be on good ground
EMPTY_ROOM = {"radius": 14.0}  # free ground wanted around an empty spot, in world units
EMPTY_STEP = 12  # distance between the spots looked at for one
LAST_HERO_ROUND = 100  # hero levels are followed to this round, freeplay included
MEDAL_ROWS = 12  # maps listed as closest to every medal
ACHIEVEMENT_ROWS = 12  # unfinished achievements listed, nearest first
DIFFICULTIES = "easy, medium, hard or impoppable"
MAP_CATEGORIES = "beginner, intermediate, advanced or expert"


def plain(name):
    """Reduce a typed or game name to lowercase letters and digits, for matching."""
    return "".join(character for character in str(name).lower() if character.isalnum())


def strategies():
    """Return {strategy key: "map, difficulty, mode"}, or "invalid: why" for one that does not load."""
    found = {}
    for key in strategy.available():
        try:
            plan = strategy.load(key)
            found[key] = f"{plan.map}, {plan.difficulty}, {plan.mode}"
        except strategy.Invalid as problem:
            found[key] = f"invalid: {problem}"
    return found


# -- paragons -----------------------------------------------------------------


def paragon_rows(game):
    """Return paragon progress for the catalogue's towers (see paragon.account_status), or raise."""
    found = game.paragons()
    if found is None:
        raise ControlError("Paragons cannot be read.")
    mine = {tower_id: info for tower_id, info in found.items() if tower_id in towers.GAME_NAMES}
    return paragon.account_status(mine, game.all_tower_xp())


def paragon_rules(game):
    """Return (rules, where they came from): the game's own, or the defaults."""
    rules = paragon.usable_rules(game.paragon_rules())
    if rules is paragon.DEFAULT_RULES:
        return rules, f"version {paragon.RULES_VERSION} values, game not readable"
    return rules, "read from the game"


def paragon_price(game, tower, difficulty, medium=None):
    """Return the price of `tower`'s paragon on `difficulty`; `medium` fills in an unread Medium price."""
    info = (game.paragons() or {}).get(towers.game_id(tower))
    medium = (info or {}).get("cost") or medium
    if not medium:
        raise ControlError("Unknown paragon tower: no price to work from.")
    if difficulty not in paragon.DIFFICULTY:
        raise ControlError(f"Difficulty is {DIFFICULTIES}.")
    return paragon.price(medium, difficulty)


def paragon_degree(game, tower, difficulty, tier5s=0, spent=0, pops=0, earned=0, totems=0, medium=None):
    """Return {"price", "power", "degree", "rules"} for a paragon with the given inputs."""
    rules, source = paragon_rules(game)
    cost = paragon_price(game, tower, difficulty, medium)
    parts = paragon.power(rules, cost, tier5s=tier5s, spent=spent, pops=pops, cash_earned=earned, totems=totems)
    return {"price": cost, "power": parts, "degree": paragon.degree(rules, parts["total"]), "rules": source}


# -- rounds and heroes --------------------------------------------------------


def round_income(game, which="default", first=1, last=40, half_cash=False):
    """Return a row per round (see rounds.income_table) from the game's own rounds, or raise."""
    if which not in ROUND_SETS:
        raise ControlError(f"Round set is {' or '.join(ROUND_SETS)}.")
    sets, incomes, cash = game.round_sets(), game.income_sets(), game.bloon_cash()
    if not (sets and incomes and cash) or ROUND_SETS[which] not in sets:
        raise ControlError("Round data cannot be read.")
    income = incomes.get(INCOME_SET) or next(iter(incomes.values()))
    factor = HALF_CASH if half_cash else 1.0
    return rounds.income_table(sets[ROUND_SETS[which]], cash, income, first, last, factor)


def round_needs(game, which="default", first=1, last=100):
    """Return {trait: [rounds]} from `first` to `last`: camo, lead, camo_lead, purple... (see needs), or raise."""
    if which not in ROUND_SETS:
        raise ControlError(f"Round set is {' or '.join(ROUND_SETS)}.")
    sets, bloons = game.round_sets(), game.bloon_models()
    if not sets or not bloons or ROUND_SETS[which] not in sets:
        raise ControlError("Round data cannot be read.")
    return needs.rounds_with(needs.by_round(sets[ROUND_SETS[which]], bloons, max(first, 1), last))


# -- costs and damage ---------------------------------------------------------


def price_tables(game):
    """Return every tower's price table, or raise."""
    tables = game.price_list()
    if not tables:
        raise ControlError("Prices cannot be read.")
    return tables


def tower_costs(game, tower, difficulty="hard", village_share=0.0):
    """Return {"tower", "in_match", "rows": [{"tiers", "upgrades", "total"}]}, cheapest first, or raise.

    In a match the prices are that match's and `difficulty` is not used.
    Knowledge is included, except discounts on only the first few towers.
    `village_share` is what villages take off, e.g. 0.15.
    """
    if difficulty not in costs.DIFFICULTY:
        raise ControlError(f"Difficulty is {DIFFICULTIES}.")
    if not 0 <= village_share < 1:
        raise ControlError("The village share is from 0 to 1, e.g. 0.15.")
    tower_id = towers.game_id(tower)
    table = price_tables(game).get(tower_id)
    if table is None:
        raise ControlError(f"No upgrade prices for '{tower}'.")
    in_match = game.state() is not None
    effects = knowledge.active(game.knowledge())
    if in_match:
        effects = knowledge.not_in_match_prices(effects)
    else:
        table = costs.at_difficulty(table, difficulty)
    table = costs.after_discounts(table, tower_id, effects, village_share)
    return {"tower": tower_id, "in_match": in_match, "rows": costs.all_totals(table)}


def tower_damage(game, tower, difficulty="hard"):
    """Return tower_costs with each row's "damage" (see damage.profile, without its weapons), or raise.

    Outside a match, or in one, these are the tower's own stats, without buffs.
    """
    found = tower_costs(game, tower, difficulty)
    for row in found["rows"]:
        name = found["tower"] + ("-" + "".join(map(str, row["tiers"])) if any(row["tiers"]) else "")
        tree = game.tower_model(name)
        profile = damage.profile(tree) if tree else None
        row["damage"] = profile and {key: value for key, value in profile.items() if key != "weapons"}
    return found


def strategy_budget(game, name):
    """Return whether strategy `name` can pay for its steps in time (see budget.check), or raise.

    Adds "strategy", "rounds" ([first, last]) and "starting_cash".
    """
    try:
        plan = strategy.load(name)
    except strategy.Invalid as problem:
        raise ControlError(f"Strategy problem: {problem}") from None
    setup, effects, income, tables, locked = match_numbers(game, plan.difficulty, plan.mode)
    entry = settings.map_entry(settings.load(), plan.map) or {"spots": {}}
    places = {
        name: camera.fraction_to_world(entry["spots"][tower["spot"]]["fx"], entry["spots"][tower["spot"]]["fy"])
        for name, tower in plan.towers.items()
        if entry["spots"].get(tower["spot"])
    }
    obstacles = next((found for name, found in game.obstacles().items()
                      if maps.is_map(plan.map, name, entry.get("game_name"))), {})  # fmt: skip
    walk = budget.Walk(
        plan.towers, tables, effects, setup, income, game.tower_model, places, obstacles, locked
    )  # fmt: skip
    found = budget.check([step for step in plan.flat_steps() if step["do"] != "shuffle"], walk)
    return {"strategy": plan.key, "rounds": [setup["first"], setup["last"]], "starting_cash": setup["cash"], **found}


def keep_ground(game):
    """Save the ground of the loaded map for planning outside a match. Return it, or None if there is none to read."""
    found, info = read_game(game, "terrain"), read_game(game, "match_info")
    if not found or not info:
        return None
    path = ground_path(maps.key_for(info["map"]))
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(found), encoding="utf-8")
    return found


def ground_path(map_name):
    """Return where the ground of a map is kept."""
    return settings.home() / "grounds" / f"{map_name}.json"


def saved_ground(map_name):
    """Return what keep_ground saved for a map, or None."""
    path = ground_path(map_name)
    if not path.exists():
        return None
    found = json.loads(path.read_text(encoding="utf-8"))
    return {**found, "tracks": [[tuple(point) for point in track] for track in found["tracks"]]}


def hero_for(game, setup, tables):
    """Return the hero picked in the game as maker.Maker takes it, or None. Adds its price to `tables`."""
    chosen, levels = (read_game(game, "heroes") or {}).get("selected"), read_game(game, "hero_levels") or {}
    tree = game.tower_model(chosen) if chosen in levels else None
    if not tree or not tree["values"].get("cost"):
        return None
    nothing = [[None] * costs.TOP_TIER] * 3
    table = costs.at_difficulty({"tower": tree["values"]["cost"], "paths": nothing, "names": nothing}, setup["price"])
    tables["hero"] = table

    def reached(placed):
        rows = rounds.hero_progress(levels[chosen], placed, setup["last"], setup["last"])
        return {number: level for number, level, _ in rows}

    return {"cost": table["tower"], "levels": reached,
            "model": lambda level: game.tower_model(chosen if level == 1 else f"{chosen} {level}")}  # fmt: skip


def make_strategy(game, cfg, name, difficulty, mode="standard", margins=None, ground=None, enough=maker.ENOUGH):
    """Propose a strategy for the loaded map (see rules.maker), save it as `name` and its spots in `cfg`, or raise.

    With `ground`, as saved_ground() gives it, no match has to be loaded.

    Replaces only a strategy made this way before. Returns {"strategy",
    "path", "rounds" ([first, last]), "map", "gaps" (rounds without an answer), "buys", "cash_left", "strengths",
    "no_key" (towers left out because the bot cannot press their key)}.
    """
    if difficulty not in maps.MODES or mode not in maps.MODES[difficulty]:
        raise ControlError(f"No mode '{mode}' on '{difficulty}'.")
    if mode in maker.UNSUPPORTED:
        raise ControlError(f"Strategies for {mode} cannot be made yet.")
    old = strategy.available().get(name)
    if old is not None and MADE_BY not in old.read_text(encoding="utf-8"):
        raise ControlError(f"There is a strategy '{name}' that was not made by the bot. Choose another name.")
    now = ground or keep_ground(game)
    if now is None:
        raise ControlError("Open the map first, in Sandbox for example: its ground is read from the match.")
    map_name = maps.key_for(now["map"])
    entry = settings.map_entry(cfg, map_name)
    if entry is None:
        raise ControlError(f"The menu location of {map_name} is not known.")
    numbers, sets = match_numbers(game, difficulty, mode), game.round_spawns()
    bloons = game.bloon_models(base=True)
    if not sets or not bloons:
        raise ControlError("Round data cannot be read.")
    bindings = game.hotkeys()
    unusable = towers.from_game(bindings)[1] if bindings else {}
    kinds = [kind for kind in maker.SHOOTERS if kind not in unusable]
    found = maker.Maker(
        numbers, sets[numbers[0]["round_set"]], bloons, now, game.tower_model, footprint, margins, kinds,
        None if "hero" in unusable else hero_for(game, numbers[0], numbers[3]), enough
    ).make()  # fmt: skip
    spots = {f"{name}-{tower}": camera.to_point(*position) for tower, position in found["places"].items()}
    data = {
        "name": name,
        "map": map_name,
        "difficulty": difficulty,
        "mode": mode,
        "towers": {tower: {**what, "spot": f"{name}-{tower}"} for tower, what in found["towers"].items()},
        "steps": found["steps"],
    }
    try:
        path = strategy.save_user(name, MADE_BY + "\n\n" + strategy.to_toml(data))
    except strategy.Invalid as problem:
        raise ControlError(f"Strategy problem: {problem}") from None
    with settings.config_lock:
        kept = {spot: at for spot, at in entry["spots"].items() if not spot.startswith(f"{name}-")}
        entry["spots"] = {**kept, **spots}
        if not entry["spots"].get("safe") and (safe := empty_spot(game, found["places"].values(), now)):
            entry["spots"]["safe"] = safe
    settings.save(cfg)
    no_key = [kind for kind in maker.SHOOTERS if kind in unusable]
    rounds_played = [numbers[0]["first"], numbers[0]["last"]]
    return {"strategy": name, "path": str(path), "rounds": rounds_played, "map": map_name,
            "gaps": found["gaps"], "buys": found["buys"],
            "cash_left": found["cash_left"], "strengths": found["strengths"], "no_key": no_key}  # fmt: skip


def copy_made(cfg, name, map_name):
    """Return what make_strategy saved as `name`: its text and its spots, for put_back."""
    spots = cfg["maps"][map_name]["spots"]
    text = strategy.available()[name].read_text(encoding="utf-8")
    return text, {spot: at for spot, at in spots.items() if spot.startswith(f"{name}-")}


def put_back(cfg, name, map_name, copied):
    """Save again what copy_made returned."""
    text, spots = copied
    strategy.save_user(name, text)
    with settings.config_lock:
        entry = cfg["maps"][map_name]
        kept = {spot: at for spot, at in entry["spots"].items() if not spot.startswith(f"{name}-")}
        entry["spots"] = {**kept, **spots}
    settings.save(cfg)


def match_numbers(game, difficulty, mode):
    """Return (setup, effects, income, tables, locked) of a match as budget.Walk takes them, or raise."""
    modes_found, tables = game.modes(), game.base_prices()
    if not modes_found or not tables:
        raise ControlError("Prices or modes cannot be read.")
    setup = modes.setup_of(modes_found, difficulty, mode)
    effects = knowledge.active(game.knowledge()) if setup["knowledge"] else []
    setup["cash"] = round(setup["cash"]) + budget.starting_bonus(effects)
    which = next((key for key, name in ROUND_SETS.items() if name == setup["round_set"]), "default")
    rows = round_income(game, which, setup["first"], setup["last"])
    income = {row["round"]: round(row["total"] * setup["income"]) for row in rows}
    tables = {key: costs.at_difficulty(table, setup["price"]) for key, table in tables.items()}
    unlocked = game.unlocked_upgrades()
    every = {upgrade for table in tables.values() for path in table["names"] for upgrade in path}
    hero_for(game, setup, tables)
    return setup, effects, income, tables, every - set(unlocked) if unlocked else set()


def spend_plan(game, tower=None):
    """Return the upgrades that leave the least cash in the loaded match (see costs.spend_plan), or raise.

    Only towers of type `tower` are upgraded, or all of them. Nothing is bought.
    """
    state, placed = game.state(), game.towers()
    if state is None or placed is None:
        raise ControlError("No match is loaded, or its towers cannot be read.")
    tables, zones = price_tables(game), game.discount_zones()
    unlocked = game.unlocked_upgrades()
    if zones is None or unlocked is None:
        raise ControlError("Village discounts or unlocked upgrades cannot be read.")
    effects = knowledge.not_in_match_prices(knowledge.active(game.knowledge()))
    wanted = tower and towers.game_id(tower)
    standing = []
    for entry in placed:
        table = tables.get(entry["base"])
        if entry["is_hero"] or table is None or (wanted and entry["base"] != wanted) or not costs.legal(entry["tiers"]):
            continue
        share = discounts.share_at(zones, entry["position"], 1, entry["id"])
        standing.append({**entry, "table": costs.after_discounts(table, entry["base"], effects, share)})
    names = {name for entry in standing for path in entry["table"]["names"] for name in path if name}
    plan = costs.spend_plan(int(state["cash"]), standing, names - set(unlocked))
    bases = {entry["id"]: entry["base"] for entry in standing}
    return {**plan, "buy": [{"tower": bases[step["id"]], **step} for step in plan["buy"]]}


def hero_names(game):
    """Return {plain name: hero id} for every hero whose levels the game gives, or raise."""
    levels = game.hero_levels()
    if not levels:
        raise ControlError("Hero levels cannot be read.")
    names = {plain(hero): hero for hero in levels}
    names.update({plain(progress.shown(hero)): hero for hero in levels})  # "Obyn Greenfoot" as well as "ObynGreenfoot"
    return names


def hero_levels(game, hero, category="beginner", difficulty="hard", placed=1, bonus=0.0):
    """Return {"hero", "xp_per_level", "level_reached_at_round", "last_round"} for a hero in a match.

    `bonus` is knowledge, e.g. 0.1 for +10%.
    """
    hero_id = hero_names(game).get(plain(hero))
    if hero_id is None:
        raise ControlError(f"Unknown hero '{hero}'.")
    if category not in rounds.MAP_XP:
        raise ControlError(f"Map category is {MAP_CATEGORIES}.")
    if difficulty not in rounds.LAST_ROUND:
        raise ControlError(f"Difficulty is {DIFFICULTIES}.")
    levels = game.hero_levels()[hero_id]
    last = rounds.LAST_ROUND[difficulty]
    timeline = rounds.hero_progress(levels, max(placed, 1), max(last, LAST_HERO_ROUND), last, category, bonus)
    return {
        "hero": hero_id,
        "xp_per_level": levels,
        "level_reached_at_round": rounds.level_rounds(timeline),
        "last_round": last,
    }


# -- the account --------------------------------------------------------------


def achievements(game, rows=ACHIEVEMENT_ROWS):
    """Return solo achievement progress with readable rewards (see progress.achievement_summary)."""
    summary = progress.achievement_summary(game.achievements())

    def item(entry):
        """Return the parts of an achievement worth showing."""
        return {"name": entry["name"], "progress": entry["progress"], "goal": entry["goal"],
                "hidden": entry.get("hidden", False), "reward": progress.parse_loot(entry["loot"])}  # fmt: skip

    return {"solo": summary["solo"], "claimed": summary["claimed"],
            "ready_to_claim": [item(e) for e in summary["ready"]],
            "nearest": [item(e) for e in summary["closest"][:rows]]}  # fmt: skip


def medals(game, rows=MEDAL_ROWS):
    """Return medal totals and the maps closest to every single-player medal (see progress.medal_summary)."""
    summary = progress.medal_summary(game.medals())
    return {
        **{key: value for key, value in summary.items() if key != "closest"},
        "closest": [{"map": m, "earned": e, "missing": x} for m, e, x in summary["closest"][:rows]],
    }


def medal_details(game, names=None):
    """Return a row per map, difficulty and mode played: wins, best round and a no-save win, or raise.

    `names` limits the rows to those maps, in that order. Each row is
    {"map", "difficulty", "mode", "times", "best_round", "no_save"}; a
    field the game does not give is None.
    """
    details = game.medal_details()
    if details is None:
        raise ControlError("Medal details cannot be read.")
    return [
        {"map": name, "difficulty": difficulty, "mode": mode, **info}
        for name in (details if names is None else [n for n in names if n in details])
        for difficulty, modes in details[name].items()
        for mode, info in modes.items()
    ]


def bot_maps(cfg):
    """Return the plain names of the map the bot would pick (the chosen strategy's), or an empty set."""
    try:
        wanted = strategy.load(cfg["strategy"]).map
    except strategy.Invalid:
        return set()
    entry = cfg.get("maps", {}).get(wanted, {})
    names = [wanted, entry.get("game_name") or "", *maps.MAP_IDS.get(wanted, [])]
    return {plain(name) for name in names if name}


def saved_games(game, cfg):
    """Return the profile's saves, each with "overwritten" when the bot's next match replaces it, or raise.

    Picking a map that has a save brings up "Overwrite save?" whatever the
    difficulty and mode, and the bot answers OK, so any save on its map goes.
    """
    saves = game.saved_games()
    if saves is None:
        raise ControlError("Saved games cannot be read.")
    mine = bot_maps(cfg)

    def replaced(save):
        """Tell whether the save's map is the bot's, by game id or by its snake-case name."""
        name = save["map"] or ""
        return bool(name) and (plain(name) in mine or plain(maps.key_for(name)) in mine)

    return [{**save, "overwritten": replaced(save)} for save in saves]


def account_progress(game):
    """Return account progression (see the reader's progress()) with sets as sorted lists, or raise."""
    found = game.progress()
    if found is None:
        raise ControlError("Account progress cannot be read.")
    return {key: sorted(value) if isinstance(value, set | frozenset) else value for key, value in found.items()}


def lifetime_stats(game):
    """Return the game's lifetime counters by its own names, or raise."""
    found = game.stats()
    if found is None:
        raise ControlError("Lifetime statistics cannot be read.")
    return found


def events(game):
    """Return event info, read only, with the next daily reward as ISO text (or None), or raise."""
    found = game.events()
    if found is None:
        raise ControlError("Events cannot be read.")
    due = found["daily_reward"]["next"]
    return {**found, "daily_reward": {**found["daily_reward"], "next": due.isoformat() if due else None}}


def screen(game):
    """Return {"menu", "in_game", "transitioning", "selection"}: where the game is, or raise.

    `menu` is the menu showing, None in a match; `selection` is the map,
    difficulty and mode picked on the menus, None when it does not read.
    """
    state = game.menu()
    if state is None:
        raise ControlError("The game's screen cannot be read; it may be between screens.")
    return {"menu": state["name"], "in_game": state["in_game"], "transitioning": state["transitioning"],
            "selection": game.selection()}  # fmt: skip


def screen_name(game):
    """Return a short name for the game's screen ("MainMenuUi", "in a match"), or None if unreadable."""
    try:
        found = screen(game)
    except ControlError:
        return None
    return found["menu"] or ("in a match" if found["in_game"] else None)


def match_view(game):
    """Return {"towers", "selected", "placement"} for the loaded match, or raise when none is."""
    placed = game.towers()
    if placed is None:
        raise ControlError("No match is loaded, or its towers cannot be read.")
    return {"towers": placed, "selected": game.selected_tower(), "placement": game.placement()}


def ground(game):
    """Return the loaded map's ground as terrain() has it, or raise."""
    found = game.terrain()
    if found is None:
        raise ControlError("No match is loaded, or its map cannot be read.")
    return found


def footprints(game):
    """Return [(position, footprint)] of the towers in the match; one whose model does not read is left out."""
    models = ((tower, game.tower_model(tower["name"])) for tower in game.towers() or [])
    return [(tower["position"], footprint(model)) for tower, model in models if model and footprint(model)]


def footprint(model):
    """Return the footprint in a tower model tree, as rules.terrain takes it, or None."""
    found = model["children"].get("footprint")
    if not found:
        return None
    values = found[0]["values"]
    return values if "radius" in values else {"width": values["xWidth"], "height": values["yWidth"]}


def how_it_fits(now, position, size, taken, on):
    """Return "yes", "tight" (round and over an edge by no more than the game has been seen to allow) or "no"."""
    if on in NO_TOWERS:
        return "no"
    if terrain.fits(now, position, size, taken, on=(on,)):
        return "yes"
    if "radius" not in size or any(terrain.overlap(position, size, *other) for other in taken):
        return "no"
    return "tight" if terrain.fits(now, position, {"radius": size["radius"] * OVERHANG}, on=(on,)) else "no"


def map_ground(game):
    """Return {"map", "ground", "obstacles", "cost_to_remove_all"} of the loaded map, or raise."""
    found = ground(game)
    return {
        "map": found["map"],
        "ground": sorted({area["type"] for area in found["areas"] if not area["disabled"]}),
        "obstacles": [
            {"name": one["name"], "cost": one["cost"], "removed": not one["active"],
             "at": camera.to_point(*one["position"]),
             "ground_below": terrain.ground_at(terrain.without(found, [one])["areas"], one["position"])}
            for one in found["removables"]
        ],
        "cost_to_remove_all": terrain.removal_cost(found["removables"]),
    }  # fmt: skip


def farm_spots(game):
    """Return {"centre", "around"}, window points for a grid of farms around the towers standing, or raise."""
    model = game.tower_model(FARM)
    found = model and terrain.farm_grid(ground(game), footprint(model), footprints(game))
    if not found:
        raise ControlError("There is no room for a grid of farms on this map.")
    return {"centre": camera.to_point(*found["centre"]), "around": [camera.to_point(*one) for one in found["around"]]}


def check_spot(game, tower, point):
    """Return what tower `tower`, such as "dart" or "dart 0-2-4", would have at window position `point`, or raise.

    "fits" is "yes", "tight" (a little over an edge, which the game may
    allow) or "no".
    The lengths of track are in world units, for now and with every
    obstacle removed.
    """
    kind, _, tiers = tower.partition(" ")
    name = towers.game_id(towers.normalize(kind)) + (f"-{tiers.replace('-', '')}" if tiers else "")
    model = game.tower_model(name)
    if not model:
        raise ControlError(f"There is no tower model called {name}.")
    here = camera.fraction_to_world(point["fx"], point["fy"])
    now, reach = ground(game), model["values"].get("range", 0.0)
    cleared = terrain.without(now, now["removables"])
    through = bool(model["values"].get("ignoreBlockers"))
    under = terrain.ground_at(now["areas"], here)
    return {
        "ground": under,
        "ground_without_obstacles": terrain.ground_at(cleared["areas"], here),
        "fits": how_it_fits(now, here, footprint(model), footprints(game), under),
        "range": reach,
        "sees_through_obstacles": through,
        "track": terrain.track_in_range(now, here, reach, through),
        "track_without_obstacles": terrain.track_in_range(cleared, here, reach, through),
    }


def empty_spot(game, planned=(), ground=None):
    """Return a window point of open ground, clear of towers and `planned` positions, or None.

    On the loaded map, or on `ground` as saved_ground() gives it.
    """
    found = ground or read_game(game, "terrain")
    if found is None:
        return None
    taken = footprints(game) + [(position, EMPTY_ROOM) for position in planned]
    (left, top), (right, bottom) = camera.fraction_to_world(0.2, 0.15), camera.fraction_to_world(0.8, 0.85)
    for x in range(round(left), round(right), EMPTY_STEP):
        for y in range(round(top), round(bottom), EMPTY_STEP):
            if terrain.fits(found, (x, y), EMPTY_ROOM, taken):
                return camera.to_point(x, y)
    return None


def match_abilities(game):
    """Return [{tower, base, name, ready, seconds_left, key}] of the placed towers' abilities, or raise."""
    found, placed = game.abilities(), game.towers()
    if found is None or placed is None:
        raise ControlError("No match is loaded, or its abilities cannot be read.")
    bases = {tower["id"]: tower["base"] for tower in placed}
    keys = {
        (one["tower"], one["name"]): None if slot["modifier"] else towers.key_name(slot["path"])
        for slot in game.ability_keys() or []
        for one in slot["abilities"]
    }
    return [
        {"tower": one["tower"], "base": bases.get(one["tower"]), "name": one["name"], "ready": one["ready"],
         "seconds_left": max(one["cooldown"], 0) / MATCH_FRAMES, "key": keys.get((one["tower"], one["name"]))}
        for one in found
    ]  # fmt: skip


def timings(cfg):
    """Return where the time of the strategy's last matches went (see records.timings), or raise."""
    key = cfg["strategy"]
    found = records.timings([entry for entry in settings.history() if entry.get("strategy") == key])
    if found is None:
        raise ControlError(f"No timed match of {key} yet. Timings come with the next one it finishes.")
    return {"strategy": key, **found}


def strategy_results(names=()):
    """Return [{"strategy", "plays", **trials.summary}] of the strategies measured so far, or raise.

    Strategies for the same map, difficulty and mode stand together, best
    first. `names` limits it to those strategies.
    """
    plays = strategies()
    found = [
        {"strategy": key, "plays": plays.get(key, "no longer there"), **summary}
        for key, summary in trials.compare(settings.history())
        if not names or key in names
    ]
    if not found:
        raise ControlError("No measured match yet. Every match from now on is measured.")
    return sorted(found, key=lambda row: row["plays"])


def safety_view(game, cfg):
    """Return the account flag, the safety rules, today's and this week's play, and what blocks play now."""
    rules = safety.policy(cfg)
    history = settings.history()
    today = records.today()
    day_seconds, day_matches = records.played(history, {today})
    week_seconds, _ = records.played(history, records.recent_days(today, safety.WEEK_DAYS))
    return {
        "flagged": game.is_flagged(),
        "rules": rules,
        "today_seconds": day_seconds,
        "today_matches": day_matches,
        "today_cap_hours": safety.day_cap(cfg["session"].get("daily_hours", 0), rules["daily_jitter"], today),
        "week_seconds": week_seconds,
        "blocked": safety.Guard(cfg, game, history=history).blocked(),
    }
