"""Score monthly payment forecasts and warnings against later ledger entries."""

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import date, timedelta
from itertools import product
from statistics import fmean

from dinary.recurrence.evidence import (
    DescriptionKey,
    Evidence,
    ProductGroup,
    ProductHint,
    RecurrenceType,
    group_evidence,
)
from dinary.recurrence.matching import (
    MonthlyTarget,
    assign,
    day_in_month,
    month_index,
    occurrences,
)
from dinary.recurrence.overview import review_groups
from dinary.recurrence.payments import (
    DEFAULT_SETTINGS,
    Coverage,
    Discrepancy,
    Expectation,
    PaymentSettings,
    Tier,
    learn_patterns,
    reconcile,
)
from dinary_analytics.recurrence_replay import Ledger, Reference

Hints = Mapping[DescriptionKey, ProductHint]

SUPPORT_THRESHOLDS = (2, 3, 4)
_ANY_MISSES = 99
MISSED_CYCLE_LIMITS = (_ANY_MISSES, 1, 0)
MATCHED_SHARES = (0.0, 0.6, 0.75)


@dataclass(frozen=True)
class Forecast:
    month: date
    group: str
    product: str
    calendar_category: bool
    expected: date
    support_months: int
    missed_cycles: int
    days_off: int | None
    entry_id: int | None
    # False while no entry matched and the snapshot ends before the matching window closes.
    resolved: bool = True


def _dominant_product(group: ProductGroup, reference: Reference) -> str:
    products = [reference.product(entry) for entry in group.evidence]
    return max(reversed(products), key=products.count)


def _forecast_targets(
    groups: Iterable[ProductGroup],
    cutoff_day: date,
    settings: PaymentSettings,
) -> Iterator[tuple[ProductGroup, MonthlyTarget, int, int]]:
    """Yield the main patterns, leaving out a cycle that was already paid in advance."""
    month = month_index(cutoff_day) + 1
    for group in groups:
        for pattern in learn_patterns(group.evidence, cutoff_day, group.type, settings):
            paid_ahead = any(match.occurrence.month == month for match in pattern.matches)
            if pattern.tier is Tier.MAIN and not paid_ahead:
                yield group, pattern.target, pattern.support_months, pattern.missed_cycles


def forecast_month(
    ledger: Ledger,
    reference: Reference,
    month: date,
    settings: PaymentSettings,
    hints: Hints | None = None,
    taken: Collection[int] = (),
) -> list[Forecast]:
    """Forecast one month from the day before it and look for entries that appeared later.

    Entries in `taken` already satisfied a forecast for an earlier month.
    """
    cutoff_day = month - timedelta(days=1)
    visible = ledger.evidence_at(ledger.end_of(cutoff_day))
    groups = group_evidence(visible, hints)
    unusable = {entry.expense_id for entry in visible} | set(taken)
    planned = list(_forecast_targets(groups, cutoff_day, settings))
    by_product = defaultdict(list)
    for group, target, support, missed in planned:
        by_product[_dominant_product(group, reference)].append((group, target, support, missed))
    actual = defaultdict(list)
    for entry in ledger.outcomes:
        if entry.expense_id not in unusable:
            actual[reference.product(entry)].append(entry)
    index = month_index(month)
    forecasts = []
    for name, plans in by_product.items():
        # Distinct groups can repeat a key, and one entry may satisfy only one forecast.
        wanted = [
            occurrences(replace(plan[1], key=str(number)), index, index)[0]
            for number, plan in enumerate(plans)
        ]
        matched = assign(wanted, actual[name])
        for occurrence, (group, target, support, missed) in zip(wanted, plans, strict=True):
            entry = matched.get(occurrence)
            closes = occurrence.expected + timedelta(days=target.tolerance_days)
            forecasts.append(
                Forecast(
                    month,
                    group.key,
                    name,
                    group.type is RecurrenceType.CALENDAR,
                    occurrence.expected,
                    support,
                    missed,
                    (entry.day - occurrence.expected).days if entry else None,
                    entry.expense_id if entry else None,
                    resolved=entry is not None or closes <= ledger.last_day,
                ),
            )
    return forecasts


