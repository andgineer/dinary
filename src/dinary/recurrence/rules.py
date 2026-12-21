"""Reminders the user confirmed: how they match expenses, and what to propose for a new one."""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_FLOOR, Decimal
from enum import StrEnum
from statistics import median

from dinary.recurrence import payments
from dinary.recurrence.evidence import Evidence, ProductGroup, RecurrenceType
from dinary.recurrence.matching import (
    MatchRange,
    MonthlyTarget,
    assign,
    day_in_month,
    month_index,
    occurrences,
)
from dinary.recurrence.payments import PaymentPattern, Tier, learn_patterns
from dinary.recurrence.supplies import IntervalTarget, combine_days, purchase_gaps

_SETTINGS = payments.DEFAULT_SETTINGS

# A reminder cannot come before the window in which its payment is looked for.
EARLIEST_REMINDER_DAYS = -_SETTINGS.tolerance_days
LATEST_REMINDER_DAYS = 14

_RECENT_GAPS = 6
_LINKED_EXPENSES = 12
_CENT = Decimal("0.01")
_MAX_PRICE_STEP = 2
_SAME_PRICE_SHARE = Decimal("0.02")


class RuleKind(StrEnum):
    CALENDAR = "calendar"
    INTERVAL = "interval"


@dataclass(frozen=True)
class Schedule:
    """Either a day of the month with a step in months, or days since the last purchase."""

    kind: RuleKind
    day: int = 1
    every_months: int = 1
    interval_days: int = 1


@dataclass(frozen=True)
class Rule:
    id: int
    label: str
    schedule: Schedule
    start: date
    group_key: str
    source_name: str = ""
    source_category: str = ""
    source_expense_id: int | None = None
    match: MatchRange = MatchRange()
    amount: Decimal | None = None
    remind_offset_days: int = 0
    paused: bool = False
    expense_ids: tuple[int, ...] = ()
    #: Month indexes of cycles the user marked as paid without a matching entry.
    settled_months: frozenset[int] = frozenset()

    @property
    def key(self) -> str:
        return f"rule:{self.id}"

    def monthly_target(self) -> MonthlyTarget:
        return MonthlyTarget(
            key=self.key,
            day=self.schedule.day,
            match=self.match,
            start=self.start,
            amount=self.amount,
            tolerance_days=_SETTINGS.tolerance_days,
            # The reminder is active from the first day after the grace period.
            grace_days=self.remind_offset_days - 1,
            every_months=self.schedule.every_months,
            paused=self.paused,
            explicit=True,
            settled=self.settled_months,
        )

    def interval_target(self) -> IntervalTarget:
        return IntervalTarget(
            self.key,
            self.schedule.interval_days,
            self.start,
            self.match,
            self.paused,
        )


@dataclass(frozen=True)
class Proposal:
    """A prefilled rule. `missing` names what the user still has to decide."""

    kind: RuleKind
    label: str
    currency: str
    day: int
    amount: Decimal
    amount_low: Decimal
    amount_high: Decimal
    interval_days: int | None
    missing: tuple[str, ...] = field(default=())


def first_due(source_day: date, day: int) -> date:
    """Return the monthly due date that a payment made on the source day belongs to."""
    month = month_index(source_day)
    due = (day_in_month(candidate, day) for candidate in range(month - 1, month + 2))
    return min(due, key=lambda expected: abs((expected - source_day).days))


def matching_expenses(rule: Rule, entries: Iterable[Evidence]) -> list[Evidence]:
    """Return the expenses that satisfied the rule, in date order."""
    entries = sorted(entries, key=lambda entry: (entry.day, entry.expense_id))
    if rule.schedule.kind is RuleKind.INTERVAL or not entries:
        return [entry for entry in entries if rule.match.accepts(entry)]
    months = month_index(entries[0].day) - 1, month_index(entries[-1].day) + 1
    matched = assign(occurrences(rule.monthly_target(), *months), entries)
    return sorted(matched.values(), key=lambda entry: (entry.day, entry.expense_id))


def linked_expenses(rule: Rule, entries: Iterable[Evidence]) -> tuple[int, ...]:
    """Choose the recent expenses that identify the rule's product if grouping changes."""
    entries = list(entries)
    linked = {entry.expense_id for entry in matching_expenses(rule, entries)[-_LINKED_EXPENSES:]}
    linked.update(e.expense_id for e in entries if e.expense_id == rule.source_expense_id)
    return tuple(sorted(linked))


def find_rule(entry: Evidence, group_key: str, rules: Iterable[Rule]) -> Rule | None:
    """Find the rule an expense already belongs to."""
    rules = list(rules)
    for rule in rules:
        if rule.source_expense_id == entry.expense_id:
            return rule
    return next(
        (
            rule
            for rule in rules
            if entry.expense_id in rule.expense_ids
            or (rule.group_key == group_key and _claims(rule, entry))
        ),
        None,
    )


def _claims(rule: Rule, entry: Evidence) -> bool:
    # Expenses known only by their category are different things unless an amount says so.
    vague = group_key_is_category(rule.group_key) and rule.match == MatchRange()
    if rule.schedule.kind is RuleKind.INTERVAL and vague:
        return False
    return bool(matching_expenses(rule, [entry]))


def can_stand_apart(rule: Rule, entry: Evidence) -> bool:
    """Tell whether an expense the rule claims may still start another payment reminder.

    Only a usual amount can tell two payments for the same product apart.
    """
    return (
        rule.schedule.kind is RuleKind.CALENDAR
        and rule.amount is not None
        and rule.source_expense_id != entry.expense_id
    )


