from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from random import Random

from dinary.recurrence import matching, payments
from dinary.recurrence.evidence import RecurrenceType
from dinary.recurrence.matching import MatchRange, MonthlyTarget, match_cost
from dinary.recurrence.payments import (
    Coverage,
    Discrepancy,
    Tier,
    compare_months,
    learn_patterns,
    reconcile,
    review_payments,
)

from _recurrence_builders import spend


def monthly(day, months, amount=100, **fields):
    return [spend(date(2026, month, day), amount, **fields) for month in months]


def coverages(review):
    return [e.coverage for e in review.expectations]


def test_day_weighs_the_median_and_the_latest_payment_equally():
    entries = [spend(f"2026-0{m}-{d}") for m, d in ((1, 10), (2, 10), (3, 10), (4, 14))]
    (pattern,) = learn_patterns(entries, date(2026, 4, 30))
    assert pattern.target.day == 12


def test_amount_is_the_median_with_a_symmetric_ratio():
    entries = [spend(f"2026-0{m}-10", a) for m, a in ((1, 100), (2, 110), (3, 115), (4, 120))]
    (pattern,) = learn_patterns(entries, date(2026, 4, 30))
    assert pattern.target.amount == Decimal("112.5")
    assert pattern.target.match.high == Decimal("168.75")
    assert pattern.target.match.low == Decimal(75)


def test_support_thresholds():
    today = date(2026, 8, 1)
    supports = (range(4, 8), (1, 3, 5, 7), range(6, 8))
    tiers = [learn_patterns(monthly(10, months), today)[0].tier for months in supports]
    assert tiers == [Tier.MAIN, Tier.DISCOVER, Tier.PREFILL]
    assert learn_patterns(monthly(10, [7]), today) == []


def test_main_needs_four_steady_months_filling_most_of_their_cycles():
    today = date(2026, 12, 1)
    assert learn_patterns(monthly(10, range(8, 12)), today)[0].tier is Tier.MAIN
    assert learn_patterns(monthly(10, range(9, 12)), today)[0].tier is not Tier.MAIN
    # Four matches across seven cycles fill 57% of them.
    assert learn_patterns(monthly(10, (5, 7, 9, 11)), today)[0].tier is not Tier.MAIN


def test_independent_dates_amounts_and_currencies():
    months = range(1, 5)
    entries = [
        *monthly(3, months, 500),
        *monthly(24, months, 500),
        *monthly(3, months, 900),
        *monthly(3, months, 500, currency="EUR"),
    ]
    patterns = learn_patterns(entries, date(2026, 4, 30))
    assert sorted((p.target.match.currency, p.target.day, p.target.amount) for p in patterns) == [
        ("EUR", 3, 500),
        ("RSD", 3, 500),
        ("RSD", 3, 900),
        ("RSD", 24, 500),
    ]


def test_identical_payments_on_one_day_stay_distinct():
    entries = [*monthly(20, range(1, 6)), *monthly(20, range(1, 6))]
    both = [*entries, *monthly(20, [6]), *monthly(20, [6])]
    today = date(2026, 6, 30)
    assert coverages(review_payments(both, today)) == [Coverage.RECORDED] * 2
    one_missing = review_payments(both[:-1], today)
    assert sorted(coverages(one_missing)) == [Coverage.MISSING, Coverage.RECORDED]
    assert one_missing.discrepancy is Discrepancy.WORTH_CHECKING


def test_combined_entry_stays_one_expense_and_needs_review():
    history = [*monthly(20, range(1, 6)), *monthly(20, range(1, 6))]
    combined = spend("2026-06-20", 200)
    review = review_payments([*history, combined], date(2026, 6, 30))
    assert coverages(review) == [Coverage.AMBIGUOUS] * 2
    assert all(e.candidates == (combined,) for e in review.expectations)
    assert review.comparison.current.count == 1
    assert review.discrepancy is Discrepancy.REVIEW


def test_payment_in_another_currency_needs_review():
    review = review_payments(
        [*monthly(10, range(1, 6), 20, currency="USD"), spend("2026-06-10", 18, currency="EUR")],
        date(2026, 6, 20),
    )
    assert coverages(review) == [Coverage.AMBIGUOUS]


