"""Underscore prefix keeps pytest from collecting this as a test module."""

import json
import shutil
from datetime import date, datetime
from decimal import Decimal

import gspread
import pytest
import requests

from dinary.config import settings
from dinary.db import storage
from dinary.background.sheet_logging import row_batches, sheet_logging
from dinary.db.expenses import ExpensePayload, ExpenseRow, insert_expense

from _fake_worksheet import FakeWorksheet


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "dinary.db")
    monkeypatch.setattr(settings, "sheet_logging_spreadsheet", "test-spreadsheet-id")


@pytest.fixture(autouse=True)
def _reset_backoff():
    # Circuit breaker state is module-level; clear it between tests so
    # a prior "transient error" test doesn't stall the next drain with
    # ``{backoff_active: True}``.
    sheet_logging._backoff.reset()
    yield
    sheet_logging._backoff.reset()


@pytest.fixture
def worksheet(monkeypatch) -> FakeWorksheet:
    """The logging sheet, with the other network calls of a sweep stubbed out."""
    ws = FakeWorksheet()
    monkeypatch.setattr(sheet_logging, "get_sheet", lambda _id: ws.as_spreadsheet())
    monkeypatch.setattr(sheet_logging.sheet_mapping, "ensure_fresh", lambda: None)
    monkeypatch.setattr(row_batches, "get_rate", lambda *_args: Decimal("117.0"))
    monkeypatch.setattr(settings, "sheet_logging_drain_inter_row_delay_sec", 0)
    return ws


@pytest.fixture
def ledger(tmp_path, blank_db) -> None:
    """An empty ledger with the categories food (mapped to Food/Essentials) and cafe."""
    shutil.copy(blank_db, tmp_path / "dinary.db")
    execute("INSERT INTO category_groups (id, name, sort_order, is_active) VALUES (1, 'g', 1, 1)")
    execute("INSERT INTO categories (id, name, group_id, is_active) VALUES (1, 'food', 1, 1)")
    execute("INSERT INTO categories (id, name, group_id, is_active) VALUES (2, 'cafe', 1, 1)")
    execute(
        "INSERT INTO sheet_mapping (row_order, category_id, sheet_category, sheet_group)"
        " VALUES (1, 1, 'Food', 'Essentials'), (2, 2, 'Cafe', 'Essentials')",
    )


def execute(sql: str, params=()) -> list[tuple]:
    with storage.connection() as con:
        return [tuple(row) for row in con.execute(sql, params).fetchall()]


def add_expense(
    key: str | None,
    amount: str = "100",
    *,
    day: date = date(2026, 4, 14),
    category_id: int = 1,
    comment: str = "",
    currency: str = "RSD",
) -> int:
    """Insert an expense waiting for export; *amount* is also its accounting amount."""
    with storage.connection() as con:
        insert_expense(
            con,
            ExpensePayload(
                client_expense_id=key,
                expense_datetime=datetime(day.year, day.month, day.day, 10),
                amount=Decimal(amount),
                amount_original=Decimal(amount),
                currency_original=currency,
                category_id=category_id,
                comment=comment,
                tag_ids=[],
            ),
            enqueue_logging=True,
        )
    return int(execute("SELECT max(id) FROM expenses")[0][0])


def jobs() -> list[tuple]:
    """``(expense_id, status, claim_token)`` of everything still queued."""
    return execute(
        "SELECT expense_id, status, claim_token FROM sheet_logging_jobs ORDER BY expense_id",
    )


def _expense_row(
    *,
    amount: Decimal,
    amount_original: Decimal,
    currency_original: str,
) -> ExpenseRow:
    return ExpenseRow(
        id=1,
        client_expense_id="x",
        datetime=datetime(2026, 4, 14, 10),
        amount=amount,
        amount_original=amount_original,
        currency_original=currency_original,
        category_id=1,
        event_id=None,
        comment=None,
        sheet_category=None,
        sheet_group=None,
    )


def api_error(status_code: int, body: dict) -> gspread.exceptions.APIError:
    response = requests.Response()
    response.status_code = status_code
    response._content = json.dumps(body).encode()
    return gspread.exceptions.APIError(response)


__all__ = [
    "_expense_row",
    "_reset_backoff",
    "add_expense",
    "api_error",
    "data_dir",
    "execute",
    "jobs",
    "ledger",
    "worksheet",
]
