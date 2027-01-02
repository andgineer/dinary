"""Optional sheet logging: add queued expenses to Google Sheets, one write per row.

Enabled when ``DINARY_SHEET_LOGGING_SPREADSHEET`` is set. Disabled
(silent no-op) when empty. Single writer: periodic ``drain_pending``.

Circuit breaker: transient Sheets errors halt the sweep with
exponential backoff (60s -> 30min cap). Permanent errors mark the jobs
of that row as ``poisoned`` and continue.
"""

import asyncio
import dataclasses
import enum
import functools
import logging
import sqlite3
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import date
from decimal import Decimal

import gspread

from dinary.adapters.sheets_client import get_sheet
from dinary.background.sheet_logging.backoff import Backoff, is_transient
from dinary.background.sheet_logging.logging_jobs import (
    claim_batch,
    clear_batch,
    delete_logging_job,
    has_logging_work,
    list_logging_jobs,
    poison_batch,
    poison_logging_job,
    reconcile_logging_jobs,
    release_batch_member,
)
from dinary.background.sheet_logging.row_batches import (
    RateLookup,
    RowContribution,
    RowKey,
    resolve_contribution,
    resolve_target,
)
from dinary.background.sheet_logging.sheets_write import (
    COL_MARKER,
    RowAddition,
    add_batch_to_row,
    ensure_category_row,
)
from dinary.config import settings, spreadsheet_id_from_setting
from dinary.db import storage
from dinary.sheets import sheet_mapping
from dinary.sheets.sheet_layout import create_layout_if_empty
from dinary.sheets.sheets import fetch_row_years

logger = logging.getLogger(__name__)

_backoff = Backoff("Expense export")

_layout_backoff = Backoff("Spreadsheet layout")
_layout_settled = threading.Event()
_layout_lock = threading.Lock()

# Wake-up channel: the lifespan drain loop registers an asyncio.Event
# and its loop reference at startup; producers (e.g. POST /api/expenses)
# call `notify_new_work` after committing a fresh ledger row so the
# drain runs immediately instead of waiting for the next periodic tick.
# The periodic timer stays as the canonical fallback for process
# restarts and for crash-recovery of claims left by a previous worker.
_wake_event: asyncio.Event | None = None
_wake_loop: asyncio.AbstractEventLoop | None = None


def get_logging_spreadsheet_id() -> str | None:
    return spreadsheet_id_from_setting(settings.sheet_logging_spreadsheet)


def register_wake_channel(
    event: asyncio.Event,
    loop: asyncio.AbstractEventLoop,
) -> None:
    """On shutdown the drain loop calls `clear_wake_channel` so stale
    `notify_new_work` calls from a parallel test can't touch a closed loop."""
    global _wake_event, _wake_loop  # noqa: PLW0603
    _wake_event = event
    _wake_loop = loop


def clear_wake_channel() -> None:
    """Detach the wake-up channel (lifespan shutdown / tests teardown)."""
    global _wake_event, _wake_loop  # noqa: PLW0603
    _wake_event = None
    _wake_loop = None


def notify_new_work() -> None:
    """Thread-safe: callable from the event loop, a `to_thread` worker, or sync
    context. Silent no-op if no drain loop registered — the periodic timer remains
    the canonical wakeup source, so a missed notify never loses work."""
    ev = _wake_event
    loop = _wake_loop
    if ev is None or loop is None or loop.is_closed():
        return
    try:
        loop.call_soon_threadsafe(ev.set)
    except RuntimeError:
        # Loop finished between the `is_closed` check and the schedule
        # call. Dropping the notify is safe: the next lifespan startup
        # will sweep any enqueued jobs on its first iteration.
        return


