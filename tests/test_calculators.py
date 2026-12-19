"""Costs, damage, round needs and the leftover cash plan."""

import itertools

import pytest

from btd6_bot.app import views
from btd6_bot.app.control import ControlError
from btd6_bot.rules import costs, damage, needs

NAMES = [[f"{path}{tier}" for tier in range(1, 6)] for path in "abc"]
DART = {"tower": 200, "paths": [[140, 200, 320, 1800, 15000], [100, 190, 450, 7200, 45000],
                                [90, 200, 575, 2050, 21500]], "names": NAMES}  # fmt: skip


def test_permutations_follow_the_games_rules():
    found = costs.permutations()
    assert len(found) == len(set(found)) == 64
    assert (5, 2, 0) in found and (3, 3, 0) not in found and (1, 1, 1) not in found
    assert costs.permutations((5, 2, 0)) == [(5, 2, 0)]


def test_difficulty_prices_are_the_games():
    prices = {name: costs.at_difficulty(DART, name)["tower"] for name in costs.DIFFICULTY}
    assert prices == {"easy": 170, "medium": 200, "hard": 215, "impoppable": 240}
    assert costs.at_difficulty({**DART, "tower": 250}, "easy")["tower"] == 210  # a wizard, as paid in matches


def test_discounts_stop_above_tier_three_and_add_to_knowledge():
    effects = [{"knowledge": "K", "kind": "UpgradeCost", "upgrade": "a1", "amount": 0, "percent": 0.1}]
    table = costs.after_discounts(DART, "DartMonkey", effects, 0.1)
    assert table["tower"] == 180
    assert table["paths"][0] == [110, 180, 290, 1800, 15000]  # 140 less 20%, then 10% each, then nothing


def test_totals_skip_what_cannot_be_bought():
    rows = costs.all_totals(DART, locked={"a1"})
    assert rows[0] == {"tiers": [0, 0, 0], "upgrades": 0, "total": 200}
    assert all(row["tiers"][0] == 0 for row in rows)
    assert costs.upgrade_total(DART, (2, 0, 1), start=(1, 0, 0)) == 290


@pytest.mark.parametrize("cash", [0, 85, 90, 475, 1234, 2777])
def test_the_spend_plan_matches_trying_everything(cash):
    standing = [{"id": 1, "tiers": [0, 0, 0], "table": DART}, {"id": 2, "tiers": [2, 0, 0], "table": DART}]
    plan = costs.spend_plan(cash, standing)
    options = [
        [costs.upgrade_total(DART, tiers, tower["tiers"]) for tiers in costs.permutations(tower["tiers"])]
        for tower in standing
    ]
    best = max(sum(pair) for pair in itertools.product(*options) if sum(pair) <= cash)
    assert plan["spent"] == best == sum(step["cost"] for step in plan["buy"]) and plan["left"] == cash - best
    for step in plan["buy"]:
        assert costs.legal(step["to"]) and costs.upgrade_total(DART, step["to"], step["from"]) == step["cost"]


def node(name, values=None, **children):
    """Return a model tree node."""
    return {"class": name, "values": values or {}, "children": children}


def tower(*behaviors, rate=0.5, pierce=2, filters=(), weapon=()):
    """Return a tower with one attack whose projectile has `behaviors`."""
    shot = node("ProjectileModel", {"pierce": pierce}, behaviors=list(behaviors), filters=list(filters))
    gun = node("WeaponModel", {"rate": rate}, projectile=[shot], behaviors=list(weapon),
               emission=[node("ArcEmissionModel", {"Count": 3})])  # fmt: skip
    return node("TowerModel", behaviors=[node("AttackModel", weapons=[gun])])


SHARP = node("DamageModel", {"damage": 1, "immuneBloonProperties": 17})


def test_damage_counts_rate_pierce_spread_and_bonuses():
    bonus = node("DamageModifierForTagModel", {"tag": "Moabs", "damageMultiplier": 1, "damageAddative": 4})
    found = damage.profile(tower(SHARP, bonus))
    assert found["single"] == 2 and found["most"] == 12 and found["against"] == {"Moabs": 10}
    assert found["sees_camo"] and not found["pops"]["lead"] and found["pops"]["purple"]
    assert found["unmodelled"] == []


def test_a_left_out_filter_flag_means_the_tower_sees_camo():
    assert damage.profile(tower(SHARP, filters=[node("FilterInvisibleModel")]))["sees_camo"]
    assert not damage.profile(tower(SHARP, filters=[node("FilterInvisibleModel", {"isActive": True})]))["sees_camo"]


def test_explosions_and_damage_over_time_are_counted():
    blast = node("ProjectileModel", {"pierce": 10}, behaviors=[node("DamageModel", {"damage": 2})])
    burst = node("CreateProjectileOnContactModel", projectile=[blast], emission=[node("SingleEmissionModel")])
    burn = node("AddBehaviorToBloonModel", behaviors=[node("DamageOverTimeModel", {"damage": 3, "interval": 1.5})])
    found = damage.profile(tower(SHARP, burst, burn))
    assert found["single"] == 2 + 4 + 2
    assert found["most"] == (3 * 2 + 3 * 2 * 10 * 2) * 2
    assert found["pops"]["lead"] and found["pops"]["camo_lead"]


