"""Account pages of the menu: an overview, then one page per subject.

Every page reads the game when it is opened, so it shows the current
state. Pages only read memory; nothing here sends input to the game.
"""

from rich.markup import escape

from ..core import settings, ui
from ..rules import costs, knowledge, needs, paragon, progress, records, rounds, towers
from . import views, watch
from .control import ControlError

PARAGON_BAR = 12  # width of the unlock progress bar
INSTA_TIERS_SHOWN = 6  # tier sets listed per tower, best first
LIVE_ROWS = 15  # towers listed while watching a match
INCOME_ROWS = 30  # longer round tables show their first and last third of this
DEFAULT_MEDIUM_PRICE = 500_000  # suggested when a paragon's price cannot be read
DATE_CHARS = 16  # "YYYY-MM-DD HH:MM" of an ISO time


def overview(game, cfg):
    """Print one panel that sums up the account."""
    account = game.account()
    rows = []
    flagged = game.is_flagged()
    if flagged is not None:
        rows.append(("Account flag", ui.paint("FLAGGED: the bot will not play", "bad") if flagged
                     else ui.paint("clean", "good")))  # fmt: skip
    if account:
        per_match = records.expected_money(settings.history(), cfg["strategy"])
        money = ui.paint(f"{account['monkey_money']:,}", "accent")
        money += ui.paint(f"  about +{per_match:,.0f} per match", "dim") if per_match else ""
        rows += [("Monkey money", money), ("Rank", ui.paint(account["rank"]))]
    heroes = game.heroes()
    if heroes:
        owned = len(heroes["owned"] & heroes["prices"].keys())  # the profile also keeps heroes no longer sold
        cost = progress.heroes_cost(heroes)
        rows.append(("Heroes", ui.paint(f"{owned} of {len(heroes['prices'])} owned")
                     + (ui.paint(f"  {cost:,} MM for the rest", "dim") if cost else "")))  # fmt: skip
    medals = progress.medal_summary(game.medals())
    if medals["maps"]:
        rows.append(("Medals", ui.paint(f"{medals['earned']:,} of {medals['possible']:,}")
                     + ui.paint(f"  {medals['complete']} maps complete", "dim")))  # fmt: skip
    achievements = progress.achievement_summary(game.achievements())
    if achievements["solo"]:
        ready = len(achievements["ready"])
        rows.append(("Achievements", ui.paint(f"{achievements['claimed']} of {achievements['solo']} solo claimed")
                     + (ui.paint(f"  {ready} ready to claim", "good") if ready else "")))  # fmt: skip
    instas = game.insta_monkeys()
    if instas is not None:
        rows.append(("Insta monkeys", ui.paint(f"{progress.insta_total(instas):,}")
                     + ui.paint(f"  across {len(instas)} towers", "dim")))  # fmt: skip
    powers = game.powers()
    if powers is not None:
        rows.append(("Powers", ui.paint(f"{sum(powers.values()):,}")
                     + ui.paint(f"  of {sum(1 for c in powers.values() if c)} kinds", "dim")))  # fmt: skip
    options = game.game_settings()
    if options:
        names = {"auto_start": "auto start", "double_cash": "double cash", "drop_and_lock": "drop and lock",
                 "hints": "hints"}  # fmt: skip
        rows.append(("Game settings", "  ".join(
            ui.paint(f"{label} {'on' if options[key] else 'off'}", "good" if options[key] else "dim")
            for key, label in names.items()
        )))  # fmt: skip
    info = game.knowledge()
    if info:
        state = ui.paint("on", "good") if info["enabled"] else ui.paint("switched off in the game", "warn")
        rows.append(("Knowledge", ui.paint(f"{len(info['owned'])} owned, ") + state))
    ui.panel("Account", rows or [("Profile", ui.paint("cannot be read", "warn"))])