def prepare_spreadsheet() -> bool:
    """Create the layout of an empty spreadsheet, until that is settled once per process.

    Returns whether the exports may write: after a transient failure they have to wait,
    because the first exported row would make the spreadsheet count as non-empty.
    """
    spreadsheet_id = get_logging_spreadsheet_id()
    if spreadsheet_id is None or _layout_settled.is_set():
        return True
    # A startup attempt that timed out keeps running in its thread; wait for its outcome.
    with _layout_lock:
        if _layout_settled.is_set():
            return True
        if _layout_backoff.is_active():
            return False
        try:
            create_layout_if_empty(get_sheet(spreadsheet_id))
        except Exception as exc:
            logger.exception("Could not check or create the spreadsheet layout; will retry")
            if is_transient(exc):
                _layout_backoff.activate()
                return False
            return True
        _layout_settled.set()
        return True


class DrainResult(enum.Enum):
    APPENDED = "appended"
    ALREADY_LOGGED = "already_logged"
    FAILED = "failed"
    NOOP_ORPHAN = "noop_orphan"
    POISONED = "poisoned"


@dataclasses.dataclass(slots=True)
class _SheetView:
    """Grid snapshot shared by every row of one sweep. The drain is the sheet's only
    writer, so the snapshot only goes stale on a manual edit mid-sweep."""

    ws: gspread.Worksheet
    all_values: list[list[str]]
    years_by_row: list[int | None]

    def markers(self) -> set[str]:
        column = COL_MARKER - 1
        cells = (row[column].strip() for row in self.all_values if len(row) > column)
        return {cell for cell in cells if cell}


def _open_sheet_view(spreadsheet_id: str) -> _SheetView:
    ws = get_sheet(spreadsheet_id).sheet1
    all_values = ws.get_all_values()
    return _SheetView(
        ws=ws,
        all_values=all_values,
        years_by_row=fetch_row_years(ws, len(all_values)),
    )


@dataclasses.dataclass(slots=True)
class _Sweep:
    spreadsheet_id: str
    summary: dict
    view: _SheetView | None = None
    rates: RateLookup = dataclasses.field(default_factory=RateLookup)
    rows_tried: int = 0
    pause_due: bool = False
    # A row without a readable date matches every year, so two row keys can share it.
    undated_rows_tried: set[tuple[int, str, str]] = dataclasses.field(default_factory=set)

    def count(self, outcome: DrainResult, expenses: int = 1) -> None:
        self.summary["attempted"] += expenses
        self.summary[outcome.value] += expenses


def _new_drain_summary() -> dict:
    return {
        "attempted": 0,
        "appended": 0,
        "already_logged": 0,
        "failed": 0,
        "noop_orphan": 0,
        "poisoned": 0,
        "rows_written": 0,
        "cap_reached": False,
    }


def _open_view(sweep: _Sweep) -> _SheetView | None:
    """Returns None when the sweep cannot go on; the backoff is armed if it was transient."""
    try:
        sweep.view = _open_sheet_view(sweep.spreadsheet_id)
    except Exception as exc:
        logger.exception("Failed to open the logging sheet; stopping the sweep")
        if is_transient(exc):
            _backoff.activate()
        sweep.summary["failed"] += 1
        return None
    return sweep.view


# ---------------------------------------------------------------------------
# Grouping
# ---------------------------------------------------------------------------


def _resolve_or_settle[T](
    con: sqlite3.Connection,
    expense_id: int,
    resolve: Callable[[sqlite3.Connection, int], T | None],
    outcomes: Counter[DrainResult],
) -> T | None:
    """Settle the job when there is nothing to export: no expense, or one that cannot be."""
    try:
        resolved = resolve(con, expense_id)
    except sqlite3.Error:
        raise
    except Exception as exc:
        logger.exception("Expense pk=%d cannot be exported; poisoning", expense_id)
        poison_logging_job(con, expense_id, f"{type(exc).__name__}: {exc}")
        outcomes[DrainResult.POISONED] += 1
        return None
    if resolved is None:
        logger.warning("Queue row for missing expense pk=%d; clearing", expense_id)
        delete_logging_job(con, expense_id)
        outcomes[DrainResult.NOOP_ORPHAN] += 1
    return resolved


