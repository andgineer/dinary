"""Receipt workflow: parse, resolve the store, classify the items and save the expenses."""

import asyncio
import dataclasses
import logging
from datetime import UTC, datetime

from llmbroker import AsyncBroker, AsyncResult

from dinary.adapters.receipts.dispatch import parse_receipt
from dinary.adapters.receipts.types import ParsedReceipt
from dinary.background.classification.batch import (
    PreparedBatch,
    load_receipt_items,
    load_top_fallback_categories,
    prepare_batch,
)
from dinary.background.classification.persist import (
    PersistenceOptions,
    persist_classification_results,
    record_journal_fallback,
)
from dinary.background.classification.receipt_classifier import (
    ClassificationResult,
    classification_messages,
    classify_receipt,
)
from dinary.background.classification.store_resolver import resolve_store
from dinary.db import storage
from dinary.db.receipts import ReceiptItemRow, ReceiptJobRow, save_parsed_receipt

logger = logging.getLogger(__name__)

_FALLBACK_CATEGORY_COUNT = 6  # 1 primary + 5 alternatives


class ClassificationExhaustedError(Exception):
    """All provider attempts failed for a receipt; fallback will be applied."""


async def process_receipt(job: ReceiptJobRow, broker: AsyncBroker) -> None:
    if job.parsed_at is None:
        parsed = await parse_receipt(job.url)
        await asyncio.to_thread(_save_parsed, job.receipt_id, parsed)
        job = _with_parsed_data(job, parsed)

    store_info = await _ensure_store(job, broker)
    store_id, chain_id = store_info if store_info else (None, None)

    items = await asyncio.to_thread(load_receipt_items, job)
    await _classify_and_persist(broker, job, items, store_id, chain_id)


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


async def _run_llm_pass(
    broker: AsyncBroker,
    job: ReceiptJobRow,
    batch: PreparedBatch,
) -> tuple[dict[int, ClassificationResult], AsyncResult | None]:
    """Return results keyed by item ID and the accepted broker response.

    Raises ConnectionError when the broker is completely unavailable so the
    caller's transient-error handler retries the job instead of silently
    completing it with zero expenses.
    Raises ClassificationExhaustedError after all retry attempts fail.
    """
    if not batch.llm_queue:
        return {}, None
    normalized_names = [name for _, name in batch.llm_queue]
    max_attempts = max(1, min(3, await broker.count()))
    for attempt in range(max_attempts):
        outcome = await classify_receipt(
            broker,
            normalized_names,
            job.store_name_raw or "Unknown Store",
            batch.categories,
            batch.tags,
            execution_id=job.receipt_id,
            examples=batch.examples,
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
                for (item_id, _), result in zip(batch.llm_queue, outcome.results, strict=True)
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
    batch: PreparedBatch,
    llm_results: dict[int, ClassificationResult],
) -> dict[int, tuple[int | None, int]]:
    """Merge rule and LLM results into {item_id: (category_id, confidence)}."""
    result: dict[int, tuple[int | None, int]] = {}
    for item in batch.items:
        if item.id in batch.rule_hits:
            hit = batch.rule_hits[item.id]
            result[item.id] = (hit.category_id, hit.confidence_level)
        else:
            llm = llm_results.get(item.id)
            if llm is None:
                result[item.id] = (None, 1)
            else:
                result[item.id] = (llm.category_id, llm.confidence_level)
    return result


async def _classify_and_persist(
    broker: AsyncBroker,
    job: ReceiptJobRow,
    items: list[ReceiptItemRow],
    store_id: int | None,
    chain_id: int | None,
) -> None:
    batch = await asyncio.to_thread(prepare_batch, job, items, chain_id)
    journal_correction_category_id = None
    if batch.needs_journal_correction:
        journal_correction_category_id = (await asyncio.to_thread(load_top_fallback_categories, 1))[
            0
        ]

    used_frequency_fallback = False
    try:
        llm_results, execution = await _run_llm_pass(broker, job, batch)
    except ClassificationExhaustedError:
        top_cats = await asyncio.to_thread(load_top_fallback_categories, _FALLBACK_CATEGORY_COUNT)
        primary_cat = top_cats[0]
        llm_results = {
            item_id: ClassificationResult(
                item_name_normalized=norm,
                category_id=primary_cat,
                confidence_level=1,
                alternative_category_ids=top_cats[1:],
            )
            for item_id, norm in batch.llm_queue
        }
        execution = None
        used_frequency_fallback = True

    classifications = _compute_classifications(batch, llm_results)

    store = job.store_name_raw or "Unknown Store"
    inputs = {
        "items": batch.llm_queue,
        "store": store,
        "categories": batch.categories,
        "tags": batch.tags,
        "examples": [dataclasses.asdict(example) for example in batch.examples],
        "messages": classification_messages(
            [name for _, name in batch.llm_queue],
            store,
            batch.categories,
            batch.tags,
            batch.examples,
        )
        if batch.llm_queue
        else [],
    }
    await asyncio.to_thread(
        persist_classification_results,
        job,
        batch.items,
        classifications,
        batch.rule_hits,
        llm_results,
        (store_id, chain_id),
        batch.norms,
        PersistenceOptions(
            llm_call_id=execution.call_id if execution else None,
            journal_correction_category_id=journal_correction_category_id,
            cutoff=batch.cutoff,
            inputs=inputs,
            model_name=execution.llm_name if execution else None,
            used_frequency_fallback=used_frequency_fallback,
        ),
    )
