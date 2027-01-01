"""Background task: drain receipt_classification_jobs queue.

See "Classification Layer" in specs/architecture/architecture.md.
"""

import asyncio
import contextlib
import dataclasses
import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import NamedTuple

import httpx
from llmbroker import AsyncBroker, AsyncResult

from dinary.adapters.receipts.dispatch import parse_receipt
from dinary.adapters.receipts.types import (
    ParsedReceipt,
    ParserItemsPendingError,
    ParserNotIndexedError,
    ParserParseError,
    ParserRequestError,
)
from dinary.background.classification.examples import select_examples
from dinary.background.classification.item_normalizer import normalize_item_name
from dinary.background.classification.persist import (
    PersistenceOptions,
    RateMissingError,
    persist_classification_results,
    record_journal_fallback,
)
from dinary.background.classification.receipt_classifier import (
    ClassificationResult,
    classification_messages,
    classify_receipt,
    load_categories,
    load_tags,
)
from dinary.background.classification.store_resolver import resolve_store
from dinary.config import settings
from dinary.db import storage
from dinary.db.catalog import VISIBLE_CATEGORY_PREDICATE
from dinary.db.classification_feedback import feedback_time
from dinary.db.classification_rules import ExampleRule, RuleHit, classify_by_rules
from dinary.db.receipts import (
    ReceiptItemRow,
    ReceiptJobRow,
    claim_next_job,
    get_receipt_items,
    poison_job,
    release_job,
    save_parsed_receipt,
)

logger = logging.getLogger(__name__)

_FIFTEEN_MINUTES = 900
_ITEMS_PENDING_RETRY_SEC = 15
_ONE_DAY = 86400
_DAILY_THRESHOLD = 100  # retry_count at which 15-min phase ends (~1 day elapsed)
_FALLBACK_CATEGORY_COUNT = 6  # 1 primary + 5 alternatives


class ClassificationExhaustedError(Exception):
    """All provider attempts failed for a receipt; fallback will be applied."""


class InsufficientCategoriesError(Exception):
    """Fewer than 5 active categories; installation is broken."""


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
            try:
                await asyncio.to_thread(
                    _release,
                    job.receipt_id,
                    job.claim_token,
                    job.retry_count,
                    None,
                )
            except Exception:
                logger.exception(
                    "Failed to release cancelled job receipt_id=%s",
                    job.receipt_id,
                )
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
            try:
                await asyncio.to_thread(
                    _release,
                    job.receipt_id,
                    job.claim_token,
                    job.retry_count,
                    None,
                )
            except Exception:
                logger.exception(
                    "Failed to release BaseException job receipt_id=%s",
                    job.receipt_id,
                )


async def _process_job(job: ReceiptJobRow, broker: AsyncBroker) -> None:
    logger.info("Receipt drain: processing receipt_id=%s", job.receipt_id)
    try:
        if job.parsed_at is None:
            parsed = await parse_receipt(job.url)
            await asyncio.to_thread(_save_parsed, job.receipt_id, parsed)
            job = _with_parsed_data(job, parsed)

        store_info = await _ensure_store(job, broker)
        store_id, chain_id = store_info if store_info else (None, None)

        items = await asyncio.to_thread(_get_items, job)
        await _classify_and_persist(broker, job, items, store_id, chain_id)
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


def _save_parsed(receipt_id: int, parsed: ParsedReceipt) -> None:
    with storage.connection() as conn:
        if not save_parsed_receipt(conn, receipt_id, parsed):
            return
        if parsed.used_journal_fallback:
            validation_errors = parsed.journal_validation_errors
            if not parsed.total_ok:
                total_error = (
                    f"item total {parsed.items_total:.2f} does not match "
                    f"receipt total {parsed.total_amount:.2f}"
                )
                if total_error not in validation_errors:
                    validation_errors += (total_error,)
            record_journal_fallback(
                conn,
                parsed.invoice_number,
                validation_errors,
            )

    if not parsed.total_ok:
        logger.warning(
            "receipt_id=%s total mismatch: items=%.2f receipt=%.2f",
            receipt_id,
            parsed.items_total,
            parsed.total_amount,
        )


def _with_parsed_data(job: ReceiptJobRow, parsed: ParsedReceipt) -> ReceiptJobRow:
    return dataclasses.replace(
        job,
        store_name_raw=parsed.store_name,
        store_pib_raw=parsed.store_pib,
        invoice_number=parsed.invoice_number,
        parsed_at=datetime.now(UTC).isoformat(),
        used_journal_fallback=parsed.used_journal_fallback,
    )


