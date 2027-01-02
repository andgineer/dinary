"""Income sheet logging: drain income_logging_jobs to the 'Income' worksheet.

Writes one row per calendar month to a worksheet named "Income" in the
same logging spreadsheet.  Column layout:
  A = First day of month (YYYY-MM-DD, USER_ENTERED date)
  B = App-currency amount
  C = EUR approximation formula =IF(D{r}="";"";B{r}/D{r})
  D = Manual rate (set-if-missing)
  E = Month number 1-12 (literal)
  F = Idempotency marker "{year}-{month}"
"""

import dataclasses
import logging
import sqlite3
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import gspread
from gspread.utils import ValueInputOption

from dinary.adapters.rates.service import get_rate
from dinary.adapters.sheets_client import get_sheet
from dinary.background.sheet_logging.backoff import Backoff, is_transient
from dinary.background.sheet_logging.sheet_logging import get_logging_spreadsheet_id
from dinary.config import settings
from dinary.db import storage
from dinary.db.income import get_income_month_split
from dinary.db.storage import best_effort_rollback, default_claim_stale_timeout
from dinary.sheets.sheet_layout import INCOME_TAB_HEADER, INCOME_TAB_TITLE
from dinary.sheets.sheets import fetch_row_years

logger = logging.getLogger(__name__)

_backoff = Backoff("Income export")

_INC_COL_DATE = 1
_INC_COL_AMOUNT = 2
_INC_COL_RATE = 4
_INC_COL_MONTH = 5
_INC_COL_MARKER = 6

_INCOME_HEADER_ROWS = 1


# ---------------------------------------------------------------------------
# Income logging jobs queue helpers
# ---------------------------------------------------------------------------


def _list_income_jobs(con: sqlite3.Connection) -> list[tuple[int, int]]:
    rows = con.execute(
        "SELECT year, month FROM income_logging_jobs"
        " WHERE status = 'pending' OR (status = 'in_progress' AND claimed_at < ?)"
        " ORDER BY year DESC, month DESC",
        [datetime.now() - default_claim_stale_timeout()],
    ).fetchall()
    return [(int(r[0]), int(r[1])) for r in rows]


@dataclasses.dataclass(frozen=True, slots=True)
class _ClaimedMonth:
    """Re-enqueueing a month resets ``claimed_at``, so a claim taken before an edit
    no longer owns the row."""

    year: int
    month: int
    claimed_at: datetime


def _claim_income_job(con: sqlite3.Connection, year: int, month: int) -> _ClaimedMonth | None:
    now = datetime.now()
    try:
        con.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        return None
    try:
        claimed = con.execute(
            "UPDATE income_logging_jobs SET status = 'in_progress', claimed_at = ?"
            " WHERE year = ? AND month = ?"
            " AND (status = 'pending' OR (status = 'in_progress' AND claimed_at < ?))"
            " RETURNING year",
            [now, year, month, now - default_claim_stale_timeout()],
        ).fetchall()
        con.execute("COMMIT")
    except Exception:
        best_effort_rollback(con, context=f"_claim_income_job({year}, {month}) generic error")
        raise
    return _ClaimedMonth(year, month, now) if claimed else None


def _clear_income_job(con: sqlite3.Connection, job: _ClaimedMonth) -> None:
    con.execute(
        "DELETE FROM income_logging_jobs"
        " WHERE year = ? AND month = ? AND status = 'in_progress' AND claimed_at = ?",
        [job.year, job.month, job.claimed_at],
    )


def _release_income_job(con: sqlite3.Connection, job: _ClaimedMonth) -> None:
    con.execute(
        "UPDATE income_logging_jobs SET status = 'pending', claimed_at = NULL"
        " WHERE year = ? AND month = ? AND status = 'in_progress' AND claimed_at = ?",
        [job.year, job.month, job.claimed_at],
    )


def _poison_income_job(con: sqlite3.Connection, job: _ClaimedMonth, error: str) -> bool:
    """Returns False when the month was re-enqueued since the claim and stays pending."""
    cursor = con.execute(
        "UPDATE income_logging_jobs SET status = 'poisoned', last_error = ?"
        " WHERE year = ? AND month = ? AND status = 'in_progress' AND claimed_at = ?",
        [error, job.year, job.month, job.claimed_at],
    )
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# Income worksheet helpers
# ---------------------------------------------------------------------------


def _get_or_create_income_worksheet(ss: gspread.Spreadsheet) -> gspread.Worksheet:
    for ws in ss.worksheets():
        if ws.title == INCOME_TAB_TITLE:
            return ws
    ws = ss.add_worksheet(title=INCOME_TAB_TITLE, rows=200, cols=10)
    ws.batch_update(
        [{"range": "A1:F1", "values": [INCOME_TAB_HEADER]}],
        value_input_option=ValueInputOption.user_entered,
    )
    return ws


def _find_income_row(
    all_values: list[list[str]],
    years_by_row: list[int | None],
    target_year: int,
    target_month: int,
) -> int | None:
    for i, row in enumerate(all_values[_INCOME_HEADER_ROWS:], start=_INCOME_HEADER_ROWS + 1):
        col_month = row[_INC_COL_MONTH - 1].strip() if len(row) >= _INC_COL_MONTH else ""
        if col_month != str(target_month):
            continue
        row_year = years_by_row[i - 1] if i - 1 < len(years_by_row) else None
        if row_year is None or row_year == target_year:
            return i
    return None