def heroes_page(game):
    """Print the heroes not owned yet, their prices, and what is left to save."""
    heroes = game.heroes()
    if not heroes:
        ui.warn("Heroes cannot be read.")
        return
    account = game.account()
    missing = progress.missing_heroes(heroes)
    owned = sorted(progress.shown(hero) for hero in heroes["owned"] & heroes["prices"].keys())
    ui.heading(f"Heroes: {len(owned)} of {len(heroes['prices'])} owned")
    ui.rows([("Selected", ui.paint(progress.shown(heroes["selected"] or "?"), "accent")),
             ("Owned", ui.paint(", ".join(owned)))])  # fmt: skip
    if not missing:
        ui.say(ui.paint("Every hero is owned.", "good"))
        return
    balance = account["monkey_money"] if account else None
    body, running = [], 0
    for hero, price in missing:
        running += price
        reach = ui.paint("affordable", "good") if balance is not None and balance >= running else ""
        body.append([escape(progress.shown(hero)), f"{price:,}", f"{running:,}", reach])
    ui.say()
    ui.table(["To buy", "Price>", "Running total>", ""], body)
    if balance is not None:
        left = max(progress.heroes_cost(heroes) - balance, 0)
        ui.say(ui.paint(f"You have {balance:,} monkey money; {left:,} to go for all of them.", "dim"))


def medals_page(game):
    """Print medal totals and the maps closest to every single-player medal."""
    summary = progress.medal_summary(game.medals())
    if not summary["maps"]:
        ui.warn("Medals cannot be read.")
        return
    ui.heading(f"Medals: {summary['earned']:,} of {summary['possible']:,}, {summary['complete']} maps complete")
    body = [
        [escape(progress.shown(name)), f"{earned}/{progress.MEDALS_PER_MAP}",
         escape(progress.compact_missing(missing))]
        for name, earned, missing in summary["closest"][: views.MEDAL_ROWS]
    ]  # fmt: skip
    ui.table(["Closest maps", "Medals>", "Missing"], body)
    ui.say(ui.paint(f"Counted over the {summary['maps']} maps you have opened; co-op medals are not counted.", "dim"))
    closest = [name for name, _, _ in summary["closest"][: views.MEDAL_ROWS]]
    try:
        rows = views.medal_details(game, closest)
    except ControlError as problem:  # the totals above still stand
        ui.say(ui.paint(str(problem), "warn"))
        return
    ui.say()
    ui.table(["Map", "Difficulty", "Mode", "Wins>", "Best round>", "No-save win"], [
        [escape(progress.shown(row["map"])), escape(row["difficulty"]), escape(progress.shown(row["mode"])),
         unknown(row["times"]), unknown(row["best_round"]),
         "?" if row["no_save"] is None else ui.paint("yes", "good") if row["no_save"] else "no"]
        for row in rows
    ])  # fmt: skip


def unknown(value):
    """Return a number as text with thousands separators, or "?" for one the game did not give."""
    return "?" if value is None else f"{value:,}"


def saves_page(game, cfg):
    """Print the saved games, marking the ones the bot's next match would overwrite."""
    saves = views.saved_games(game, cfg)
    ui.heading(f"Saved games: {len(saves)}")
    if not saves:
        ui.say(ui.paint("No saved games.", "dim"))
        return
    body = [
        [escape(progress.shown(save["map"] or "?")), escape(save["difficulty"] or "?"),
         escape(progress.shown(save["mode"] or "?")), unknown(save["round"]),
         ui.paint("won, in freeplay", "good") if save["won"] else "",
         ui.paint("bot overwrites", "warn") if save["overwritten"] else ""]
        for save in saves
    ]  # fmt: skip
    ui.table(["Map", "Difficulty", "Mode", "Round>", "", ""], body)
    ui.say(ui.paint("Starting any match on a map with a save replaces that save, whatever its difficulty and mode.",
                    "dim"))  # fmt: skip


