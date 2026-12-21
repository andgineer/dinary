from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from _recurrence_builders import every, spend

from dinary.recurrence.evidence import (
    DescriptionKey,
    ProductHint,
    RecurrenceType,
    group_evidence,
    relinked_key,
)
from dinary.recurrence.matching import MatchRange
from dinary.recurrence.rules import (
    Rule,
    RuleKind,
    Schedule,
    find_rule,
    first_due,
    linked_expenses,
    matching_expenses,
    propose,
    separate,
)

TODAY = date(2026, 9, 20)


def moved_key(rule, groups):
    return relinked_key(rule.group_key, rule.expense_ids, rule.source_name, groups)


def calendar_rule(**fields):
    defaults = {
        "id": 1,
        "label": "Internet",
        "schedule": Schedule(RuleKind.CALENDAR, day=8),
        "start": date(2026, 1, 8),
        "group_key": "category:internet",
        "match": MatchRange("RSD", Decimal(80), Decimal(120)),
        "amount": Decimal(100),
    }
    return Rule(**defaults | fields)


def monthly(months, amount, day=8, **fields):
    return [spend(f"2026-{month:02}-{day:02}", amount, **fields) for month in months]


MILK = {DescriptionKey("milk", "groceries"): ProductHint("milk", RecurrenceType.SUPPLY)}


def only_group(entries, hints=None):
    (group,) = group_evidence(entries, hints)
    return group


@pytest.mark.parametrize(
    ("paid", "day", "due"),
    [
        ("2026-12-08", 8, "2026-12-08"),
        ("2026-11-29", 1, "2026-12-01"),
        ("2026-01-02", 31, "2025-12-31"),
        ("2026-02-28", 31, "2026-02-28"),
    ],
)
def test_first_due_is_the_closest_cycle(paid, day, due):
    assert first_due(date.fromisoformat(paid), day) == date.fromisoformat(due)


def test_prefill_uses_the_learned_day_and_amount():
    entries = monthly(range(5, 10), 3600)
    proposal = propose(entries[-1], only_group(entries), TODAY)
    assert (proposal.kind, proposal.day, proposal.missing) == (RuleKind.CALENDAR, 8, ())
    assert (proposal.amount_low, proposal.amount, proposal.amount_high) == (2400, 3600, 5400)


@pytest.mark.parametrize("source", [0, 4, -1])
def test_prefill_follows_a_moved_price(source):
    entries = monthly(range(1, 5), 100) + monthly(range(5, 10), 190)
    proposal = propose(entries[source], only_group(entries), TODAY)
    assert proposal.amount == 190
    assert proposal.amount_low == Decimal("126.67")
    assert proposal.amount_high == 285


def test_prefill_follows_a_price_that_moved_only_this_month():
    entries = monthly(range(1, 9), 100) + monthly([9], 190)
    assert propose(entries[3], only_group(entries), TODAY).amount == 190


def test_prefill_prefers_the_new_price_inside_the_learned_range():
    entries = monthly(range(1, 7), 100) + monthly(range(7, 10), 115)
    assert propose(entries[-1], only_group(entries), TODAY).amount == 115


def test_prefill_keeps_the_median_of_a_varying_bill():
    entries = [spend(f"2026-0{m}-10", a) for m, a in enumerate((100, 108, 96, 104, 112), 5)]
    assert propose(entries[-1], only_group(entries), TODAY).amount == 104


def test_prefill_does_not_mistake_a_parallel_payment_for_a_new_price():
    entries = monthly(range(4, 9), 100) + monthly(range(4, 10), 150, day=9)
    assert propose(entries[0], only_group(entries), TODAY).amount == 100


def test_two_months_are_enough_for_prefill():
    entries = monthly([8, 9], 500, day=12)
    proposal = propose(entries[-1], only_group(entries), TODAY)
    assert (proposal.day, proposal.amount, proposal.missing) == (12, 500, ())


def test_one_expense_supplies_the_defaults():
    entry = spend("2026-09-12", 500)
    internet = {DescriptionKey("", "internet"): ProductHint(None, RecurrenceType.CALENDAR)}
    proposal = propose(entry, only_group([entry], internet), TODAY)
    assert (proposal.day, proposal.amount, proposal.missing) == (12, 500, ())


def test_supply_prefill_uses_the_usual_interval():
    entries = every("2026-08-01", [7, 7, 8, 6])
    proposal = propose(entries[-1], only_group(entries, MILK), TODAY)
    assert (proposal.kind, proposal.interval_days, proposal.missing) == ("interval", 7, ())


