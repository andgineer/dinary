"""Rebuild what the recurrence detectors could have known at a past moment."""

import json
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dinary.db.recurrence_evidence import load_all_purchases
from dinary.recurrence.evidence import (
    DescriptionKey,
    Evidence,
    ProductHint,
    RecurrenceType,
)

_RECORDING = """
SELECT e.id, e.rule_id, COALESCE(r.parsed_at, r.created_at) AS recorded_at,
       CASE WHEN u.source = 'user_correction' THEN u.updated_at END AS rule_corrected_at
  FROM expenses e
  LEFT JOIN receipts r ON r.id = e.receipt_id
  LEFT JOIN classification_rules u ON u.id = e.rule_id
"""

_REVIEWS = """
SELECT r.reviewed_at, r.target, r.rule_id, p.expense_id,
       COALESCE(c.code, c.name) AS previous
  FROM classification_reviews r
  JOIN categories c ON c.id = r.previous_category_id
  LEFT JOIN classification_predictions p ON p.id = r.prediction_id
 ORDER BY r.id
"""


@dataclass(frozen=True)
class Record:
    """One purchase with the period in which its entry must have been created.

    The ledger has no creation time for expenses, so it is bracketed by receipts with
    neighbouring ids. `earliest` is the estimate used for visibility.
    """

    evidence: Evidence
    earliest: datetime
    latest: datetime
    backfilled: bool
    later_categories: tuple[tuple[datetime, str], ...] = ()
    unrecorded_correction: datetime | None = None

    def seen_at(self, cutoff: datetime) -> Evidence | None:
        if self.earliest > cutoff:
            return None
        previous = next((old for changed, old in self.later_categories if changed > cutoff), None)
        return replace(self.evidence, category=previous) if previous else self.evidence

    def is_uncertain_at(self, cutoff: datetime) -> bool:
        return self.earliest <= cutoff < self.latest

    def has_uncertain_category_at(self, cutoff: datetime) -> bool:
        return (
            self.earliest <= cutoff
            and self.unrecorded_correction is not None
            and self.unrecorded_correction > cutoff
        )


@dataclass(frozen=True)
class Ledger:
    records: tuple[Record, ...]
    excluded: dict[str, int]
    timezone: ZoneInfo
    last_day: date

    def end_of(self, day: date) -> datetime:
        """Return the last moment of a local day."""
        return _end_of(day, self.timezone)

    def until(self, day: date) -> "Ledger":
        """Keep only what had been recorded by the end of a day, with the categories it had then.

        Settings chosen on the result cannot depend on anything recorded later.
        """
        cutoff = self.end_of(day)
        records = tuple(
            replace(
                record,
                evidence=seen,
                latest=min(record.latest, cutoff),
                later_categories=tuple(c for c in record.later_categories if c[0] <= cutoff),
            )
            for record in self.records
            if (seen := record.seen_at(cutoff)) is not None and seen.day <= day
        )
        return Ledger(records, self.excluded, self.timezone, min(day, self.last_day))

    def evidence_at(self, cutoff: datetime) -> list[Evidence]:
        return [seen for r in self.records if (seen := r.seen_at(cutoff)) is not None]

    @property
    def outcomes(self) -> list[Evidence]:
        return [record.evidence for record in self.records]


@dataclass(frozen=True)
class Reference:
    """Hand-assigned products, kept apart from the grouping that the replay evaluates."""

    products: Mapping[str, str]
    calendar: frozenset[str]

    def product(self, entry: Evidence) -> str:
        if not entry.name:
            return f"category:{entry.category}"
        return self.products.get(entry.name, entry.name)


def load_reference(path: Path) -> Reference:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Reference(data["products"], frozenset(data["calendar"]))


def load_hints(path: Path) -> dict[DescriptionKey, ProductHint]:
    """Read cached answers: a list of objects with name, category, group, type and scope."""
    return {
        DescriptionKey(row["name"], row["category"]): ProductHint(
            row.get("group"),
            RecurrenceType(row["type"]) if row.get("type") else None,
            row.get("scope", ""),
        )
        for row in json.loads(path.read_text(encoding="utf-8"))
    }


def _moment(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _latest_creation(rows: list[sqlite3.Row], snapshot_end: datetime) -> list[datetime]:
    """Bound each entry by the receipts recorded after it."""
    bounds, bound = [], snapshot_end
    for row in reversed(rows):
        if row["recorded_at"]:
            bound = min(bound, _moment(row["recorded_at"]))
        bounds.append(bound)
    return bounds[::-1]


def _category_changes(
    con: sqlite3.Connection,
) -> tuple[dict[int, list[tuple[datetime, str]]], dict[int, list[tuple[datetime, str]]]]:
    by_rule, by_expense = defaultdict(list), defaultdict(list)
    for row in con.execute(_REVIEWS):
        change = datetime.fromisoformat(row["reviewed_at"]), row["previous"]
        if row["target"] == "rule" and row["rule_id"] is not None:
            by_rule[row["rule_id"]].append(change)
        elif row["expense_id"] is not None:
            by_expense[row["expense_id"]].append(change)
    return by_rule, by_expense


def _end_of(day: date, timezone: ZoneInfo) -> datetime:
    return datetime.combine(day + timedelta(days=1), time(), timezone) - timedelta(microseconds=1)


def load_ledger(con: sqlite3.Connection, timezone: ZoneInfo, last_day: date) -> Ledger:
    loaded = load_all_purchases(con, timezone)
    recording = {row["id"]: row for row in con.execute(_RECORDING)}
    rows = [recording[purchase.evidence.expense_id] for purchase in loaded.purchases]
    by_rule, by_expense = _category_changes(con)
    snapshot_end = _end_of(last_day, timezone)
    records = []
    proven = datetime.min.replace(tzinfo=UTC)
    for purchase, row, latest in zip(
        loaded.purchases,
        rows,
        _latest_creation(rows, snapshot_end),
        strict=True,
    ):
        purchased = purchase.purchased_at
        recorded = _moment(row["recorded_at"]) if row["recorded_at"] else purchased
        earliest = max(proven, recorded, purchased)
        if recorded <= latest:
            proven = max(proven, recorded)
        changes = sorted(by_rule[row["rule_id"]] + by_expense[row["id"]])
        corrected = row["rule_corrected_at"]
        records.append(
            Record(
                purchase.evidence,
                earliest,
                max(earliest, latest),
                earliest.astimezone(timezone).date() > purchase.evidence.day,
                tuple(changes),
                _moment(corrected) if corrected and not changes else None,
            ),
        )
    return Ledger(tuple(records), loaded.excluded, timezone, last_day)


def uncertainty(ledger: Ledger, cutoffs: Iterable[datetime]) -> list[dict]:
    """Count entries whose visibility or category at a cutoff cannot be proved."""
    return [
        {
            "cutoff": cutoff.isoformat(),
            "visible": sum(r.earliest <= cutoff for r in ledger.records),
            "uncertain_visibility": sum(r.is_uncertain_at(cutoff) for r in ledger.records),
            "uncertain_category": sum(r.has_uncertain_category_at(cutoff) for r in ledger.records),
        }
        for cutoff in cutoffs
    ]


def reference_hints(ledger: Ledger, reference: Reference) -> dict[DescriptionKey, ProductHint]:
    """Group exactly as the scoring does, to bound what better grouping could add."""
    return {
        DescriptionKey(entry.name, entry.category): ProductHint(reference.product(entry))
        for entry in ledger.outcomes
        if entry.name
    }