def progress_page(game):
    """Print veteran rank, knowledge points, trophies, towers being unlocked and paragons bought."""
    found = views.account_progress(game)
    ui.heading("Progress")
    trophies = unknown(found["trophies"])
    if found["lifetime_trophies"] is not None:
        trophies += ui.paint(f"  {found['lifetime_trophies']:,} earned in all", "dim")
    paragons = found["paragons_purchased"]
    ui.rows([
        ("Veteran rank", ui.paint(unknown(found["veteran_rank"]))
         + ui.paint(f"  {unknown(found['veteran_xp'])} XP", "dim")),
        ("Knowledge points", ui.paint(unknown(found["knowledge_points"]))),
        ("Trophies", ui.paint(trophies)),
        ("Paragons owned", ui.paint("?" if paragons is None else
                                    ", ".join(shown_tower(p) for p in paragons) or "none")),
    ])  # fmt: skip
    if found["unlock_progress"]:
        ui.say()
        body = [[escape(progress.shown(tower)), f"{xp:,}"] for tower, xp in sorted(found["unlock_progress"].items())]
        ui.table(["Being unlocked", "XP>"], body)


def stats_page(game):
    """Print the game's own lifetime counters."""
    found = views.lifetime_stats(game)
    ui.heading("Lifetime statistics")
    # The game's camelCase names read as words once spaced ("bloonsPopped" -> "Bloons Popped").
    ui.table(["Counter", "Count>"], [[escape(progress.shown(name[:1].upper() + name[1:])), unknown(value)]
                                      for name, value in found.items()])  # fmt: skip


def events_page(game):
    """Print collection event amounts and when the next daily reward is due; read only."""
    found = views.events(game)
    ui.heading("Events")
    due = found["daily_reward"]["next"]
    ui.rows([("Next daily reward", ui.paint(due.replace("T", " ")[:DATE_CHARS] + " UTC" if due else "unknown")),
             ("Daily reward day", ui.paint(unknown(found["daily_reward"]["index"])))])  # fmt: skip
    if found["collection"]:
        ui.say()
        body = [[escape(progress.shown(event)), unknown(info["collected"]), unknown(info["rewarded_for"])]
                for event, info in found["collection"].items()]  # fmt: skip
        ui.table(["Collection event", "Collected>", "Rewarded for>"], body)
    ui.say(ui.paint("Shown only; the bot never plays or claims events.", "dim"))


def achievements_page(game):
    """Print solo achievements ready to claim, and the ones nearest to done."""
    summary = views.achievements(game)
    if not summary["solo"]:
        raise ControlError("Achievements cannot be read.")
    ui.heading(f"Achievements: {summary['claimed']} of {summary['solo']} solo claimed")
    if summary["ready_to_claim"]:
        ui.say(ui.paint("Ready to claim in the game:", "good"))
        for item in summary["ready_to_claim"]:
            ui.say(f"  {escape(progress.shown(item['name']))}  " + ui.paint(", ".join(item["reward"]), "dim"))
        ui.say()
    body = []
    for item in summary["nearest"]:
        share = item["progress"] / item["goal"] if item["goal"] else 0
        body.append([
            escape(progress.shown(item["name"])) + (ui.paint(" (hidden)", "dim") if item["hidden"] else ""),
            f"{item['progress']:,.0f} / {item['goal']:,}",
            f"{share:.0%}",
            escape(", ".join(item["reward"])),
        ])  # fmt: skip
    ui.table(["Nearest to done", "Progress>", ">", "Reward"], body)
    ui.say(
        ui.paint("Co-op achievements are left out. Some others need online modes, which the bot never plays.", "dim")
    )