def _group_by_row(con: sqlite3.Connection, sweep: _Sweep) -> dict[RowKey, list[int]]:
    """Jobs come ordered by expense ID, which orders both the groups and their members."""
    groups: dict[RowKey, list[int]] = {}
    outcomes: Counter[DrainResult] = Counter()
    for expense_id in list_logging_jobs(con):
        try:
            target = _resolve_or_settle(con, expense_id, resolve_target, outcomes)
        except sqlite3.Error:
            logger.exception("Database error resolving expense pk=%d", expense_id)
            outcomes[DrainResult.FAILED] += 1
            continue
        if target is not None:
            groups.setdefault(target.key, []).append(expense_id)
    for outcome, expenses in outcomes.items():
        sweep.count(outcome, expenses)
    return groups


# ---------------------------------------------------------------------------
# One row
# ---------------------------------------------------------------------------


@dataclasses.dataclass(slots=True)
class _Batch:
    batch_id: str
    key: RowKey
    amount: Decimal = Decimal(0)
    comments: list[str] = dataclasses.field(default_factory=list)
    rate: Decimal | None = None
    first_day: date | None = None
    size: int = 0
    outcomes: Counter[DrainResult] = dataclasses.field(default_factory=Counter)

    def add(self, contribution: RowContribution, amount: Decimal) -> None:
        self.size += 1
        self.amount += amount
        self.comments.append(contribution.comment)
        if self.first_day is None:
            self.first_day = contribution.day
        if self.rate is None:
            self.rate = contribution.rate


def _claim_row_batch(key: RowKey, expense_ids: list[int], rates: RateLookup) -> _Batch:
    """Re-reads every expense after the claim: it may have been edited since grouping."""
    batch = _Batch(batch_id=str(uuid.uuid4()), key=key)
    resolve = functools.partial(resolve_contribution, rates=rates)
    with storage.connection() as con:
        for expense_id in claim_batch(con, batch.batch_id, expense_ids):
            contribution = _resolve_or_settle(con, expense_id, resolve, batch.outcomes)
            if contribution is None:
                continue
            if contribution.key != key:
                release_batch_member(con, batch.batch_id, expense_id)
            elif contribution.amount is None:
                release_batch_member(con, batch.batch_id, expense_id)
                batch.outcomes[DrainResult.FAILED] += 1
            else:
                batch.add(contribution, contribution.amount)
    return batch


def _ensure_row(sweep: _Sweep, view: _SheetView, batch: _Batch, day: date) -> int:
    key = batch.key
    try:
        sheet_row, all_values = ensure_category_row(
            view.ws,
            view.all_values,
            key.month,
            key.sheet_category,
            key.sheet_group,
            day,
            years_by_row=view.years_by_row,
            rate=batch.rate,
        )
    except Exception:
        # A half-done insertion has shifted the rows below it.
        sweep.view = None
        raise
    if all_values is not view.all_values:
        at = sheet_row - 1
        view.years_by_row = [*view.years_by_row[:at], key.year, *view.years_by_row[at:]]
        view.all_values = all_values
        if len(all_values) != len(view.years_by_row):
            sweep.view = None
    return sheet_row


def _write_batch(sweep: _Sweep, view: _SheetView, batch: _Batch, day: date) -> None:
    key = batch.key
    sheet_row = _ensure_row(sweep, view, batch, day)
    if view.years_by_row[sheet_row - 1] is None:
        sweep.undated_rows_tried.add((key.month, key.sheet_category, key.sheet_group))
    add_batch_to_row(
        view.ws,
        sheet_row,
        batch_id=batch.batch_id,
        addition=RowAddition(amount=batch.amount, comments=batch.comments, rate=batch.rate),
    )
    logger.info(
        "Added %s for %s/%s in %d-%02d (%d expenses, batch %s)",
        batch.amount,
        key.sheet_category,
        key.sheet_group,
        key.year,
        key.month,
        batch.size,
        batch.batch_id,
    )