def test_early_payment_belongs_to_the_next_cycle():
    entries = [*monthly(2, range(1, 6)), spend("2026-05-30")]
    review = review_payments(entries, date(2026, 6, 5))
    assert coverages(review) == [Coverage.RECORDED]
    assert (review.comparison.current.count, review.comparison.previous_full.count) == (1, 1)
    assert review.discrepancy is Discrepancy.NONE


def test_warning_waits_for_the_learned_range_and_clears_on_entry():
    days = ((1, 10), (2, 10), (3, 14), (4, 10), (5, 10))
    entries = [spend(f"2026-0{m}-{d}") for m, d in days]

    def check(day, *extra):
        return review_payments([*entries, *extra], date(2026, 6, day)).discrepancy

    assert check(9) is Discrepancy.NONE
    assert check(14) is Discrepancy.DIFFERENT
    assert check(15) is Discrepancy.WORTH_CHECKING
    assert check(16, spend("2026-06-15")) is not Discrepancy.WORTH_CHECKING


def test_late_receipt_and_deletion_change_only_coverage():
    entries = monthly(10, range(1, 6))
    today = date(2026, 5, 20)
    targets = [p.target for p in learn_patterns(entries, today)]
    assert reconcile(targets, entries, today)[0].coverage is Coverage.RECORDED
    assert reconcile(targets, entries[:-1], today)[0].coverage is Coverage.MISSING


def test_edited_expense_is_rematched():
    entries = monthly(10, range(1, 7))
    moved = [*entries[:-1], replace(entries[-1], amount=Decimal(10))]
    review = review_payments(moved, date(2026, 6, 20))
    assert coverages(review) == [Coverage.MISSING]


def test_month_end_payer_keeps_the_last_day():
    entries = [spend(d) for d in ("2026-01-31", "2026-02-28", "2026-03-31", "2026-04-30")]
    (pattern,) = learn_patterns(entries, date(2026, 5, 15))
    assert pattern.target.day == 31
    (expectation,) = reconcile([pattern.target], entries, date(2026, 5, 31))
    assert expectation.expected == date(2026, 5, 31)


def test_payments_around_a_month_boundary_are_one_pattern():
    entries = [
        spend(d) for d in ("2026-01-31", "2026-03-02", "2026-03-31", "2026-05-01", "2026-05-31")
    ]
    (pattern,) = learn_patterns(entries, date(2026, 6, 5))
    assert pattern.support_months == 5


def test_gradual_price_drift_is_followed():
    prices = [100, 106, 112, 119, 126, 133]
    entries = [spend(date(2026, m, 10), p) for m, p in enumerate(prices, 1)]
    review = review_payments(entries, date(2026, 6, 20))
    assert coverages(review) == [Coverage.RECORDED]


def test_price_jump_is_unclear_rather_than_missing():
    review = review_payments(
        [*monthly(10, range(1, 6)), spend("2026-06-10", 200)], date(2026, 6, 20)
    )
    assert coverages(review) == [Coverage.AMBIGUOUS]


def test_an_ended_payment_stops_warning():
    entries = monthly(10, range(1, 6))
    assert review_payments(entries, date(2026, 6, 20)).discrepancy is Discrepancy.WORTH_CHECKING
    later = review_payments(entries, date(2026, 7, 20))
    assert later.expectations == ()
    assert later.patterns[0].tier is Tier.PREFILL


def test_only_concentrated_evidence_promotes_other_types():
    subscription = monthly(8, range(1, 6), 20)
    today = date(2026, 5, 31)
    for kind in (RecurrenceType.CALENDAR, RecurrenceType.OTHER, RecurrenceType.UNCERTAIN):
        assert learn_patterns(subscription, today, kind)[0].tier is Tier.MAIN
    frequent = [spend(date(2026, m, d), 20) for m in range(1, 6) for d in (1, 8, 15, 22)]
    for kind in (RecurrenceType.OTHER, RecurrenceType.UNCERTAIN):
        assert {p.tier for p in learn_patterns(frequent, today, kind)} <= {Tier.PREFILL}


