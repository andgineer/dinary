"""``sheet_logging_jobs`` queue: batch claims, and what reconciliation does with them."""

from datetime import datetime

import allure
import pytest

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
from dinary.db import storage
from dinary.db.expenses import ExpensePayload, insert_expense

from _ledger_repo_helpers import (  # noqa: F401  (autouse + fixtures)
    data_dir,
    fresh_db,
    populated_catalog,
)


@pytest.fixture
def con(populated_catalog):
    """Three queued expenses with IDs 1-3 and client IDs c1-c3."""
    with storage.connection() as connection:
        for number in (1, 2, 3):
            insert_expense(
                connection,
                ExpensePayload(
                    client_expense_id=f"c{number}",
                    expense_datetime=datetime(2026, 1, 1, 12),
                    amount=1.0,
                    amount_original=1.0,
                    currency_original="EUR",
                    category_id=1,
                    comment="",
                    tag_ids=[],
                ),
                enqueue_logging=True,
            )
        yield connection


def _jobs(con) -> dict[int, tuple]:
    rows = con.execute("SELECT expense_id, status, claim_token, claimed_at FROM sheet_logging_jobs")
    return {row[0]: (row[1], row[2], row[3] is not None) for row in rows}


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
class TestBatchClaims:
    def test_claim_then_clear(self, con):
        assert claim_batch(con, "batch", [1, 2]) == [1, 2]
        assert _jobs(con)[1] == ("in_progress", "batch", True)
        clear_batch(con, "batch")
        assert list_logging_jobs(con) == [3]

    def test_claim_is_committed_with_full_durability(self, con):
        claim_batch(con, "batch", [1])
        full = 2
        assert con.execute("PRAGMA synchronous").fetchone()[0] == full

    def test_only_free_jobs_are_claimed(self, con):
        claim_batch(con, "other", [1])
        poison_logging_job(con, 2, "boom")
        assert claim_batch(con, "batch", [1, 2, 3, 99]) == [3]
        assert _jobs(con)[1] == ("in_progress", "other", True)

    def test_requeued_job_is_not_free_until_reconciled(self, con):
        con.execute("UPDATE sheet_logging_jobs SET claim_token = 'old' WHERE expense_id = 1")
        assert list_logging_jobs(con) == [2, 3]
        assert claim_batch(con, "batch", [1]) == []
        reconcile_logging_jobs(con, set())
        assert claim_batch(con, "batch", [1]) == [1]

    def test_released_member_leaves_the_batch(self, con):
        claim_batch(con, "batch", [1, 2])
        release_batch_member(con, "other", 2)
        release_batch_member(con, "batch", 1)
        assert _jobs(con)[1] == ("pending", None, False)
        assert _jobs(con)[2] == ("in_progress", "batch", True)

    def test_poisoned_batch_keeps_its_id(self, con):
        claim_batch(con, "batch", [1, 2])
        poison_batch(con, "batch", "boom")
        assert _jobs(con)[1][:2] == _jobs(con)[2][:2] == ("poisoned", "batch")
        assert _jobs(con)[3][:2] == ("pending", None)
        assert list_logging_jobs(con) == [3]

    def test_delete_removes_one_job(self, con):
        delete_logging_job(con, 2)
        assert list_logging_jobs(con) == [1, 3]


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
class TestHasWork:
    def test_poisoned_job_counts_only_with_a_batch(self, con):
        assert has_logging_work(con)
        claim_batch(con, "batch", [1, 2, 3])
        poison_batch(con, "batch", "boom")
        assert has_logging_work(con)
        reconcile_logging_jobs(con, set())
        assert not has_logging_work(con)

    def test_empty_queue(self, con):
        con.execute("DELETE FROM sheet_logging_jobs")
        assert not has_logging_work(con)


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
class TestReconcile:
    @pytest.mark.parametrize("status", ["pending", "in_progress", "poisoned"])
    @pytest.mark.parametrize("marker", ["batch", "c1"])
    def test_landed_job_is_deleted(self, con, status, marker):
        claim_batch(con, "batch", [1])
        con.execute("UPDATE sheet_logging_jobs SET status = ? WHERE expense_id = 1", [status])
        assert reconcile_logging_jobs(con, {marker, "unrelated"}) == 1
        assert list(_jobs(con)) == [2, 3]

    @pytest.mark.parametrize(
        ("status", "expected"),
        [("pending", "pending"), ("in_progress", "pending"), ("poisoned", "poisoned")],
    )
    def test_claim_of_a_job_that_did_not_land_is_dropped(self, con, status, expected):
        claim_batch(con, "batch", [1])
        con.execute("UPDATE sheet_logging_jobs SET status = ? WHERE expense_id = 1", [status])
        assert reconcile_logging_jobs(con, {"unrelated"}) == 0
        assert _jobs(con)[1] == (expected, None, False)