def _split_ranges(new: Rule, other: Rule) -> tuple[Rule, Rule]:
    """Give each payment its own amounts. Equal prices keep a shared range."""
    if (
        other.schedule.kind is not RuleKind.CALENDAR
        or new.amount is None
        or other.amount is None
        or new.amount == other.amount
        or not new.match.overlaps(other.match)
    ):
        return new, other
    lower, upper = sorted((new.amount, other.amount))
    limit = (lower * upper).sqrt().quantize(_CENT, ROUND_FLOOR)
    if new.amount < other.amount:
        # A limit the user chose stands unless it takes in the other payment itself.
        if new.match.high is not None and new.match.high < other.amount:
            limit = new.match.high
        cheaper, dearer = new, other
    else:
        if new.match.low is not None and new.match.low > other.amount:
            limit = new.match.low - _CENT
        cheaper, dearer = other, new
    cheaper = replace(cheaper, match=replace(cheaper.match, high=limit))
    dearer = replace(dearer, match=replace(dearer.match, low=limit + _CENT))
    return (cheaper, dearer) if new.amount < other.amount else (dearer, cheaper)


def separate(new: Rule, others: Iterable[Rule]) -> tuple[Rule, list[Rule]]:
    """Return the new rule and the other rules that had to change so that no ranges overlap."""
    changed = []
    for other in others:
        new, kept = _split_ranges(new, other)
        if kept != other:
            changed.append(kept)
    return new, changed


def usual_range(amount: Decimal, currency: str) -> MatchRange:
    ratio = _SETTINGS.max_amount_ratio
    return MatchRange(currency, (amount / ratio).quantize(_CENT), (amount * ratio).quantize(_CENT))


def group_key_is_category(key: str) -> bool:
    return key.startswith("category:")


def _patterns(group: ProductGroup, today: date) -> list[PaymentPattern]:
    """Return usable patterns. Two months are enough only for something that may be a payment."""
    settled = group.type in (RecurrenceType.CALENDAR, RecurrenceType.UNCERTAIN)
    return [
        pattern
        for pattern in learn_patterns(group.evidence, today, group.type)
        if settled or pattern.tier > Tier.PREFILL
    ]


def _latest_price(
    last: Evidence,
    day: int,
    group: ProductGroup,
    parallel: Collection[int],
) -> Decimal | None:
    """Find what the same payment cost later, if its price moved beyond the learned range."""
    later = [
        entry
        for entry in group.evidence
        if entry.day > last.day
        and entry.currency == last.currency
        and entry.expense_id not in parallel
        and abs((entry.day - first_due(entry.day, day)).days) <= _SETTINGS.tolerance_days
        and last.amount / _MAX_PRICE_STEP <= entry.amount <= last.amount * _MAX_PRICE_STEP
    ]
    return max(later, key=lambda entry: (entry.day, entry.expense_id)).amount if later else None


def _parallel_expenses(pattern: PaymentPattern, others: Iterable[PaymentPattern]) -> set[int]:
    """Return the expenses of other payments that ran in the same months as this one."""
    months = {match.occurrence.month for match in pattern.matches}
    return {
        match.entry.expense_id
        for other in others
        if any(match.occurrence.month in months for match in other.matches)
        for match in other.matches
    }


def _current_amount(
    entry: Evidence,
    group: ProductGroup,
    pattern: PaymentPattern | None,
    patterns: Sequence[PaymentPattern],
) -> Decimal:
    if pattern is None:
        parallel = {m.entry.expense_id for p in patterns for m in p.matches}
        return _latest_price(entry, entry.day.day, group, parallel) or entry.amount
    others = [other for other in patterns if other is not pattern]
    parallel = _parallel_expenses(pattern, others)
    if moved := _latest_price(pattern.last, pattern.target.day, group, parallel):
        return moved
    latest, previous = pattern.last.amount, pattern.matches[-2].entry.amount
    # The same price twice in a row is a new price. A varying bill keeps its median.
    repeated = abs(latest - previous) <= latest * _SAME_PRICE_SHARE
    return latest if repeated else pattern.target.amount or latest


def _usual_interval(group: ProductGroup) -> int | None:
    gaps = purchase_gaps(combine_days(group.key, group.evidence).days)[-_RECENT_GAPS:]
    return max(1, round(median(gaps))) if gaps else None


def propose(
    entry: Evidence,
    group: ProductGroup,
    today: date,
    wanted: RuleKind | None = None,
) -> Proposal:
    """Prefill a rule from the expense's own pattern, or from the expense alone.

    The result describes both kinds of schedule, so the user can switch between them.
    """
    patterns = _patterns(group, max(today, entry.day))
    pattern = next(
        (
            pattern
            for pattern in patterns
            if any(match.entry.expense_id == entry.expense_id for match in pattern.matches)
        ),
        None,
    )
    interval = _usual_interval(group)
    if pattern or group.type is RecurrenceType.CALENDAR:
        kind, settled = RuleKind.CALENDAR, True
    elif group.type is RecurrenceType.SUPPLY:
        kind, settled = RuleKind.INTERVAL, True
    else:
        kind, settled = RuleKind.CALENDAR, False
    kind, settled = (wanted, True) if wanted else (kind, settled)
    missing = [] if settled else ["kind"]
    if kind is RuleKind.INTERVAL and interval is None:
        missing.append("interval_days")
    amount = _current_amount(entry, group, pattern, patterns)
    accepted = usual_range(amount, entry.currency)
    return Proposal(
        kind=kind,
        label=group.name or entry.name,
        currency=entry.currency,
        day=pattern.target.day if pattern else entry.day.day,
        amount=amount.quantize(_CENT),
        amount_low=accepted.low or amount,
        amount_high=accepted.high or amount,
        interval_days=interval,
        missing=tuple(missing),
    )
