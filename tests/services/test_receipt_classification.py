"""Tests for the receipt classification drain cycle."""

import asyncio
import json
import shutil
import sqlite3
import unittest.mock
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import allure
import llmbroker
import pytest

from dinary.adapters.rates.helpers import save_db_rate
from dinary.api.controllers.expense_editing import ExpenseEditRequest, edit_expense_sync
from dinary.api.controllers.rules import approve_rule_category, build_rules_feed, confirm_rules_bulk
from dinary.background.classification import examples
from dinary.background.classification.receipt_classifier import (
    ClassificationResult,
    ClassifyOutcome,
)
from dinary.background.classification.item_normalizer import normalize_item_name
from dinary.background.recurrence.signal import refresh_signal
from dinary.background.classification.persist import (
    PersistenceOptions,
    RateMissingError,
    persist_classification_results,
)
from dinary.db.storage import connect
from dinary.background.classification.batch import (
    InsufficientCategoriesError,
    PreparedBatch,
    load_top_fallback_categories,
)
from dinary.background.classification.task import _drain_all_pending
from dinary.background.classification.workflow import (
    _check_store_already_resolved,
    _classify_and_persist,
    _run_llm_pass,
    ClassificationExhaustedError,
)
from dinary.config import settings
from dinary.db import db_migrations, storage
from dinary.db.classification_rules import RuleSpec, create_or_update_rule
from dinary.db.receipts import (
    ReceiptJobRow,
    claim_next_job,
    delete_receipt_cascade,
    get_receipt_items,
    insert_job,
    requeue_receipts,
)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    dst = tmp_path / "dinary.db"
    blank_src = tmp_path / "blank.db"

    def _migration_connect(self, dburi):
        con = sqlite3.connect(str(self.uri.database), isolation_level=None)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=5000")
        return con

    with unittest.mock.patch.object(db_migrations.SQLiteBackend, "connect", _migration_connect):
        db_migrations.migrate_db(blank_src)

    shutil.copy(blank_src, dst)
    monkeypatch.setattr(storage, "DB_PATH", dst)
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)

    c = storage.get_connection()
    yield c
    c.close()


def _seed_catalog(conn):
    conn.execute(
        "INSERT INTO category_groups (id, name, sort_order, is_active) VALUES (1, 'Food', 1, 1)"
    )
    conn.execute(
        "INSERT INTO categories (id, name, group_id, is_active) VALUES (1, 'groceries', 1, 1)"
    )
    conn.execute(
        "INSERT INTO categories (id, name, group_id, is_active) VALUES (2, 'household', 1, 1)"
    )
    # Add more categories so load_top_fallback_categories pre-check (>= 5) passes
    conn.execute("INSERT INTO categories (id, name, group_id, is_active) VALUES (3, 'cat3', 1, 1)")
    conn.execute("INSERT INTO categories (id, name, group_id, is_active) VALUES (4, 'cat4', 1, 1)")
    conn.execute("INSERT INTO categories (id, name, group_id, is_active) VALUES (5, 'cat5', 1, 1)")


def _seed_receipt(conn, name_raw="hleb"):
    conn.execute(
        "INSERT INTO receipts (client_receipt_id, url, parsed_at, total_amount)"
        " VALUES ('r1', 'https://x', '2026-05-01T10:00:00', 120.0)"
    )
    receipt_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    conn.execute(
        "INSERT INTO receipt_items (receipt_id, name_raw, total_price, quantity, unit_price)"
        " VALUES (?, ?, 120.0, 1, 120.0)",
        [receipt_id, name_raw],
    )
    insert_job(conn, receipt_id)
    return receipt_id


def _make_job(receipt_id: int, claim_token: str = "tok") -> ReceiptJobRow:
    return ReceiptJobRow(
        receipt_id=receipt_id,
        url="https://x",
        store_name_raw="",
        store_pib_raw="",
        invoice_number="INV-1",
        parsed_at="2026-05-01T10:00:00",
        used_journal_fallback=False,
        claim_token=claim_token,
    )


def _broker() -> llmbroker.AsyncBroker:
    # classify_receipt is patched in these tests, so the broker is only consulted for
    # count(); 1 keeps max_attempts at 1 (as an empty broker did under llmbroker 0.0.11).
    broker = MagicMock(spec=llmbroker.AsyncBroker)
    broker.count = AsyncMock(return_value=1)
    return broker


def _make_execution():
    execution = MagicMock()
    execution.text = "ok"
    execution.call_id = "call-test-model"
    execution.llm_name = "test-model"
    execution.record_quality = AsyncMock()
    return execution


def _classify_patch(results: list[ClassificationResult], execution_failed: bool = False):
    execution = _make_execution()
    outcome = ClassifyOutcome(
        results=results,
        broker_unavailable=False,
        execution_failed=execution_failed
        or any(r.category_id is None for r in results)
        or not results,
        execution=execution,
    )
    return patch(
        "dinary.background.classification.workflow.classify_receipt",
        return_value=outcome,
    )


def _hleb_result(cat_id=1, conf=3) -> ClassificationResult:
    return ClassificationResult(
        item_name_normalized="hleb", category_id=cat_id, confidence_level=conf
    )


