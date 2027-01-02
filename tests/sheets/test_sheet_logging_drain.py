"""What a sweep puts into the sheet, checked on the final cells."""

import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock

import allure
import pytest

from dinary.background.sheet_logging import row_batches, sheet_logging
from dinary.background.sheet_logging.sheets_write import ensure_category_row

from _fake_worksheet import COL_AMOUNT, COL_COMMENT, COL_MARKER, COL_RATE, FakeWorksheet, sheet_row
from _sheet_logging_helpers import (  # noqa: F401  (autouse + fixtures)
    _reset_backoff,
    add_expense,
    data_dir,
    execute,
    jobs,
    ledger,
    worksheet,
)


def _use_rows(worksheet: FakeWorksheet, *rows) -> None:
    worksheet.rows = FakeWorksheet(rows).rows


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
@allure.story("Drain pending")
class TestRowTotals:
    def test_expenses_of_one_row_are_added_together(self, ledger, worksheet):
        _use_rows(worksheet, sheet_row(2026, 4, "Food", amount="=100+50", comment="old"))
        add_expense("a", "10.10", comment="milk")
        add_expense("b", "20.20", day=date(2026, 4, 2))
        add_expense("c", "2", comment="bread", currency="EUR")

        summary = sheet_logging.drain_pending()

        row = worksheet.row_of(2026, 4, "Food")
        assert row[COL_AMOUNT - 1] == 414.3
        assert row[COL_COMMENT - 1] == "old; milk; bread"
        assert row[COL_RATE - 1] == 117
        assert str(uuid.UUID(row[COL_MARKER - 1])) == row[COL_MARKER - 1]
        assert worksheet.calls.count("read_row") == worksheet.calls.count("write_row") == 1
        assert jobs() == []
        assert summary == {
            "attempted": 3,
            "appended": 3,
            "already_logged": 0,
            "failed": 0,
            "noop_orphan": 0,
            "poisoned": 0,
            "rows_written": 1,
            "cap_reached": False,
        }

    def test_rows_differ_by_year_month_and_category(self, ledger, worksheet):
        _use_rows(worksheet, sheet_row(2026, 4, "Food", amount=5))
        add_expense("a", "1", day=date(2027, 4, 1))
        add_expense("b", "2")
        add_expense("c", "4", day=date(2026, 5, 1))
        add_expense("d", "8", category_id=2)
        add_expense("e", "16", day=date(2027, 4, 30))

        summary = sheet_logging.drain_pending()

        assert worksheet.row_of(2027, 4, "Food")[COL_AMOUNT - 1] == 17
        assert worksheet.row_of(2026, 4, "Food")[COL_AMOUNT - 1] == 7
        assert worksheet.row_of(2026, 5, "Food")[COL_AMOUNT - 1] == 4
        assert worksheet.row_of(2026, 4, "Cafe")[COL_AMOUNT - 1] == 8
        assert len(worksheet.rows) == 5
        assert (summary["appended"], summary["rows_written"]) == (5, 4)

    def test_unmapped_category_falls_back_to_its_name(self, ledger, worksheet):
        execute("DELETE FROM sheet_mapping")
        add_expense("a", "7")
        sheet_logging.drain_pending()
        assert worksheet.row_of(2026, 4, "food", "")[COL_AMOUNT - 1] == 7

    def test_undated_row_takes_one_batch_per_sweep(self, ledger, worksheet):
        _use_rows(worksheet, ["", "", "", "Food", "Essentials", "", 4])
        add_expense("a", "1")
        add_expense("b", "2", day=date(2027, 4, 1))

        assert sheet_logging.drain_pending()["appended"] == 1
        assert sheet_logging.drain_pending()["appended"] == 1
        assert worksheet.rows[1][COL_AMOUNT - 1] == 3
        assert jobs() == []


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
@allure.story("Drain pending")
class TestMissingRate:
    def test_others_in_the_row_are_written_and_the_date_is_asked_once(
        self,
        ledger,
        worksheet,
        monkeypatch,
    ):
        get_rate = MagicMock(side_effect=ValueError("no rate"))
        monkeypatch.setattr(row_batches, "get_rate", get_rate)
        waiting = [add_expense(f"eur{i}", "1", currency="EUR") for i in range(3)]
        add_expense("rsd", "50")

        summary = sheet_logging.drain_pending()

        row = worksheet.row_of(2026, 4, "Food")
        assert (row[COL_AMOUNT - 1], row[COL_RATE - 1]) == (50, "")
        assert (summary["appended"], summary["failed"]) == (1, 3)
        assert jobs() == [(pk, "pending", None) for pk in waiting]
        get_rate.assert_called_once()

        monkeypatch.setattr(row_batches, "get_rate", lambda *_args: Decimal(100))
        sheet_logging.drain_pending()
        row = worksheet.row_of(2026, 4, "Food")
        assert (row[COL_AMOUNT - 1], row[COL_RATE - 1]) == (350, 100)

    def test_rate_comes_from_the_first_expense_that_has_one(self, ledger, worksheet, monkeypatch):
        known = {date(2026, 4, 2): Decimal(110), date(2026, 4, 3): Decimal(120)}

        def get_rate(_con, day, *_currencies):
            if day not in known:
                raise ValueError("no rate")
            return known[day]

        monkeypatch.setattr(row_batches, "get_rate", get_rate)
        for day in (1, 2, 3):
            add_expense(f"e{day}", day=date(2026, 4, day))

        sheet_logging.drain_pending()

        assert worksheet.row_of(2026, 4, "Food")[COL_RATE - 1] == 110


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
@allure.story("Drain pending")
class TestUnexportableExpenses:
    def test_imported_expense_is_poisoned(self, ledger, worksheet):
        pk = add_expense(None)
        assert sheet_logging.drain_pending()["poisoned"] == 1
        assert worksheet.row_writes == 0
        assert execute("SELECT expense_id, status, last_error FROM sheet_logging_jobs") == [
            (
                pk,
                "poisoned",
                f"UnexportableExpenseError: Runtime expense pk={pk} has no client_expense_id",
            ),
        ]

    def test_unknown_category_is_poisoned_and_the_rest_is_written(
        self,
        ledger,
        worksheet,
        monkeypatch,
    ):
        real = row_batches.logging_projection
        monkeypatch.setattr(
            row_batches,
            "logging_projection",
            lambda con, **kw: None if kw["category_id"] == 2 else real(con, **kw),
        )
        pk = add_expense("a", category_id=2)
        add_expense("b", "5")

        summary = sheet_logging.drain_pending()

        assert (summary["poisoned"], summary["appended"]) == (1, 1)
        assert jobs() == [(pk, "poisoned", None)]

    def test_job_of_a_missing_expense_is_deleted(self, ledger, worksheet, monkeypatch):
        add_expense("a")
        monkeypatch.setattr(row_batches, "get_expense_by_id", lambda *_args: None)
        assert sheet_logging.drain_pending()["noop_orphan"] == 1
        assert jobs() == []


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
@allure.story("Drain pending")
class TestChangedBetweenGroupingAndWriting:
    @pytest.fixture
    def change_after_grouping(self, monkeypatch):
        """Runs SQL while the sweep creates the row of the first expense, the cafe one."""

        def arrange(*statements: str) -> None:
            pending = list(statements)

            def ensure(*args, **kwargs):
                while pending:
                    execute(pending.pop(0))
                return ensure_category_row(*args, **kwargs)

            monkeypatch.setattr(sheet_logging, "ensure_category_row", ensure)

        add_expense("first", "1", category_id=2)
        return arrange

    def test_deleted_expense_is_dropped(self, ledger, change_after_grouping, worksheet):
        pk = add_expense("a", "10")
        add_expense("b", "20")
        change_after_grouping(
            f"DELETE FROM sheet_logging_jobs WHERE expense_id = {pk}",
            f"DELETE FROM expenses WHERE id = {pk}",
        )
        sheet_logging.drain_pending()
        assert worksheet.row_of(2026, 4, "Food")[COL_AMOUNT - 1] == 20
        assert jobs() == []

    def test_edited_amount_is_used(self, ledger, change_after_grouping, worksheet):
        pk = add_expense("a", "10")
        change_after_grouping(f"UPDATE expenses SET amount_original = 11 WHERE id = {pk}")
        sheet_logging.drain_pending()
        assert worksheet.row_of(2026, 4, "Food")[COL_AMOUNT - 1] == 11

    def test_expense_moved_to_another_row_waits(self, ledger, change_after_grouping, worksheet):
        pk = add_expense("a", "10")
        add_expense("b", "20")
        change_after_grouping(f"UPDATE expenses SET category_id = 2 WHERE id = {pk}")

        sheet_logging.drain_pending()
        assert worksheet.row_of(2026, 4, "Food")[COL_AMOUNT - 1] == 20
        assert jobs() == [(pk, "pending", None)]

        sheet_logging.drain_pending()
        assert worksheet.row_of(2026, 4, "Cafe")[COL_AMOUNT - 1] == 11
        assert jobs() == []
