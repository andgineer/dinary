"""Committed classification observations and explicit category decisions."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from dinary.config import settings


@dataclass(frozen=True, slots=True)
class Prediction:
    item_id: int
    expense_id: int
    rule_id: int | None
    chain_id: int | None
    product: str
    source: Literal["inference", "exact", "fallback"]
    category_id: int
    alternatives_json: str
    confidence: int


@dataclass(frozen=True, slots=True)
class Decision:
    chosen_category_id: int
    action: Literal["approve", "bulk", "correct", "expense_edit"]
    scope: str
    target: Literal["rule", "expense"] = "rule"


def feedback_time() -> str:
    return datetime.now(ZoneInfo(settings.user_timezone)).isoformat()


def record_batch(
    con: sqlite3.Connection,
    receipt: tuple[int, int | None],
    cutoff: tuple[str, int],
    inputs: dict,
    model: tuple[str | None, str | None],
) -> int:
    cursor = con.execute(
        """
        INSERT INTO classification_batches
            (receipt_id, store_id, selected_at, review_cutoff_id, decided_at, inputs_json,
             model_name, call_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [*receipt, *cutoff, feedback_time(), json.dumps(inputs, ensure_ascii=False), *model],
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def record_prediction(con: sqlite3.Connection, batch_id: int, prediction: Prediction) -> None:
    cursor = con.execute(
        """
        INSERT INTO classification_predictions
            (batch_id, item_id, classified_item_id, expense_id, rule_id, chain_id, product, source,
             category_id, alternatives_json, confidence)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            batch_id,
            prediction.item_id,
            prediction.item_id,
            prediction.expense_id,
            prediction.rule_id,
            prediction.chain_id,
            prediction.product,
            prediction.source,
            prediction.category_id,
            prediction.alternatives_json,
            prediction.confidence,
        ],
    )

    if prediction.rule_id is not None and prediction.source != "exact":
        con.execute(
            """
            INSERT INTO classification_rule_origins (rule_id, prediction_id)
            VALUES (?, ?)
            ON CONFLICT(rule_id) DO UPDATE SET prediction_id = excluded.prediction_id
            """,
            [prediction.rule_id, cursor.lastrowid],
        )


def record_rule_decision(con: sqlite3.Connection, rule_id: int, decision: Decision) -> None:
    # The rule feed edits the current rule. A later exact hit did not write the rule.
    con.execute(
        """
        INSERT INTO classification_reviews
            (receipt_id, prediction_id, rule_id, chain_id, product, previous_category_id,
             chosen_category_id, reviewed_at, action, scope, target)
        SELECT COALESCE(b.receipt_id, (
                   SELECT e.receipt_id FROM expenses e WHERE e.rule_id = r.id
                   ORDER BY e.id DESC LIMIT 1
               )),
               p.id, r.id, r.chain_id, r.item_name_normalized, r.category_id,
               ?, ?, ?, ?, ?
          FROM classification_rules r
          LEFT JOIN classification_rule_origins o ON o.rule_id = r.id
          LEFT JOIN classification_predictions p ON p.id = o.prediction_id
          LEFT JOIN classification_batches b ON b.id = p.batch_id
         WHERE r.id = ?
        """,
        [
            decision.chosen_category_id,
            feedback_time(),
            decision.action,
            decision.scope,
            decision.target,
            rule_id,
        ],
    )


def record_expense_decisions(
    con: sqlite3.Connection,
    expense_id: int,
    decision: Decision,
    *,
    match_rule_by_name: bool = False,
) -> dict[str, int]:
    # Group legacy or duplicate receipt lines by product. Use the prediction for the edited
    # expense even if the rule has since been updated by classification on another receipt.
    cursor = con.execute(
        """
        INSERT INTO classification_reviews
            (receipt_id, prediction_id, rule_id, chain_id, product, previous_category_id,
             chosen_category_id, reviewed_at, action, scope, target)
        SELECT e.receipt_id, MAX(p.id), r.id,
               CASE WHEN ? = 'rule' AND r.id IS NOT NULL THEN r.chain_id ELSE s.chain_id END,
               ri.name_normalized,
               CASE WHEN ? = 'rule' THEN COALESCE(r.category_id, e.category_id)
                    ELSE e.category_id END,
               ?, ?, ?, ?, ?
          FROM expenses e
          JOIN receipt_items ri ON ri.expense_id = e.id AND ri.receipt_id = e.receipt_id
          LEFT JOIN stores s ON s.id = e.store_id
          LEFT JOIN classification_predictions p ON p.expense_id = e.id AND p.item_id = ri.id
          LEFT JOIN classification_rules r ON r.id = CASE WHEN ? THEN (
              SELECT id FROM classification_rules
               WHERE chain_id IS s.chain_id AND item_name_normalized = ri.name_normalized
               LIMIT 1
          ) ELSE e.rule_id END
         WHERE e.id = ? AND ri.name_normalized <> ''
         GROUP BY ri.name_normalized, r.id
        RETURNING product, id, rule_id
        """,
        [
            decision.target,
            decision.target,
            decision.chosen_category_id,
            feedback_time(),
            decision.action,
            decision.scope,
            decision.target,
            match_rule_by_name,
            expense_id,
        ],
    )
    return {
        name: review_id
        for name, review_id, rule_id in cursor
        if match_rule_by_name and rule_id is None
    }
