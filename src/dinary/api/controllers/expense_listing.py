"""Paged expense feed."""

import json
import sqlite3

from pydantic import BaseModel


class ExpenseListTag(BaseModel):
    id: int
    name: str


class ExpenseListItem(BaseModel):
    id: int
    datetime: str
    category_id: int
    category_name: str
    event_id: int | None
    event_name: str | None
    store_id: int | None
    store_name: str | None
    receipt_id: int | None
    confidence_level: int | None
    tags: list[ExpenseListTag]
    has_rule: bool
    rule_id: int | None
    item_name: str | None = None
    amount_original: float
    currency_original: str
    comment: str | None = None


def list_expenses_sync(
    con: sqlite3.Connection,
    page: int,
    page_size: int,
) -> dict:
    offset = (page - 1) * page_size
    total = con.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]
    rows = con.execute(
        """
        SELECT
            e.id,
            e.datetime,
            e.category_id,
            c.name          AS category_name,
            e.event_id,
            ev.name         AS event_name,
            e.store_id,
            sc.name         AS store_name,
            e.receipt_id,
            e.confidence_level,
            e.rule_id,
            e.amount_original,
            e.currency_original,
            e.comment,
            COALESCE((
                SELECT json_group_array(json_object('id', t.id, 'name', t.name))
                  FROM expense_tags et JOIN tags t ON t.id = et.tag_id
                 WHERE et.expense_id = e.id
            ), '[]') AS tags_json,
            (SELECT ri.name_raw FROM receipt_items ri
              WHERE ri.expense_id = e.id LIMIT 1) AS item_name
        FROM expenses e
        JOIN categories c ON c.id = e.category_id
        LEFT JOIN events ev ON ev.id = e.event_id
        LEFT JOIN stores s ON s.id = e.store_id
        LEFT JOIN shop_chains sc ON sc.id = s.chain_id
        LEFT JOIN receipts rec ON rec.id = e.receipt_id
        ORDER BY e.datetime DESC, e.id DESC
        LIMIT ? OFFSET ?
        """,
        [page_size, offset],
    ).fetchall()

    items = []
    for r in rows:
        try:
            raw_tags = json.loads(r["tags_json"]) if r["tags_json"] else []
            tags = [ExpenseListTag(id=int(t["id"]), name=str(t["name"])) for t in raw_tags]
        except (json.JSONDecodeError, KeyError, TypeError):
            tags = []
        items.append(
            ExpenseListItem(
                id=int(r["id"]),
                datetime=str(r["datetime"]),
                category_id=int(r["category_id"]),
                category_name=str(r["category_name"]),
                event_id=int(r["event_id"]) if r["event_id"] is not None else None,
                event_name=str(r["event_name"]) if r["event_name"] is not None else None,
                store_id=int(r["store_id"]) if r["store_id"] is not None else None,
                store_name=str(r["store_name"]) if r["store_name"] is not None else None,
                receipt_id=int(r["receipt_id"]) if r["receipt_id"] is not None else None,
                confidence_level=int(r["confidence_level"])
                if r["confidence_level"] is not None
                else None,
                tags=tags,
                rule_id=int(r["rule_id"]) if r["rule_id"] is not None else None,
                has_rule=r["rule_id"] is not None,
                item_name=str(r["item_name"]) if r["item_name"] is not None else None,
                amount_original=float(r["amount_original"]),
                currency_original=str(r["currency_original"]),
                comment=str(r["comment"]) if r["comment"] else None,
            ),
        )
    return {
        "items": items,
        "has_more": offset + page_size < total,
    }
