"""Monkey knowledge: discounts, charges and descriptions."""

from btd6_bot.rules import knowledge

CONSCRIPTION = {
    "knowledge": "MilitaryConscription",
    "kind": "TowerDiscount",
    "towers": ["SniperMonkey", "MonkeyAce"],
    "heroes": False,
    "multiplier": 0.33,
    "subtraction": 0.0,
    "charges": 1,
}
RANGS = {**CONSCRIPTION, "knowledge": "CheapRangs", "towers": ["BoomerangMonkey"], "multiplier": 0.0,
         "subtraction": 50.0, "charges": 999999}  # fmt: skip
DOUBLES = {"knowledge": "CheaperDoubles", "kind": "UpgradeCost", "upgrade": "Double Shot", "amount": 50, "percent": 0.0}


def test_knowledge_off_or_unread_has_no_effects():
    assert knowledge.active(None) == []
    assert knowledge.active({"enabled": False, "effects": [DOUBLES]}) == []
    assert knowledge.active({"enabled": True, "effects": [DOUBLES]}) == [DOUBLES]


def test_a_one_off_tower_discount_applies_to_the_first_tower_only():
    used = {}
    assert knowledge.tower_price(680, "MonkeyAce", [CONSCRIPTION], used) == 455  # to the nearest $5
    knowledge.spend_charges([CONSCRIPTION], "MonkeyAce", used)
    assert knowledge.tower_price(680, "MonkeyAce", [CONSCRIPTION], used) == 680
    assert knowledge.tower_price(680, "DartMonkey", [CONSCRIPTION], used) == 680


def test_an_unlimited_discount_never_runs_out():
    used = {}
    for _ in range(5):
        knowledge.spend_charges([RANGS], "BoomerangMonkey", used)
    assert used == {}
    assert knowledge.tower_price(270, "BoomerangMonkey", [RANGS], used) == 220


def test_upgrade_discounts_match_by_name():
    assert knowledge.upgrade_price(1530, "Double Shot", [DOUBLES]) == 1480
    assert knowledge.upgrade_price(1530, "Bomb Shuriken", [DOUBLES]) == 1530
    assert knowledge.upgrade_price(30, "Double Shot", [DOUBLES]) == 0


def test_descriptions_say_what_an_effect_does():
    assert knowledge.describe(CONSCRIPTION) == "SniperMonkey, MonkeyAce -33% (first 1)"
    assert knowledge.describe(DOUBLES) == "Double Shot -50"
    assert knowledge.describe({"kind": "MonkeyMoney", "multiplier": 1.1}) == "x1.1 monkey money"
    assert knowledge.describe({"kind": "Hypothermia"}) == "Hypothermia"