def _settle_failed_write(sweep: _Sweep, batch: _Batch, exc: Exception) -> bool:
    """Returns whether the sweep may go on. The batch ID stays on the jobs either way,
    because the write may have landed."""
    if is_transient(exc):
        _backoff.activate()
        sweep.count(DrainResult.FAILED, batch.size)
        return False
    try:
        with storage.connection() as con:
            poison_batch(con, batch.batch_id, f"{type(exc).__name__}: {exc}")
    except sqlite3.Error:
        logger.exception("Database error poisoning batch %s", batch.batch_id)
        sweep.count(DrainResult.FAILED, batch.size)
    else:
        sweep.count(DrainResult.POISONED, batch.size)
    return True


def _export_row(
    sweep: _Sweep,
    view: _SheetView,
    key: RowKey,
    expense_ids: list[int],
) -> bool:
    """Returns whether the sweep may go on."""
    try:
        batch = _claim_row_batch(key, expense_ids, sweep.rates)
    except sqlite3.Error:
        logger.exception("Database error preparing the batch for %s", key)
        sweep.count(DrainResult.FAILED, len(expense_ids))
        return True
    for outcome, expenses in batch.outcomes.items():
        sweep.count(outcome, expenses)
    if batch.first_day is None:
        return True

    sweep.rows_tried += 1
    sweep.pause_due = True
    try:
        _write_batch(sweep, view, batch, batch.first_day)
    except Exception as exc:
        logger.exception("Writing batch %s for %s failed", batch.batch_id, key)
        return _settle_failed_write(sweep, batch, exc)

    try:
        with storage.connection() as con:
            clear_batch(con, batch.batch_id)
    except sqlite3.Error:
        logger.exception("Batch %s is in the sheet but its jobs remain", batch.batch_id)
        sweep.count(DrainResult.FAILED, batch.size)
        return True
    sweep.summary["rows_written"] += 1
    sweep.count(DrainResult.APPENDED, batch.size)
    return True


# ---------------------------------------------------------------------------
# Periodic drain
# ---------------------------------------------------------------------------


def _pause_between_rows(sweep: _Sweep) -> None:
    """Pauses before the claim, so that a claimed expense is written without delay."""
    delay = settings.sheet_logging_drain_inter_row_delay_sec
    if sweep.pause_due and delay > 0:
        time.sleep(delay)
    sweep.pause_due = False


def _sweep_rows(sweep: _Sweep, groups: dict[RowKey, list[int]]) -> bool:
    """Returns False when the sweep was halted — the caller must not reset the backoff."""
    for key, expense_ids in groups.items():
        if sweep.rows_tried >= settings.sheet_logging_drain_max_attempts_per_iteration:
            sweep.summary["cap_reached"] = True
            return True
        if (key.month, key.sheet_category, key.sheet_group) in sweep.undated_rows_tried:
            # A second batch could overwrite the ID of one that is not settled yet.
            logger.info("Leaving %s for the next sweep: its row was already tried", key)
            continue
        view = sweep.view or _open_view(sweep)
        if view is None:
            return False
        _pause_between_rows(sweep)
        if not _export_row(sweep, view, key, expense_ids):
            return False
    return True


def drain_pending() -> dict:
    """Drain ``sheet_logging_jobs`` from the single ``dinary.db``."""
    spreadsheet_id = get_logging_spreadsheet_id()
    if spreadsheet_id is None:
        return {"disabled": True}

    if _backoff.is_active():
        return {"backoff_active": True}

    sweep = _Sweep(spreadsheet_id=spreadsheet_id, summary=_new_drain_summary())
    with storage.connection() as con:
        has_work = has_logging_work(con)
    if not has_work:
        _backoff.reset()
        return sweep.summary

    # Lazy sheet-mapping refresh: cheap modifiedTime check via Drive API;
    # only reparses the map tab when it actually changed.
    sheet_mapping.ensure_fresh()

    view = _open_view(sweep)
    if view is None:
        return sweep.summary

    with storage.connection() as con:
        sweep.count(DrainResult.ALREADY_LOGGED, reconcile_logging_jobs(con, view.markers()))
        groups = _group_by_row(con, sweep)

    if _sweep_rows(sweep, groups) and not sweep.summary["cap_reached"]:
        _backoff.reset()
    return sweep.summary
