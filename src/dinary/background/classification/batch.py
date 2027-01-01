"""Database reads that prepare a receipt for classification."""

import dataclasses
import sqlite3

from dinary.background.classification.examples import select_examples
from dinary.background.classification.item_normalizer import normalize_item_name
from dinary.background.classification.journal import JournalReconciliation, reconcile_journal
from dinary.background.classification.receipt_classifier import load_categories, load_tags
from dinary.db import storage
from dinary.db.catalog import VISIBLE_CATEGORY_PREDICATE
from dinary.db.classification_feedback import feedback_time
from dinary.db.classification_rules import ExampleRule, RuleHit, classify_by_rules
from dinary.db.receipts import ReceiptItemRow, ReceiptJobRow, get_receipt_items
from dinary.local_day import local_today


class InsufficientCategoriesError(Exception):
    """Fewer than 5 active categories; installation is broken."""


@dataclasses.dataclass(frozen=True, slots=True)
class PreparedBatch:
    items: list[ReceiptItemRow]
    needs_journal_correction: bool
    rule_hits: dict[int, RuleHit]
    llm_queue: list[tuple[int, str]]
    norms: dict[int, str]
    cutoff: tuple[str, int]
    categories: dict[int, str]
    tags: dict[int, str]
    examples: list[ExampleRule]


def load_receipt_items(job: ReceiptJobRow) -> list[ReceiptItemRow]:
    with storage.connection() as conn:
        items = get_receipt_items(conn, job.receipt_id)
        if not items and not job.used_journal_fallback:
            raise RuntimeError(
                f"receipt_id={job.receipt_id}: no items after parsing — parse error",
            )
        return items


def _run_rules_pass(
    conn: sqlite3.Connection,
    items: list[ReceiptItemRow],
    chain_id: int | None,
) -> tuple[dict[int, RuleHit], list[tuple[int, str]], dict[int, str]]:
    """Classify items by rules; return (rule_hits, llm_queue, norms) for remaining items."""
    rule_hits: dict[int, RuleHit] = {}
    llm_queue: list[tuple[int, str]] = []
    norms: dict[int, str] = {}
    for item in items:
        norm = normalize_item_name(item.name_raw)
        norms[item.id] = norm
        rule = classify_by_rules(conn, chain_id, norm)
        if rule and rule.confidence_level > 1:
            rule_hits[item.id] = rule
        else:
            llm_queue.append((item.id, norm))
    return rule_hits, llm_queue, norms


def _read_journal_reconciliation(
    conn: sqlite3.Connection,
    job: ReceiptJobRow,
) -> JournalReconciliation:
    if not job.used_journal_fallback:
        return JournalReconciliation()
    totals = conn.execute(
        """
        SELECT r.total_amount, COALESCE(SUM(ri.total_price), 0)
          FROM receipts r LEFT JOIN receipt_items ri ON ri.receipt_id = r.id
         WHERE r.id = ?
         GROUP BY r.id
        """,
        [job.receipt_id],
    ).fetchone()
    return JournalReconciliation() if totals is None else reconcile_journal(*totals)


def prepare_batch(
    job: ReceiptJobRow,
    items: list[ReceiptItemRow],
    chain_id: int | None,
) -> PreparedBatch:
    with storage.connection() as conn:
        conn.execute("BEGIN")
        cutoff_id = conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM classification_reviews",
        ).fetchone()[0]
        cutoff = (feedback_time(), cutoff_id)
        reconciliation = _read_journal_reconciliation(conn, job)
        batch_items = [] if reconciliation.discard_items else items
        rule_hits, llm_queue, norms = _run_rules_pass(conn, batch_items, chain_id)
        categories = load_categories(conn)
        tags = load_tags(conn)
        names = [name for _, name in llm_queue]
        examples = select_examples(names, categories, conn=conn) if names else []
    return PreparedBatch(
        items=batch_items,
        needs_journal_correction=reconciliation.amount_original is not None,
        rule_hits=rule_hits,
        llm_queue=llm_queue,
        norms=norms,
        cutoff=cutoff,
        categories=categories,
        tags=tags,
        examples=examples,
    )


def load_top_fallback_categories(n: int) -> list[int]:
    """Return top-n category IDs by recent usage, padded with visible categories."""
    with storage.connection() as conn:
        visible_count = conn.execute(
            f"SELECT COUNT(*) AS visible_count FROM categories c"  # noqa: S608
            f" WHERE {VISIBLE_CATEGORY_PREDICATE}",
        ).fetchone()["visible_count"]
        minimum_visible = min(n, 5)
        if visible_count < minimum_visible:
            raise InsufficientCategoriesError(
                f"only {visible_count} visible categories — need at least {minimum_visible}",
            )

        rows = conn.execute(
            f"""
            SELECT e.category_id, COUNT(*) AS cnt
              FROM expenses e
              JOIN categories c ON c.id = e.category_id
             WHERE local_day(e.datetime) >= date(?, '-3 months')
               AND {VISIBLE_CATEGORY_PREDICATE}
             GROUP BY e.category_id
             ORDER BY cnt DESC, e.category_id
             LIMIT ?
            """,  # noqa: S608
            [local_today(), n],
        ).fetchall()
        result = [int(r["category_id"]) for r in rows]

        if len(result) < n:
            if result:
                placeholders = ",".join("?" * len(result))
                not_in_clause = f"AND c.id NOT IN ({placeholders})"
                pad_params: list = [*result, n - len(result)]
            else:
                not_in_clause = ""
                pad_params = [n - len(result)]
            pad_rows = conn.execute(
                f"""
                SELECT c.id FROM categories c
                 WHERE {VISIBLE_CATEGORY_PREDICATE}
                   {not_in_clause}
                 ORDER BY c.id
                 LIMIT ?
                """,  # noqa: S608
                pad_params,
            ).fetchall()
            result.extend(int(r["id"]) for r in pad_rows)

    return result