def forecast_months(
    ledger: Ledger,
    reference: Reference,
    months: Iterable[date],
    settings: PaymentSettings,
    hints: Hints | None = None,
) -> dict[date, tuple[list[Forecast], list[Evidence]]]:
    """Forecast consecutive months and list the calendar payments that none of them covered."""
    forecasts: dict[date, list[Forecast]] = {}
    taken: set[int] = set()
    for month in months:
        forecasts[month] = forecast_month(ledger, reference, month, settings, hints, taken)
        taken |= {f.entry_id for f in forecasts[month] if f.entry_id is not None}
    missed = [
        entry
        for entry in ledger.outcomes
        if reference.product(entry) in reference.calendar and entry.expense_id not in taken
    ]
    return {
        month: (found, [e for e in missed if month_index(e.day) == month_index(month)])
        for month, found in forecasts.items()
    }


def _score(forecasts: list[Forecast], unmatched: int) -> dict:
    resolved = [f for f in forecasts if f.resolved]
    errors = [abs(f.days_off) for f in resolved if f.days_off is not None]
    return {
        "forecasts": len(resolved),
        "matched": len(errors),
        "unmatched_forecasts": len(resolved) - len(errors),
        "unresolved_forecasts": len(forecasts) - len(resolved),
        "calendar_entries_without_forecast": unmatched,
        "mean_date_error_days": round(fmean(errors), 2) if errors else None,
        "max_date_error_days": max(errors, default=None),
    }


def sweep_support(
    ledger: Ledger,
    reference: Reference,
    months: Iterable[date],
    hints: Hints | None = None,
) -> list[dict]:
    """Score support thresholds against limits on missed cycles and shares of matched ones."""
    results = []
    months = list(months)
    for share, support, misses in product(
        MATCHED_SHARES,
        SUPPORT_THRESHOLDS,
        MISSED_CYCLE_LIMITS,
    ):
        settings = replace(
            DEFAULT_SETTINGS,
            main_months=support,
            main_missed_cycles=misses,
            main_matched_share=share,
        )
        by_month = forecast_months(ledger, reference, months, settings, hints)
        every = [forecast for forecasts, _ in by_month.values() for forecast in forecasts]
        unmatched = sum(len(left) for _, left in by_month.values())
        calendar = [f for f in every if f.product in reference.calendar]
        results.append(
            {
                "min_matched_share": share,
                "support_months": support,
                "max_missed_cycles": None if misses == _ANY_MISSES else misses,
                "all": _score(every, unmatched),
                "reference_calendar_payments": _score(calendar, unmatched),
                "by_month": {
                    month.isoformat(): _score(forecasts, len(left))
                    for month, (forecasts, left) in by_month.items()
                },
                "forecast_details": [asdict(forecast) for forecast in every],
            },
        )
    return results


@dataclass
class _Episode:
    group: str
    started: date
    days: int
    missing: dict[tuple[str, int], Expectation] = field(default_factory=dict)

    def add(self, expectations: Iterable[Expectation]) -> None:
        self.days += 1
        for item in expectations:
            if item.coverage is Coverage.MISSING:
                self.missing.setdefault((item.target.key, month_index(item.expected)), item)


def _resolution(
    missing: Expectation,
    entries: Iterable[Evidence],
    started: date,
    ended: date,
) -> str:
    """Check the cycle that was warned about, even if the next one has begun."""
    following = day_in_month(
        month_index(missing.expected) + missing.target.every_months,
        missing.target.day,
    )
    cycle_end = following - timedelta(days=missing.target.tolerance_days + 1)
    (now,) = reconcile([missing.target], entries, min(ended, cycle_end))
    if now.entry is not None:
        return "warned_before_payment" if now.entry.day >= started else "cleared_by_late_entry"
    return "became_ambiguous" if now.coverage is Coverage.AMBIGUOUS else "lapsed_without_entry"


# One episode can cover several payments. It takes the first of these that applies.
_OUTCOMES = (
    "warned_before_payment",
    "became_ambiguous",
    "cleared_by_late_entry",
    "lapsed_without_entry",
)
# Only a warning about an entry dated earlier but recorded later is known to have helped.
FALSE_WARNINGS = frozenset(_OUTCOMES) - {"cleared_by_late_entry"}


def _close(episode: _Episode, entries: Sequence[Evidence], ended: date) -> dict:
    found = [
        _resolution(missing, entries, episode.started, ended)
        for missing in episode.missing.values()
    ]
    outcome = min(found, key=_OUTCOMES.index)
    return {
        "group": episode.group,
        "started": episode.started,
        "ended": ended,
        "days": episode.days,
        "payments": len(episode.missing),
        "outcome": outcome,
    }


