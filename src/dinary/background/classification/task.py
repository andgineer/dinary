"""Background task: drain receipt_classification_jobs queue.

See specs/reference/classification-pipeline.md.
"""

import asyncio
import contextlib
import logging
import sqlite3
from datetime import UTC, datetime, timedelta

import httpx
from llmbroker import AsyncBroker

from dinary.adapters.receipts.types import (
    ParserItemsPendingError,
    ParserNotIndexedError,
    ParserParseError,
    ParserRequestError,
)
from dinary.background.classification.batch import InsufficientCategoriesError
from dinary.background.classification.persist import RateMissingError
from dinary.background.classification.workflow import process_receipt
from dinary.config import settings
from dinary.db import storage
from dinary.db.receipts import ReceiptJobRow, claim_next_job, poison_job, release_job

logger = logging.getLogger(__name__)

_FIFTEEN_MINUTES = 900
_ITEMS_PENDING_RETRY_SEC = 15
_ONE_DAY = 86400
_DAILY_THRESHOLD = 100  # retry_count at which 15-min phase ends (~1 day elapsed)

_TRANSIENT_ERROR_REASONS: tuple[tuple[type[Exception], str], ...] = (
    (ParserItemsPendingError, "Waiting for receipt items from PURS"),
    (ParserNotIndexedError, "Waiting for receipt to appear in PURS"),
    (ParserRequestError, "Could not reach PURS — network issue"),
    (httpx.HTTPError, "Network error, retrying"),
    (ConnectionError, "AI classification service unavailable"),
    (RateMissingError, "Exchange rate not available yet"),
    (InsufficientCategoriesError, "Not enough categories configured"),
)


def _transient_error_reason(exc: Exception) -> str | None:
    if storage.is_lock_error(exc):
        return "Database is busy, retrying"
    for exc_type, reason in _TRANSIENT_ERROR_REASONS:
        if isinstance(exc, exc_type):
            return reason
    return None


def _describe_permanent_error(exc: Exception) -> str:
    if isinstance(exc, ParserParseError):
        return "Could not read receipt data from PURS"
    return f"Unexpected error: {exc}"


def _retry_delay(retry_count: int) -> int:
    # No ceiling: the schedule tops out at one day but never stops retrying (by design).
    if retry_count == 0:
        return 0
    if retry_count == 1:
        return 3
    if retry_count == 2:
        return 60
    if retry_count < _DAILY_THRESHOLD:
        return _FIFTEEN_MINUTES
    return _ONE_DAY


def _transient_retry_delay(exc: Exception, retry_count: int) -> int:
    if isinstance(exc, ParserItemsPendingError):
        return _ITEMS_PENDING_RETRY_SEC
    return _retry_delay(retry_count)


_wakeup_event: asyncio.Event | None = None
_wakeup_loop: asyncio.AbstractEventLoop | None = None


def _register_wake_channel(
    event: asyncio.Event,
    loop: asyncio.AbstractEventLoop,
) -> None:
    global _wakeup_event, _wakeup_loop  # noqa: PLW0603
    _wakeup_event = event
    _wakeup_loop = loop


def _clear_wake_channel() -> None:
    global _wakeup_event, _wakeup_loop  # noqa: PLW0603
    _wakeup_event = None
    _wakeup_loop = None


def notify_new_receipt() -> None:
    """Signal the drain loop that a new receipt is ready.

    Thread-safe: safe to call from the event loop thread, from an
    asyncio.to_thread worker, or from a regular sync context.
    """
    ev = _wakeup_event
    loop = _wakeup_loop
    if ev is None or loop is None or loop.is_closed():
        return
    try:
        loop.call_soon_threadsafe(ev.set)
    except RuntimeError:
        return


def _schedule_wakeup(delay_sec: float) -> None:
    """Schedule the drain loop to wake after delay_sec seconds."""
    # Multiple concurrent failures each register a timer; asyncio.Event.set() is idempotent.
    ev = _wakeup_event
    loop = _wakeup_loop
    if ev is None or loop is None or loop.is_closed():
        return
    try:
        loop.call_soon_threadsafe(lambda: loop.call_later(delay_sec, ev.set))
    except RuntimeError:
        return


async def receipt_classification_task(broker: AsyncBroker) -> None:
    event = asyncio.Event()
    loop = asyncio.get_running_loop()
    _register_wake_channel(event, loop)
    try:
        if not settings.receipt_classification_enabled:
            return
        logger.info("Receipt classification drain started")

        await _drain_all_pending(broker)  # pick up jobs surviving a restart

        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(event.wait(), timeout=300)
            event.clear()  # clear BEFORE drain so receipts arriving during drain re-set it
            await _drain_all_pending(broker)
    finally:
        _clear_wake_channel()


