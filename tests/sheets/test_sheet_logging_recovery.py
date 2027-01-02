"""Failures and interruptions: every expense ends up in the sheet exactly once."""

import sqlite3
from datetime import date
from unittest.mock import MagicMock

import allure
import pytest

import tasks.sheet_jobs
from dinary.background.sheet_logging import row_batches, sheet_logging
from dinary.background.sheet_logging.sheets_write import ensure_category_row

from _fake_worksheet import COL_AMOUNT, COL_MARKER, FakeWorksheet, sheet_row
from _sheet_logging_helpers import (  # noqa: F401  (autouse + fixtures)
    _reset_backoff,
    add_expense,
    api_error,
    data_dir,
    execute,
    jobs,
    ledger,
    worksheet,
)

LOST_RESPONSE = TimeoutError("read timed out")


def _bad_request():
    return api_error(400, {"error": {"code": 400, "message": "bad request"}})


def _sweep_after_backoff() -> dict:
    sheet_logging._backoff.reset()
    return sheet_logging.drain_pending()


def _amount(worksheet, category="Food", month=4):
    return worksheet.row_of(2026, month, category)[COL_AMOUNT - 1]


class _ProcessKilledError(BaseException):
    pass


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
@allure.story("Recovery")
class TestUnknownOutcome:
    def test_lost_response_halts_the_sweep_and_keeps_the_batch(self, ledger, worksheet):
        first = [add_expense("a"), add_expense("b")]
        other = add_expense("c", category_id=2)
        worksheet.fail_row_write(LOST_RESPONSE, landed=True)

        summary = sheet_logging.drain_pending()

        batch_id = worksheet.row_of(2026, 4, "Food")[COL_MARKER - 1]
        assert jobs() == [
            *[(pk, "in_progress", batch_id) for pk in first],
            (other, "pending", None),
        ]
        assert (summary["failed"], summary["rows_written"]) == (2, 0)
        assert sheet_logging._backoff.is_active()

    def test_landed_write_is_not_repeated(self, ledger, worksheet):
        add_expense("a", "10")
        add_expense("b", "20")
        worksheet.fail_row_write(LOST_RESPONSE, landed=True)
        sheet_logging.drain_pending()

        summary = _sweep_after_backoff()

        assert _amount(worksheet) == 30
        assert (summary["already_logged"], summary["appended"]) == (2, 0)
        assert worksheet.row_writes == 1
        assert jobs() == []

    def test_write_that_did_not_land_is_repeated_once(self, ledger, worksheet):
        add_expense("a", "10")
        add_expense("b", "20")
        worksheet.fail_row_write(LOST_RESPONSE, landed=False)
        sheet_logging.drain_pending()

        assert _sweep_after_backoff()["appended"] == 2
        sheet_logging.drain_pending()

        assert _amount(worksheet) == 30
        assert jobs() == []

    def test_process_stopped_after_the_write(self, ledger, worksheet, monkeypatch):
        add_expense("a", "10")
        with monkeypatch.context() as patched:
            patched.setattr(
                sheet_logging, "clear_batch", MagicMock(side_effect=_ProcessKilledError)
            )
            with pytest.raises(_ProcessKilledError):
                sheet_logging.drain_pending()
        add_expense("b", "20")

        summary = sheet_logging.drain_pending()

        assert _amount(worksheet) == 30
        assert (summary["already_logged"], summary["appended"]) == (1, 1)
        assert jobs() == []

    def test_batch_id_is_saved_before_the_write(self, ledger, worksheet):
        pk = add_expense("a")
        seen = []
        worksheet.before_row_write = lambda: seen.extend(jobs())
        sheet_logging.drain_pending()
        assert seen == [(pk, "in_progress", worksheet.row_of(2026, 4, "Food")[COL_MARKER - 1])]

    @pytest.mark.parametrize(
        "change",
        [
            pytest.param("UPDATE expenses SET amount_original = 99, category_id = 2", id="edit"),
            pytest.param("UPDATE expenses SET datetime = '2026-05-01 10:00:00'", id="moved-month"),
            pytest.param("UPDATE sheet_mapping SET sheet_category = 'Other'", id="map-change"),
        ],
    )
    def test_landed_batch_survives_a_later_change(self, ledger, worksheet, change):
        add_expense("a", "10")
        worksheet.fail_row_write(LOST_RESPONSE, landed=True)
        sheet_logging.drain_pending()
        execute(change)

        assert _sweep_after_backoff()["already_logged"] == 1
        assert _amount(worksheet) == 10
        assert worksheet.row_writes == 1

    def test_landed_batch_with_a_deleted_member(self, ledger, worksheet):
        pk = add_expense("a", "10")
        add_expense("b", "20")
        worksheet.fail_row_write(LOST_RESPONSE, landed=True)
        sheet_logging.drain_pending()
        execute("DELETE FROM sheet_logging_jobs WHERE expense_id = ?", [pk])
        execute("DELETE FROM expenses WHERE id = ?", [pk])

        assert _sweep_after_backoff()["already_logged"] == 1
        assert _amount(worksheet) == 30
        assert jobs() == []

    def test_marker_is_found_in_a_moved_row(self, ledger, worksheet):
        add_expense("a", "10")
        worksheet.fail_row_write(LOST_RESPONSE, landed=True)
        sheet_logging.drain_pending()
        worksheet.rows.insert(1, sheet_row(2026, 5, "Food"))

        assert _sweep_after_backoff()["already_logged"] == 1
        assert worksheet.row_writes == 1

    @pytest.mark.parametrize("status", ["pending", "in_progress", "poisoned"])
    def test_marker_of_an_earlier_release(self, ledger, worksheet, status):
        worksheet.rows = FakeWorksheet([sheet_row(2026, 4, "Food", amount="=10", j="a")]).rows
        add_expense("a", "10")
        add_expense("b", "20")
        execute(
            "UPDATE sheet_logging_jobs SET status = ?, claim_token = 'hex' WHERE expense_id = 1",
            [status],
        )

        summary = sheet_logging.drain_pending()

        assert (summary["already_logged"], summary["appended"]) == (1, 1)
        assert _amount(worksheet) == 30
        assert jobs() == []


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
@allure.story("Recovery")
class TestPermanentError:
    def test_poisons_its_row_only(self, ledger, worksheet):
        worksheet.rows = FakeWorksheet([sheet_row(2026, 4, "Food", amount="#REF!")]).rows
        pk = add_expense("a")
        add_expense("b", "20", category_id=2)

        summary = sheet_logging.drain_pending()

        assert (summary["poisoned"], summary["appended"]) == (1, 1)
        assert _amount(worksheet) == "#REF!"
        assert _amount(worksheet, "Cafe") == 20
        [(status, error)] = execute("SELECT status, last_error FROM sheet_logging_jobs")
        assert status == "poisoned"
        assert "B2" in error
        assert [job[0] for job in jobs()] == [pk]
        assert not sheet_logging._backoff.is_active()

    def test_poisoned_batch_that_landed_is_cleared(self, ledger, worksheet):
        add_expense("a", "10")
        worksheet.fail_row_write(_bad_request(), landed=True)
        assert sheet_logging.drain_pending()["poisoned"] == 1

        assert sheet_logging.drain_pending()["already_logged"] == 1
        assert _amount(worksheet) == 10
        assert jobs() == []

    def test_poisoned_batch_that_did_not_land_stays_poisoned(self, ledger, worksheet):
        pk = add_expense("a", "10")
        worksheet.fail_row_write(_bad_request(), landed=False)
        sheet_logging.drain_pending()

        sheet_logging.drain_pending()

        assert jobs() == [(pk, "poisoned", None)]
        assert "APIError" in execute("SELECT last_error FROM sheet_logging_jobs")[0][0]
        worksheet.calls.clear()
        sheet_logging.drain_pending()
        assert worksheet.calls == []

    @pytest.mark.parametrize("landed", [True, False])
    def test_requeued_batch_is_counted_once(self, ledger, worksheet, landed):
        add_expense("a", "10")
        worksheet.fail_row_write(_bad_request(), landed=landed)
        sheet_logging.drain_pending()
        for statement in tasks.sheet_jobs._REQUEUE_STATEMENTS:
            execute(statement)

        sheet_logging.drain_pending()

        assert _amount(worksheet) == 10
        assert jobs() == []

    def test_grid_is_read_again_after_a_failed_insertion(self, ledger, worksheet, monkeypatch):
        """The blank row that insertion left behind shifts the rows below it."""
        worksheet.rows = FakeWorksheet([sheet_row(2026, 3, "Food", amount=5)]).rows
        add_expense("a")
        add_expense("b", "20", day=date(2026, 3, 1))
        failures = [_bad_request()]

        def ensure(ws, *args, **kwargs):
            if failures:
                ws.insert_rows([[]], row=2)
                raise failures.pop()
            return ensure_category_row(ws, *args, **kwargs)

        monkeypatch.setattr(sheet_logging, "ensure_category_row", ensure)

        summary = sheet_logging.drain_pending()

        assert (summary["poisoned"], summary["appended"]) == (1, 1)
        assert _amount(worksheet, month=3) == 25


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
@allure.story("Recovery")
class TestDatabaseError:
    """A locked database says nothing about the expense, so it never poisons."""

    @pytest.mark.parametrize("failing", ["claim_batch", "clear_batch"])
    def test_around_the_write(self, ledger, worksheet, monkeypatch, failing):
        add_expense("a", "10")
        add_expense("b", "20", category_id=2)
        real = getattr(sheet_logging, failing)
        errors = [sqlite3.OperationalError("database is locked")]

        def flaky(*args):
            if errors:
                raise errors.pop()
            return real(*args)

        monkeypatch.setattr(sheet_logging, failing, flaky)

        summary = sheet_logging.drain_pending()
        assert (summary["failed"], summary["appended"], summary["poisoned"]) == (1, 1, 0)
        assert len(jobs()) == 1

        sheet_logging.drain_pending()
        assert (_amount(worksheet), _amount(worksheet, "Cafe")) == (10, 20)
        assert jobs() == []

    def test_while_poisoning(self, ledger, worksheet, monkeypatch):
        add_expense("a", "10")
        worksheet.fail_row_write(_bad_request(), landed=True)
        monkeypatch.setattr(
            sheet_logging,
            "poison_batch",
            MagicMock(side_effect=sqlite3.OperationalError("locked")),
        )
        assert sheet_logging.drain_pending()["failed"] == 1

        assert sheet_logging.drain_pending()["already_logged"] == 1
        assert _amount(worksheet) == 10

    def test_while_resolving_or_looking_up_a_rate(self, ledger, worksheet, monkeypatch):
        add_expense("a", "10")
        locked = MagicMock(side_effect=sqlite3.OperationalError("locked"))
        for name in ("get_expense_by_id", "get_rate"):
            with monkeypatch.context() as patched:
                patched.setattr(row_batches, name, locked)
                summary = sheet_logging.drain_pending()
            assert (summary["failed"], summary["poisoned"]) == (1, 0)
        assert worksheet.row_writes == 0

        sheet_logging.drain_pending()
        assert _amount(worksheet) == 10
