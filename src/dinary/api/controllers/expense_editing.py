"""Edit and delete stored expenses."""

import dataclasses
import logging
import sqlite3
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, Field

from dinary.adapters.rates.service import convert_to_accounting_amount
from dinary.api.controllers.expense_corrections import (
    CategoryCorrectionRequest,
    CorrectionScope,
    apply_category_correction,
)
from dinary.api.controllers.rule_decisions import apply_rule_decision
from dinary.api.http_errors import value_error_as_422
from dinary.config import settings
from dinary.db.classification_feedback import Decision
from dinary.db.expenses import delete_expenses
from dinary.db.receipts import PENDING_CORRECTION_PREDICATE
from dinary.db.storage import transaction

logger = logging.getLogger(__name__)


class ExpenseEditRequest(BaseModel):
    category_id: int | None = None
    category_selected: bool = True
    tag_ids: list[int] = Field(default_factory=list)
    event_id: int | None = None
    clear_event: bool = False
    scope: CorrectionScope = CorrectionScope.single
    update_rule: bool = False
    amount_original: Decimal | None = None
    currency_original: str | None = None
    comment: str | None = None
    expense_date: date | None = None


@dataclasses.dataclass(frozen=True)
class _AmountUpdate:
    moved_datetime: datetime | None
    amount_original: Decimal
    currency_original: str
    amount: Decimal


def _plan_amount_update(
    con: sqlite3.Connection,
    expense_id: int,
    req: ExpenseEditRequest,
    receipt_id: int | None,
) -> _AmountUpdate | None:
    amount_changes = req.amount_original is not None and receipt_id is None
    if not amount_changes and req.expense_date is None:
        return None
    row = con.execute(
        "SELECT datetime, amount_original, currency_original FROM expenses WHERE id = ?",
        [expense_id],
    ).fetchone()
    stored = datetime.fromisoformat(str(row[0]))
    moved = None
    if req.expense_date is not None:
        timezone = stored.tzinfo and ZoneInfo(settings.user_timezone)
        moved = datetime.combine(req.expense_date, stored.time(), timezone)
    if req.amount_original is not None and amount_changes:
        amount_original = req.amount_original
        currency = req.currency_original or settings.app_currency
    else:
        amount_original = Decimal(str(row[1]))
        currency = str(row[2])
    with value_error_as_422():
        amount_acc = convert_to_accounting_amount(
            con,
            amount_original,
            currency,
            (moved or stored).date(),
        )
    return _AmountUpdate(moved, amount_original, currency, amount_acc)


def _apply_amount_update(con: sqlite3.Connection, expense_id: int, update: _AmountUpdate) -> None:
    if update.moved_datetime is not None:
        con.execute(
            "UPDATE expenses SET datetime = ? WHERE id = ?",
            [update.moved_datetime, expense_id],
        )
    con.execute(
        "UPDATE expenses SET amount_original = ?, currency_original = ?, amount = ? WHERE id = ?",
        [float(update.amount_original), update.currency_original, float(update.amount), expense_id],
    )


def delete_expense_sync(expense_id: int, con: sqlite3.Connection) -> None:
    """Delete a manual expense. Raises 404 if not found, 409 if receipt-backed."""
    with transaction(con):
        row = con.execute(
            "SELECT id, receipt_id FROM expenses WHERE id = ?",
            [expense_id],
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Expense not found")
        if row[1] is not None:
            raise HTTPException(
                status_code=409,
                detail="Receipt-backed expenses must be deleted via DELETE /api/receipts/:id",
            )
        delete_expenses(con, [expense_id])


def edit_expense_sync(
    expense_id: int,
    req: ExpenseEditRequest,
    con: sqlite3.Connection,
    pending_ratings: list[tuple[str, float]] | None = None,
) -> None:
    row = con.execute(
        "SELECT id, receipt_id FROM expenses WHERE id = ?",
        [expense_id],
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Expense not found")

    receipt_id = row[1]
    if req.expense_date is not None and receipt_id is not None:
        raise HTTPException(
            status_code=409,
            detail="Receipt-backed expenses keep the date of their receipt",
        )

    # Planned before any write: a missing rate must not leave the category correction committed.
    amount_update = _plan_amount_update(con, expense_id, req, receipt_id)

    with transaction(con):
        if _decides_category(con, expense_id, req):
            _apply_edit_category(con, expense_id, req, pending_ratings)
        if amount_update is not None:
            _apply_amount_update(con, expense_id, amount_update)
        _apply_expense_details(con, expense_id, req)

        if req.update_rule:
            _apply_rule_update(con, expense_id, req.category_id, req.tag_ids, pending_ratings)


def _apply_expense_details(
    con: sqlite3.Connection,
    expense_id: int,
    req: ExpenseEditRequest,
) -> None:
    if req.comment is not None:
        con.execute(
            "UPDATE expenses SET comment = ? WHERE id = ?",
            [req.comment, expense_id],
        )
    con.execute("DELETE FROM expense_tags WHERE expense_id = ?", [expense_id])
    for tag_id in req.tag_ids:
        con.execute(
            "INSERT OR IGNORE INTO expense_tags (expense_id, tag_id) VALUES (?, ?)",
            [expense_id, tag_id],
        )

    if req.clear_event:
        con.execute("UPDATE expenses SET event_id = NULL WHERE id = ?", [expense_id])
    elif req.event_id is not None:
        con.execute(
            "UPDATE expenses SET event_id = ? WHERE id = ?",
            [req.event_id, expense_id],
        )


def _decides_category(
    con: sqlite3.Connection,
    expense_id: int,
    req: ExpenseEditRequest,
) -> bool:
    if req.category_id is None:
        return False
    if req.category_selected or req.update_rule:
        return True
    pending = con.execute(
        f"SELECT 1 FROM expenses e WHERE e.id = ? AND {PENDING_CORRECTION_PREDICATE}",  # noqa: S608
        [expense_id],
    ).fetchone()
    return pending is not None


def _apply_edit_category(
    con: sqlite3.Connection,
    expense_id: int,
    req: ExpenseEditRequest,
    pending_ratings: list[tuple[str, float]] | None,
) -> None:
    assert req.category_id is not None
    decision = None
    if req.category_selected:
        linked_rule = (
            req.update_rule
            and con.execute(
                "SELECT 1 FROM expenses WHERE id = ? AND rule_id IS NOT NULL",
                [expense_id],
            ).fetchone()
            is not None
        )
        decision = Decision(
            req.category_id,
            "expense_edit",
            req.scope,
            "rule" if linked_rule else "expense",
        )
    apply_category_correction(
        con,
        expense_id,
        CategoryCorrectionRequest(category_id=req.category_id, scope=req.scope),
        req.update_rule,
        pending_ratings,
        decision,
    )


def _apply_rule_update(
    con: sqlite3.Connection,
    expense_id: int,
    category_id: int | None,
    tag_ids: list[int],
    pending_ratings: list[tuple[str, float]] | None = None,
) -> None:
    row = con.execute(
        "SELECT rule_id, category_id FROM expenses WHERE id = ?",
        [expense_id],
    ).fetchone()
    if row is None or row[0] is None:
        logger.error(
            "update_rule=True for expense_id=%s but rule_id is not set — skipping",
            expense_id,
        )
        return
    effective_category_id = category_id if category_id is not None else int(row[1])
    apply_rule_decision(con, int(row[0]), effective_category_id, tag_ids, pending_ratings)
