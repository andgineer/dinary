"""When a sweep runs at all, how many rows it takes, and what it costs in API calls."""

from datetime import date
from unittest.mock import MagicMock

import allure
import pytest

from dinary.background.sheet_logging import sheet_logging
from dinary.config import settings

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


def _add_rows(rows: int, per_row: int = 1) -> None:
    for number in range(rows * per_row):
        add_expense(f"e{number}", day=date(2026, 1 + number % rows, 5))


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
class TestSweepStart:
    def test_disabled_without_a_spreadsheet(self, monkeypatch):
        monkeypatch.setattr(settings, "sheet_logging_spreadsheet", "")
        assert sheet_logging.drain_pending() == {"disabled": True}

    def test_active_backoff_short_circuits(self, ledger, worksheet):
        add_expense("a")
        sheet_logging._backoff.activate()
        assert sheet_logging.drain_pending() == {"backoff_active": True}
        assert worksheet.calls == []

    def test_empty_queue_makes_no_calls(self, ledger, worksheet):
        assert sheet_logging.drain_pending()["attempted"] == 0
        assert worksheet.calls == []

    def test_poisoned_jobs_without_a_batch_make_no_calls(self, ledger, worksheet):
        add_expense("a")
        execute("UPDATE sheet_logging_jobs SET status = 'poisoned'")
        sheet_logging.drain_pending()
        assert worksheet.calls == []

    def test_rate_limited_grid_read_backs_off_without_poisoning(
        self,
        ledger,
        worksheet,
        monkeypatch,
    ):
        pk = add_expense("a")
        quota = api_error(429, {"error": {"code": 429, "message": "Quota exceeded"}})
        monkeypatch.setattr(sheet_logging, "get_sheet", MagicMock(side_effect=quota))

        summary = sheet_logging.drain_pending()

        assert summary["failed"] == 1
        assert summary["poisoned"] == 0
        assert sheet_logging._backoff.is_active()
        assert jobs() == [(pk, "pending", None)]


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
class TestSweepLimits:
    def test_limit_counts_rows_not_expenses(self, ledger, worksheet):
        _add_rows(5, per_row=6)
        execute("DELETE FROM sheet_logging_jobs WHERE expense_id > 28")

        summary = sheet_logging.drain_pending()

        assert summary["appended"] == 28
        assert summary["rows_written"] == 5
        assert summary["cap_reached"] is False
        assert jobs() == []
        assert worksheet.row_writes == 5

    def test_limit_leaves_the_rest_for_the_next_sweep(self, ledger, worksheet, monkeypatch):
        monkeypatch.setattr(settings, "sheet_logging_drain_max_attempts_per_iteration", 2)
        _add_rows(3)

        first = sheet_logging.drain_pending()
        assert (first["rows_written"], first["cap_reached"]) == (2, True)

        second = sheet_logging.drain_pending()
        assert (second["rows_written"], second["cap_reached"]) == (1, False)
        assert jobs() == []

    def test_reaching_the_limit_on_the_last_row_is_not_a_cap(
        self,
        ledger,
        worksheet,
        monkeypatch,
    ):
        monkeypatch.setattr(settings, "sheet_logging_drain_max_attempts_per_iteration", 2)
        _add_rows(2)
        assert sheet_logging.drain_pending()["cap_reached"] is False

    def test_pauses_between_rows(self, ledger, worksheet, monkeypatch):
        sleep = MagicMock()
        monkeypatch.setattr(sheet_logging.time, "sleep", sleep)
        monkeypatch.setattr(settings, "sheet_logging_drain_inter_row_delay_sec", 0.5)
        _add_rows(3, per_row=2)

        sheet_logging.drain_pending()

        assert [call.args for call in sleep.call_args_list] == [(0.5,), (0.5,)]

    def test_groups_without_rates_use_neither_the_limit_nor_the_pause(
        self,
        ledger,
        worksheet,
        monkeypatch,
    ):
        sleep = MagicMock()
        monkeypatch.setattr(sheet_logging.time, "sleep", sleep)
        monkeypatch.setattr(settings, "sheet_logging_drain_inter_row_delay_sec", 0.5)
        monkeypatch.setattr(settings, "sheet_logging_drain_max_attempts_per_iteration", 1)
        monkeypatch.setattr(
            "dinary.background.sheet_logging.row_batches.get_rate",
            MagicMock(side_effect=ValueError("no rate")),
        )
        for month in (1, 2, 3):
            add_expense(f"eur{month}", day=date(2026, month, 5), currency="EUR")
        add_expense("rsd", day=date(2026, 4, 5))

        summary = sheet_logging.drain_pending()

        assert (summary["failed"], summary["appended"]) == (3, 1)
        assert summary["cap_reached"] is False
        sleep.assert_not_called()

    def test_one_row_costs_one_read_and_one_write(self, ledger, worksheet):
        _add_rows(1)
        sheet_logging.drain_pending()
        worksheet.calls.clear()
        execute("DELETE FROM expenses")
        for number in range(5):
            add_expense(f"more{number}", day=date(2026, 1, 5))

        sheet_logging.drain_pending()

        assert worksheet.calls == ["get_all_values", "read_years", "read_row", "write_row"]


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
class TestPermanentOpenFailure:
    @pytest.mark.parametrize("status", [403, 404])
    def test_stops_without_backoff_or_poisoning(self, ledger, worksheet, monkeypatch, status):
        pk = add_expense("a")
        denied = api_error(status, {"error": {"code": status, "message": "denied"}})
        monkeypatch.setattr(sheet_logging, "get_sheet", MagicMock(side_effect=denied))

        assert sheet_logging.drain_pending()["failed"] == 1
        assert not sheet_logging._backoff.is_active()
        assert jobs() == [(pk, "pending", None)]