def instas_page(game, cfg):
    """Print insta monkeys per tower, best tiers first, and the insta goals."""
    instas = game.insta_monkeys()
    if instas is None:
        ui.warn("Insta monkeys cannot be read.")
        return
    ui.heading(f"Insta monkeys: {progress.insta_total(instas):,} across {len(instas)} towers")
    body = []
    for tower, owned in sorted(instas.items(), key=lambda item: -progress.insta_total(instas, item[0])):
        best = sorted(owned.items(), key=lambda item: (-sum(map(int, item[0].split("-"))), item[0]))
        shown = "  ".join(f"{tiers}" + (f" ×{count}" if count > 1 else "") for tiers, count in best[:INSTA_TIERS_SHOWN])
        more = len(best) - INSTA_TIERS_SHOWN
        body.append([escape(progress.shown(tower)), str(progress.insta_total(instas, tower)),
                     escape(shown) + (ui.paint(f"  +{more} more", "dim") if more > 0 else "")])  # fmt: skip
    ui.table(["Tower", "Count>", "Best tiers"], body)
    goals = cfg.get("insta_goals", {})
    if goals:
        left = progress.insta_goals_left(goals, instas)
        text = ", ".join(f"{progress.shown(k)} {v} more" for k, v in left.items()) or "all reached"
        ui.say(ui.paint("Goals: ", "label") + ui.paint(text, "good" if not left else ""))


