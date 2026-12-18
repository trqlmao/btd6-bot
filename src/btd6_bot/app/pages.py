"""Account pages of the menu: an overview, then one page per subject.

Every page reads the game when it is opened, so it shows the current
state. Pages only read memory; nothing here sends input to the game.
"""

import time

from rich.markup import escape

from ..app.control import ControlError
from ..core import settings, ui
from ..play import safety
from ..rules import knowledge, paragon, progress, rounds, towers

MEDAL_ROWS = 12  # maps listed as closest to every medal
ACHIEVEMENT_ROWS = 12  # unfinished achievements listed, nearest first
INSTA_TIERS_SHOWN = 6  # tier sets listed per tower, best first


def overview(game, cfg):
    """Print one panel that sums up the account."""
    account = game.account()
    rows = []
    flagged = game.is_flagged()
    if flagged is not None:
        rows.append(("Account flag", ui.paint("FLAGGED: the bot will not play", "bad") if flagged
                     else ui.paint("clean", "good")))  # fmt: skip
    if account:
        per_match = settings.expected_money(cfg["strategy"])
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
        for name, earned, missing in summary["closest"][:MEDAL_ROWS]
    ]  # fmt: skip
    ui.table(["Closest maps", "Medals>", "Missing"], body)
    ui.say(ui.paint(f"Counted over the {summary['maps']} maps you have opened; co-op medals are not counted.", "dim"))