@allure.epic("Receipts")
@allure.feature("Background tasks")
class TestClassifyAndPersist:
    @pytest.fixture(autouse=True)
    def _no_fx_conversion(self, monkeypatch):
        """Patch accounting_currency to RSD so tests skip currency conversion."""
        monkeypatch.setattr(settings, "accounting_currency", "RSD")

    def test_rule_hit_creates_expense_without_llm(self, conn):
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        conn.execute(
            "INSERT INTO classification_rules"
            " (item_name_normalized, category_id, confidence_level, source)"
            " VALUES ('hleb', 1, 4, 'llm')"
        )
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        broker = _broker()
        with (
            _classify_patch([_hleb_result(conf=4)]) as mock_classify,
            patch("dinary.background.classification.batch.select_examples") as mock_select,
        ):
            asyncio.run(_classify_and_persist(broker, job, items, None, None))
            mock_classify.assert_not_called()
            mock_select.assert_not_called()
            broker.count.assert_not_awaited()

        conn2 = storage.get_connection()
        try:
            exp = conn2.execute(
                "SELECT amount, category_id, confidence_level FROM expenses WHERE receipt_id = ?",
                [receipt_id],
            ).fetchone()
        finally:
            conn2.close()

        assert exp is not None
        assert exp[0] == 120.0
        assert exp[1] == 1
        assert exp[2] == 4

    def test_mixed_receipt_sends_same_examples_on_retry_and_keeps_review_provenance(self, conn):
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        conn.execute(
            "INSERT INTO receipt_items (receipt_id, name_raw, total_price, quantity, unit_price)"
            " VALUES (?, 'Jogurt novi', 10, 1, 10)",
            [receipt_id],
        )
        create_or_update_rule(conn, None, "hleb", RuleSpec(1, 4, "llm"))
        create_or_update_rule(conn, None, "jogurt 1", RuleSpec(2, 4, "user_correction"))
        for index in range(2, 12):
            create_or_update_rule(conn, None, f"jogurt {index}", RuleSpec(1, 3, "llm"))
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        failed, accepted = _make_execution(), _make_execution()
        accepted.text = (
            '[{"item":"jogurt novi","category_id":2,"confidence":3,"alternatives":[1,3]}]'
        )
        broker = _broker()
        broker.count.return_value = 2
        executions = iter([failed, accepted])

        with patch.object(
            examples, "list_example_rules", wraps=examples.list_example_rules
        ) as read:

            async def chat(*_args, **_kwargs):
                with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
                    read.call_args.args[0].execute("SELECT 1")
                return next(executions)

            broker.chat.side_effect = chat
            asyncio.run(_classify_and_persist(broker, job, items, None, None))
            read.assert_called_once()

        first, second = broker.chat.await_args_list
        assert first.args[0] == second.args[0]
        system, user = (message["content"] for message in first.args[0])
        assert 'Always add "alternatives"' in system
        before_items, queued_items = user.split("\n\nItems:\n")
        assert queued_items == "- jogurt novi"
        example_lines = before_items.split("Historical examples:\n")[1].splitlines()[1:]
        assert len(example_lines) == 8
        assert example_lines[0] == '- "jogurt 1" → 2 (user reviewed)'
        assert example_lines[1] == '- "jogurt 2" → 1 (model assigned)'

        rule = conn.execute(
            "SELECT id, source, llm_call_id FROM classification_rules WHERE item_name_normalized = ?",
            ["jogurt novi"],
        ).fetchone()
        assert (rule["source"], rule["llm_call_id"]) == ("llm", accepted.call_id)
        assert [entry["id"] for entry in build_rules_feed(conn, 1, 10)["items"]] == [rule["id"]]

        batch = conn.execute("SELECT * FROM classification_batches").fetchone()
        inputs = json.loads(batch["inputs_json"])
        assert inputs["messages"] == first.args[0]
        assert inputs["items"] == [[items[1].id, "jogurt novi"]]
        assert inputs["examples"][0]["rule_id"] is not None
        assert inputs["examples"][0]["source"] == "user_correction"
        assert batch["model_name"] == "test-model"
        assert batch["call_id"] == accepted.call_id
        assert batch["review_cutoff_id"] == 0
        rows = conn.execute(
            "SELECT source, category_id, alternatives_json, confidence"
            " FROM classification_predictions ORDER BY id"
        )
        assert [tuple(row) for row in rows] == [
            ("exact", 1, "[]", 4),
            ("inference", 2, "[1, 3]", 3),
        ]

    def test_decisions_keep_prediction_across_retries_reversals_and_reclassification(self, conn):
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        conn.execute(
            "INSERT INTO receipt_items (receipt_id, name_raw, total_price) VALUES (?, 'hleb', 10)",
            [receipt_id],
        )
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        with _classify_patch([_hleb_result(), _hleb_result()]):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))
        asyncio.run(_classify_and_persist(_broker(), job, items, None, None))
        assert conn.execute("SELECT COUNT(*) FROM classification_batches").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM classification_predictions").fetchone()[0] == 2

        origin = conn.execute(
            "SELECT prediction_id, rule_id FROM classification_rule_origins",
        ).fetchone()
        prediction_id, rule_id = origin
        ratings = []
        confirm_rules_bulk(conn, [rule_id, rule_id, 99999])
        approve_rule_category(rule_id, 2, conn, ratings)
        approve_rule_category(rule_id, 1, conn, ratings)
        assert ratings == []
        assert [
            tuple(r)
            for r in conn.execute(
                "SELECT prediction_id, previous_category_id, chosen_category_id, action"
                " FROM classification_reviews ORDER BY id"
            )
        ] == [
            (prediction_id, 1, 1, "bulk"),
            (prediction_id, 1, 2, "approve"),
            (prediction_id, 2, 1, "approve"),
        ]

        with storage.transaction(conn):
            requeue_receipts(conn, [receipt_id], clear_rules=True)
        new_job = claim_next_job(conn)
        with _classify_patch([_hleb_result(cat_id=2), _hleb_result(cat_id=2)]):
            asyncio.run(_classify_and_persist(_broker(), new_job, items, None, None))
        new_prediction_id, new_rule_id = conn.execute(
            "SELECT prediction_id, rule_id FROM classification_rule_origins",
        ).fetchone()
        assert new_rule_id != rule_id
        approve_rule_category(new_rule_id, 1, conn)
        assert [
            row[0]
            for row in conn.execute(
                "SELECT prediction_id FROM classification_reviews ORDER BY id",
            )
        ] == [prediction_id, prediction_id, prediction_id, new_prediction_id]
        assert (
            conn.execute("SELECT MAX(review_cutoff_id) FROM classification_batches").fetchone()[0]
            == 3
        )
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()

        delete_receipt_cascade(conn, receipt_id)
        for table in (
            "classification_batches",
            "classification_predictions",
            "classification_reviews",
        ):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0

    @pytest.mark.parametrize("initial_rule", [False, True], ids=["new product", "model rule"])
    def test_correction_made_while_classifying_wins(self, conn, initial_rule):
        _seed_catalog(conn)
        conn.execute("INSERT INTO tags (id, name, is_active) VALUES (7, 'picnic', 1)")
        receipt_id = _seed_receipt(conn)
        conn.execute(
            "INSERT INTO receipt_items (receipt_id, name_raw, total_price) VALUES (?, 'sir', 10)",
            [receipt_id],
        )
        if initial_rule:
            create_or_update_rule(conn, None, "hleb", RuleSpec(1, 3, "llm"))
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        results = [
            ClassificationResult(
                item_name_normalized=name,
                category_id=1,
                confidence_level=3,
                alternative_category_ids=[],
            )
            for name in (["sir"] if initial_rule else ["hleb", "sir"])
        ]

        async def correct_then_answer(*_args, **_kwargs):
            create_or_update_rule(
                conn, None, "hleb", RuleSpec(2, 4, "user_correction", tag_ids=(7,))
            )
            return ClassifyOutcome(
                results=results,
                broker_unavailable=False,
                execution_failed=False,
                execution=_make_execution(),
            )

        with patch(
            "dinary.background.classification.workflow.classify_receipt",
            side_effect=correct_then_answer,
        ):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        rule = conn.execute(
            "SELECT id, category_id, source, tag_ids FROM classification_rules"
            " WHERE item_name_normalized = 'hleb'"
        ).fetchone()
        assert tuple(rule)[1:] == (2, "user_correction", "[7]")
        expense = conn.execute(
            "SELECT e.category_id, e.confidence_level, e.rule_id, et.tag_id"
            "  FROM expenses e JOIN receipt_items ri ON ri.expense_id = e.id"
            "  LEFT JOIN expense_tags et ON et.expense_id = e.id"
            " WHERE ri.name_raw = 'hleb'"
        ).fetchone()
        assert tuple(expense) == (2, 4, rule["id"], 7)
        predictions = conn.execute(
            "SELECT product, source, category_id FROM classification_predictions ORDER BY id"
        )
        assert [tuple(row) for row in predictions] == [
            ("hleb", "exact", 2),
            ("sir", "inference", 1),
        ]

    def test_rule_tags_that_are_missing_or_inactive_are_ignored(self, conn):
        _seed_catalog(conn)
        conn.execute(
            "INSERT INTO tags (id, name, is_active) VALUES (7, 'picnic', 1), (8, 'old', 0)"
        )
        receipt_id = _seed_receipt(conn)
        create_or_update_rule(conn, None, "hleb", RuleSpec(1, 4, "llm", tag_ids=(999, 8, 7)))
        job = claim_next_job(conn)

        asyncio.run(
            _classify_and_persist(_broker(), job, get_receipt_items(conn, receipt_id), None, None)
        )

        assert [r[0] for r in conn.execute("SELECT tag_id FROM expense_tags")] == [7]

    def test_tag_deleted_while_classifying_is_dropped_from_expense_and_rule(self, conn):
        _seed_catalog(conn)
        conn.execute("INSERT INTO tags (id, name, is_active) VALUES (7, 'picnic', 1)")
        receipt_id = _seed_receipt(conn)
        job = claim_next_job(conn)
        answer = ClassificationResult(
            item_name_normalized="hleb", category_id=1, confidence_level=3, tag_ids=[999, 7]
        )

        with _classify_patch([answer]):
            asyncio.run(
                _classify_and_persist(
                    _broker(), job, get_receipt_items(conn, receipt_id), None, None
                )
            )

        assert [r[0] for r in conn.execute("SELECT tag_id FROM expense_tags")] == [7]
        assert conn.execute("SELECT tag_ids FROM classification_rules").fetchone()[0] == "[7]"

    def test_replaced_claim_cannot_commit_a_prediction(self, conn, monkeypatch):
        refreshes = []
        monkeypatch.setattr(refresh_signal, "request", lambda: refreshes.append(1))
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        stale_job = claim_next_job(conn)
        assert stale_job is not None
        items = get_receipt_items(conn, receipt_id)
        with storage.transaction(conn):
            requeue_receipts(conn, [receipt_id])
        current_job = claim_next_job(conn)
        assert current_job is not None and current_job.claim_token != stale_job.claim_token

        with _classify_patch([_hleb_result(cat_id=1)]):
            asyncio.run(_classify_and_persist(_broker(), stale_job, items, None, None))
        assert conn.execute("SELECT COUNT(*) FROM classification_batches").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0] == 0
        assert refreshes == []

        with _classify_patch([_hleb_result(cat_id=2)]):
            asyncio.run(_classify_and_persist(_broker(), current_job, items, None, None))
        assert refreshes == [1]
        assert conn.execute("SELECT category_id FROM classification_predictions").fetchone()[0] == 2

    def test_expense_edit_records_scope_and_rolls_back_with_details(self, conn):
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        job = claim_next_job(conn)
        with _classify_patch([_hleb_result()]):
            asyncio.run(
                _classify_and_persist(
                    _broker(), job, get_receipt_items(conn, receipt_id), None, None
                )
            )
        expense_id, prediction_id = conn.execute(
            "SELECT expense_id, id FROM classification_predictions",
        ).fetchone()

        with pytest.raises(sqlite3.IntegrityError):
            edit_expense_sync(expense_id, ExpenseEditRequest(category_id=2, tag_ids=[999]), conn)
        assert conn.execute("SELECT COUNT(*) FROM classification_reviews").fetchone()[0] == 0
        assert conn.execute("SELECT category_id FROM expenses").fetchone()[0] == 1
        assert conn.execute("SELECT category_id FROM classification_rules").fetchone()[0] == 1

        edit_expense_sync(
            expense_id,
            ExpenseEditRequest(category_id=1, category_selected=False),
            conn,
        )
        edit_expense_sync(expense_id, ExpenseEditRequest(category_id=2), conn)
        edit_expense_sync(
            expense_id,
            ExpenseEditRequest(category_id=3, update_rule=True, scope="month"),
            conn,
        )
        assert [
            tuple(r)
            for r in conn.execute(
                "SELECT prediction_id, previous_category_id, chosen_category_id, scope, target"
                " FROM classification_reviews ORDER BY id",
            )
        ] == [
            (prediction_id, 1, 2, "single", "expense"),
            (prediction_id, 2, 3, "month", "rule"),
        ]

    def test_llm_result_creates_expense(self, conn):
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        with _classify_patch([_hleb_result(cat_id=1, conf=3)]) as mock_classify:
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))
            mock_classify.assert_called_once()

        conn2 = storage.get_connection()
        try:
            exp = conn2.execute(
                "SELECT amount, category_id, confidence_level FROM expenses WHERE receipt_id = ?",
                [receipt_id],
            ).fetchone()
        finally:
            conn2.close()

        assert exp is not None
        assert exp[0] == 120.0
        assert exp[1] == 1
        assert exp[2] == 3

    def test_all_none_result_uses_fallback_and_creates_expense(self, conn):
        """When LLM returns cat_id=None for all items, fallback kicks in and creates expense."""
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        # classify_receipt returns execution_failed=True (any None) → retry loop exhausted
        # → ClassificationExhaustedError → fallback
        with patch(
            "dinary.background.classification.workflow.classify_receipt",
            side_effect=_exhausted_classify_side_effect(),
        ):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        conn2 = storage.get_connection()
        try:
            exp_count = conn2.execute(
                "SELECT COUNT(*) FROM expenses WHERE receipt_id = ?", [receipt_id]
            ).fetchone()[0]
            job_row = conn2.execute(
                "SELECT status FROM receipt_classification_jobs WHERE receipt_id = ?",
                [receipt_id],
            ).fetchone()
        finally:
            conn2.close()

        assert exp_count == 1, "fallback must create an expense at the top catalog category"
        assert job_row is None, "job must be completed (deleted) after fallback"
        with storage.connection() as read_conn:
            row = read_conn.execute(
                "SELECT source, model_name FROM classification_predictions"
                " JOIN classification_batches ON classification_batches.id = batch_id",
            ).fetchone()
        assert tuple(row) == ("fallback", None)

    def test_conf1_llm_result_creates_expense_and_rule(self, conn):
        """cat_id=1, conf=1 → execution_failed=False → expense IS created and rule IS created."""
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        with _classify_patch(
            [ClassificationResult(item_name_normalized="hleb", category_id=1, confidence_level=1)]
        ):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        conn2 = storage.get_connection()
        try:
            exp_count = conn2.execute(
                "SELECT COUNT(*) FROM expenses WHERE receipt_id = ?", [receipt_id]
            ).fetchone()[0]
            rule = conn2.execute(
                "SELECT category_id FROM classification_rules WHERE item_name_normalized = 'hleb'"
            ).fetchone()
        finally:
            conn2.close()

        assert exp_count == 1, "conf=1 with valid category must create expense"
        assert rule is not None, "conf=1 with valid category must create rule"

    def test_complete_job_inside_transaction(self, conn):
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        with _classify_patch([_hleb_result()]):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        conn2 = storage.get_connection()
        try:
            job_row = conn2.execute(
                "SELECT status FROM receipt_classification_jobs WHERE receipt_id = ?",
                [receipt_id],
            ).fetchone()
        finally:
            conn2.close()

        assert job_row is None

    def test_idempotency_guard_skips_on_existing_expenses(self, conn):
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)

        conn.execute(
            "INSERT INTO expenses"
            " (datetime, amount, amount_original, currency_original, category_id, confidence_level, receipt_id)"
            " VALUES ('2026-05-01T10:00:00', 120.0, 120.0, 'RSD', 1, 3, ?)",
            [receipt_id],
        )

        job = _make_job(receipt_id)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        with _classify_patch([_hleb_result()]):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        conn2 = storage.get_connection()
        try:
            exp_count = conn2.execute(
                "SELECT COUNT(*) FROM expenses WHERE receipt_id = ?", [receipt_id]
            ).fetchone()[0]
        finally:
            conn2.close()

        assert exp_count == 1

    def test_journal_source_does_not_reduce_confidence(self, conn):
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        conn.execute("UPDATE receipts SET used_journal_fallback = 1 WHERE id = ?", [receipt_id])
        job = ReceiptJobRow(
            receipt_id=receipt_id,
            url="https://x",
            store_name_raw="",
            store_pib_raw="",
            invoice_number="INV-1",
            parsed_at="2026-05-01",
            used_journal_fallback=True,
            claim_token="tok",
        )
        conn.execute(
            "UPDATE receipt_classification_jobs SET status='in_progress', claim_token='tok'"
            " WHERE receipt_id = ?",
            [receipt_id],
        )
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        with _classify_patch([_hleb_result(conf=3)]):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        conn2 = storage.get_connection()
        try:
            exp = conn2.execute(
                "SELECT confidence_level FROM expenses WHERE receipt_id = ?", [receipt_id]
            ).fetchone()
        finally:
            conn2.close()

        assert exp[0] == 3

    def test_llm_rule_created_for_high_confidence(self, conn):
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        with _classify_patch([_hleb_result(conf=3)]):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        conn2 = storage.get_connection()
        try:
            rule = conn2.execute(
                "SELECT category_id, confidence_level, source FROM classification_rules"
                " WHERE item_name_normalized = 'hleb'"
            ).fetchone()
        finally:
            conn2.close()

        assert rule is not None
        assert rule[0] == 1
        assert rule[1] == 3
        assert rule[2] == "llm"

    def test_conf1_rule_hit_still_calls_llm(self, conn):
        """A stored rule with conf=1 is treated as a miss so the LLM can reclassify."""
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        conn.execute(
            "INSERT INTO classification_rules"
            " (item_name_normalized, category_id, confidence_level, source)"
            " VALUES ('hleb', 1, 1, 'llm')"
        )
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        with _classify_patch([_hleb_result(cat_id=1, conf=3)]) as mock_classify:
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))
            mock_classify.assert_called_once()

        conn2 = storage.get_connection()
        try:
            exp = conn2.execute(
                "SELECT confidence_level FROM expenses WHERE receipt_id = ?", [receipt_id]
            ).fetchone()
        finally:
            conn2.close()

        assert exp is not None
        assert exp[0] == 3

    def test_amount_converted_to_accounting_currency(self, conn, monkeypatch):
        """expenses.amount stores the converted accounting-currency value."""
        monkeypatch.setattr(settings, "accounting_currency", "EUR")
        _seed_catalog(conn)
        conn.execute(
            "INSERT INTO receipts (client_receipt_id, url, parsed_at, purchase_datetime)"
            " VALUES ('r_fx', 'https://x', '2026-05-01T10:00:00', '2026-05-01T10:00:00')"
        )
        receipt_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.execute(
            "INSERT INTO receipt_items (receipt_id, name_raw, total_price, quantity, unit_price)"
            " VALUES (?, 'hleb', 120.0, 1, 120.0)",
            [receipt_id],
        )
        insert_job(conn, receipt_id)
        save_db_rate(conn, date(2026, 5, 1), "RSD", "EUR", Decimal("0.009"))
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        with _classify_patch([_hleb_result(cat_id=1, conf=3)]):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        conn2 = storage.get_connection()
        try:
            exp = conn2.execute(
                "SELECT amount, amount_original, currency_original"
                " FROM expenses WHERE receipt_id = ?",
                [receipt_id],
            ).fetchone()
        finally:
            conn2.close()

        assert exp is not None
        assert float(exp[0]) == pytest.approx(1.08)  # 120 * 0.009
        assert exp[1] == 120.0
        assert exp[2] == "RSD"

    def test_montenegrin_receipt_stored_in_eur_and_converted(self, conn):
        """A Montenegrin receipt keeps its EUR original and converts to accounting RSD."""
        _seed_catalog(conn)
        mne_url = (
            "https://mapr.tax.gov.me/ic/#/verify?iic=X&tin=Y"
            "&crtd=2026-05-01T10:00:00+02:00&prc=120.0"
        )
        conn.execute(
            "INSERT INTO receipts (client_receipt_id, url, parsed_at, purchase_datetime)"
            " VALUES ('r_mne', ?, '2026-05-01T10:00:00', '2026-05-01T10:00:00')",
            [mne_url],
        )
        receipt_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.execute(
            "INSERT INTO receipt_items (receipt_id, name_raw, total_price, quantity, unit_price)"
            " VALUES (?, 'hleb', 120.0, 1, 120.0)",
            [receipt_id],
        )
        insert_job(conn, receipt_id)
        save_db_rate(conn, date(2026, 5, 1), "EUR", "RSD", Decimal("117.0"))
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        with _classify_patch([_hleb_result(cat_id=1, conf=3)]):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        conn2 = storage.get_connection()
        try:
            exp = conn2.execute(
                "SELECT amount, amount_original, currency_original"
                " FROM expenses WHERE receipt_id = ?",
                [receipt_id],
            ).fetchone()
        finally:
            conn2.close()

        assert exp is not None
        assert float(exp[0]) == pytest.approx(14040.0)  # 120 * 117
        assert exp[1] == 120.0
        assert exp[2] == "EUR"

    def test_fallback_preserves_item_name_normalized(self, conn):
        """Fallback ClassificationResult carries the original item name, not the category label."""
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)  # name_raw = "hleb"
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        captured: list = []

        def _cap_persist(job, items, classifications, rule_hits, llm_results, *args, **kwargs):
            captured.extend(llm_results.values())

        with (
            patch(
                "dinary.background.classification.workflow.classify_receipt",
                side_effect=_exhausted_classify_side_effect(),
            ),
            patch(
                "dinary.background.classification.workflow.persist_classification_results",
                _cap_persist,
            ),
        ):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        assert len(captured) == 1
        assert captured[0].item_name_normalized == normalize_item_name("hleb")

    def test_fallback_alternative_category_ids_is_top_cats_tail(self, conn):
        """Fallback alternative_category_ids equals top_cats[1:]; primary not repeated."""
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        captured: list = []

        def _cap_persist(job, items, classifications, rule_hits, llm_results, *args, **kwargs):
            captured.extend(llm_results.values())

        with (
            patch(
                "dinary.background.classification.workflow.classify_receipt",
                side_effect=_exhausted_classify_side_effect(),
            ),
            patch(
                "dinary.background.classification.workflow.load_top_fallback_categories",
                return_value=[3, 1, 2, 4, 5],
            ),
            patch(
                "dinary.background.classification.workflow.persist_classification_results",
                _cap_persist,
            ),
        ):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        assert len(captured) == 1
        assert captured[0].category_id == 3
        assert captured[0].alternative_category_ids == [1, 2, 4, 5]

    def test_notify_new_work_raises_expenses_committed_no_propagation(self, conn):
        """notify_new_work raising must not propagate — expenses stay committed, job not poisoned."""
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        with (
            _classify_patch([_hleb_result(cat_id=1, conf=3)]),
            patch(
                "dinary.background.classification.persist.sheet_logging.notify_new_work",
                side_effect=RuntimeError("sheet down"),
            ),
        ):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        conn2 = storage.get_connection()
        try:
            exp_count = conn2.execute(
                "SELECT COUNT(*) FROM expenses WHERE receipt_id = ?", [receipt_id]
            ).fetchone()[0]
        finally:
            conn2.close()

        assert exp_count == 1

    def test_record_quality_raises_fallback_creates_expense(self, conn):
        """record_quality(0.0) raising on the last attempt must not block fallback creation."""
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        async def _failing_record_quality(*_args, **_kwargs):
            execution = MagicMock()
            execution.text = "bad json"
            execution.call_id = "call-test-model"
            execution.record_quality = AsyncMock(side_effect=RuntimeError("telemetry down"))
            return ClassifyOutcome(
                results=[],
                broker_unavailable=False,
                execution_failed=True,
                execution=execution,
            )

        with patch(
            "dinary.background.classification.workflow.classify_receipt",
            side_effect=_failing_record_quality,
        ):
            asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        conn2 = storage.get_connection()
        try:
            exp_count = conn2.execute(
                "SELECT COUNT(*) FROM expenses WHERE receipt_id = ?", [receipt_id]
            ).fetchone()[0]
        finally:
            conn2.close()

        assert exp_count == 1, "fallback must create an expense even when record_quality raises"

    def test_rate_missing_raises_and_no_expense(self, conn, monkeypatch):
        """When no rate is available RateMissingError is raised and no expense is stored."""
        monkeypatch.setattr(settings, "accounting_currency", "EUR")
        _seed_catalog(conn)
        conn.execute(
            "INSERT INTO receipts (client_receipt_id, url, parsed_at, purchase_datetime)"
            " VALUES ('r_nofx', 'https://x', '2026-05-01T10:00:00', '2026-05-01T10:00:00')"
        )
        receipt_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        conn.execute(
            "INSERT INTO receipt_items (receipt_id, name_raw, total_price, quantity, unit_price)"
            " VALUES (?, 'hleb', 120.0, 1, 120.0)",
            [receipt_id],
        )
        insert_job(conn, receipt_id)
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        with _classify_patch([_hleb_result(cat_id=1, conf=3)]):
            with patch(
                "dinary.background.classification.persist.get_rate",
                side_effect=ValueError("no rate"),
            ):
                with pytest.raises(RateMissingError):
                    asyncio.run(_classify_and_persist(_broker(), job, items, None, None))

        conn2 = storage.get_connection()
        try:
            exp_count = conn2.execute(
                "SELECT COUNT(*) FROM expenses WHERE receipt_id = ?", [receipt_id]
            ).fetchone()[0]
        finally:
            conn2.close()

        assert exp_count == 0