def test_what_is_not_understood_is_named_and_no_rate_is_no_damage():
    found = damage.profile(tower(SHARP, weapon=[node("CritMultiplierModel", {"damage": 60})]))
    assert found["unmodelled"] == ["CritMultiplierModel"]
    assert damage.profile(tower(SHARP, rate=None))["single"] == 0
    assert damage.profile(tower(SHARP, pierce=9999))["most"] is None


def test_psi_handles_bloons_though_its_damage_is_listed_as_zero():
    nothing = node("DamageModel", {"immuneBloonProperties": 72})
    found = damage.profile(tower(nothing, weapon=[node("PsiLimitProjectileModel")]))
    assert found["single"] == 0 and found["unmodelled"] == ["PsiLimitProjectileModel"]
    assert found["sees_camo"] and found["pops"]["camo_lead"] and not found["pops"]["purple"]
    assert damage.profile(tower(nothing))["weapons"] == []


def test_an_instant_pop_is_not_a_rate_of_damage():
    found = damage.profile(tower(SHARP, node("DamageModel", {"damage": 9999999})))
    assert found["instant"] and found["single"] == 2 and found["most"] == 12


def test_bursts_by_pierce_count_and_sub_towers_are_named():
    blast = node("ProjectileModel", {"pierce": 10}, behaviors=[node("DamageModel", {"damage": 2})])
    burst = node("CreateProjectileOnExhaustPierceModel", {"pierceInterval": 2.0, "count": 99}, projectile=[blast])
    tree = tower(burst, pierce=4)
    tree["children"]["behaviors"].append(node("LeashModel", towerModel=[node("TowerModel")]))
    found = damage.profile(tree)
    assert found["single"] == 4 and found["most"] == 3 * 2 * 10 * 2 * 2
    assert found["unmodelled"] == ["LeashModel"]


def bloon(properties=0, children=(), **flags):
    """Return the traits of a bloon as bloon_models gives them."""
    plain = {"camo": False, "regrow": False, "fortified": False, "moab": False}
    return {**plain, **flags, "properties": properties, "children": list(children)}


BLOONS = {
    "Red": bloon(),
    "Black": bloon(2, ["Red"]),
    "Lead": bloon(1, ["Black", "Black"]),
    "RedCamo": bloon(camo=True),
    "DdtCamo": bloon(3, ["RedCamo"], camo=True, moab=True),
}
ROUNDS = [[("Red", 5)], [("Lead", 1)], [("Lead", 1), ("RedCamo", 1)], [("DdtCamo", 1), ("New", 1)]]


def test_needs_look_inside_bloons_and_tell_camo_lead_apart():
    rows = needs.by_round(ROUNDS, BLOONS)
    assert rows[1]["traits"] == ["black", "lead"]
    assert "camo_lead" not in rows[2]["traits"] and "camo_lead" in rows[3]["traits"]
    assert rows[3]["unknown"] == ["New"]
    assert needs.rounds_with(rows)["lead"] == [2, 3, 4]
    assert needs.spans([1, 2, 3, 7]) == "1-3, 7"


class Game:
    """A game with two dart monkeys and a hero in a match."""

    playing = True

    def state(self):
        return {"cash": 250} if self.playing else None

    def towers(self):
        common = {"base": "DartMonkey", "position": (0, 0), "is_hero": False}
        return [{**common, "id": 1, "tiers": [0, 0, 0]}, {**common, "id": 2, "tiers": [5, 2, 0]},
                {**common, "id": 3, "tiers": [0, 0, 0], "is_hero": True}]  # fmt: skip

    def price_list(self):
        return {"DartMonkey": DART}

    def discount_zones(self):
        return []

    def unlocked_upgrades(self):
        return {"a1", "c1"}

    def knowledge(self):
        return None

    def tower_model(self, name):
        return tower(SHARP) if name == "DartMonkey-100" else None

    def round_sets(self):
        return {"DefaultRoundSet": ROUNDS}

    def bloon_models(self):
        return BLOONS


def test_the_views_join_the_readers_and_the_rules():
    game = Game()
    plan = views.spend_plan(game, "dart")
    assert plan["left"] == 20 and plan["buy"] == [
        {"tower": "DartMonkey", "id": 1, "from": [0, 0, 0], "to": [1, 0, 1], "cost": 230}
    ]
    assert views.tower_costs(game, "dart")["rows"][0]["total"] == 200  # the match's own prices
    game.playing = False
    rows = views.tower_damage(game, "dart", "easy")["rows"]
    assert rows[0]["total"] == 170 and rows[0]["damage"] is None
    assert next(row for row in rows if row["tiers"] == [1, 0, 0])["damage"]["single"] == 2
    assert views.round_needs(game, last=2) == {"black": [2], "lead": [2]}
    for call in (lambda: views.spend_plan(game), lambda: views.tower_costs(game, "nope"),
                 lambda: views.tower_costs(game, "dart", "silly"), lambda: views.round_needs(game, "x")):  # fmt: skip
        with pytest.raises(ControlError):
            call()