def _claim_all_pending() -> list[ReceiptJobRow]:
    jobs: list[ReceiptJobRow] = []
    try:
        with storage.connection() as conn:
            while (job := claim_next_job(conn)) is not None:
                jobs.append(job)
    except sqlite3.OperationalError as exc:
        if not storage.is_lock_error(exc):
            raise
        logger.warning(
            "Receipt claim sweep stopped after %d jobs (%s) — retrying on the next sweep",
            len(jobs),
            exc,
        )
    return jobs


async def _drain_all_pending(broker: AsyncBroker) -> None:
    jobs = await asyncio.to_thread(_claim_all_pending)
    if not jobs:
        return
    results = await asyncio.gather(
        *[_process_job(job, broker) for job in jobs],
        return_exceptions=True,
    )
    for job, result in zip(jobs, results, strict=True):
        if isinstance(result, asyncio.CancelledError):
            logger.warning(
                "_process_job cancelled for receipt_id=%s — releasing",
                job.receipt_id,
            )
            await _release_interrupted(job)
        elif isinstance(result, Exception):
            logger.error(
                "Unhandled exception in _process_job for receipt_id=%s",
                job.receipt_id,
                exc_info=result,
            )
        elif isinstance(result, BaseException):
            logger.warning(
                "Unexpected BaseException in _process_job for receipt_id=%s — releasing",
                job.receipt_id,
                exc_info=result,
            )
            await _release_interrupted(job)


async def _release_interrupted(job: ReceiptJobRow) -> None:
    try:
        await asyncio.to_thread(
            _release,
            job.receipt_id,
            job.claim_token,
            job.retry_count,
            None,
        )
    except Exception:
        logger.exception("Failed to release interrupted job receipt_id=%s", job.receipt_id)


async def _process_job(job: ReceiptJobRow, broker: AsyncBroker) -> None:
    logger.info("Receipt drain: processing receipt_id=%s", job.receipt_id)
    try:
        await process_receipt(job, broker)
        logger.info("Receipt drain: completed receipt_id=%s", job.receipt_id)

    except ParserParseError as exc:
        logger.error(
            "Permanent parse error for receipt_id=%s — poisoning: %s",
            job.receipt_id,
            exc,
        )
        await _poison_claimed(job, exc)
    except Exception as exc:
        reason = _transient_error_reason(exc)
        if reason is not None:
            await _release_for_retry(job, exc, reason)
            return
        logger.exception("Permanent error for receipt_id=%s — poisoning", job.receipt_id)
        await _poison_claimed(job, exc)


async def _poison_claimed(job: ReceiptJobRow, exc: Exception) -> None:
    await asyncio.to_thread(
        _poison,
        job.receipt_id,
        job.claim_token,
        _describe_permanent_error(exc),
    )


async def _release_for_retry(job: ReceiptJobRow, exc: Exception, reason: str) -> None:
    # delay uses the pre-increment count: retry_count=0 → delay=0 → one free immediate retry.
    delay = _transient_retry_delay(exc, job.retry_count)
    new_retry_count = job.retry_count + 1
    retry_after = (
        None
        if delay == 0
        else (datetime.now(UTC) + timedelta(seconds=delay)).strftime("%Y-%m-%d %H:%M:%S")
    )
    logger.warning(
        "Transient error for receipt_id=%s (%s) — releasing for retry in %ds (attempt %d)",
        job.receipt_id,
        exc,
        delay,
        new_retry_count,
    )
    try:
        await asyncio.to_thread(
            _release,
            job.receipt_id,
            job.claim_token,
            new_retry_count,
            retry_after,
            reason,
        )
    except Exception:
        logger.exception(
            "Failed to release receipt_id=%s — stale timeout will recover",
            job.receipt_id,
        )
        return
    if delay == 0:
        notify_new_receipt()
    else:
        _schedule_wakeup(delay)


def _release(
    receipt_id: int,
    claim_token: str,
    retry_count: int,
    retry_after: str | None,
    last_error: str | None = None,
) -> None:
    with storage.connection() as conn:
        release_job(conn, receipt_id, claim_token, retry_count, retry_after, last_error)


def _poison(receipt_id: int, claim_token: str, error: str) -> None:
    with storage.connection() as conn:
        poison_job(conn, receipt_id, claim_token, error)