def _check_store_already_resolved(receipt_id: int) -> tuple[int, int | None] | None:
    with storage.connection() as conn:
        row = conn.execute(
            """
            SELECT s.id AS store_id, s.chain_id
              FROM receipts r
              JOIN stores s ON s.id = r.store_id
             WHERE r.id = ?
            """,
            [receipt_id],
        ).fetchone()
    if row is None:
        return None
    return int(row["store_id"]), row["chain_id"]


def _save_store_to_receipt(receipt_id: int, store_id: int) -> None:
    with storage.connection() as conn:
        conn.execute(
            "UPDATE receipts SET store_id = ? WHERE id = ?",
            [store_id, receipt_id],
        )


async def _ensure_store(job: ReceiptJobRow, broker: AsyncBroker) -> tuple[int, int | None] | None:
    if not job.store_name_raw and not job.store_pib_raw:
        return None

    result = await asyncio.to_thread(_check_store_already_resolved, job.receipt_id)
    if result is not None:
        return result

    store_id, chain_id = await resolve_store(broker, job.store_pib_raw, job.store_name_raw)
    await asyncio.to_thread(_save_store_to_receipt, job.receipt_id, store_id)
    return store_id, chain_id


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


def _load_top_fallback_categories(n: int) -> list[int]:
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
             WHERE e.datetime >= datetime('now', '-3 months')
               AND {VISIBLE_CATEGORY_PREDICATE}
             GROUP BY e.category_id
             ORDER BY cnt DESC, e.category_id
             LIMIT ?
            """,  # noqa: S608
            [n],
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


async def _run_llm_pass(
    broker: AsyncBroker,
    job: ReceiptJobRow,
    llm_queue: list[tuple[int, str]],
    categories: dict[int, str],
    tags: dict[int, str],
    examples: list[ExampleRule] | None = None,
) -> tuple[dict[int, ClassificationResult], AsyncResult | None]:
    """Return results keyed by item ID and the accepted broker response.

    Raises ConnectionError when the broker is completely unavailable so the
    caller's transient-error handler retries the job instead of silently
    completing it with zero expenses.
    Raises ClassificationExhaustedError after all retry attempts fail.
    """
    if not llm_queue:
        return {}, None
    normalized_names = [name for _, name in llm_queue]
    max_attempts = max(1, min(3, await broker.count()))
    for attempt in range(max_attempts):
        outcome = await classify_receipt(
            broker,
            normalized_names,
            job.store_name_raw or "Unknown Store",
            categories,
            tags,
            execution_id=job.receipt_id,
            examples=examples,
        )
        if outcome.broker_unavailable:
            raise ConnectionError(
                f"LLM broker unavailable for receipt_id={job.receipt_id}"
                " — all providers returned None, releasing for retry",
            )
        if not outcome.execution_failed:
            if outcome.execution is not None:
                try:
                    await outcome.execution.record_quality(1.0)
                except Exception:
                    logger.exception(
                        "record_quality(1.0) raised for receipt_id=%s — continuing",
                        job.receipt_id,
                    )
            return {
                item_id: result
                for (item_id, _), result in zip(llm_queue, outcome.results, strict=True)
            }, outcome.execution
        if outcome.execution is not None:
            try:
                await outcome.execution.record_quality(0.0)
            except Exception:
                logger.exception(
                    "record_quality raised for receipt_id=%s attempt %d — continuing",
                    job.receipt_id,
                    attempt + 1,
                )
        logger.warning(
            "classification execution_failed attempt %d/%d receipt_id=%s",
            attempt + 1,
            max_attempts,
            job.receipt_id,
        )

    raise ClassificationExhaustedError(
        f"receipt_id={job.receipt_id}: all {max_attempts} attempts failed",
    )


def _compute_classifications(
    items: list[ReceiptItemRow],
    rule_hits: dict[int, RuleHit],
    llm_results: dict[int, ClassificationResult],
) -> dict[int, tuple[int | None, int]]:
    """Merge rule and LLM results into {item_id: (category_id, confidence)}."""
    result: dict[int, tuple[int | None, int]] = {}
    for item in items:
        if item.id in rule_hits:
            hit = rule_hits[item.id]
            result[item.id] = (hit.category_id, hit.confidence_level)
        else:
            llm = llm_results.get(item.id)
            if llm is None:
                result[item.id] = (None, 1)
            else:
                result[item.id] = (llm.category_id, llm.confidence_level)
    return result


def _get_items(job: ReceiptJobRow) -> list[ReceiptItemRow]:
    with storage.connection() as conn:
        items = get_receipt_items(conn, job.receipt_id)
        if not items and not job.used_journal_fallback:
            raise RuntimeError(
                f"receipt_id={job.receipt_id}: no items after parsing — parse error",
            )
        return items


def _journal_items(
    conn: sqlite3.Connection,
    job: ReceiptJobRow,
    items: list[ReceiptItemRow],
) -> tuple[list[ReceiptItemRow], bool]:
    if not job.used_journal_fallback:
        return items, False
    totals = conn.execute(
        """
        SELECT r.total_amount, COALESCE(SUM(ri.total_price), 0)
          FROM receipts r LEFT JOIN receipt_items ri ON ri.receipt_id = r.id
         WHERE r.id = ?
         GROUP BY r.id
        """,
        [job.receipt_id],
    ).fetchone()
    if totals is None:
        return items, False
    receipt_total, items_total = (
        Decimal(str(amount)).quantize(Decimal("0.01")) for amount in totals
    )
    return ([] if items_total > receipt_total else items), items_total != receipt_total


class _PreparedBatch(NamedTuple):
    items: list[ReceiptItemRow]
    needs_journal_correction: bool
    rule_hits: dict[int, RuleHit]
    llm_queue: list[tuple[int, str]]
    norms: dict[int, str]
    cutoff: tuple[str, int]
    categories: dict[int, str]
    tags: dict[int, str]
    examples: list[ExampleRule]


def _prepare_batch(
    job: ReceiptJobRow,
    items: list[ReceiptItemRow],
    chain_id: int | None,
) -> _PreparedBatch:
    with storage.connection() as conn:
        conn.execute("BEGIN")
        cutoff_id = conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM classification_reviews",
        ).fetchone()[0]
        cutoff = (feedback_time(), cutoff_id)
        classification_items, journal_correction_required = _journal_items(conn, job, items)
        rule_hits, llm_queue, norms = _run_rules_pass(conn, classification_items, chain_id)
        categories = load_categories(conn)
        tags = load_tags(conn)
        names = [name for _, name in llm_queue]
        examples = select_examples(names, categories, conn=conn) if names else []
    return _PreparedBatch(
        classification_items,
        journal_correction_required,
        rule_hits,
        llm_queue,
        norms,
        cutoff,
        categories,
        tags,
        examples,
    )


async def _classify_and_persist(
    broker: AsyncBroker,
    job: ReceiptJobRow,
    items: list[ReceiptItemRow],
    store_id: int | None,
    chain_id: int | None,
) -> None:
    (
        classification_items,
        journal_correction_required,
        rule_hits,
        llm_queue,
        norms,
        cutoff,
        categories,
        tags,
        examples,
    ) = await asyncio.to_thread(_prepare_batch, job, items, chain_id)
    journal_correction_category_id = None
    if journal_correction_required:
        journal_correction_category_id = (
            await asyncio.to_thread(_load_top_fallback_categories, 1)
        )[0]

    used_frequency_fallback = False
    try:
        llm_results, execution = await _run_llm_pass(
            broker,
            job,
            llm_queue,
            categories,
            tags,
            examples,
        )
    except ClassificationExhaustedError:
        top_cats = await asyncio.to_thread(_load_top_fallback_categories, _FALLBACK_CATEGORY_COUNT)
        primary_cat = top_cats[0]
        llm_results = {
            item_id: ClassificationResult(
                item_name_normalized=norm,
                category_id=primary_cat,
                confidence_level=1,
                alternative_category_ids=top_cats[1:],
            )
            for item_id, norm in llm_queue
        }
        execution = None
        used_frequency_fallback = True

    classifications = _compute_classifications(classification_items, rule_hits, llm_results)

    store = job.store_name_raw or "Unknown Store"
    inputs = {
        "items": llm_queue,
        "store": store,
        "categories": categories,
        "tags": tags,
        "examples": [dataclasses.asdict(example) for example in examples],
        "messages": classification_messages(
            [name for _, name in llm_queue],
            store,
            categories,
            tags,
            examples,
        )
        if llm_queue
        else [],
    }
    await asyncio.to_thread(
        persist_classification_results,
        job,
        classification_items,
        classifications,
        rule_hits,
        llm_results,
        (store_id, chain_id),
        norms,
        PersistenceOptions(
            llm_call_id=execution.call_id if execution else None,
            journal_correction_category_id=journal_correction_category_id,
            cutoff=cutoff,
            inputs=inputs,
            model_name=execution.llm_name if execution else None,
            used_frequency_fallback=used_frequency_fallback,
        ),
    )