def replay_warnings(
    ledger: Ledger,
    first: date,
    last: date,
    hints: Hints | None = None,
    settings: PaymentSettings = DEFAULT_SETTINGS,
) -> dict:
    """Open the payment list at the end of every day and follow each warning to its end."""
    open_episodes: dict[str, _Episode] = {}
    episodes, days_with_payments, quiet_days, review_days = [], 0, 0, 0
    total_days = (last - first).days + 1
    for day in (first + timedelta(days=offset) for offset in range(total_days)):
        groups = group_evidence(ledger.evidence_at(ledger.end_of(day)), hints)
        entries = {group.key: group.evidence for group in groups}
        overview = review_groups(groups, day, settings=settings)
        reviews = {review.group.key: review.payments for review in overview.payments}
        warned = {
            key
            for key, review in reviews.items()
            if review.discrepancy is Discrepancy.WORTH_CHECKING
        }
        unclear = any(r.discrepancy is Discrepancy.REVIEW for r in reviews.values())
        for key in open_episodes.keys() - warned:
            episodes.append(_close(open_episodes.pop(key), entries.get(key, ()), day))
        for key in warned:
            episode = open_episodes.setdefault(key, _Episode(key, day, 0))
            episode.add(reviews[key].expectations)
        checked = any(review.expectations for review in reviews.values())
        days_with_payments += checked
        quiet_days += checked and not warned and not unclear
        review_days += unclear
    episodes += [
        {
            "group": episode.group,
            "started": episode.started,
            "ended": None,
            "days": episode.days,
            "payments": len(episode.missing),
            "outcome": "still_open",
        }
        for episode in open_episodes.values()
    ]
    outcomes = [episode["outcome"] for episode in episodes]
    return {
        "false_warnings": sum(outcome in FALSE_WARNINGS for outcome in outcomes),
        "support_months": settings.main_months,
        "days": total_days,
        "days_with_main_patterns": days_with_payments,
        "quiet_days": quiet_days,
        "days_with_ambiguous_coverage": review_days,
        "warnings": len(episodes),
        "outcomes": {outcome: outcomes.count(outcome) for outcome in sorted(set(outcomes))},
        "episodes": episodes,
    }


def second_look(
    ledger: Ledger,
    day: date,
    later: date,
    hints: Hints | None = None,
) -> dict:
    """Check the same learned payments on a mid-month day and again on a later day."""
    groups = group_evidence(ledger.evidence_at(ledger.end_of(day)), hints)
    afterwards = defaultdict(list)
    for group in group_evidence(ledger.evidence_at(ledger.end_of(later)), hints):
        afterwards[group.key].extend(group.evidence)
    rows = []
    for review in review_groups(groups, day).payments:
        targets = [expectation.target for expectation in review.payments.expectations]
        # Entries dated by the first day but recorded afterwards.
        corrected = reconcile(targets, afterwards[review.group.key], day)
        final = reconcile(targets, afterwards[review.group.key], later)
        for now, late, then in zip(
            review.payments.expectations,
            corrected,
            final,
            strict=True,
        ):
            rows.append(
                {
                    "group": review.group.key,
                    "expected": now.expected,
                    "due_by": now.due_by,
                    "coverage": now.coverage,
                    "coverage_with_late_records": late.coverage,
                    "coverage_at_second_look": then.coverage,
                    "expected_at_second_look": then.expected,
                },
            )
    last_month_end = day_in_month(month_index(day) - 1, 31)
    earlier = group_evidence(ledger.evidence_at(ledger.end_of(last_month_end)), hints)
    learned_before = [
        group.key
        for group in earlier
        for pattern in learn_patterns(group.evidence, last_month_end, group.type)
        if pattern.tier is Tier.MAIN
    ]
    counts = {
        name: {
            str(coverage): sum(row[name] is coverage for row in rows)
            for coverage in Coverage
            if any(row[name] is coverage for row in rows)
        }
        for name in ("coverage", "coverage_with_late_records", "coverage_at_second_look")
    }
    return {
        "day": day,
        "second_look": later,
        "main_patterns_learned_before_this_month": len(learned_before),
        "main_patterns": len(rows),
        **counts,
        "details": rows,
    }
