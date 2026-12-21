"""Learn independent monthly payments and compare them with what is recorded by a given day."""

import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import IntEnum, StrEnum
from heapq import heappop, heappush
from statistics import median

from dinary.recurrence.evidence import Evidence, RecurrenceType
from dinary.recurrence.matching import (
    MatchRange,
    MonthlyTarget,
    Occurrence,
    assign,
    assign_by_priority,
    day_in_month,
    match_cost,
    month_index,
    occurrences,
    window_opens,
)

_MAX_REFINEMENTS = 8
# A larger change of amount is taken for a different payment.
_MAX_REPRICING = 2


@dataclass(frozen=True)
class PaymentSettings:
    tolerance_days: int = 7
    max_amount_ratio: Decimal = Decimal("1.50")
    main_months: int = 4
    discover_months: int = 4
    prefill_months: int = 2
    lookback_months: int = 12
    # Keeps a gap-ridden history, such as a quarterly bill, from passing for a monthly one.
    main_matched_share: float = 0.6
    # Both bound the work in a busy group; the closest patterns come first.
    max_patterns: int = 60
    joint_patterns: int = 12
    # A pattern this many cycles behind has probably ended or changed.
    main_missed_cycles: int = 1
    discover_missed_cycles: int = 1
    grace_days: int = 2
    # Stricter evidence for patterns found outside calendar payment categories.
    promotion_share: float = 0.75
    promotion_day_spread: int = 3


DEFAULT_SETTINGS = PaymentSettings()


class Tier(IntEnum):
    PREFILL = 1
    DISCOVER = 2
    MAIN = 3


@dataclass(frozen=True)
class Match:
    occurrence: Occurrence
    entry: Evidence

    @property
    def days_late(self) -> int:
        return (self.entry.day - self.occurrence.expected).days


@dataclass(frozen=True)
class PaymentPattern:
    target: MonthlyTarget
    matches: tuple[Match, ...]
    missed_cycles: int
    tier: Tier

    @property
    def support_months(self) -> int:
        return len(self.matches)

    @property
    def last(self) -> Evidence:
        return self.matches[-1].entry


class Coverage(StrEnum):
    RECORDED = "recorded"
    EXPECTED = "expected"
    AMBIGUOUS = "ambiguous"
    MISSING = "missing"
    PAUSED = "paused"
    SETTLED = "settled"


@dataclass(frozen=True)
class Expectation:
    """The cycle of one payment that is current on the day it is checked."""

    target: MonthlyTarget
    expected: date
    due_by: date
    coverage: Coverage
    entry: Evidence | None = None
    candidates: tuple[Evidence, ...] = ()