def achievements_page(game):
    """Print solo achievements ready to claim, and the ones nearest to done."""
    summary = progress.achievement_summary(game.achievements())
    if not summary["solo"]:
        ui.warn("Achievements cannot be read.")
        return
    ui.heading(f"Achievements: {summary['claimed']} of {summary['solo']} solo claimed")
    if summary["ready"]:
        ui.say(ui.paint("Ready to claim in the game:", "good"))
        for item in summary["ready"]:
            ui.say(
                f"  {escape(progress.shown(item['name']))}  "
                + ui.paint(", ".join(progress.parse_loot(item["loot"])), "dim")
            )
        ui.say()
    body = []
    for item in summary["closest"][:ACHIEVEMENT_ROWS]:
        share = item["progress"] / item["goal"] if item["goal"] else 0
        body.append([
            escape(progress.shown(item["name"])) + (ui.paint(" (hidden)", "dim") if item["hidden"] else ""),
            f"{item['progress']:,.0f} / {item['goal']:,}",
            f"{share:.0%}",
            escape(", ".join(progress.parse_loot(item["loot"]))),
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
    ("h", "Heroes"),
    ("m", "Medals"),
    ("a", "Achievements"),
    ("i", "Insta monkeys"),
    ("p", "Powers"),
    ("k", "Monkey knowledge"),
    ("r", "Paragons"),
    ("c", "Paragon degree calculator"),
    ("n", "Round income"),
    ("l", "Hero levels"),
    ("s", "Account safety"),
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
        {
            "h": lambda: heroes_page(game),
            "m": lambda: medals_page(game),
            "a": lambda: achievements_page(game),
            "i": lambda: instas_page(game, controller.cfg),
            "p": lambda: powers_page(game),
            "k": lambda: knowledge_page(game),
            "r": lambda: paragons_page(game),
            "c": lambda: calculator_page(game),
            "n": lambda: income_page(game),
            "l": lambda: hero_levels_page(game),
            "s": lambda: safety_page(game, controller.cfg),
        }[choice]()
        ui.back()


def shown_tower(game_id):
    """Return a tower's short name for a game id ("Druid" -> "druid")."""
    return next((name for name, known in towers.GAME_IDS.items() if known == game_id), progress.shown(game_id))


def paragon_rows(game):
    """Return account paragon progress for real towers only, or None if unreadable."""
    found = game.paragons()
    if found is None:
        return None
    known = set(towers.GAME_IDS.values())
    return paragon.account_status({k: v for k, v in found.items() if k in known}, game.all_tower_xp())


def paragons_page(game):
    """Print every paragon: unlocked or not, and the tower XP still needed."""
    rows = paragon_rows(game)
    if rows is None:
        ui.warn("Paragons cannot be read.")
        return
    owned = sum(row["owned"] for row in rows)
    ui.heading(f"Paragons: {owned} of {len(rows)} unlocked")
    body = []
    for row in rows:
        if row["owned"]:
            state = ui.paint("unlocked", "good")
        elif not row["missing"]:
            state = ui.paint("ready to unlock", "accent")
        else:
            state = ui.paint(f"{row['missing']:,} XP to go", "dim")
        body.append([shown_tower(row["tower"]), f"{row['xp']:,}", f"{row['have']:,}", f"${row['cost']:,}", state])
    ui.table(["Tower", "Unlock XP>", "Tower XP>", "Medium price>", "Status"], body)
    ui.say(ui.paint("Unlock in the game: the tower's upgrade screen, once all three tier 5s are unlocked.", "dim"))
    ui.say(ui.paint("Farm toward one with an XP target of tower:paragon (menu 3).", "dim"))


def calculator_page(game):
    """Ask for a paragon's numbers and print its degree, then what a target degree needs."""
    rules = game.paragon_rules() or paragon.DEFAULT_RULES
    found = game.paragons() or {}
    source = "read from the game" if rules is not paragon.DEFAULT_RULES else "version 57 values, game not readable"
    ui.heading("Paragon degree calculator")
    ui.say(ui.paint(f"Rules {source}.", "dim"))
    name = ui.ask("Tower", "druid", lambda a: None if towers.GAME_IDS.get(towers.normalize(a)) in found or not found
                  else "no paragon for that tower")  # fmt: skip
    game_id = towers.GAME_IDS.get(towers.normalize(name), name)
    difficulty = ui.ask("Difficulty", "hard", lambda a: None if a.lower() in paragon.DIFFICULTY else
                        "easy, medium, hard or impoppable").lower()  # fmt: skip
    medium = found.get(game_id, {}).get("cost") or int(ui.ask_number("Medium price", 500000))
    cost = paragon.price(medium, difficulty)
    tier5s = int(ui.ask_number("Extra tier 5s (beyond the three)", 0))
    spent = int(ui.ask_number("Cash spent on other towers of the type", 0))
    pops = int(ui.ask_number("Pops by towers of the type", 0))
    earned = int(ui.ask_number("Cash they earned", 0))
    totems = int(ui.ask_number("Paragon power totems", 0))
    parts = paragon.power(rules, cost, tier5s=tier5s, spent=spent, pops=pops, cash_earned=earned, totems=totems)
    reached = paragon.degree(rules, parts["total"])
    ui.rows([
        ("Price", ui.paint(f"${cost:,}")),
        ("Power", ui.paint(f"{parts['total']:,}", "accent") + ui.paint(
            f"  tier 5 {parts['tier5']:,} · cash {parts['money']:,} · pops {parts['pops']:,}"
            f" · totems {parts['totems']:,}",
            "dim")),
        ("Degree", ui.paint(str(reached), "good")),
    ])  # fmt: skip
    wanted = int(ui.ask_number("Target degree (0 to skip)", 100))
    if wanted > reached:
        need = paragon.plan(rules, cost, wanted, tier5s=tier5s, pops=pops)
        ui.say(f"Degree {wanted} needs {need['needed']:,} power: about ${need['cash']:,} more in towers of the type"
               + (f" and {need['totems']} totems." if need["totems"] else "."))  # fmt: skip


ROUND_SETS = {"default": "DefaultRoundSet", "abr": "AlternateRoundSet"}


def income_page(game):
    """Ask for a round range and print the cash each round pays, from the game's own rounds."""
    ui.heading("Round income")
    sets, incomes, cash = game.round_sets(), game.income_sets(), game.bloon_cash()
    if not (sets and incomes and cash):
        ui.warn("Round data cannot be read.")
        return
    which = ui.ask("Rounds: default or abr", "default", lambda a: None if a.lower() in ROUND_SETS else "default or abr")
    first = max(1, int(ui.ask_number("From round", 1)))
    last = int(ui.ask_number("To round", 40))
    half = ui.ask("Half cash? y/n", "n").lower().startswith("y")
    income = incomes.get("DefaultIncomeSet") or next(iter(incomes.values()))
    rows = rounds.income_table(sets[ROUND_SETS[which.lower()]], cash, income, first, last, 0.5 if half else 1.0)
    shown = rows if len(rows) <= 30 else rows[:10] + rows[-10:]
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


def hero_levels_page(game):
    """Ask for a hero and a match, and print the round each level is reached."""
    ui.heading("Hero levels")
    levels = game.hero_levels()
    if not levels:
        ui.warn("Hero levels cannot be read.")
        return
    names = {progress.shown(hero).lower().replace(" ", ""): hero for hero in levels}
    picked = ui.ask("Hero", "quincy", lambda a: None if a.lower().replace(" ", "") in names else
                    "one of: " + ", ".join(sorted(progress.shown(h) for h in levels)))  # fmt: skip
    hero = names[picked.lower().replace(" ", "")]

    def category_problem(answer):
        return None if answer.lower() in rounds.MAP_XP else "beginner, intermediate, advanced or expert"

    category = ui.ask("Map: beginner, intermediate, advanced or expert", "beginner", category_problem).lower()
    difficulty = ui.ask("Difficulty", "hard", lambda a: None if a.lower() in rounds.LAST_ROUND else
                        "easy, medium, hard or impoppable").lower()  # fmt: skip
    placed = max(1, int(ui.ask_number("Placed in round", 1)))
    bonus = ui.ask_number("XP bonus from knowledge, % (e.g. 10)", 0) / 100
    last = rounds.LAST_ROUND[difficulty]
    timeline = rounds.hero_progress(levels[hero], placed, max(last, 100), last, category, bonus)
    reached = rounds.level_rounds(timeline)
    body = [[str(level), str(number) + (ui.paint("  freeplay", "dim") if number > last else "")]
            for level, number in sorted(reached.items()) if level > 1]  # fmt: skip
    ui.table(["Level", "Reached at the end of round"], body)
    top = max(reached)
    if top < 20:
        ui.say(ui.paint(f"Level {top + 1} and up are not reached by round 100.", "dim"))


def safety_page(game, cfg):
    """Print the account flag and every safety limit with today's and this week's use."""
    rules = safety.policy(cfg)
    guard = safety.Guard(cfg, game)
    history = settings.history()
    today = time.strftime("%Y-%m-%d")
    day_seconds, day_matches = safety.played(history, {today})
    week_seconds, _ = safety.played(history, safety.recent_days(today, 7))
    cap = safety.day_cap(cfg["session"].get("daily_hours", 0), rules["daily_jitter"], today)
    flagged = game.is_flagged()
    blocked = guard.blocked()
    ui.heading("Account safety")
    ui.rows([
        ("Account flag", ui.paint("unknown", "warn") if flagged is None else
         ui.paint("FLAGGED", "bad") if flagged else ui.paint("clean", "good")),
        ("Today", ui.paint(f"{day_seconds / 3600:.1f} h of {cap:.1f} h" if cap else f"{day_seconds / 3600:.1f} h")
         + ui.paint(f"  {day_matches} matches", "dim")),
        ("This week", ui.paint(f"{week_seconds / 3600:.1f} h of {rules['weekly_hours']:g} h"
                                if rules["weekly_hours"] else f"{week_seconds / 3600:.1f} h")),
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
    for page in (heroes_page, medals_page, achievements_page, powers_page, knowledge_page):
        page(game)
    instas_page(game, controller.cfg)