def _to_app_currency(
    con: sqlite3.Connection,
    entered_in_app: Decimal,
    other: Decimal,
    for_date: date,
) -> tuple[float, float | None] | None:
    """Returns (amount, month's rate if any), or None when that rate is unavailable. The rate is
    needed even when nothing is converted: the EUR column divides by it."""
    accounting = settings.accounting_currency.upper()
    app = settings.app_currency.upper()
    if accounting == app:
        return float((entered_in_app + other).quantize(Decimal("0.01"))), None
    try:
        rate = get_rate(con, for_date, accounting, app)
    except (ValueError, OSError):
        return None
    return float((entered_in_app + other * rate).quantize(Decimal("0.01"))), float(rate)


def _write_row_to_worksheet(
    ws: gspread.Worksheet,
    all_values: list[list[str]],
    years_by_row: list[int | None],
    year: int,
    month: int,
    app_amount: float,
    marker: str,
    rate: float | None,
) -> str:
    """Find target row and write income. Returns 'appended', 'updated', or 'skipped'."""
    target_row = _find_income_row(all_values, years_by_row, year, month)
    if target_row is not None:
        row_data = all_values[target_row - 1]
        existing_marker = (
            row_data[_INC_COL_MARKER - 1].strip() if len(row_data) >= _INC_COL_MARKER else ""
        )
        existing_b = (
            row_data[_INC_COL_AMOUNT - 1].strip() if len(row_data) >= _INC_COL_AMOUNT else ""
        )
        try:
            amounts_match = abs(float(existing_b) - app_amount) < 0.005 if existing_b else False
        except ValueError:
            amounts_match = False
        if existing_marker == marker and amounts_match:
            return "skipped"
        r = target_row
        existing_rate = (
            row_data[_INC_COL_RATE - 1].strip() if len(row_data) >= _INC_COL_RATE else ""
        )
        updates: list[dict[str, Any]] = [
            {"range": f"B{r}", "values": [[app_amount]]},
            {"range": f"F{r}", "values": [[marker]]},
        ]
        if not existing_rate and rate is not None:
            updates.append({"range": f"D{r}", "values": [[rate]]})
        ws.batch_update(updates, value_input_option=ValueInputOption.user_entered)
        return "updated"

    r = len(all_values) + 1
    date_str = date(year, month, 1).strftime("%Y-%m-%d")
    ws.append_row(
        [
            date_str,
            app_amount,
            f'=IF(D{r}="";"";B{r}/D{r})',
            "" if rate is None else rate,
            month,
            marker,
        ],
        value_input_option=ValueInputOption.user_entered,
    )
    return "appended"


def _export_month(job: _ClaimedMonth, *, spreadsheet_id: str) -> str:
    """Returns 'appended', 'updated', 'skipped', 'orphan' or 'failed' (no rate yet)."""
    year, month = job.year, job.month
    with storage.connection() as con:
        split = get_income_month_split(con, year, month, settings.app_currency)
        if split is None:
            logger.warning("Income job (%d, %d) has no income rows; clearing", year, month)
            _clear_income_job(con, job)
            return "orphan"
        converted = _to_app_currency(con, *split, date(year, month, 1))
        if converted is None:
            logger.warning(
                "Skip income export for (%d, %d): no exchange rate; will retry on next sweep",
                year,
                month,
            )
            _release_income_job(con, job)
            return "failed"

    app_amount, used_rate = converted
    ws = _get_or_create_income_worksheet(get_sheet(spreadsheet_id))
    all_values = ws.get_all_values()
    years_by_row = fetch_row_years(ws, len(all_values))
    result = _write_row_to_worksheet(
        ws,
        all_values,
        years_by_row,
        year,
        month,
        app_amount,
        f"{year}-{month}",
        used_rate,
    )

    if result == "skipped":
        logger.info("Income (%d, %d) already logged; skipping", year, month)
    else:
        logger.info("Income (%d, %d) %s to sheet", year, month, result)
    with storage.connection() as con:
        _clear_income_job(con, job)
    return result


# ---------------------------------------------------------------------------
# Public drain entry point
# ---------------------------------------------------------------------------


def drain_income_pending() -> dict:
    """Drain income_logging_jobs; returns a summary dict."""
    spreadsheet_id = get_logging_spreadsheet_id()
    if spreadsheet_id is None:
        return {"disabled": True}

    if _backoff.is_active():
        return {"backoff_active": True}

    summary: dict = {
        "attempted": 0,
        "appended": 0,
        "updated": 0,
        "skipped": 0,
        "orphan": 0,
        "failed": 0,
        "poisoned": 0,
    }

    with storage.connection() as con:
        jobs = _list_income_jobs(con)

    if not jobs:
        _backoff.reset()
        return summary

    for year, month in jobs:
        summary["attempted"] += 1
        with storage.connection() as con:
            job = _claim_income_job(con, year, month)
        if job is None:
            summary["skipped"] += 1
            continue
        try:
            outcome = _export_month(job, spreadsheet_id=spreadsheet_id)
        except Exception as exc:
            logger.exception("Error draining income (%d, %d)", year, month)
            if is_transient(exc):
                _backoff.activate()
                with storage.connection() as con:
                    _release_income_job(con, job)
                summary["failed"] += 1
                return summary
            with storage.connection() as con:
                poisoned = _poison_income_job(con, job, f"{type(exc).__name__}: {exc}")
            outcome = "poisoned" if poisoned else "failed"
        summary[outcome] += 1

    _backoff.reset()
    return summary
