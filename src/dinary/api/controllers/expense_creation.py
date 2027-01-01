"""Validate and store a manually entered expense."""

import sqlite3
from datetime import datetime
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, Field

from dinary.adapters.rates.service import convert_to_accounting_amount
from dinary.api.controllers.catalog import (
    FrequentCategory,
    frequent_categories_sync,
    most_used_category_per_group,
    most_used_group,
)
from dinary.api.http_errors import value_error_as_422
from dinary.config import settings
from dinary.db.catalog import activate_category, get_catalog_version
from dinary.db.event_tags import resolve_effective_tag_ids
from dinary.db.expenses import (
    ExpensePayload,
    describe_expense_conflict,
    insert_expense,
    lookup_existing_expense,
)


class ExpenseRequest(BaseModel):
    client_expense_id: str = Field(min_length=1)
    amount: Decimal = Field(gt=Decimal(0))
    currency: str | None = None
    category_id: int
    event_id: int | None = None
    tag_ids: list[int] = Field(default_factory=list)
    comment: str | None = None
    expense_datetime: datetime


class ExpenseResponse(BaseModel):
    status: Literal["ok", "duplicate"]
    month: str
    category_id: int
    amount_original: Decimal
    currency_original: str
    catalog_version: int
    default_group_id: int | None = None
    default_category_ids: dict[str, int] = Field(default_factory=dict)
    frequent_categories: list[FrequentCategory] = Field(default_factory=list)


def create_expense_sync(req: ExpenseRequest, con: sqlite3.Connection) -> ExpenseResponse:
    currency = req.currency or settings.app_currency

    _resolve_category_for_write(con, req)
    _validate_event(con, req)
    _validate_tags(con, req)

    expense_dt = _on_sent_day(req.expense_datetime, ZoneInfo(settings.user_timezone))

    with value_error_as_422():
        amount_acc = convert_to_accounting_amount(con, req.amount, currency, expense_dt.date())

    effective_tag_ids = resolve_effective_tag_ids(con, req.tag_ids, req.event_id)

    payload = ExpensePayload(
        client_expense_id=req.client_expense_id,
        expense_datetime=expense_dt,
        amount=float(amount_acc),
        amount_original=float(req.amount),
        currency_original=currency,
        category_id=req.category_id,
        event_id=req.event_id,
        comment=req.comment or "",
        tag_ids=effective_tag_ids,
    )
    with value_error_as_422():
        result = insert_expense(con, payload, enqueue_logging=settings.sheet_logging_enabled)

    if result == "conflict":
        diff = describe_expense_conflict(con, payload)
        detail = f"client_expense_id {req.client_expense_id!r} already exists with different data"
        if diff:
            detail = f"{detail}: {diff}"
        raise HTTPException(status_code=409, detail=detail)

    catalog_version = get_catalog_version(con)
    default_group_id = most_used_group(con)
    category_defaults = most_used_category_per_group(con)
    freq_cats = frequent_categories_sync(con)

    return ExpenseResponse(
        status="ok" if result == "created" else "duplicate",
        month=expense_dt.strftime("%Y-%m"),
        category_id=req.category_id,
        amount_original=req.amount,
        currency_original=currency,
        catalog_version=catalog_version,
        default_group_id=default_group_id,
        default_category_ids={str(k): v for k, v in category_defaults.items()},
        frequent_categories=freq_cats,
    )


def _on_sent_day(sent: datetime, timezone: ZoneInfo) -> datetime:
    """The moment in the user's timezone, or the sent clock time when that is another day."""
    converted = sent.astimezone(timezone)
    return converted if converted.date() == sent.date() else sent.replace(tzinfo=timezone)


def _is_replay(con: sqlite3.Connection, client_expense_id: str) -> bool:
    return lookup_existing_expense(client_expense_id, con=con) is not None


def _resolve_category_for_write(con: sqlite3.Connection, req: ExpenseRequest) -> None:
    row = con.execute(
        "SELECT code, is_active, is_hidden, is_retired FROM categories WHERE id = ?",
        [req.category_id],
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=422, detail=f"Unknown category_id: {req.category_id}")
    if row["is_retired"]:
        if _is_replay(con, req.client_expense_id):
            return
        raise HTTPException(status_code=422, detail=f"Retired category_id: {req.category_id}")
    if row["is_hidden"]:
        if _is_replay(con, req.client_expense_id):
            return
        raise HTTPException(status_code=422, detail=f"Hidden category_id: {req.category_id}")
    if not row["is_active"]:
        activate_category(con, row["code"])


def _validate_event(con: sqlite3.Connection, req: ExpenseRequest) -> None:
    if req.event_id is None:
        return
    row = con.execute("SELECT is_active FROM events WHERE id = ?", [req.event_id]).fetchone()
    if row is None:
        raise HTTPException(status_code=422, detail=f"Unknown event_id: {req.event_id}")
    if bool(row[0]):
        return
    if _is_replay(con, req.client_expense_id):
        return
    raise HTTPException(status_code=422, detail=f"Inactive event_id: {req.event_id}")


def _validate_tags(con: sqlite3.Connection, req: ExpenseRequest) -> None:
    if not req.tag_ids:
        return
    unique_ids = list({int(t) for t in req.tag_ids})
    placeholders = ",".join(["?"] * len(unique_ids))
    rows = con.execute(
        f"SELECT id, is_active FROM tags WHERE id IN ({placeholders})",  # noqa: S608
        unique_ids,
    ).fetchall()
    found = {int(r[0]): bool(r[1]) for r in rows}
    missing = [t for t in unique_ids if t not in found]
    if missing:
        raise HTTPException(status_code=422, detail=f"Unknown tag_ids: {missing}")
    inactive = [t for t in unique_ids if not found[t]]
    if not inactive:
        return
    if _is_replay(con, req.client_expense_id):
        return
    raise HTTPException(status_code=422, detail=f"Inactive tag_ids: {inactive}")
