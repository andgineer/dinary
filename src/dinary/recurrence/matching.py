"""Match expenses one-to-one with the monthly occurrences of learned patterns and user rules."""

import math
from calendar import monthrange
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache

from dinary.recurrence.evidence import Evidence

_ROUNDING = 1e-9
_AMOUNT_COST_SCALE = math.log(1.2)


@dataclass(frozen=True)
class MatchRange:
    """Which expenses belong. Missing bounds accept any amount or currency."""

    currency: str | None = None
    low: Decimal | None = None
    high: Decimal | None = None

    def accepts(self, entry: Evidence) -> bool:
        return (
            (self.currency is None or entry.currency == self.currency)
            and (self.low is None or entry.amount >= self.low)
            and (self.high is None or entry.amount <= self.high)
        )

    def overlaps(self, other: "MatchRange") -> bool:
        if self.currency and other.currency and self.currency != other.currency:
            return False
        below = self.high is not None and other.low is not None and self.high < other.low
        above = self.low is not None and other.high is not None and self.low > other.high
        return not below and not above


@dataclass(frozen=True)
class MonthlyTarget:
    """A payment expected on a calendar day, learned from history or set by a user rule."""

    key: str
    day: int
    match: MatchRange
    start: date
    amount: Decimal | None = None
    tolerance_days: int = 7
    grace_days: int = 2
    every_months: int = 1
    paused: bool = False
    explicit: bool = False
    #: Month indexes of cycles the user marked as paid without a matching entry.
    settled: frozenset[int] = frozenset()

    def __post_init__(self) -> None:
        if not 1 <= self.day <= 31 or self.every_months < 1 or self.tolerance_days < 0:
            raise ValueError("Use a day from 1 to 31, a positive interval and a tolerance")


@dataclass(frozen=True)
class Occurrence:
    target: MonthlyTarget
    month: int
    expected: date


def month_index(day: date) -> int:
    return day.year * 12 + day.month - 1


@lru_cache(maxsize=1024)
def day_in_month(month: int, day: int) -> date:
    year, month_zero = divmod(month, 12)
    return date(year, month_zero + 1, min(day, monthrange(year, month_zero + 1)[1]))


def occurrences(target: MonthlyTarget, first_month: int, last_month: int) -> list[Occurrence]:
    phase = month_index(target.start)
    return [
        Occurrence(target, month, day_in_month(month, target.day))
        for month in range(first_month, last_month + 1)
        if (month - phase) % target.every_months == 0
    ]


def match_cost(occurrence: Occurrence, entry: Evidence) -> float | None:
    """Joint date and amount distance, or None when the entry cannot satisfy the occurrence."""
    target = occurrence.target
    days = abs((entry.day - occurrence.expected).days)
    if days > target.tolerance_days or not target.match.accepts(entry):
        return None
    cost = days / max(1, target.tolerance_days)
    if target.amount:
        cost += abs(math.log(entry.amount / target.amount)) / _AMOUNT_COST_SCALE
    return cost


def _cheapest_path(
    edges: dict[int, dict[int, float]],
    chosen: dict[int, int],
) -> list[tuple[int, int]]:
    """Find the cheapest chain of reassignments that covers one more occurrence."""
    owner = {column: row for row, column in chosen.items()}
    distance = {row: 0.0 for row in edges if row not in chosen}
    parent: dict[int, tuple[int, int]] = {}
    changed = True
    while changed:
        changed = False
        for row, options in edges.items():
            for column, cost in options.items():
                rival = owner.get(column, row)
                if rival == row or row not in distance:
                    continue
                total = distance[row] + cost - edges[rival][column]
                if total < distance.get(rival, math.inf) - _ROUNDING:
                    distance[rival], parent[rival] = total, (row, column)
                    changed = True
    ends = [
        (distance[row] + cost, row, column)
        for row, options in edges.items()
        if row in distance
        for column, cost in options.items()
        if column not in owner
    ]
    if not ends:
        return []
    _, row, column = min(ends)
    path = [(row, column)]
    while row in parent:
        row, column = parent[row]
        path.append((row, column))
    return path


def assign(
    wanted: Sequence[Occurrence],
    entries: Sequence[Evidence],
) -> dict[Occurrence, Evidence]:
    """Cover as many occurrences as possible, then prefer the closest joint matches."""
    ordered = sorted(entries, key=lambda entry: (entry.day, entry.expense_id))
    edges: dict[int, dict[int, float]] = {}
    for row, occurrence in enumerate(wanted):
        costs = ((column, match_cost(occurrence, entry)) for column, entry in enumerate(ordered))
        edges[row] = {column: cost for column, cost in costs if cost is not None}
    chosen: dict[int, int] = {}
    while path := _cheapest_path(edges, chosen):
        chosen.update(path)
    return {wanted[row]: ordered[column] for row, column in sorted(chosen.items())}


def assign_by_priority(
    targets: Iterable[MonthlyTarget],
    entries: Sequence[Evidence],
    first_month: int,
    last_month: int,
) -> dict[Occurrence, Evidence]:
    """Let explicit rules claim their expenses before learned patterns do."""
    targets = list(targets)
    matched: dict[Occurrence, Evidence] = {}
    remaining = list(entries)
    for explicit in (True, False):
        wanted = [
            occurrence
            for target in targets
            if target.explicit is explicit
            for occurrence in occurrences(target, first_month, last_month)
        ]
        found = assign(wanted, remaining)
        claimed = {entry.expense_id for entry in found.values()}
        remaining = [entry for entry in remaining if entry.expense_id not in claimed]
        matched.update(found)
    return matched


def window_opens(occurrence: Occurrence) -> date:
    return occurrence.expected - timedelta(days=occurrence.target.tolerance_days)
