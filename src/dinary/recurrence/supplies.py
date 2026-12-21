"""Estimate which supplies are due, which are late, and when evidence is too weak to say."""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from itertools import pairwise
from statistics import median

from dinary.recurrence.evidence import Evidence, Measure
from dinary.recurrence.matching import MatchRange

HORIZON_DAYS = 3


@dataclass(frozen=True)
class SupplySettings:
    min_purchase_days: int = 5
    max_idle_days: int = 45
    min_score: float = 0.45
    period_days: int = 28
    primary_slots: int = 3
    secondary_slots: int = 2
    demotion_min_median: int = 3
    demotion_share: float = 2 / 3
    gap_history: int = 6
    gap_exceeded: int = 5
    gap_prominent_days: int = 7
    gap_visible_days: int = 14
    history_days: int = 730
    slow_min_purchase_days: int = 3
    slow_min_typical_gap: int = 21
    slow_horizon_days: int = 14


DEFAULT_SETTINGS = SupplySettings()


@dataclass(frozen=True)
class Purchase:
    """Everything bought of one supply on one local day."""

    day: date
    totals: tuple[tuple[str, Decimal], ...]
    measure: Measure | None
    expense_ids: tuple[int, ...]


@dataclass(frozen=True)
class SupplyHistory:
    key: str
    purchases: tuple[Purchase, ...]

    @property
    def days(self) -> list[date]:
        return [purchase.day for purchase in self.purchases]

    @property
    def last(self) -> Purchase:
        return self.purchases[-1]


class Stability(StrEnum):
    STAPLE = "staple"
    SEASONAL = "seasonal"
    DECLINING = "declining"


_STABILITY_ORDER = {Stability.STAPLE: 0, Stability.SEASONAL: 1, Stability.DECLINING: 2}


@dataclass(frozen=True)
class Suggestion:
    history: SupplyHistory
    score: float
    stability: Stability


@dataclass(frozen=True)
class UnusualGap:
    history: SupplyHistory
    elapsed_days: int
    usual_days: int
    stability: Stability
    prominent: bool


@dataclass(frozen=True)
class SlowSupply:
    history: SupplyHistory
    expected: date


@dataclass(frozen=True)
class IntervalTarget:
    """A user rule that asks for a purchase a fixed time after the last matching one."""

    key: str
    interval_days: int
    start: date
    match: MatchRange = MatchRange()
    paused: bool = False

    def __post_init__(self) -> None:
        if self.interval_days < 1:
            raise ValueError("Use an interval of at least one day")


@dataclass(frozen=True)
class SupplyRanking:
    primary: tuple[Suggestion, ...]
    secondary: tuple[Suggestion, ...]
    unusual_gaps: tuple[UnusualGap, ...]
    slower: tuple[SlowSupply, ...]


Scorer = Callable[[SupplyHistory, date], float]


def _sum_measures(entries: Iterable[Evidence]) -> Measure | None:
    measures = [entry.measure for entry in entries]
    known = [measure for measure in measures if measure is not None]
    if len(known) < len(measures) or len({measure.unit for measure in known}) != 1:
        return None
    return Measure(sum((measure.value for measure in known), Decimal(0)), known[0].unit)


def combine_days(key: str, entries: Iterable[Evidence]) -> SupplyHistory:
    by_day: dict[date, list[Evidence]] = defaultdict(list)
    for entry in entries:
        by_day[entry.day].append(entry)
    purchases = []
    for day, bought in sorted(by_day.items()):
        totals: dict[str, Decimal] = defaultdict(Decimal)
        for entry in bought:
            totals[entry.currency] += entry.amount
        purchases.append(
            Purchase(
                day,
                tuple(sorted(totals.items())),
                _sum_measures(bought),
                tuple(sorted(entry.expense_id for entry in bought)),
            ),
        )
    return SupplyHistory(key, tuple(purchases))


def purchase_gaps(days: Sequence[date]) -> list[int]:
    return [(later - earlier).days for earlier, later in pairwise(days)]


def interval_score(history: SupplyHistory, today: date) -> float:
    """Return the smoothed share of past gaps that ended at this point once they got this far."""
    elapsed = (today - history.last.day).days
    reached = [gap for gap in purchase_gaps(history.days) if gap >= elapsed]
    ended = sum(gap < elapsed + HORIZON_DAYS for gap in reached)
    return (ended + 0.5) / (len(reached) + 1)


def is_short_term(
    history: SupplyHistory,
    today: date,
    settings: SupplySettings = DEFAULT_SETTINGS,
) -> bool:
    days = history.days
    return (
        len(days) >= settings.min_purchase_days
        and (today - days[-1]).days <= settings.max_idle_days
    )


