"""Village discounts, against prices read from a Sandbox match."""

import pytest

from btd6_bot.rules import discounts


def village(tower, x):
    """Return the two zones of a 0-0-2 village at (x, 0)."""
    zone = {"tower": tower, "position": (x, 0.0), "range": 44.0, "highest_tier": 3}
    return [
        {**zone, "discount": 0.12, "stack": "DiscountZoneMajor", "stack_limit": 1},
        {**zone, "discount": 0.05, "stack": "DiscountZoneMinor", "stack_limit": 3},
    ]


ONE = village(1, 0.0)
THREE = ONE + village(2, 10.0) + village(3, 20.0)


@pytest.mark.parametrize(
    ("zones", "listed", "charged"),
    [(ONE, 170, 140), (THREE, 170, 125), (THREE, 120, 90), (THREE, 86, 65), (THREE, 77, 55)],
)
def test_prices_seen_in_the_game(zones, listed, charged):
    assert discounts.price_with(listed, discounts.share_at(zones, (5.0, 0.0))) == charged


def test_a_percentage_from_knowledge_is_added_to_the_villages():
    assert discounts.price_with(1020, discounts.share_at(ONE, (5.0, 0.0)) + 0.02) == 825


def test_a_fourth_village_adds_nothing():
    assert discounts.share_at(THREE + village(4, 5.0), (5.0, 0.0)) == pytest.approx(0.27)


def test_no_discount_out_of_range_above_the_tier_or_for_the_village_itself():
    assert discounts.share_at(ONE, (44.1, 0.0)) == 0
    assert discounts.share_at(ONE, (5.0, 0.0), tier=4) == 0
    assert discounts.share_at(ONE, (0.0, 0.0), tower=1) == 0
