from datetime import date, timedelta
from decimal import Decimal

from _recurrence_builders import every, spend

from dinary.recurrence.evidence import (
    DescriptionKey,
    ProductHint,
    RecurrenceType,
    group_evidence,
)
from dinary.recurrence.matching import MatchRange, MonthlyTarget
from dinary.recurrence.overview import review_groups
from dinary.recurrence.payments import Coverage

TODAY = date(2026, 5, 1)
MILK = "name:groceries:milk"


def keys(overview):
    return (
        [review.group.key for review in overview.payments],
        [supply.key for supply in overview.supplies],
    )


def test_groups_reach_one_detector():
    entries = [
        *every("2026-01-01", [4] * 20),
        *(spend(date(2026, m, 8)) for m in range(1, 5)),
        *(spend(date(2026, m, 12), category="entertainment", name="video") for m in range(1, 5)),
        *(spend(date(2026, 4, d), category="groceries") for d in range(1, 9)),
    ]
    payments, supplies = keys(review_groups(group_evidence(entries), TODAY))
    assert payments == ["category:internet", "name:entertainment:video"]
    assert supplies == [MILK]


def test_a_contradicted_calendar_type_is_still_tried_as_a_supply():
    hints = {DescriptionKey("milk", "groceries"): ProductHint(None, RecurrenceType.CALENDAR)}
    groups = group_evidence(every("2026-04-01", [2, 3, 2, 3, 4]), hints)
    assert keys(review_groups(groups, TODAY))[1] == [MILK]


def test_rules_silence_automatic_supply_suggestions():
    groups = group_evidence(every("2026-01-01", [4] * 20))
    assert keys(review_groups(groups, TODAY, supply_rule_groups={MILK}))[1] == []
    monthly = MonthlyTarget(
        "rule",
        10,
        MatchRange("RSD", Decimal(1), Decimal(2)),
        TODAY,
        paused=True,
        explicit=True,
    )
    payments, supplies = keys(review_groups(groups, TODAY, {MILK: [monthly]}))
    assert (payments, supplies) == ([MILK], [])


def test_a_rule_without_evidence_is_still_reviewed():
    groups = group_evidence([spend(date(2026, 4, 8))])
    rule = MonthlyTarget("rule", 5, MatchRange(), date(2026, 4, 20), explicit=True)
    (review,) = review_groups(groups, date(2026, 5, 20), {"name:software:gone": [rule]}).payments
    assert review.group.key == "name:software:gone"
    assert [e.coverage for e in review.payments.expectations] == [Coverage.MISSING]


def test_old_purchases_are_left_out_of_supply_histories():
    groups = group_evidence([*every("2023-01-01", [4] * 10), *every("2026-04-01", [4] * 5)])
    (supply,) = review_groups(groups, TODAY).supplies
    assert len(supply.purchases) == 6


def test_later_purchases_are_ignored():
    groups = group_evidence(every("2026-04-01", [4] * 20))
    (supply,) = review_groups(groups, TODAY).supplies
    assert supply.last.day <= TODAY
    assert supply.last.day > TODAY - timedelta(days=4)