@dataclass(frozen=True)
class PeriodTotal:
    count: int
    totals: dict[str, Decimal]
    entries: tuple[Evidence, ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class MonthComparison:
    current: PeriodTotal
    previous_to_date: PeriodTotal
    previous_full: PeriodTotal


class Discrepancy(StrEnum):
    NONE = "none"
    DIFFERENT = "different"
    REVIEW = "review"
    WORTH_CHECKING = "worth_checking"


@dataclass(frozen=True)
class PaymentReview:
    patterns: tuple[PaymentPattern, ...]
    expectations: tuple[Expectation, ...]
    comparison: MonthComparison
    discrepancy: Discrepancy


@dataclass(frozen=True)
class _Growth:
    matches: list[Match]
    cost: float
    picked: set[int]


def _chain(
    target: MonthlyTarget,
    entries: Sequence[Evidence],
    days: Sequence[date],
    months: tuple[int, int],
) -> tuple[list[Match], float]:
    """Take the closest entry in each month for one tentative pattern."""
    matches, total, taken = [], 0.0, set()
    for occurrence in occurrences(target, *months):
        tolerance = timedelta(days=target.tolerance_days)
        first = bisect_left(days, occurrence.expected - tolerance)
        last = bisect_right(days, occurrence.expected + tolerance)
        options = [
            (cost, entry.expense_id, entry)
            for entry in entries[first:last]
            if entry.expense_id not in taken and (cost := match_cost(occurrence, entry)) is not None
        ]
        if options:
            cost, expense_id, entry = min(options, key=lambda option: option[:2])
            taken.add(expense_id)
            total += cost
            matches.append(Match(occurrence, entry))
    return matches, total


def _make_target(
    entry: Evidence,
    day: int,
    amount: Decimal,
    settings: PaymentSettings,
) -> MonthlyTarget:
    ratio = settings.max_amount_ratio
    return MonthlyTarget(
        key=f"{entry.currency}:{entry.expense_id}",
        day=day,
        match=MatchRange(entry.currency, amount / ratio, amount * ratio),
        start=entry.day.replace(day=1),
        amount=amount,
        tolerance_days=settings.tolerance_days,
        grace_days=settings.grace_days,
    )


def _day_shift(matches: Sequence[Match]) -> int:
    # Work relative to the expected date so a payer on the 31st keeps that day in February.
    lateness = [match.days_late for match in matches]
    return math.floor((median(lateness) + lateness[-1]) / 2 + 0.5)


def _refit(
    target: MonthlyTarget,
    matches: Sequence[Match],
    settings: PaymentSettings,
) -> MonthlyTarget:
    """Average the median day with the latest one and take the median amount."""
    day = target.day + _day_shift(matches)
    day = day + 30 if day < 1 else day - 30 if day > 31 else day
    amount = median(match.entry.amount for match in matches)
    return _make_target(matches[0].entry, day, amount, settings)


def _grow(
    seed: Evidence,
    entries: Sequence[Evidence],
    days: Sequence[date],
    months: tuple[int, int],
    settings: PaymentSettings,
) -> _Growth:
    target = _make_target(seed, seed.day.day, seed.amount, settings)
    best: list[Match] = []
    best_cost = 0.0
    picked: set[int] = set()
    visited = set()
    for _ in range(_MAX_REFINEMENTS):
        if (target.day, target.amount) in visited:
            break
        visited.add((target.day, target.amount))
        matches, cost = _chain(target, entries, days, months)
        if not matches:
            break
        picked.update(match.entry.expense_id for match in matches)
        if (len(matches), -cost) > (len(best), -best_cost):
            best, best_cost = matches, cost
        target = _refit(target, matches, settings)
    return _Growth(best, best_cost, picked)


def _is_too_frequent(
    pool: Sequence[Evidence],
    kind: RecurrenceType,
    settings: PaymentSettings,
) -> bool:
    """Tell early that no pattern can make up the share of purchases it needs to be shown."""
    if kind in (RecurrenceType.CALENDAR, RecurrenceType.UNCERTAIN):
        return False
    days = sorted(entry.day for entry in pool)
    fewest = min(settings.main_months, settings.discover_months)
    widest = int((settings.lookback_months + 2) / settings.promotion_share)
    for first in range(len(days)):
        for last in range(first + fewest - 1, min(len(days), first + widest)):
            count = last - first + 1
            span = (days[last] - days[first]).days + 2 * settings.tolerance_days
            # Monthly dates are at least 28 days apart.
            cycles = min(count, span // 28 + 1)
            if cycles >= max(fewest, settings.promotion_share * count):
                return False
    return True


def _settle(
    targets: list[MonthlyTarget],
    history: Sequence[Evidence],
    months: tuple[int, int],
    settings: PaymentSettings,
) -> list[tuple[MonthlyTarget, list[Match]]]:
    """Match all patterns together and refit them until their days and amounts stop moving."""
    for _ in range(_MAX_REFINEMENTS):
        matched: dict[str, list[Match]] = defaultdict(list)
        wanted = [occurrence for target in targets for occurrence in occurrences(target, *months)]
        for occurrence, entry in assign(wanted, history).items():
            matched[occurrence.target.key].append(Match(occurrence, entry))
        settled = [
            (target, matches)
            for target in targets
            if len(matches := matched[target.key]) >= settings.prefill_months
        ]
        refitted = [_refit(target, matches, settings) for target, matches in settled]
        moved = any(
            (old.day, old.amount) != (new.day, new.amount)
            for (old, _), new in zip(settled, refitted, strict=True)
        )
        if not moved:
            break
        targets = refitted
    return settled


def _settle_in_batches(
    scored: Sequence[tuple[MonthlyTarget, float]],
    history: Sequence[Evidence],
    months: tuple[int, int],
    settings: PaymentSettings,
) -> list[tuple[MonthlyTarget, list[Match]]]:
    """Settle the closest patterns first so chance ones get only what they leave over."""
    ranked = [target for target, _ in sorted(scored, key=lambda pair: -pair[1])]
    remaining = list(history)
    settled = []
    for first in range(0, min(len(ranked), settings.max_patterns), settings.joint_patterns):
        batch = _settle(
            ranked[first : first + settings.joint_patterns],
            remaining,
            months,
            settings,
        )
        used = {match.entry.expense_id for _, matches in batch for match in matches}
        remaining = [entry for entry in remaining if entry.expense_id not in used]
        settled.extend(batch)
    return settled


def _learn_targets(
    entries: Sequence[Evidence],
    months: tuple[int, int],
    settings: PaymentSettings,
) -> list[tuple[MonthlyTarget, float]]:
    """Split the entries into tentative patterns, each with a score for length and closeness."""
    remaining = sorted(entries, key=lambda e: (e.day, e.expense_id))
    days = [entry.day for entry in remaining]
    seeds: dict[tuple[int, Decimal], list[Evidence]] = defaultdict(list)
    for entry in remaining:
        seeds[entry.day.day, entry.amount].append(entry)
    grown: dict[tuple[int, Decimal], _Growth] = {}
    queue: list[tuple[int, float, int, tuple[int, Decimal]]] = []

    def grow(key: tuple[int, Decimal]) -> None:
        growth = _grow(seeds[key][-1], remaining, days, months, settings)
        if len(growth.matches) >= settings.prefill_months:
            grown[key] = growth
            latest = growth.matches[-1].entry.day.toordinal()
            heappush(queue, (-len(growth.matches), growth.cost, -latest, key))

    for key in seeds:
        grow(key)
    targets: list[tuple[MonthlyTarget, float]] = []
    used: set[int] = set()
    while queue:
        key = heappop(queue)[-1]
        best = grown[key]
        if best.picked.isdisjoint(used):
            target = _refit(best.matches[0].occurrence.target, best.matches, settings)
            targets.append((target, len(best.matches) - best.cost))
            taken = {match.entry.expense_id for match in best.matches}
            used |= taken
            remaining = [entry for entry in remaining if entry.expense_id not in taken]
            days = [entry.day for entry in remaining]
        # Fewer entries rarely grow a better pattern, so an outdated one waits for its turn.
        seeds[key] = [entry for entry in seeds[key] if entry.expense_id not in used]
        if seeds[key]:
            grow(key)
    return targets


def due_by(occurrence: Occurrence) -> date:
    return occurrence.expected + timedelta(days=occurrence.target.grace_days)


def _missed_cycles(target: MonthlyTarget, matches: Sequence[Match], today: date) -> int:
    last_month = max(match.occurrence.month for match in matches)
    following = occurrences(target, last_month + 1, month_index(today))
    return sum(due_by(occurrence) < today for occurrence in following)


def _is_concentrated(
    pattern: PaymentPattern,
    entries: Sequence[Evidence],
    kind: RecurrenceType,
    settings: PaymentSettings,
) -> bool:
    """Tell a payment from a frequent purchase that happens to recur near the same day.

    A service of unknown type may have other charges beside its subscription. Any
    other purchase must consist mostly of the payment itself.
    """
    if kind is RecurrenceType.CALENDAR:
        return True
    target = pattern.target
    scope = (
        target.match
        if kind is RecurrenceType.UNCERTAIN
        else MatchRange(currency=target.match.currency)
    )
    margin = timedelta(days=settings.tolerance_days)
    first = pattern.matches[0].occurrence.expected - margin
    last = pattern.matches[-1].occurrence.expected + margin
    nearby = sum(first <= entry.day <= last and scope.accepts(entry) for entry in entries)
    spread = median(abs(match.days_late) for match in pattern.matches)
    return (
        pattern.support_months >= settings.promotion_share * nearby
        and spread <= settings.promotion_day_spread
    )


def _steady_support(matches: Sequence[Match], share: float) -> int:
    """Count the latest matches that fill enough of their cycles, ignoring an earlier pause."""
    last = matches[-1].occurrence.month
    return max(
        count
        for count in range(1, len(matches) + 1)
        if count >= share * (last - matches[-count].occurrence.month + 1)
    )


def _tier(matches: Sequence[Match], missed: int, settings: PaymentSettings) -> Tier:
    steady = _steady_support(matches, settings.main_matched_share)
    if steady >= settings.main_months and missed <= settings.main_missed_cycles:
        return Tier.MAIN
    if len(matches) >= settings.discover_months and missed <= settings.discover_missed_cycles:
        return Tier.DISCOVER
    return Tier.PREFILL


def learn_patterns(
    entries: Iterable[Evidence],
    today: date,
    kind: RecurrenceType = RecurrenceType.CALENDAR,
    settings: PaymentSettings = DEFAULT_SETTINGS,
) -> list[PaymentPattern]:
    """Fit as many independent monthly payments as one product group supports, strongest first.

    A supply bought about once a month is still shopping, so it never has a payment.
    """
    if kind is RecurrenceType.SUPPLY:
        return []
    first_month = month_index(today) - settings.lookback_months
    # One month ahead lets an early payment belong to the next cycle.
    months = first_month, month_index(today) + 1
    history = [e for e in entries if month_index(e.day) >= first_month and e.day <= today]
    by_currency: dict[str, list[Evidence]] = defaultdict(list)
    for entry in history:
        by_currency[entry.currency].append(entry)
    scored = [
        pair
        for pool in by_currency.values()
        if not _is_too_frequent(pool, kind, settings)
        for pair in _learn_targets(pool, months, settings)
    ]
    patterns = []
    for target, matches in _settle_in_batches(scored, history, months, settings):
        grace = max(settings.grace_days, *(match.days_late for match in matches))
        final = replace(target, grace_days=grace)
        missed = _missed_cycles(final, matches, today)
        pattern = PaymentPattern(
            final,
            tuple(matches),
            missed,
            _tier(matches, missed, settings),
        )
        if not _is_concentrated(pattern, history, kind, settings):
            pattern = replace(pattern, tier=Tier.PREFILL)
        patterns.append(pattern)
    return sorted(
        patterns,
        key=lambda p: (-p.tier, p.missed_cycles, -p.support_months, p.target.day, p.target.key),
    )


def _claimed_by_rules(
    rules: Sequence[MonthlyTarget],
    entries: Sequence[Evidence],
) -> dict[Occurrence, Evidence]:
    if not rules or not entries:
        return {}
    months = [month_index(entry.day) for entry in entries]
    return assign_by_priority(rules, entries, min(months) - 1, max(months) + 1)


def _is_near_price(entry: Evidence, rule: MonthlyTarget) -> bool:
    low, high = rule.match.low, rule.match.high
    return (low is None or entry.amount * _MAX_REPRICING >= low) and (
        high is None or entry.amount <= high * _MAX_REPRICING
    )


def _replaced_by(
    pattern: PaymentPattern,
    rule: MonthlyTarget,
    claimed: Iterable[Occurrence],
) -> bool:
    apart = abs(pattern.target.day - rule.day)
    tolerance = max(pattern.target.tolerance_days, rule.tolerance_days)
    if min(apart, 31 - apart) > tolerance:
        return False
    if rule.match.currency not in (None, pattern.target.match.currency):
        return False
    ruled = {occurrence.month for occurrence in claimed if occurrence.target.key == rule.key}
    supporting = {match.occurrence.month for match in pattern.matches}
    if len(ruled & supporting) > 1:
        # A price change can put both amounts in one month, but not in two.
        return False
    if rule.match.overlaps(pattern.target.match):
        return True
    return bool(ruled) and max(ruled) > max(supporting) and _is_near_price(pattern.last, rule)


def current_occurrence(target: MonthlyTarget, today: date) -> Occurrence:
    """Return the latest cycle whose matching window is open, or the first one to come."""
    month = month_index(today)
    first = month_index(target.start)
    upcoming = occurrences(target, max(first, month - target.every_months), month + 1)
    opened = [occurrence for occurrence in upcoming if window_opens(occurrence) <= today]
    if opened:
        return opened[-1]
    return occurrences(target, max(first, month), max(first, month) + target.every_months)[0]


def _candidates(
    occurrence: Occurrence,
    unmatched: Iterable[Evidence],
    today: date,
) -> tuple[Evidence, ...]:
    """Find unused entries that could be this payment: a combined, late or repriced one."""
    target = occurrence.target
    closes = occurrence.expected + timedelta(days=target.tolerance_days)
    lowest = target.amount or target.match.low
    following = day_in_month(occurrence.month + target.every_months, target.day)
    until = min(today, following - timedelta(days=target.tolerance_days + 1))
    return tuple(
        entry
        for entry in unmatched
        if window_opens(occurrence) <= entry.day <= until
        and (
            lowest is None
            or target.match.low is None
            or entry.amount >= target.match.low
            or (entry.day <= closes and entry.amount * _MAX_REPRICING >= lowest)
            or entry.currency != target.match.currency
        )
    )


def _paid_early(
    occurrence: Occurrence,
    unmatched: Iterable[Evidence],
    matched: Mapping[Occurrence, Evidence],
) -> Evidence | None:
    """Find the latest entry that fits the payment before its window opened in this cycle."""
    target = occurrence.target
    previous = _shifted(occurrence, -1)
    after = previous.expected + timedelta(days=target.tolerance_days)
    between = sorted(
        (
            entry
            for entry in unmatched
            if after < entry.day < window_opens(occurrence) and target.match.accepts(entry)
        ),
        key=lambda entry: (entry.day, entry.expense_id),
    )
    if between and previous not in matched:
        first = between[0].day
        if first - previous.expected <= occurrence.expected - first:
            # It paid the previous cycle late, so it cannot pay this one too.
            between = between[1:]
    return between[-1] if between else None


def _shifted(occurrence: Occurrence, cycles: int) -> Occurrence:
    month = occurrence.month + cycles * occurrence.target.every_months
    return Occurrence(occurrence.target, month, day_in_month(month, occurrence.target.day))


def _match_recent(
    targets: Sequence[MonthlyTarget],
    known: Sequence[Evidence],
    today: date,
) -> dict[Occurrence, Evidence]:
    month = month_index(today)
    longest = max((target.every_months for target in targets), default=1)
    return assign_by_priority(targets, known, month - 2 * longest, month + 1)


def _check(
    targets: Iterable[MonthlyTarget],
    matched: dict[Occurrence, Evidence],
    known: Iterable[Evidence],
    today: date,
    elsewhere: Mapping[str, set[int]] | None = None,
) -> list[Expectation]:
    elsewhere = elsewhere or {}
    used = {entry.expense_id for entry in matched.values()}
    unmatched = [entry for entry in known if entry.expense_id not in used]
    expectations = []
    for target in targets:
        occurrence = current_occurrence(target, today)
        entry = matched.get(occurrence)
        if entry is None and occurrence.expected < target.start:
            occurrence = _shifted(occurrence, 1)
            entry = matched.get(occurrence)
        others = elsewhere.get(target.key, set())
        free = [candidate for candidate in unmatched if candidate.expense_id not in others]
        settled = entry is None and occurrence.month in target.settled
        candidates = () if entry or settled else _candidates(occurrence, free, today)
        if not entry and not candidates and not target.paused and not settled:
            entry = _paid_early(occurrence, free, matched)
            if entry:
                unmatched.remove(entry)
        if entry:
            coverage = Coverage.RECORDED
        elif settled:
            coverage = Coverage.SETTLED
        elif target.paused:
            coverage = Coverage.PAUSED
        elif candidates:
            coverage = Coverage.AMBIGUOUS
        elif today <= due_by(occurrence):
            coverage = Coverage.EXPECTED
        else:
            coverage = Coverage.MISSING
        expectations.append(
            Expectation(
                target,
                occurrence.expected,
                due_by(occurrence),
                coverage,
                entry,
                candidates,
            ),
        )
    return expectations


def _paid_elsewhere(
    claimed: Mapping[Occurrence, Evidence],
    patterns: Iterable[PaymentPattern],
) -> dict[str, set[int]]:
    """List for each payment the expenses of other patterns once paid in the same month as it.

    A pattern that never shared a month with the payment may be its new price.
    """
    shown = {
        pattern.target.key: {m.occurrence.month: m.entry.expense_id for m in pattern.matches}
        for pattern in patterns
        if pattern.tier >= Tier.DISCOVER
    }
    paid: dict[str, set[int]] = defaultdict(set)
    for occurrence in claimed:
        paid[occurrence.target.key].add(occurrence.month)
    paid.update((key, set(months)) for key, months in shown.items())
    return {
        key: {
            expense_id
            for other, entries in shown.items()
            if other != key and not months.isdisjoint(entries)
            for expense_id in entries.values()
        }
        for key, months in paid.items()
    }


def reconcile(
    targets: Iterable[MonthlyTarget],
    entries: Iterable[Evidence],
    today: date,
) -> list[Expectation]:
    """Check the current cycle of every target against the entries recorded by today."""
    targets = list(targets)
    known = [entry for entry in entries if entry.day <= today]
    return _check(targets, _match_recent(targets, known, today), known, today)


def period_total(entries: Iterable[Evidence]) -> PeriodTotal:
    counted = tuple(entries)
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for entry in counted:
        totals[entry.currency] += entry.amount
    return PeriodTotal(len(counted), dict(totals), counted)


def _paid_ahead(matched: dict[Occurrence, Evidence]) -> dict[int, int]:
    return {
        entry.expense_id: occurrence.month
        for occurrence, entry in matched.items()
        if occurrence.month > month_index(entry.day)
    }


def previous_cutoff(today: date) -> date:
    """Return the day last month that this day is compared with."""
    month = month_index(today)
    month_ended = today == day_in_month(month, 31)
    return day_in_month(month - 1, 31 if month_ended else today.day)


def compare_months(
    entries: Iterable[Evidence],
    today: date,
    paid_ahead: Mapping[int, int] | None = None,
) -> MonthComparison:
    """Compare this month through today with last month.

    A payment made ahead counts in the month it was due, given as a month index by expense.
    """
    ahead = paid_ahead or {}
    month = month_index(today)
    cutoff = previous_cutoff(today)
    known = [
        (entry, ahead.get(entry.expense_id, month_index(entry.day)))
        for entry in entries
        if entry.day <= today
    ]
    previous = [entry for entry, belongs in known if belongs == month - 1]
    return MonthComparison(
        period_total(entry for entry, belongs in known if belongs == month),
        period_total(entry for entry in previous if entry.day <= cutoff),
        period_total(previous),
    )


def _differs(comparison: MonthComparison, max_ratio: Decimal) -> bool:
    now, before = comparison.current, comparison.previous_to_date
    if now.count != before.count or now.totals.keys() != before.totals.keys():
        return True
    return any(
        max(total, before.totals[currency]) > max_ratio * min(total, before.totals[currency])
        for currency, total in now.totals.items()
    )


def discrepancy(
    expectations: Iterable[Expectation],
    comparison: MonthComparison,
    max_amount_ratio: Decimal = DEFAULT_SETTINGS.max_amount_ratio,
) -> Discrepancy:
    """Escalate only an expectation whose learned date range has passed without an entry."""
    coverages = {expectation.coverage for expectation in expectations}
    if Coverage.MISSING in coverages:
        return Discrepancy.WORTH_CHECKING
    if Coverage.AMBIGUOUS in coverages:
        return Discrepancy.REVIEW
    if _differs(comparison, max_amount_ratio):
        return Discrepancy.DIFFERENT
    return Discrepancy.NONE


def review_payments(
    entries: Iterable[Evidence],
    today: date,
    kind: RecurrenceType = RecurrenceType.CALENDAR,
    rules: Sequence[MonthlyTarget] = (),
    settings: PaymentSettings = DEFAULT_SETTINGS,
) -> PaymentReview:
    """Combine user rules with patterns learned from the expenses those rules leave over."""
    history = [entry for entry in entries if entry.day <= today]
    claimed = _claimed_by_rules(rules, history)
    claimed_ids = {entry.expense_id for entry in claimed.values()}
    unclaimed = [entry for entry in history if entry.expense_id not in claimed_ids]
    patterns = [
        pattern
        for pattern in learn_patterns(unclaimed, today, kind, settings)
        if not any(_replaced_by(pattern, rule, claimed) for rule in rules)
    ]
    targets = [*rules, *(p.target for p in patterns if p.tier is Tier.MAIN)]
    matched = _match_recent(targets, history, today)
    expectations = _check(targets, matched, history, today, _paid_elsewhere(claimed, patterns))
    comparison = compare_months(history, today, _paid_ahead(matched))
    return PaymentReview(
        tuple(patterns),
        tuple(expectations),
        comparison,
        discrepancy(expectations, comparison, settings.max_amount_ratio),
    )