def powers_page(game):
    """Print the powers owned."""
    powers = game.powers()
    if powers is None:
        ui.warn("Powers cannot be read.")
        return
    ui.heading(f"Powers: {sum(powers.values()):,}")
    ordered = sorted(powers.items(), key=lambda item: (-item[1], item[0]))
    half = -(-len(ordered) // 2)
    body = []
    for left, right in zip(ordered[:half], [*ordered[half:], None][:half], strict=True):
        row = [escape(progress.shown(left[0])), str(left[1])]
        row += [escape(progress.shown(right[0])), str(right[1])] if right else ["", ""]
        body.append(row)
    ui.table(["Power", "Count>", "Power", "Count>"], body)


def knowledge_page(game):
    """Print the monkey knowledge the bot accounts for, grouped by what it changes."""
    info = game.knowledge()
    if not info:
        ui.warn("Monkey knowledge cannot be read.")
        return
    state = "on" if info["enabled"] else "switched off in the game, so the bot plans without it"
    ui.heading(f"Monkey knowledge: {len(info['owned'])} owned, {state}")
    if info["disabled"]:
        ui.say(ui.paint("Disabled: " + ", ".join(info["disabled"]), "warn"))
    groups = [
        ("Tower prices", "TowerDiscount"),
        ("Upgrade prices", "UpgradeCost"),
        ("Free towers", "FreeTower"),
        ("Starting cash", "StartingCash"),
        ("Tower XP", "TowerXp"),
        ("Monkey money", "MonkeyMoney"),
    ]
    body = []
    for title, kind in groups:
        for index, effect in enumerate(e for e in knowledge.active(info) if e["kind"] == kind):
            label = ui.paint(title, "label") if index == 0 else ""
            body.append([label, escape(effect["knowledge"]), escape(knowledge.describe(effect))])
    ui.table(["", "Knowledge", "Effect"], body)


PAGES = [
    "Profile",
    ("h", "Heroes"),
    ("m", "Medals"),
    ("a", "Achievements"),
    ("i", "Insta monkeys"),
    ("p", "Powers"),
    ("k", "Monkey knowledge"),
    ("g", "Saved games"),
    ("v", "Progress"),
    ("t", "Lifetime statistics"),
    ("e", "Events"),
    ("s", "Account safety"),
    "Tools",
    ("r", "Paragons", "unlock progress"),
    ("c", "Paragon degree"),
    ("n", "Round income"),
    ("l", "Hero levels"),
    ("d", "Tower costs and damage"),
    ("x", "What the rounds need"),
    ("u", "Best use of leftover cash"),
    ("b", "Back"),
]


def account_menu(controller):
    """Show the account overview and open its pages until the user goes back."""
    try:
        game = controller.attach()
    except ControlError as problem:
        ui.warn(str(problem))
        ui.back()
        return
    while True:
        ui.clear()
        overview(game, controller.cfg)
        choice = ui.choose(PAGES)
        if choice == "b":
            return
        ui.clear()
        page = {
            "h": lambda: heroes_page(game),
            "m": lambda: medals_page(game),
            "a": lambda: achievements_page(game),
            "i": lambda: instas_page(game, controller.cfg),
            "p": lambda: powers_page(game),
            "k": lambda: knowledge_page(game),
            "g": lambda: saves_page(game, controller.cfg),
            "v": lambda: progress_page(game),
            "t": lambda: stats_page(game),
            "e": lambda: events_page(game),
            "r": lambda: paragons_page(game),
            "c": lambda: calculator_page(game),
            "n": lambda: income_page(game),
            "l": lambda: hero_levels_page(game),
            "d": lambda: damage_page(game),
            "x": lambda: needs_page(game),
            "u": lambda: spend_page(game),
            "s": lambda: safety_page(game, controller.cfg),
        }[choice]
        try:
            page()
        except ControlError as problem:  # a page whose data cannot be read says so and goes back
            ui.warn(str(problem))
        ui.back()


def shown_tower(game_id):
    """Return the bot's name for a game tower id ("Druid" -> "druid"), or a spaced game name."""
    return towers.name_for_game_id(game_id) or progress.shown(game_id)


def paragons_page(game):
    """Print every paragon: unlocked or not, and the tower XP still needed."""
    rows = views.paragon_rows(game)
    owned = sum(row["owned"] for row in rows)
    ui.heading(f"Paragons: {owned} of {len(rows)} unlocked")
    body = []
    for row in rows:
        if row["owned"]:
            state = ui.paint("unlocked", "good")
        elif not row["missing"]:
            state = ui.paint("ready to unlock", "accent")
        else:
            state = ui.bar(row["have"], row["xp"], PARAGON_BAR) + ui.paint(f"  {row['missing']:,} to go", "dim")
        body.append([shown_tower(row["tower"]), f"{row['xp']:,}", f"{row['have']:,}", f"${row['cost']:,}", state])
    ui.table(["Tower", "Unlock XP>", "Tower XP>", "Medium price>", "Status"], body)
    ui.say(ui.paint("Unlock in the game: the tower's upgrade screen, once all three tier 5s are unlocked.", "dim"))
    ui.say(ui.paint("Farm toward one with an XP target of tower:paragon, under Goals.", "dim"))


def calculator_page(game):
    """Ask for a paragon's numbers and print its degree, then what a target degree needs."""
    rules, source = views.paragon_rules(game)
    found = game.paragons() or {}
    ui.heading("Paragon degree calculator")
    ui.say(ui.paint(f"Rules {source}.", "dim"))
    name = ui.ask("Tower", "druid", lambda a: None if towers.game_id(a) in found or not found
                  else "no paragon for that tower")  # fmt: skip
    difficulty = ui.ask("Difficulty", "hard", lambda a: None if a.lower() in paragon.DIFFICULTY else
                        views.DIFFICULTIES).lower()  # fmt: skip
    medium = None if found.get(towers.game_id(name)) else int(ui.ask_number("Medium price", DEFAULT_MEDIUM_PRICE))
    inputs = {
        "tier5s": int(ui.ask_number("Extra tier 5s (beyond the three)", 0)),
        "spent": int(ui.ask_number("Cash spent on other towers of the type", 0)),
        "pops": int(ui.ask_number("Pops by towers of the type", 0)),
        "earned": int(ui.ask_number("Cash they earned", 0)),
        "totems": int(ui.ask_number("Paragon power totems", 0)),
    }
    result = views.paragon_degree(game, name, difficulty, medium=medium, **inputs)
    parts = result["power"]
    ui.rows([
        ("Price", ui.paint(f"${result['price']:,}")),
        ("Power", ui.paint(f"{parts['total']:,}", "accent") + ui.paint(
            f"  tier 5 {parts['tier5']:,} · cash {parts['money']:,} · pops {parts['pops']:,}"
            f" · totems {parts['totems']:,}",
            "dim")),
        ("Degree", ui.paint(str(result["degree"]), "good")),
    ])  # fmt: skip
    wanted = int(ui.ask_number("Target degree (0 to skip)", paragon.DEGREES))
    if wanted > result["degree"]:
        need = paragon.plan(rules, result["price"], wanted, tier5s=inputs["tier5s"], pops=inputs["pops"])
        ui.say(f"Degree {wanted} needs {need['needed']:,} power: about ${need['cash']:,} more in towers of the type"
               + (f" and {need['totems']} totems." if need["totems"] else "."))  # fmt: skip


def income_page(game):
    """Ask for a round range and print the cash each round pays, from the game's own rounds."""
    ui.heading("Round income")
    which = ui.ask("Rounds: default or abr", "default",
                   lambda a: None if a.lower() in views.ROUND_SETS else "default or abr").lower()  # fmt: skip
    first = max(1, int(ui.ask_number("From round", 1)))
    last = int(ui.ask_number("To round", 40))
    half = ui.ask("Half cash? y/n", "n").lower().startswith("y")
    rows = views.round_income(game, which, first, last, half)
    shown = rows if len(rows) <= INCOME_ROWS else rows[: INCOME_ROWS // 3] + rows[-(INCOME_ROWS // 3) :]
    body = [
        [str(r["round"]), f"${r['pops']:,}", f"${r['bonus']:,}", f"${r['total']:,}", f"${r['running']:,}"]
        for r in shown
    ]
    ui.table(["Round", "Pops>", "Round bonus>", "Total>", "Since round " + str(first) + ">"], body)
    if len(rows) > len(shown):
        ui.say(ui.paint(f"{len(rows) - len(shown)} rounds in the middle not shown.", "dim"))
    ui.say(
        ui.paint("Pops count every layer at $1 with the game's income steps; modes like Deflation pay nothing.", "dim")
    )


def damage_page(game):
    """Ask for a tower and print what every permutation costs and does."""
    ui.heading("Tower costs and damage")
    name = ui.ask("Tower", "druid", lambda a: None if towers.game_id(a) in towers.GAME_NAMES else "no such tower")
    difficulty = ui.ask("Difficulty", "hard", lambda a: None if a.lower() in costs.DIFFICULTY else
                        views.DIFFICULTIES).lower()  # fmt: skip
    found = views.tower_damage(game, name, difficulty)
    body, left_out = [], set()
    for row in found["rows"]:
        profile = row["damage"]
        cells = ["?"] * 4
        if profile:
            left_out |= set(profile["unmodelled"])
            worth = profile["single"] / row["total"] * 1000 if row["total"] else 0
            handles = ["camo"] * profile["sees_camo"]
            handles += [trait for trait, can in profile["pops"].items() if can and trait in ("lead", "purple")]
            handles += ["instant"] * profile["instant"]
            cells = [f"{profile['single']:.1f}" + ("*" if profile["unmodelled"] else ""), f"{worth:.1f}",
                     "no limit" if profile["most"] is None else f"{profile['most']:,.0f}",
                     " ".join(handles)]  # fmt: skip
        body.append(["-".join(map(str, row["tiers"])), f"${row['total']:,}", *cells])
    ui.table(["Upgrades", "Cost>", "DPS, one bloon>", "Per $1,000>", "DPS at most>", "Handles"], body)
    if left_out:
        ui.say(ui.paint(f"* not counted: {', '.join(sorted(left_out))}", "dim"))
    if any(row["damage"] and row["damage"]["instant"] for row in found["rows"]):
        ui.say(ui.paint("instant: also pops some bloons outright, which is not in the DPS", "dim"))
    ui.say(ui.paint("Worked out from the game's models, without buffs. Not measured in a match.", "dim"))


def live_page(game):
    """Follow the match being played: damage, income, bananas, XP and what comes next. Only reads."""
    watcher = watch.Watcher(game)

    def draw():
        playing = watcher.look()
        found = watcher.report()
        if found is None:
            ui.say(ui.paint("Waiting for a match. Press any key to go back.", "dim"))
            return
        draw_live(found, playing)

    ui.live(draw, watch.LOOK_SECONDS)


def stats_range(row):
    """Return what a tower's stats allow, from one bloon hit to every projectile used up, for a live row."""
    if row["model_dps"] is None:
        return "?"
    most = "no limit" if row["model_most"] is None else f"{row['model_most']:,.0f}"
    return f"{row['model_dps']:,.1f} to {most}" + ("*" if row["partial"] else "")


def draw_live(found, playing=True):
    """Print one watch.Watcher report."""
    ui.heading(f"Round {found['round']}" + ("" if playing else " (match over)"))
    ground = found["ground"]
    ui.rows([
        ("Cash", ui.paint(f"${found['cash']:,}") + ui.paint(
            f"  +${found['income']:,.0f} a minute · ${found['earned']:,} came in", "dim")),
        ("Bananas", f"{ground['count']} waiting, ${ground['cash']:,.0f}" + ui.paint(
            f"  ${found['bananas_made']:,.0f} a minute made · ${found['lost']:,.0f} ran out", "dim")),
        ("Damage", ui.paint(f"{found['dps']:,.0f} a second", "accent")),
        ("Tower XP", " · ".join(f"{shown_tower(base)} {xp:,}" for base, xp in found["xp"].items())
         or ui.paint("counted as rounds end", "dim")),
        ("Abilities", " · ".join(
            f"{a['name']} " + ("ready" if a["ready"] else f"in {a['seconds_left']:.0f} s") for a in found["abilities"])
         or ui.paint("none", "dim")),
        ("Not handled", ui.paint(" · ".join(
            f"{trait.replace('_', ' ')} from round {number}" for trait, number in found["gaps"].items()), "warn")
         if found["gaps"] else ui.paint("nothing soon", "good")),
    ])  # fmt: skip
    body = [
        [shown_tower(row["base"]), "hero" if row["is_hero"] else "-".join(map(str, row["tiers"])),
         f"{row['dps']:,.1f}", f"{row['average_dps']:,.1f}",
         stats_range(row),
         "?" if row["damage"] is None else f"{row['damage']:,.0f}",
         f"${row['cash_earned']:,.0f}" if row["cash_earned"] else ""]
        for row in found["towers"][:LIVE_ROWS]
    ]  # fmt: skip
    ui.table(["Tower", "Upgrades", "DPS now>", "Average>", "Stats allow>", "Damage>", "Earned>"], body)
    hidden = len(found["towers"]) - len(body)
    more = f"{hidden} more towers not shown. " if hidden > 0 else ""
    ui.say(ui.paint(f"{more}Times are match time, so fast-forward does not change the rates. "
                    "Stats allow: from one bloon hit to every projectile used up; * leaves some "
                    "attacks out. Any key goes back.", "dim"))  # fmt: skip


def needs_page(game):
    """Ask for a round range and print which rounds need camo detection, lead popping and so on."""
    ui.heading("What the rounds need")
    which = ui.ask("Rounds: default or abr", "default",
                   lambda a: None if a.lower() in views.ROUND_SETS else "default or abr").lower()  # fmt: skip
    first, last = int(ui.ask_number("From round", 1)), int(ui.ask_number("To round", 40))
    found = views.round_needs(game, which, first, last)
    ui.table(["Bloons", "First>", "Rounds"], [
        [trait.replace("_", " "), str(seen[0]), needs.spans(seen)] for trait, seen in found.items()
    ])  # fmt: skip


def spend_page(game):
    """Print the upgrades that would leave the least cash in the loaded match."""
    plan = views.spend_plan(game)
    ui.heading(f"Spend ${plan['spent']:,}, ${plan['left']:,} left")
    ui.table(["Tower", "From", "To", "Cost>"], [
        [shown_tower(step["tower"]), "-".join(map(str, step["from"])), "-".join(map(str, step["to"])),
         f"${step['cost']:,}"]
        for step in plan["buy"]
    ])  # fmt: skip


def hero_levels_page(game):
    """Ask for a hero and a match, and print the round each level is reached."""
    ui.heading("Hero levels")
    names = views.hero_names(game)
    shown_names = ", ".join(sorted({progress.shown(hero) for hero in names.values()}))
    hero = ui.ask("Hero", "quincy", lambda a: None if views.plain(a) in names else f"one of: {shown_names}")
    category = ui.ask(f"Map: {views.MAP_CATEGORIES}", "beginner",
                      lambda a: None if a.lower() in rounds.MAP_XP else views.MAP_CATEGORIES).lower()  # fmt: skip
    difficulty = ui.ask("Difficulty", "hard", lambda a: None if a.lower() in rounds.LAST_ROUND else
                        views.DIFFICULTIES).lower()  # fmt: skip
    placed = max(1, int(ui.ask_number("Placed in round", 1)))
    bonus = ui.ask_number("XP bonus from knowledge, % (e.g. 10)", 0) / 100
    result = views.hero_levels(game, hero, category, difficulty, placed, bonus)
    reached, last = result["level_reached_at_round"], result["last_round"]
    body = [[str(level), str(number) + (ui.paint("  freeplay", "dim") if number > last else "")]
            for level, number in sorted(reached.items()) if level > 1]  # fmt: skip
    ui.table(["Level", "Reached at the end of round"], body)
    top = max(reached)
    if top <= len(result["xp_per_level"]):
        ui.say(ui.paint(f"Level {top + 1} and up are not reached by round {views.LAST_HERO_ROUND}.", "dim"))


def safety_page(game, cfg):
    """Print the account flag and every safety limit with today's and this week's use."""
    view = views.safety_view(game, cfg)
    rules, flagged, blocked = view["rules"], view["flagged"], view["blocked"]
    ui.heading("Account safety")
    ui.rows([
        ("Account flag", ui.paint("unknown", "warn") if flagged is None else
         ui.paint("FLAGGED", "bad") if flagged else ui.paint("clean", "good")),
        ("Today", ui.paint(ui.hours(view["today_seconds"], round(view["today_cap_hours"], 1)))
         + ui.paint(f"  {view['today_matches']} matches", "dim")),
        ("This week", ui.paint(ui.hours(view["week_seconds"], rules["weekly_hours"]))),
        ("Quiet hours", ui.paint("{}:00 to {}:00".format(*rules["quiet_hours"]) if rules["quiet_hours"] else "off")),
        ("Rests", ui.paint("{:g}-{:g} min after {:g}-{:g} min of play".format(
            *rules["rest_for"], *rules["rest_after"]))),
        ("Now", ui.paint(blocked or "free to play", "warn" if blocked else "good")),
    ])  # fmt: skip
    ui.say(ui.paint('Change these under "safety" in config.json; see docs/safety.md.', "dim"))


def show_everything(controller):
    """Print the overview and every page in a row, for the `account` command."""
    try:
        game = controller.attach()
    except ControlError as problem:
        ui.warn(str(problem))
        return
    overview(game, controller.cfg)
    pages = (heroes_page, medals_page, achievements_page, powers_page, knowledge_page, progress_page, stats_page,
             events_page, lambda game: saves_page(game, controller.cfg))  # fmt: skip
    for page in pages:
        try:
            page(game)
        except ControlError as problem:
            ui.warn(str(problem))
    instas_page(game, controller.cfg)