def test_uncertain_service_may_have_other_charges():
    entries = [*monthly(8, range(1, 6), 20), *monthly(20, (2, 3), 5)]
    today = date(2026, 5, 31)
    assert learn_patterns(entries, today, RecurrenceType.UNCERTAIN)[0].tier is Tier.MAIN
    assert learn_patterns(entries, today, RecurrenceType.OTHER)[0].tier is Tier.PREFILL
    assert learn_patterns(entries, today, RecurrenceType.SUPPLY) == []


def test_comparison_uses_the_same_portion_of_last_month():
    entries = [
        *monthly(5, (3, 4), 10),
        *monthly(20, (3, 4), 30),
        spend("2026-03-31", 7, currency="EUR"),
    ]
    result = compare_months(entries, date(2026, 4, 15))
    assert (result.current.count, result.previous_to_date.count) == (1, 1)
    assert result.previous_full.totals == {"RSD": 40, "EUR": 7}
    assert compare_months(entries, date(2026, 4, 30)).previous_to_date.count == 3


def rule(**fields):
    defaults = {
        "day": 10,
        "match": MatchRange("RSD", Decimal(90), Decimal(130)),
        "start": date(2026, 5, 1),
        "explicit": True,
    }
    return MonthlyTarget("rule", **(defaults | fields))


def test_rule_replaces_the_learned_pattern():
    entries = monthly(10, range(1, 5))
    review = review_payments(entries, date(2026, 5, 20), rules=[rule()])
    assert review.patterns == ()
    assert [(e.target.key, e.coverage) for e in review.expectations] == [
        ("rule", Coverage.MISSING),
    ]
    paid = review_payments([*entries, spend("2026-05-11")], date(2026, 5, 20), rules=[rule()])
    assert coverages(paid) == [Coverage.RECORDED]


def test_paused_rule_silences_the_suggestion():
    review = review_payments(monthly(10, range(1, 5)), date(2026, 5, 20), rules=[rule(paused=True)])
    assert coverages(review) == [Coverage.PAUSED]
    assert review.discrepancy is not Discrepancy.WORTH_CHECKING


def test_rule_at_a_new_price_replaces_the_old_price_only():
    entries = [
        *monthly(10, range(1, 5), 60),
        *monthly(10, range(1, 6), 500),
        spend("2026-05-10", 100),
    ]
    review = review_payments(entries, date(2026, 5, 20), rules=[rule()])
    assert [p.target.amount for p in review.patterns] == [500]


def test_rule_without_history_waits_for_its_first_cycle():
    (expectation,) = reconcile([rule(day=28)], [], date(2026, 5, 2))
    assert (expectation.expected, expectation.coverage) == (date(2026, 5, 28), Coverage.EXPECTED)


def test_yearly_rule_checks_only_its_own_month():
    yearly = rule(every_months=12, start=date(2025, 3, 1))
    (expectation,) = reconcile([yearly], [spend("2026-03-12")], date(2026, 8, 1))
    assert (expectation.expected, expectation.coverage) == (date(2026, 3, 10), Coverage.RECORDED)


def test_rule_keeps_a_second_payment_with_a_close_day_and_amount():
    months = range(1, 6)
    entries = [*monthly(6, months, 900), *monthly(8, months, 800), spend("2026-06-06", 900)]
    first = rule(day=6, match=MatchRange("RSD", Decimal(750), Decimal(1080)), amount=Decimal(900))
    review = review_payments(entries, date(2026, 6, 20), rules=[first])
    assert coverages(review) == [Coverage.RECORDED, Coverage.MISSING]


def test_rule_keeps_the_twin_of_an_identical_payment():
    months = range(1, 6)
    entries = [*monthly(10, months), *monthly(10, months), spend("2026-06-10")]
    review = review_payments(entries, date(2026, 6, 20), rules=[rule()])
    assert coverages(review) == [Coverage.RECORDED, Coverage.MISSING]


def test_quarterly_payment_never_passes_for_a_monthly_one():
    entries = monthly(10, (2, 5, 8, 11))
    review = review_payments(entries, date(2026, 12, 13))
    assert review.expectations == ()
    assert review.discrepancy is not Discrepancy.WORTH_CHECKING


def test_payment_every_second_or_third_month_stays_off_the_main_tier():
    with_gaps = learn_patterns(monthly(10, (1, 2, 3, 4, 5, 6, 7, 8, 10)), date(2026, 10, 30))
    assert with_gaps[0].tier is Tier.MAIN
    for months, today in (
        ((1, 3, 5, 7), date(2026, 7, 30)),
        ((2, 5, 8, 11), date(2026, 11, 30)),
    ):
        assert learn_patterns(monthly(10, months), today)[0].tier is Tier.DISCOVER


