from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from dinary.recurrence.matching import (
    MatchRange,
    MonthlyTarget,
    assign,
    assign_by_priority,
    day_in_month,
    month_index,
    occurrences,
)

from _recurrence_builders import spend

JANUARY = month_index(date(2026, 1, 1))


def target(key="t", day=10, amount=100, **fields):
    amount = Decimal(amount)
    defaults = {
        "match": MatchRange("RSD", amount / Decimal("1.2"), amount * Decimal("1.2")),
        "start": date(2026, 1, 1),
        "amount": amount,
    }
    return MonthlyTarget(key, day, **(defaults | fields))


def matched_ids(wanted, entries):
    return {(o.target.key, o.month): e.expense_id for o, e in assign(wanted, entries).items()}


def test_month_end_is_clamped():
    assert day_in_month(month_index(date(2026, 2, 1)), 31) == date(2026, 2, 28)
    assert day_in_month(month_index(date(2028, 2, 1)), 31) == date(2028, 2, 29)


def test_longer_intervals_keep_the_phase_of_the_start_month():
    quarterly = target(every_months=3, start=date(2026, 2, 1))
    months = [o.expected.month for o in occurrences(quarterly, JANUARY, JANUARY + 11)]
    assert months == [2, 5, 8, 11]


def test_one_expense_covers_one_occurrence():
    wanted = [occurrences(target(key), JANUARY, JANUARY)[0] for key in ("a", "b")]
    first, second = spend("2026-01-10"), spend("2026-01-10")
    assert len(matched_ids(wanted, [first])) == 1
    assert set(matched_ids(wanted, [first, second]).values()) == {
        first.expense_id,
        second.expense_id,
    }


def test_date_and_amount_decide_together():
    wanted = [
        occurrences(target("small", amount=100), JANUARY, JANUARY)[0],
        occurrences(target("large", amount=115), JANUARY, JANUARY)[0],
    ]
    large, small = spend("2026-01-10", 114, id_=901), spend("2026-01-11", 101, id_=902)
    assert matched_ids(wanted, [large, small]) == {
        ("small", JANUARY): 902,
        ("large", JANUARY): 901,
    }


def test_a_fuller_matching_beats_a_closer_one():
    wanted = [
        occurrences(target("early", day=10), JANUARY, JANUARY)[0],
        occurrences(target("late", day=16), JANUARY, JANUARY)[0],
    ]
    entries = [spend("2026-01-15", id_=901), spend("2026-01-22", id_=902)]
    assert matched_ids(wanted, entries) == {("early", JANUARY): 901, ("late", JANUARY): 902}


@pytest.mark.parametrize(
    "entry",
    [
        spend("2026-01-18"),
        spend("2026-01-10", 121),
        spend("2026-01-10", 83),
        spend("2026-01-10", currency="EUR"),
    ],
)
def test_outside_the_tolerance_nothing_matches(entry):
    assert matched_ids(occurrences(target(), JANUARY, JANUARY), [entry]) == {}


def test_rules_claim_before_learned_patterns():
    rule = replace(target("rule", day=12, explicit=True, match=MatchRange()), amount=None)
    entry = spend("2026-01-10")
    matched = assign_by_priority([target("learned"), rule], [entry], JANUARY, JANUARY)
    assert [o.target.key for o in matched] == ["rule"]


def test_open_ranges_overlap_unless_currency_or_amount_separates_them():
    euros = MatchRange("EUR", Decimal(10), Decimal(20))
    assert MatchRange().overlaps(euros)
    assert not MatchRange("RSD").overlaps(euros)
    assert not MatchRange("EUR", low=Decimal(21)).overlaps(euros)


@pytest.mark.parametrize("fields", [{"day": 0}, {"day": 32}, {"every_months": 0}])
def test_impossible_schedules_are_rejected(fields):
    with pytest.raises(ValueError, match="day from 1 to 31"):
        target(**fields)