def _exhausted_classify_side_effect():
    """Return a side_effect that always returns execution_failed=True, simulating exhaustion."""

    async def _side_effect(*_args, **_kwargs):
        execution = MagicMock()
        execution.text = "bad json"
        execution.call_id = "call-test-model"
        execution.record_quality = AsyncMock()
        return ClassifyOutcome(
            results=[],
            broker_unavailable=False,
            execution_failed=True,
            execution=execution,
        )

    return _side_effect


@allure.epic("Receipts")
@allure.feature("Background tasks")
class TestLoadTopFallbackCategories:
    def test_raises_when_fewer_than_5_active_categories(self, conn):
        conn.execute(
            "INSERT INTO category_groups (id, name, sort_order, is_active) VALUES (1, 'G', 1, 1)"
        )
        conn.execute("INSERT INTO categories (id, name, group_id, is_active) VALUES (1, 'a', 1, 1)")
        conn.execute("INSERT INTO categories (id, name, group_id, is_active) VALUES (2, 'b', 1, 1)")
        conn.close()

        with pytest.raises(InsufficientCategoriesError):
            load_top_fallback_categories(6)

    def test_pads_with_active_categories_when_no_history(self, conn):
        conn.execute(
            "INSERT INTO category_groups (id, name, sort_order, is_active) VALUES (1, 'G', 1, 1)"
        )
        for i in range(1, 7):
            conn.execute(
                f"INSERT INTO categories (id, name, group_id, is_active) VALUES ({i}, 'c{i}', 1, 1)"
            )
        conn.close()

        result = load_top_fallback_categories(6)

        assert result == [1, 2, 3, 4, 5, 6]

    def test_returns_only_visible_category_for_single_category_request(self, conn):
        conn.execute(
            "INSERT INTO category_groups (id, name, sort_order, is_active) VALUES (1, 'G', 1, 1)"
        )
        conn.execute("INSERT INTO categories (id, name, group_id) VALUES (1, 'only', 1)")
        conn.close()

        assert load_top_fallback_categories(1) == [1]

    def test_returns_top_history_then_pads(self, conn):
        conn.execute(
            "INSERT INTO category_groups (id, name, sort_order, is_active) VALUES (1, 'G', 1, 1)"
        )
        for i in range(1, 8):
            conn.execute(
                f"INSERT INTO categories (id, name, group_id, is_active) VALUES ({i}, 'c{i}', 1, 1)"
            )
        conn.execute("INSERT INTO receipts (client_receipt_id, url) VALUES ('r1', 'https://x')")
        rid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        for j in range(3):
            conn.execute(
                "INSERT INTO expenses (client_expense_id, datetime, amount, amount_original,"
                " currency_original, category_id, receipt_id)"
                " VALUES (?, datetime('now'), 100, 100, 'RSD', 5, ?)",
                [f"e5-{j}", rid],
            )
        conn.execute(
            "INSERT INTO expenses (client_expense_id, datetime, amount, amount_original,"
            " currency_original, category_id, receipt_id)"
            " VALUES ('e6', datetime('now'), 100, 100, 'RSD', 6, ?)",
            [rid],
        )
        conn.close()

        result = load_top_fallback_categories(4)

        assert result[0] == 5
        assert result[1] == 6
        assert len(result) == 4
        assert 5 not in result[2:]
        assert 6 not in result[2:]

    def test_padding_excludes_categories_already_in_history(self, conn):
        conn.execute(
            "INSERT INTO category_groups (id, name, sort_order, is_active) VALUES (1, 'G', 1, 1)"
        )
        for i in range(1, 7):
            conn.execute(
                f"INSERT INTO categories (id, name, group_id, is_active) VALUES ({i}, 'c{i}', 1, 1)"
            )
        conn.execute("INSERT INTO receipts (client_receipt_id, url) VALUES ('r1', 'https://x')")
        rid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        for cat_id in [3, 4, 5]:
            conn.execute(
                "INSERT INTO expenses (client_expense_id, datetime, amount, amount_original,"
                " currency_original, category_id, receipt_id)"
                " VALUES (?, datetime('now'), 100, 100, 'RSD', ?, ?)",
                [f"e{cat_id}", cat_id, rid],
            )
        conn.close()

        result = load_top_fallback_categories(6)

        assert len(result) == 6
        assert len(set(result)) == 6, "no duplicates"
        for cat_id in [1, 2, 3, 4, 5, 6]:
            assert cat_id in result


