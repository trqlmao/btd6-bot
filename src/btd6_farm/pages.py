"""Account pages of the menu: an overview, then one page per subject.

Every page reads the game when it is opened, so it shows the current
state. Pages only read memory; nothing here sends input to the game.
"""

from rich.markup import escape

from . import knowledge, progress, settings, ui
from .control import ControlError

MEDAL_ROWS = 12  # maps listed as closest to every medal
ACHIEVEMENT_ROWS = 12  # unfinished achievements listed, nearest first
INSTA_TIERS_SHOWN = 6  # tier sets listed per tower, best first


def overview(game, cfg):
    """Print one panel that sums up the account."""
    account = game.account()
    rows = []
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
        }[choice]()
        ui.back()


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