def test_a_payment_resumed_after_a_pause_is_judged_by_its_latest_run():
    (pattern,) = learn_patterns(monthly(10, (1, 2, 7, 8, 9, 10, 11)), date(2026, 11, 30))
    assert pattern.tier is Tier.MAIN


def test_price_cut_is_unclear_but_a_small_charge_is_not_the_payment():
    history = monthly(10, range(1, 6), 1000)
    today = date(2026, 6, 20)
    assert coverages(review_payments([*history, spend("2026-06-10", 600)], today)) == [
        Coverage.AMBIGUOUS,
    ]
    for other in (spend("2026-06-10", 400), spend("2026-06-19", 600)):
        assert coverages(review_payments([*history, other], today)) == [Coverage.MISSING]


def test_rule_ignores_a_cycle_before_it_started_unless_it_was_paid():
    late = rule(day=5, start=date(2026, 12, 15), match=MatchRange())
    today = date(2026, 12, 20)
    (expectation,) = reconcile([late], [], today)
    assert (expectation.expected, expectation.coverage) == (date(2027, 1, 5), Coverage.EXPECTED)
    (expectation,) = reconcile([late], [spend("2026-12-06")], today)
    assert (expectation.expected, expectation.coverage) == (date(2026, 12, 5), Coverage.RECORDED)


def test_equal_payments_on_both_sides_of_a_month_end_keep_their_days():
    entries = [spend(date(2026, m, d)) for m in range(1, 10) for d in (1, 24)]
    for day in range(1, 31):
        today = date(2026, 9, day)
        known = [entry for entry in entries if entry.day <= today]
        assert sorted(p.target.day for p in learn_patterns(known, today)) == [1, 24]


def random_pool(count, today, seed=1):
    rng = Random(seed)
    return [
        spend(today - timedelta(rng.randint(0, 364)), rng.randint(100, 3000)) for _ in range(count)
    ]


def test_learning_work_stays_well_below_quadratic_growth(monkeypatch):
    today = date(2026, 12, 19)
    calls = Counter()

    def counted(occurrence, entry):
        calls["costs"] += 1
        return match_cost(occurrence, entry)

    monkeypatch.setattr(payments, "match_cost", counted)
    monkeypatch.setattr(matching, "match_cost", counted)
    work = []
    for count in (200, 800):
        calls.clear()
        learn_patterns(random_pool(count, today), today)
        work.append(calls["costs"])
    assert work[1] < 12 * work[0]
    assert work[1] < 6_000_000


def test_a_frequent_purchase_is_not_searched_for_payments(monkeypatch):
    today = date(2026, 12, 19)
    pool = random_pool(400, today)
    monkeypatch.setattr(payments, "_grow", None)
    for kind in (RecurrenceType.SUPPLY, RecurrenceType.OTHER):
        assert learn_patterns(pool, today, kind) == []


def fixed_rule(day, amount, start, low, high):
    match = MatchRange("RSD", Decimal(low), Decimal(high))
    return rule(day=day, amount=Decimal(amount), start=date(2026, start, 1), match=match)


def kept_beside(review):
    return [(p.target.amount, p.tier) for p in review.patterns]


def test_rule_keeps_an_unrelated_payment_that_is_now_missing():
    entries = [*monthly(10, range(1, 9), 60), *monthly(10, range(6, 10), 500)]
    other = fixed_rule(10, 500, 6, 450, 550)
    review = review_payments(entries, date(2026, 9, 20), rules=[other])
    assert kept_beside(review) == [(60, Tier.MAIN)]
    assert coverages(review) == [Coverage.RECORDED, Coverage.MISSING]


def test_rule_paid_earlier_this_month_keeps_an_unrelated_payment():
    entries = [*monthly(10, range(1, 10), 60), *monthly(12, range(6, 11), 500)]
    other = fixed_rule(12, 500, 6, 450, 550)
    review = review_payments(entries, date(2026, 10, 12), rules=[other])
    assert kept_beside(review) == [(60, Tier.MAIN)]
    assert coverages(review) == [Coverage.RECORDED, Coverage.EXPECTED]