_HLEB_BATCH = PreparedBatch(
    items=[],
    needs_journal_correction=False,
    rule_hits={},
    llm_queue=[(1, "hleb")],
    norms={1: "hleb"},
    cutoff=("2026-05-01T10:00:00+02:00", 0),
    categories={1: "x"},
    tags={},
    examples=[],
)


@allure.epic("Receipts")
@allure.feature("Background tasks")
class TestRunLLMPass:
    def test_single_provider_one_attempt_on_success(self):
        """provider_count=1 → max_attempts=1; success on first attempt."""
        broker = MagicMock(spec=llmbroker.AsyncBroker)
        broker.count = AsyncMock(return_value=1)
        job = _make_job(receipt_id=1)
        expected = ClassificationResult(
            item_name_normalized="hleb", category_id=1, confidence_level=3
        )
        outcome = ClassifyOutcome(
            results=[expected],
            broker_unavailable=False,
            execution_failed=False,
            execution=_make_execution(),
        )
        with patch(
            "dinary.background.classification.workflow.classify_receipt",
            return_value=outcome,
        ) as mock_classify:
            results, execution = asyncio.run(_run_llm_pass(broker, job, _HLEB_BATCH))
        assert mock_classify.call_count == 1
        assert results[1] == expected
        assert execution.call_id == "call-test-model"

    def test_accepted_outcome_records_positive_quality(self):
        """An accepted reply records a positive (1.0) quality rating on that model."""
        broker = MagicMock(spec=llmbroker.AsyncBroker)
        broker.count = AsyncMock(return_value=1)
        job = _make_job(receipt_id=1)
        execution = _make_execution()
        outcome = ClassifyOutcome(
            results=[
                ClassificationResult(item_name_normalized="hleb", category_id=1, confidence_level=3)
            ],
            broker_unavailable=False,
            execution_failed=False,
            execution=execution,
        )
        with patch(
            "dinary.background.classification.workflow.classify_receipt",
            return_value=outcome,
        ):
            asyncio.run(_run_llm_pass(broker, job, _HLEB_BATCH))
        execution.record_quality.assert_awaited_once_with(1.0)

    def test_three_providers_all_fail_raises_exhausted_after_3_calls(self):
        """provider_count=3 → max_attempts=3; all fail → ClassificationExhaustedError after 3 calls."""
        broker = MagicMock(spec=llmbroker.AsyncBroker)
        broker.count = AsyncMock(return_value=3)
        job = _make_job(receipt_id=1)
        with patch(
            "dinary.background.classification.workflow.classify_receipt",
            side_effect=_exhausted_classify_side_effect(),
        ) as mock_classify:
            with pytest.raises(ClassificationExhaustedError):
                asyncio.run(_run_llm_pass(broker, job, _HLEB_BATCH))
        assert mock_classify.call_count == 3

    def test_provider_count_above_3_caps_attempts_at_3(self):
        """provider_count=5 → max_attempts capped at 3, not 5."""
        broker = MagicMock(spec=llmbroker.AsyncBroker)
        broker.count = AsyncMock(return_value=5)
        job = _make_job(receipt_id=1)
        with patch(
            "dinary.background.classification.workflow.classify_receipt",
            side_effect=_exhausted_classify_side_effect(),
        ) as mock_classify:
            with pytest.raises(ClassificationExhaustedError):
                asyncio.run(_run_llm_pass(broker, job, _HLEB_BATCH))
        assert mock_classify.call_count == 3

    def test_record_quality_raises_still_raises_exhausted(self):
        """record_quality(0.0) raising must not prevent ClassificationExhaustedError."""
        broker = MagicMock(spec=llmbroker.AsyncBroker)
        broker.count = AsyncMock(return_value=1)
        job = _make_job(receipt_id=1)

        async def _failing_record_quality(*_args, **_kwargs):
            execution = MagicMock()
            execution.text = "bad json"
            execution.call_id = "call-test-model"
            execution.record_quality = AsyncMock(side_effect=RuntimeError("telemetry down"))
            return ClassifyOutcome(
                results=[],
                broker_unavailable=False,
                execution_failed=True,
                execution=execution,
            )

        with patch(
            "dinary.background.classification.workflow.classify_receipt",
            side_effect=_failing_record_quality,
        ):
            with pytest.raises(ClassificationExhaustedError):
                asyncio.run(_run_llm_pass(broker, job, _HLEB_BATCH))

    def test_second_attempt_succeeds_after_first_fails(self):
        """provider_count=2 → max_attempts=2; first fails, second succeeds."""
        broker = MagicMock(spec=llmbroker.AsyncBroker)
        broker.count = AsyncMock(return_value=2)
        job = _make_job(receipt_id=1)
        expected = ClassificationResult(
            item_name_normalized="hleb", category_id=1, confidence_level=3
        )
        call_count = {"n": 0}

        async def _side_effect(*_args, **_kwargs):
            call_count["n"] += 1
            execution = MagicMock()
            execution.text = "ok"
            execution.call_id = "call-test-model"
            execution.record_quality = AsyncMock()
            if call_count["n"] == 1:
                return ClassifyOutcome(
                    results=[], broker_unavailable=False, execution_failed=True, execution=execution
                )
            return ClassifyOutcome(
                results=[expected],
                broker_unavailable=False,
                execution_failed=False,
                execution=execution,
            )

        with patch(
            "dinary.background.classification.workflow.classify_receipt",
            side_effect=_side_effect,
        ) as mock_classify:
            results, execution = asyncio.run(_run_llm_pass(broker, job, _HLEB_BATCH))
        assert mock_classify.call_count == 2
        assert results[1] == expected
        assert execution.call_id == "call-test-model"


