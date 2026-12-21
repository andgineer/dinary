"""Products the user never wants suggested. They outlive every derived recurrence table."""

import json
import sqlite3
from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, datetime

from dinary.recurrence.hidden import HiddenProduct


def list_hidden(con: sqlite3.Connection) -> list[HiddenProduct]:
    return [
        HiddenProduct(
            id=row["id"],
            label=row["label"],
            source_name=row["source_name"],
            source_category=row["source_category"],
            group_key=row["group_key"],
            expense_ids=tuple(json.loads(row["expense_ids_json"])),
        )
        for row in con.execute("SELECT * FROM recurrence_hidden ORDER BY label, id")
    ]


def insert_hidden(con: sqlite3.Connection, item: HiddenProduct) -> HiddenProduct:
    """Store a new product. The id of the given one is ignored."""
    cursor = con.execute(
        "INSERT INTO recurrence_hidden"
        " (label, source_name, source_category, group_key, expense_ids_json, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        [
            item.label,
            item.source_name,
            item.source_category,
            item.group_key,
            json.dumps(item.expense_ids),
            datetime.now(UTC).isoformat(),
        ],
    )
    return replace(item, id=int(cursor.lastrowid or 0))


def delete_hidden(con: sqlite3.Connection, hidden_id: int) -> bool:
    return con.execute("DELETE FROM recurrence_hidden WHERE id = ?", [hidden_id]).rowcount > 0


def relink_hidden_product(
    con: sqlite3.Connection,
    hidden_id: int,
    group_key: str,
    expense_ids: Collection[int],
) -> None:
    con.execute(
        "UPDATE recurrence_hidden SET group_key = ?, expense_ids_json = ? WHERE id = ?",
        [group_key, json.dumps(list(expense_ids)), hidden_id],
    )