def test_rule_keeps_a_close_payment_after_several_shared_months():
    entries = [*monthly(8, range(1, 12), 800), *monthly(6, range(8, 13), 900)]
    other = fixed_rule(6, 900, 8, 850, 1080)
    review = review_payments(entries, date(2026, 12, 18), rules=[other])
    assert kept_beside(review) == [(800, Tier.MAIN)]
    assert coverages(review) == [Coverage.RECORDED, Coverage.MISSING]


def test_new_unrelated_rule_does_not_stand_for_an_earlier_price():
    entries = [*monthly(10, range(1, 9), 60), *monthly(10, [9], 500)]
    other = fixed_rule(10, 500, 9, 450, 550)
    review = review_payments(entries, date(2026, 9, 20), rules=[other])
    assert coverages(review) == [Coverage.RECORDED, Coverage.MISSING]


def test_price_change_with_both_amounts_in_one_month_is_one_payment():
    entries = [*monthly(10, range(1, 6), 60), *monthly(12, range(5, 7), 100)]
    review = review_payments(entries, date(2026, 6, 20), rules=[rule()])
    assert review.patterns == ()
    assert coverages(review) == [Coverage.RECORDED]


def test_another_learned_payment_does_not_explain_a_missing_one():
    entries = [*monthly(10, range(1, 9), 1000), *monthly(12, (3, 5, 7, 9), 600)]
    today = date(2026, 9, 20)
    review = review_payments(entries, today)
    assert kept_beside(review) == [(1000, Tier.MAIN), (600, Tier.DISCOVER)]
    assert coverages(review) == [Coverage.MISSING]
    unexplained = review_payments([*entries, spend("2026-09-11", 1600)], today)
    assert coverages(unexplained) == [Coverage.AMBIGUOUS]


def test_rule_offers_its_payment_at_a_doubled_price():
    entries = [*monthly(10, range(2, 6)), *monthly(10, range(6, 9), 200)]
    review = review_payments(entries, date(2026, 8, 20), rules=[rule()])
    assert coverages(review) == [Coverage.AMBIGUOUS]


def test_every_payment_of_a_large_group_is_shown():
    entries = [e for n in range(15) for e in monthly(2 + n, range(5, 13), 200 * (n + 1))]
    review = review_payments(entries, date(2026, 12, 24))
    assert sorted(kept_beside(review)) == [(200 * (n + 1), Tier.MAIN) for n in range(15)]
    assert coverages(review) == [Coverage.RECORDED] * 15


def test_clear_payment_is_found_among_many_random_purchases():
    today = date(2026, 12, 19)
    payment = monthly(15, range(8, 13), 9000)
    for count, seed in ((300, 1), (300, 2), (300, 3), (800, 1)):
        patterns = learn_patterns([*random_pool(count, today, seed), *payment], today)
        assert (9000, Tier.MAIN) in [(p.target.amount, p.tier) for p in patterns]


def test_a_settled_cycle_is_not_missing_and_the_next_cycle_is_checked():
    settled = rule(settled=frozenset({matching.month_index(date(2026, 5, 1))}))
    review = review_payments([], date(2026, 5, 20), rules=[settled])
    assert coverages(review) == [Coverage.SETTLED]
    assert review.discrepancy is not Discrepancy.WORTH_CHECKING
    (expectation,) = reconcile([settled], [], date(2026, 6, 20))
    assert (expectation.expected, expectation.coverage) == (date(2026, 6, 10), Coverage.MISSING)


def test_an_entry_recorded_for_a_settled_cycle_still_counts():
    settled = rule(settled=frozenset({matching.month_index(date(2026, 5, 1))}))
    (expectation,) = reconcile([settled], [spend("2026-05-12")], date(2026, 5, 20))
    assert expectation.coverage is Coverage.RECORDED


def test_a_settled_cycle_asks_about_no_possible_match():
    settled = rule(settled=frozenset({matching.month_index(date(2026, 5, 1))}))
    (expectation,) = reconcile([settled], [spend("2026-05-12", 300)], date(2026, 5, 20))
    assert (expectation.coverage, expectation.candidates) == (Coverage.SETTLED, ())
