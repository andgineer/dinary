"""Rules feed business logic."""

import json
import sqlite3
from typing import Any

from fastapi import HTTPException

from dinary.api.controllers.rule_decisions import apply_rule_decision
from dinary.db.catalog import VISIBLE_CATEGORY_PREDICATE, active_tag_ids
from dinary.db.classification_feedback import Decision, record_rule_decision
from dinary.db.classification_rules import confirm_rule
from dinary.db.receipts import PENDING_CORRECTION_PREDICATE, classification_job_counts
from dinary.db.storage import transaction


def count_doubtful(con: sqlite3.Connection) -> int:
    return con.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT cr.id
              FROM classification_rules cr
              JOIN receipt_items ri ON ri.name_normalized = cr.item_name_normalized
              JOIN receipts rec ON rec.id = ri.receipt_id
              LEFT JOIN stores s ON s.id = rec.store_id
             WHERE cr.confidence_level < 4
               AND (cr.chain_id IS NULL OR s.chain_id = cr.chain_id)
             GROUP BY cr.id
        )
        """,
    ).fetchone()[0]


def count_pending_correction_reviews(con: sqlite3.Connection) -> int:
    return con.execute(
        f"SELECT COUNT(*) FROM expenses e WHERE {PENDING_CORRECTION_PREDICATE}",  # noqa: S608
    ).fetchone()[0]


def _resolve_ids_to_names(
    con: sqlite3.Connection,
    table: str,
    ids_json: str | None,
) -> list[dict[str, Any]]:
    """Parse a JSON id-array and resolve each to {id, name} via active rows in table."""
    if not ids_json:
        return []
    try:
        ids = [int(i) for i in json.loads(ids_json) if isinstance(i, (int, float))]
    except Exception:  # noqa: BLE001
        return []
    if not ids:
        return []
    placeholders = ",".join("?" * len(ids))
    rows = con.execute(
        f"SELECT id, name FROM {table} WHERE id IN ({placeholders}) AND is_active = 1",  # noqa: S608
        ids,
    ).fetchall()
    name_by_id = {int(r[0]): str(r[1]) for r in rows}
    return [{"id": i, "name": name_by_id[i]} for i in ids if i in name_by_id]


def query_rules(
    con: sqlite3.Connection,
    limit: int,
    offset: int,
    *,
    doubtful_only: bool = False,
) -> list[dict[str, Any]]:
    base_query = """
        WITH rule_stats AS (
            SELECT
                cr.id,
                cr.item_name_normalized,
                cr.category_id,
                cr.confidence_level,
                cr.alternative_category_ids,
                cr.tag_ids,
                sc.name                     AS store_chain,
                c.name                      AS category_name,
                SUM(ri.total_price)         AS amount_at_stake,
                COUNT(ri.id)                AS occurrence_count,
                MAX(ri.expense_id)          AS expense_id,
                MAX(e.currency_original)    AS currency,
                MAX(rec.created_at)         AS last_receipt_date
              FROM classification_rules cr
              JOIN categories c   ON c.id = cr.category_id
              LEFT JOIN shop_chains sc ON sc.id = cr.chain_id
              JOIN receipt_items ri ON ri.name_normalized = cr.item_name_normalized
              JOIN receipts rec   ON rec.id = ri.receipt_id
              LEFT JOIN stores rec_s ON rec_s.id = rec.store_id
              LEFT JOIN expenses e ON e.id = ri.expense_id
             WHERE (cr.chain_id IS NULL OR rec_s.chain_id = cr.chain_id)
             GROUP BY cr.id
        )
        SELECT *
          FROM rule_stats
        """
    order_clause = """
         ORDER BY
             (confidence_level < 4) DESC,
             CASE WHEN confidence_level < 4 THEN amount_at_stake ELSE 0 END DESC,
             CASE WHEN confidence_level >= 4 THEN last_receipt_date ELSE '' END DESC
         LIMIT ? OFFSET ?
        """
    if doubtful_only:
        sql = base_query + " WHERE confidence_level < 4 " + order_clause
    else:
        sql = base_query + order_clause
    rows = con.execute(sql, [limit, offset]).fetchall()  # noqa: S608
    return [
        {
            "is_doubtful": bool(r["confidence_level"] < 4),
            "id": int(r["id"]),
            "name": str(r["item_name_normalized"]) if r["item_name_normalized"] else None,
            "store": str(r["store_chain"]) if r["store_chain"] else None,
            "total": float(r["amount_at_stake"] or 0),
            "count": int(r["occurrence_count"]),
            "currency": str(r["currency"]) if r["currency"] else None,
            "confidence_level": int(r["confidence_level"]),
            "category_id": int(r["category_id"]),
            "category_name": str(r["category_name"]),
            "expense_id": int(r["expense_id"]) if r["expense_id"] is not None else None,
            "datetime": str(r["last_receipt_date"]) if r["last_receipt_date"] else None,
            "alternative_categories": _resolve_ids_to_names(
                con,
                "categories",
                r["alternative_category_ids"],
            ),
            "tags": _resolve_ids_to_names(con, "tags", r["tag_ids"]),
        }
        for r in rows
    ]


def query_pending_correction_reviews(
    con: sqlite3.Connection,
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    rows = con.execute(
        f"""
        SELECT e.id,
               e.datetime,
               e.amount_original,
               e.currency_original,
               e.category_id,
               e.confidence_level,
               e.comment,
               e.receipt_id,
               r.total_amount AS receipt_total,
               e.event_id,
               ev.name AS event_name,
               COALESCE(sc.name, s.name) AS store_name,
               c.name AS category_name,
               (SELECT json_group_array(et.tag_id)
                  FROM expense_tags et
                 WHERE et.expense_id = e.id) AS tag_ids
          FROM expenses e
          JOIN receipts r ON r.id = e.receipt_id
          JOIN categories c ON c.id = e.category_id
          LEFT JOIN events ev ON ev.id = e.event_id
          LEFT JOIN stores s ON s.id = e.store_id
          LEFT JOIN shop_chains sc ON sc.id = s.chain_id
         WHERE {PENDING_CORRECTION_PREDICATE}
         ORDER BY e.amount_original DESC, e.id DESC
         LIMIT ? OFFSET ?
        """,  # noqa: S608
        [limit, offset],
    ).fetchall()
    return [
        {
            "review_kind": "expense_correction",
            "is_doubtful": True,
            "is_correction": True,
            "id": int(row["id"]),
            "expense_id": int(row["id"]),
            "name": str(row["comment"]) if row["comment"] else "Receipt processing correction",
            "store": str(row["store_name"]) if row["store_name"] else None,
            "total": float(row["amount_original"]),
            "count": 1,
            "currency": str(row["currency_original"]),
            "confidence_level": int(row["confidence_level"]),
            "category_id": int(row["category_id"]),
            "category_name": str(row["category_name"]),
            "datetime": str(row["datetime"]),
            "alternative_categories": [],
            "tags": _resolve_ids_to_names(con, "tags", row["tag_ids"]),
            "receipt_id": int(row["receipt_id"]),
            "receipt_total": float(row["receipt_total"]),
            "event_id": int(row["event_id"]) if row["event_id"] is not None else None,
            "event_name": str(row["event_name"]) if row["event_name"] else None,
            "has_rule": False,
            "rule_id": None,
            "item_name": None,
            "amount_original": float(row["amount_original"]),
            "currency_original": str(row["currency_original"]),
            "comment": str(row["comment"]) if row["comment"] else None,
        }
        for row in rows
    ]


def confirm_rules_bulk(con: sqlite3.Connection, rule_ids: list[int]) -> int:
    with transaction(con):
        for rule_id in dict.fromkeys(rule_ids):
            row = con.execute(
                "SELECT category_id FROM classification_rules WHERE id = ?",
                [rule_id],
            ).fetchone()
            if row is None:
                continue
            record_rule_decision(con, rule_id, Decision(row[0], "bulk", "all"))
            confirm_rule(con, rule_id, row[0])
            con.execute("UPDATE expenses SET confidence_level = 4 WHERE rule_id = ?", [rule_id])
    return len(rule_ids)


def _validate_rule_tags(con: sqlite3.Connection, tag_ids: list[int]) -> None:
    unusable = sorted(set(tag_ids) - active_tag_ids(con))
    if unusable:
        raise HTTPException(status_code=422, detail=f"Unknown or inactive tag_ids: {unusable}")


def approve_rule_category(
    rule_id: int,
    category_id: int,
    con: sqlite3.Connection,
    pending_ratings: list[tuple[str, float]] | None = None,
    tag_ids: list[int] | None = None,
) -> dict:
    if (
        con.execute(
            "SELECT id FROM classification_rules WHERE id = ?",
            [rule_id],
        ).fetchone()
        is None
    ):
        raise HTTPException(status_code=404, detail="Rule not found")
    if (
        con.execute(
            f"SELECT c.id FROM categories c WHERE c.id = ? AND {VISIBLE_CATEGORY_PREDICATE}",  # noqa: S608
            [category_id],
        ).fetchone()
        is None
    ):
        raise HTTPException(
            status_code=422,
            detail=f"Unknown or inactive category_id: {category_id}",
        )
    if tag_ids:
        _validate_rule_tags(con, tag_ids)
    with transaction(con):
        record_rule_decision(con, rule_id, Decision(category_id, "approve", "all"))
        count = apply_rule_decision(con, rule_id, category_id, tag_ids, pending_ratings)
    return {"updated_expenses_count": count}


def build_rules_feed(
    con: sqlite3.Connection,
    page: int,
    page_size: int,
    *,
    doubtful_only: bool = True,
) -> dict[str, Any]:
    offset = (page - 1) * page_size
    rule_total = count_doubtful(con)
    correction_total = count_pending_correction_reviews(con)
    d_total = rule_total + correction_total
    effective_total = d_total

    if doubtful_only:
        correction_rows = query_pending_correction_reviews(con, page_size, offset)
        remaining = page_size - len(correction_rows)
        rule_offset = max(0, offset - correction_total)
        rule_rows = (
            query_rules(con, remaining, rule_offset, doubtful_only=True) if remaining else []
        )
        rows = [*correction_rows, *rule_rows]
    else:
        rows = query_rules(con, page_size, offset, doubtful_only=False)
    return {
        "doubtful_count": d_total,
        "items": rows,
        "has_more": offset + page_size < effective_total,
        "receipts_queue": classification_job_counts(con),
    }
