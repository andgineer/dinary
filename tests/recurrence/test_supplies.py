from datetime import date, timedelta
from decimal import Decimal

import pytest
from _recurrence_builders import every, history, kilograms, spend

from dinary.recurrence.evidence import Measure
from dinary.recurrence.matching import MatchRange
from dinary.recurrence.supplies import (
    IntervalTarget,
    Stability,
    combine_days,
    find_slow_supply,
    find_unusual_gap,
    interval_score,
    is_short_term,
    next_due,
    rank_supplies,
    score_supplies,
    stability_of,
)


def after(supply, days):
    return supply.last.day + timedelta(days=days)


def test_same_day_purchases_are_combined():
    entries = [
        spend("2026-01-01", 10, measure=kilograms(1)),
        spend("2026-01-01", 15, measure=kilograms(2)),
        spend("2026-01-01", 3, currency="EUR", measure=kilograms(1)),
        spend("2026-01-05", 12, measure=kilograms(1)),
    ]
    first, second = combine_days("flour", entries).purchases
    assert first.totals == (("EUR", 3), ("RSD", 25))
    assert first.measure == kilograms(4)
    assert len(first.expense_ids) == 3
    assert second.totals == (("RSD", 12),)


def test_quantities_in_different_units_are_not_combined():
    pieces = Measure(Decimal(2), "pc")
    mixed = combine_days(
        "flour",
        [spend("2026-01-01", measure=kilograms(1)), spend("2026-01-01", measure=pieces)],
    )
    assert mixed.last.measure is None


def test_usual_gap_score_is_the_share_of_gaps_that_ended_soon_after_this_long():
    supply = history("2026-01-01", [4] * 6)
    assert interval_score(supply, after(supply, 1)) == pytest.approx(0.5 / 7)
    assert interval_score(supply, after(supply, 2)) == pytest.approx(6.5 / 7)
    assert interval_score(supply, after(supply, 9)) == 0.5


def test_usual_gap_score_counts_only_gaps_that_lasted_this_long():
    supply = history("2026-01-01", [2, 2, 10, 10, 11])
    # The two short gaps never reached day 9; all three long ones ended within the next 3 days.
    assert interval_score(supply, after(supply, 9)) == pytest.approx(3.5 / 4)
    assert interval_score(supply, after(supply, 1)) == pytest.approx(2.5 / 6)


def test_short_term_needs_five_days_and_recent_activity():
    assert not is_short_term(history("2026-01-01", [4] * 3), date(2026, 1, 20))
    supply = history("2026-01-01", [4] * 4)
    assert is_short_term(supply, after(supply, 45))
    assert not is_short_term(supply, after(supply, 46))


def test_stability_separates_staples_seasonal_and_declining():
    staple = history("2026-01-01", [7] * 16)
    assert stability_of(staple, after(staple, 3)) is Stability.STAPLE
    seasonal = history("2026-04-01", [4] * 6)
    assert stability_of(seasonal, after(seasonal, 1)) is Stability.SEASONAL
    slowing = history("2026-01-01", [7] * 12 + [24])
    assert stability_of(slowing, after(slowing, 3)) is Stability.DECLINING


def ranked_keys(supplies, today, scores):
    ranking = rank_supplies(supplies, lambda h, _: scores[h.key], today)
    return [[s.history.key for s in part] for part in (ranking.primary, ranking.secondary)]


def test_ranking_prefers_staples_then_seasonal_then_declining():
    staples = [history("2026-01-01", [4] * 28, key=f"staple {n}") for n in range(2)]
    seasonal = [history("2026-04-01", [4] * 5, key=f"season {n}") for n in range(3)]
    slowing = history("2026-01-01", [4] * 20 + [30], key="slowing")
    today = after(staples[0], 4)
    supplies = [slowing, *seasonal, *staples]
    scores = {s.key: 0.9 - n / 100 for n, s in enumerate(supplies)}
    assert ranked_keys(supplies, today, scores) == [
        ["staple 0", "staple 1", "season 0"],
        ["season 1", "season 2"],
    ]
    assert ranked_keys([slowing, *staples], today, scores) == [
        ["staple 0", "staple 1"],
        ["slowing"],
    ]


def test_weak_evidence_leaves_slots_empty():
    supply = history("2026-01-01", [4] * 28)
    today = after(supply, 4)
    assert rank_supplies([supply], lambda *_: 0.44, today).primary == ()
    assert len(rank_supplies([supply], lambda *_: 0.45, today).primary) == 1


def test_a_purchase_today_removes_the_suggestion():
    supply = history("2026-01-01", [4] * 28)
    assert score_supplies([supply], lambda *_: 1.0, supply.last.day) == []
    ranking = rank_supplies([supply], lambda *_: 1.0, supply.last.day)
    assert ranking.primary == ranking.unusual_gaps == ranking.slower == ()


def test_unusual_gap_appears_fades_and_ends():
    supply = history("2026-01-01", [3, 4, 5, 4, 5, 9])
    assert find_unusual_gap(supply, after(supply, 5)) is None
    gap = find_unusual_gap(supply, after(supply, 6))
    assert (gap.elapsed_days, gap.usual_days, gap.prominent) == (6, 5, True)
    assert not find_unusual_gap(supply, after(supply, 13)).prominent
    assert find_unusual_gap(supply, after(supply, 20)) is None


def test_restock_resets_the_gap():
    gaps = [3, 4, 5, 4, 5, 9]
    restocked = history("2026-01-01", [*gaps, 8])
    assert find_unusual_gap(restocked, after(restocked, 1)) is None


def test_unusual_gap_needs_six_earlier_gaps():
    supply = history("2026-01-01", [3] * 5)
    assert find_unusual_gap(supply, after(supply, 6)) is None


def test_slower_supply_is_expected_around_its_usual_gap():
    supply = history("2026-01-01", [30, 34])
    assert find_slow_supply(supply, after(supply, 17)) is None
    assert find_slow_supply(supply, after(supply, 18)).expected == after(supply, 32)
    assert find_slow_supply(supply, after(supply, 47)) is None
    frequent = history("2026-01-01", [7, 7])
    assert find_slow_supply(frequent, after(frequent, 7)) is None


def test_interval_rule_restarts_after_a_matching_purchase():
    rule = IntervalTarget("r", 7, date(2026, 1, 1), MatchRange("RSD", low=Decimal(50)))
    today = date(2026, 3, 1)
    assert next_due(rule, [], today) == date(2026, 1, 8)
    purchases = [spend("2026-02-01"), spend("2026-02-05", 10), *every("2025-01-01", [])]
    assert next_due(rule, [*purchases, spend("2026-06-01")], today) == date(2026, 2, 8)
    paused = IntervalTarget("r", 7, date(2026, 1, 1), paused=True)
    assert next_due(paused, purchases, today) is None
    with pytest.raises(ValueError, match="at least one day"):
        IntervalTarget("r", 0, date(2026, 1, 1))