def test_prefill_asks_only_for_what_one_expense_cannot_tell():
    milk = spend("2026-09-12", category="groceries", name="milk")
    gift = spend("2026-09-12", category="gifts", name="vase")
    assert propose(milk, only_group([milk], MILK), TODAY).missing == ("interval_days",)
    assert propose(gift, only_group([gift]), TODAY).missing == ("kind",)
    assert propose(gift, only_group([gift]), TODAY, RuleKind.INTERVAL).missing == ("interval_days",)


def test_rule_follows_its_expenses_to_a_new_group():
    entries = every("2026-08-01", [7, 7], id_=None)
    rule = calendar_rule(
        group_key="name:groceries:milk",
        expense_ids=tuple(e.expense_id for e in entries),
    )
    hint = {DescriptionKey("milk", "groceries"): ProductHint("milk", RecurrenceType.SUPPLY)}
    assert moved_key(rule, group_evidence(entries, hint)) == "product:milk"


def test_rule_without_its_expenses_is_found_by_name():
    entries = every("2026-08-01", [7, 7])
    hint = {DescriptionKey("milk", "groceries"): ProductHint("dairy", RecurrenceType.SUPPLY)}
    rule = calendar_rule(group_key="name:fruit:milk", source_name="milk", expense_ids=(999_999,))
    assert moved_key(rule, group_evidence(entries, hint)) == "product:dairy"
    unknown = replace(rule, source_name="bread")
    assert moved_key(unknown, group_evidence(entries, hint)) == "name:fruit:milk"


def test_links_keep_the_source_and_recent_matches():
    entries = monthly(range(1, 10), 100)
    other = spend("2026-05-20", 900)
    source = spend("2026-03-30", 400)
    rule = calendar_rule(source_expense_id=source.expense_id)
    linked = linked_expenses(rule, [*entries, other, source])
    assert set(linked) == {source.expense_id, *(e.expense_id for e in entries)}


def test_limited_interval_rule_counts_only_matching_amounts():
    rule = calendar_rule(
        schedule=Schedule(RuleKind.INTERVAL, interval_days=7),
        match=MatchRange("RSD", Decimal(50), None),
    )
    small, large = spend("2026-09-01", 10), spend("2026-09-02", 60)
    assert matching_expenses(rule, [small, large]) == [large]


def test_an_expense_finds_its_rule():
    rule = calendar_rule(source_expense_id=-1)
    current = spend("2026-09-09", 100)
    assert find_rule(current, "category:internet", [rule]) == rule
    assert find_rule(current, "category:mobile", [rule]) is None
    assert find_rule(spend("2026-09-25", 100), "category:internet", [rule]) is None
    assert find_rule(spend("2026-09-09", 900), "category:internet", [rule]) is None
    assert find_rule(spend("2026-01-01", 1, id_=-1), "category:other", [rule]) == rule


def payment(id_, amount, low, high):
    bounds = [None if bound is None else Decimal(bound) for bound in (low, high)]
    return calendar_rule(id=id_, amount=Decimal(amount), match=MatchRange("RSD", *bounds))


def bounds(rule):
    return rule.match.low, rule.match.high


@pytest.mark.parametrize(
    ("new", "other", "new_bounds", "other_bounds"),
    [
        # The new range takes in the other payment, so they part midway.
        ((1000, 500, 1500), (1480, 987, 2220), ("500", "1216.55"), ("1216.56", "2220")),
        ((1480, 987, 2220), (1000, 667, 1500), ("1216.56", "2220"), ("667", "1216.55")),
        # A limit the user chose is kept.
        ((1000, 900, 1100), (1480, 987, 2220), ("900", "1100"), ("1100.01", "2220")),
        ((1480, 1400, 1600), (1000, 667, 1500), ("1400", "1600"), ("667", "1399.99")),
        ((1000, None, None), (1480, None, None), (None, "1216.55"), ("1216.56", None)),
    ],
)
def test_separate_payments_share_no_amounts(new, other, new_bounds, other_bounds):
    kept, (changed,) = separate(payment(2, *new), [payment(1, *other)])
    wanted = [
        tuple(None if bound is None else Decimal(bound) for bound in pair)
        for pair in (new_bounds, other_bounds)
    ]
    assert [bounds(kept), bounds(changed)] == wanted


def test_separating_leaves_rules_that_do_not_compete():
    new = payment(3, 1000, 900, 1100)
    others = [
        payment(1, 1480, 1300, 1600),
        payment(2, 1000, 900, 1100),
        calendar_rule(id=4, amount=Decimal(1100), match=MatchRange("EUR", None, None)),
        calendar_rule(id=5, schedule=Schedule(RuleKind.INTERVAL, interval_days=7), amount=None),
    ]
    assert separate(new, others) == (new, [])