@allure.epic("Receipts")
@allure.feature("Background tasks")
class TestDrainAllPending:
    def test_cancelled_job_does_not_propagate(self):
        """CancelledError from a gather result must be logged, not propagated."""
        broker = MagicMock(spec=llmbroker.AsyncBroker)
        job = _make_job(receipt_id=99)

        async def _raise_cancelled(*_args, **_kwargs):
            raise asyncio.CancelledError()

        with (
            patch(
                "dinary.background.classification.task._claim_all_pending",
                return_value=[job],
            ),
            patch(
                "dinary.background.classification.task._process_job",
                side_effect=_raise_cancelled,
            ),
        ):
            asyncio.run(_drain_all_pending(broker))


@allure.epic("Receipts")
@allure.feature("Background tasks")
class TestCheckStoreAlreadyResolved:
    def test_null_chain_id_returns_store_id_with_none_chain(self, conn):
        """stores.chain_id = NULL must return (store_id, None), not None — store is resolved, chain is pending."""
        conn.execute("INSERT INTO stores (name) VALUES ('NULL CHAIN STORE')")
        store_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO receipts (client_receipt_id, url, parsed_at, store_id)"
            " VALUES ('r_nullchain', 'https://x', '2026-05-01T10:00:00', ?)",
            [store_id],
        )
        receipt_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()

        result = _check_store_already_resolved(receipt_id)
        assert result == (store_id, None)