def _period_counts(days: Sequence[date], today: date, period: int) -> list[int]:
    """Count purchase days in four consecutive periods, latest first."""
    counts = [0, 0, 0, 0]
    for day in days:
        index = ((today - day).days - 1) // period
        if 0 <= index < len(counts):
            counts[index] += 1
    return counts


def stability_of(
    history: SupplyHistory,
    today: date,
    settings: SupplySettings = DEFAULT_SETTINGS,
) -> Stability:
    latest, *earlier = _period_counts(history.days, today, settings.period_days)
    usual = median(earlier)
    if usual >= settings.demotion_min_median and latest < settings.demotion_share * usual:
        return Stability.DECLINING
    return Stability.STAPLE if latest and all(earlier) else Stability.SEASONAL


def find_unusual_gap(
    history: SupplyHistory,
    today: date,
    settings: SupplySettings = DEFAULT_SETTINGS,
) -> UnusualGap | None:
    gaps = purchase_gaps(history.days)[-settings.gap_history :]
    if len(gaps) < settings.gap_history or not is_short_term(history, today, settings):
        return None
    elapsed = (today - history.last.day).days
    usual = sorted(gaps)[settings.gap_exceeded - 1]
    overdue = elapsed - usual
    if not 0 < overdue <= settings.gap_visible_days:
        return None
    return UnusualGap(
        history,
        elapsed,
        usual,
        stability_of(history, today, settings),
        prominent=overdue <= settings.gap_prominent_days,
    )


def find_slow_supply(
    history: SupplyHistory,
    today: date,
    settings: SupplySettings = DEFAULT_SETTINGS,
) -> SlowSupply | None:
    """Expect an infrequent purchase around its typical gap and give up soon after."""
    gaps = purchase_gaps(history.days)
    if len(history.purchases) < settings.slow_min_purchase_days:
        return None
    typical = median(gaps)
    if typical < settings.slow_min_typical_gap:
        return None
    expected = history.last.day + timedelta(days=round(typical))
    if abs((expected - today).days) > settings.slow_horizon_days:
        return None
    return SlowSupply(history, expected)


def score_supplies(
    histories: Iterable[SupplyHistory],
    score: Scorer,
    today: date,
    settings: SupplySettings = DEFAULT_SETTINGS,
) -> list[Suggestion]:
    """Score every supply with enough recent history that has no purchase today, best first."""
    suggestions = [
        Suggestion(history, score(history, today), stability_of(history, today, settings))
        for history in histories
        if history.last.day < today and is_short_term(history, today, settings)
    ]
    return sorted(suggestions, key=lambda s: (-s.score, s.history.key))


def rank_supplies(
    histories: Iterable[SupplyHistory],
    score: Scorer,
    today: date,
    settings: SupplySettings = DEFAULT_SETTINGS,
) -> SupplyRanking:
    """Suggest supplies to buy from today on. A purchase recorded today removes a product."""
    histories = [history for history in histories if history.last.day < today]
    suggestions = score_supplies(histories, score, today, settings)
    likely = [s for s in suggestions if s.score >= settings.min_score]
    # Sorting is stable, so each kind stays ordered by score.
    likely.sort(key=lambda s: _STABILITY_ORDER[s.stability])
    steady = [s for s in likely if s.stability is not Stability.DECLINING]
    primary = steady[: settings.primary_slots]
    secondary = [s for s in likely if s not in primary][: settings.secondary_slots]
    shown = {s.history.key for s in (*primary, *secondary)}
    gaps = [
        gap
        for history in histories
        if history.key not in shown and (gap := find_unusual_gap(history, today, settings))
    ]
    gaps.sort(
        key=lambda gap: (
            not gap.prominent,
            gap.stability is not Stability.STAPLE,
            -len(gap.history.purchases),
            gap.history.key,
        ),
    )
    slower = [
        slow
        for history in histories
        if history.key not in shown and (slow := find_slow_supply(history, today, settings))
    ]
    slower.sort(key=lambda slow: (slow.expected, slow.history.key))
    return SupplyRanking(
        tuple(primary),
        tuple(secondary),
        tuple(gaps),
        tuple(slower),
    )


def next_due(target: IntervalTarget, entries: Iterable[Evidence], today: date) -> date | None:
    """Return when a user rule asks for the next purchase, or None while it is paused."""
    if target.paused:
        return None
    matching = [
        entry.day for entry in entries if entry.day <= today and target.match.accepts(entry)
    ]
    return max(matching, default=target.start) + timedelta(days=target.interval_days)
