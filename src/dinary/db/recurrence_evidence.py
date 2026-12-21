"""Turn ledger expenses into purchase evidence for the recurrence detectors."""

import sqlite3
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from dinary.db.receipts import JOURNAL_CORRECTION_COMMENT
from dinary.recurrence.evidence import Evidence, measure_item, normalize_description
from dinary.recurrence.supplies import DEFAULT_SETTINGS

# The longest history any detector reads, plus a month for calendar alignment.
HISTORY_DAYS = DEFAULT_SETTINGS.history_days + 31

_EXPENSES = """
SELECT e.id, e.client_expense_id, e.datetime, e.amount_original, e.currency_original,
       e.comment, e.receipt_id, COALESCE(c.code, c.name) AS category,
       i.id AS item_id, i.name_raw, i.quantity, COUNT(i.id) AS items
  FROM expenses e
  JOIN categories c ON c.id = e.category_id
  LEFT JOIN receipt_items i ON i.expense_id = e.id
"""


@dataclass(frozen=True)
class Purchase:
    evidence: Evidence
    purchased_at: datetime


@dataclass(frozen=True)
class LoadedPurchases:
    purchases: tuple[Purchase, ...]
    excluded: dict[str, int]

    @property
    def evidence(self) -> list[Evidence]:
        return [purchase.evidence for purchase in self.purchases]


def _moment(value: str | datetime, timezone: ZoneInfo) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone)).astimezone(timezone)


def _exclusion(row: sqlite3.Row) -> str | None:
    """Imports have no client id. A correction is a receipt expense without any item."""
    if row["client_expense_id"] is None:
        return "aggregate_imports"
    if (
        row["receipt_id"] is not None
        and row["item_id"] is None
        and row["comment"] == JOURNAL_CORRECTION_COMMENT
    ):
        return "receipt_adjustments"
    if row["amount_original"] <= 0:
        return "refunds"
    if row["items"] > 1:
        return "several_items"
    return None


def _purchase(row: sqlite3.Row, timezone: ZoneInfo) -> Purchase:
    item = row["name_raw"]
    purchased = _moment(row["datetime"], timezone)
    evidence = Evidence(
        row["id"],
        purchased.date(),
        Decimal(str(row["amount_original"])),
        row["currency_original"],
        row["category"],
        normalize_description(item or row["comment"]),
        measure_item(item, Decimal(str(row["quantity"]))) if item else None,
    )
    return Purchase(evidence, purchased)


def _load(
    con: sqlite3.Connection,
    timezone: ZoneInfo,
    condition: str = "",
    parameters: Collection[str | int] = (),
) -> LoadedPurchases:
    purchases, excluded = [], Counter()
    query = f"{_EXPENSES} {condition} GROUP BY e.id ORDER BY e.id"
    for row in con.execute(query, tuple(parameters)):
        if reason := _exclusion(row):
            excluded[reason] += 1
        else:
            purchases.append(_purchase(row, timezone))
    return LoadedPurchases(tuple(purchases), dict(excluded))


def load_all_purchases(con: sqlite3.Connection, timezone: ZoneInfo) -> LoadedPurchases:
    return _load(con, timezone)


def load_purchases_since(
    con: sqlite3.Connection,
    timezone: ZoneInfo,
    first_day: date,
    categories: Collection[str] | None = None,
) -> LoadedPurchases:
    """Load purchases from about the first day on. Stored offsets can shift the edge by a day."""
    condition = "WHERE e.client_expense_id IS NOT NULL AND e.datetime >= ?"
    parameters = [first_day.isoformat()]
    if categories is not None:
        condition += f" AND COALESCE(c.code, c.name) IN ({', '.join('?' * len(categories))})"
        parameters += categories
    return _load(con, timezone, condition, parameters)


def load_purchase(
    con: sqlite3.Connection,
    timezone: ZoneInfo,
    expense_id: int,
) -> Purchase | None:
    """Return one expense, or None when it is missing or is not evidence of a purchase."""
    found = _load(con, timezone, "WHERE e.id = ?", [expense_id]).purchases
    return found[0] if found else None