@allure.epic("Receipts")
@allure.feature("Background tasks")
class TestPersistRollbackSafety:
    @pytest.fixture(autouse=True)
    def _no_fx_conversion(self, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "RSD")

    def test_write_failure_propagates_original_exception(self, conn, monkeypatch):
        """Write failures inside the transaction must reach the caller unchanged."""
        _seed_catalog(conn)
        receipt_id = _seed_receipt(conn)
        job = claim_next_job(conn)
        items = get_receipt_items(conn, receipt_id)
        conn.close()

        def _bad_write(*_args, **_kw):
            raise RuntimeError("intentional write failure")

        monkeypatch.setattr(
            "dinary.background.classification.persist._write_single_item",
            _bad_write,
        )

        with pytest.raises(RuntimeError, match="intentional write failure"):
            persist_classification_results(
                job,
                items,
                {item.id: (1, 3) for item in items},
                {},
                {},
                (None, None),
                {item.id: normalize_item_name(item.name_raw) for item in items},
                PersistenceOptions(cutoff=("2026-05-01T10:00:00+02:00", 0)),
            )
        with storage.connection() as read_conn:
            assert (
                read_conn.execute("SELECT COUNT(*) FROM classification_batches").fetchone()[0] == 0
            )

    def test_best_effort_rollback_suppresses_secondary_error(self, tmp_path):
        """best_effort_rollback on a closed connection must not raise.

        This is what prevents a failed ROLLBACK from masking the original
        exception in persist_classification_results's except BaseException block.
        """
        from dinary.db.storage import best_effort_rollback

        c = connect(str(tmp_path / "t.db"))
        c.close()
        best_effort_rollback(c, context="test")  # must not raise


@allure.epic("Infrastructure")
@allure.feature("Storage")
class TestConnectRowFactory:
    def test_connection_has_row_factory_set(self, tmp_path):
        """connect() must return a connection with row_factory=sqlite3.Row so
        named column access works without per-call cursor setup."""
        db_path = tmp_path / "test.db"
        con = connect(str(db_path))
        try:
            con.execute("CREATE TABLE t (id INTEGER, name TEXT)")
            con.execute("INSERT INTO t VALUES (1, 'hello')")
            row = con.execute("SELECT id, name FROM t").fetchone()
            assert row["name"] == "hello"
            assert row["id"] == 1
            assert row[0] == 1  # integer indexing must still work
        finally:
            con.close()

    def test_read_only_connection_has_row_factory_set(self, tmp_path):
        """read_only=True path must also set row_factory."""
        db_path = tmp_path / "test_ro.db"
        rw = connect(str(db_path))
        rw.execute("CREATE TABLE t (id INTEGER)")
        rw.execute("INSERT INTO t VALUES (42)")
        rw.close()

        ro = connect(str(db_path), read_only=True)
        try:
            row = ro.execute("SELECT id FROM t").fetchone()
            assert row["id"] == 42
        finally:
            ro.close()
