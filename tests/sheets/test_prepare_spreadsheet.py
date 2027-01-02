"""When the layout of the logging spreadsheet is created, retried and skipped."""

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from unittest.mock import MagicMock

import allure
import pytest

from dinary.background.sheet_logging import sheet_logging, task
from dinary.config import settings

from _fake_spreadsheet import FakeSpreadsheet, FakeTab
from _sheet_logging_helpers import (  # noqa: F401  (autouse + fixtures)
    _reset_backoff,
    add_expense,
    api_error,
    data_dir,
    jobs,
    ledger,
    worksheet,
)

pytestmark = [
    allure.epic("Sheets Sync"),
    allure.feature("Spreadsheet layout"),
    pytest.mark.usefixtures("real_prepare_spreadsheet"),
]


@pytest.fixture
def spreadsheet(worksheet, monkeypatch) -> FakeSpreadsheet:  # noqa: ARG001, F811
    fake = FakeSpreadsheet()
    monkeypatch.setattr(sheet_logging, "get_sheet", MagicMock(return_value=fake))
    return fake


def _expire_layout_backoff() -> None:
    sheet_logging._layout_backoff._until -= timedelta(hours=1)


@pytest.mark.parametrize(
    ("tabs", "batches"),
    [
        ([FakeTab(0, "Sheet1")], 1),
        ([FakeTab(0, "Sheet1", [["mine"]])], 0),
        ([FakeTab(0, "Sheet1"), FakeTab(1, "Sheet2")], 0),
    ],
    ids=["empty", "with content", "two tabs"],
)
def test_settled_spreadsheet_gets_no_more_requests(spreadsheet, tabs, batches):
    spreadsheet.tabs = tabs
    assert sheet_logging.prepare_spreadsheet()
    sheet_logging.get_sheet.reset_mock()
    assert sheet_logging.prepare_spreadsheet()
    sheet_logging.get_sheet.assert_not_called()
    assert len(spreadsheet.batches) == batches


def test_no_requests_while_sheet_logging_is_disabled(spreadsheet, monkeypatch):
    monkeypatch.setattr(settings, "sheet_logging_spreadsheet", "")
    assert sheet_logging.prepare_spreadsheet()
    sheet_logging.get_sheet.assert_not_called()


@pytest.mark.parametrize("landed", [False, True])
def test_transient_failure_holds_the_exports_until_the_backoff_ends(spreadsheet, landed):
    spreadsheet.failures = [(ConnectionError("reset"), landed)]

    assert not sheet_logging.prepare_spreadsheet()
    sheet_logging.get_sheet.reset_mock()
    assert not sheet_logging.prepare_spreadsheet()
    sheet_logging.get_sheet.assert_not_called()

    _expire_layout_backoff()
    assert sheet_logging.prepare_spreadsheet()
    assert len(spreadsheet.batches) == 1
    assert spreadsheet.titles() == ["Expenses", "map", "Income", "Summary"]


def test_empty_queue_does_not_end_the_pause_of_the_layout(ledger, spreadsheet):  # noqa: ARG001, F811
    spreadsheet.failures = [(ConnectionError("reset"), False)]
    assert not sheet_logging.prepare_spreadsheet()
    sheet_logging.get_sheet.reset_mock()

    assert sheet_logging.drain_pending()["attempted"] == 0
    assert not sheet_logging.prepare_spreadsheet()
    sheet_logging.get_sheet.assert_not_called()


def test_backoff_of_the_expense_export_does_not_hold_the_layout(spreadsheet):
    sheet_logging._backoff.activate()
    assert sheet_logging.prepare_spreadsheet()
    assert len(spreadsheet.batches) == 1
    assert sheet_logging._backoff.is_active()


def _permanent_error() -> Exception:
    return api_error(400, {"error": {"code": 400, "message": "x"}})


def test_permanent_failure_lets_the_exports_go_on_and_is_retried(spreadsheet):
    spreadsheet.failures = [(_permanent_error(), False)]
    assert sheet_logging.prepare_spreadsheet()
    assert spreadsheet.batches == []
    assert sheet_logging.prepare_spreadsheet()
    assert len(spreadsheet.batches) == 1


def test_concurrent_attempt_waits_for_the_running_one(spreadsheet, monkeypatch):
    inside, release = threading.Event(), threading.Event()

    def slow_get_sheet(_id):
        inside.set()
        assert release.wait(10)
        return spreadsheet

    get_sheet = MagicMock(side_effect=slow_get_sheet)
    monkeypatch.setattr(sheet_logging, "get_sheet", get_sheet)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(sheet_logging.prepare_spreadsheet)
        assert inside.wait(10)
        second = pool.submit(sheet_logging.prepare_spreadsheet)
        release.set()
        assert first.result(10)
        assert second.result(10)
    get_sheet.assert_called_once()
    assert len(spreadsheet.batches) == 1


def test_first_expense_lands_in_row_2(ledger, spreadsheet):  # noqa: ARG001, F811
    add_expense("a", "100", day=date(2026, 4, 14))
    assert sheet_logging.prepare_spreadsheet()
    assert sheet_logging.drain_pending()["appended"] == 1

    header, row = spreadsheet.sheet1.rows
    assert header[0] == "Month"
    assert row[:5] == [date(2026, 4, 1), 100, '=IF(H2="";"";B2/H2)', "Food", "Essentials"]
    assert row[7] == 117
    assert jobs() == []


def _sweep_until(monkeypatch, done) -> None:
    monkeypatch.setattr(settings, "sheet_logging_drain_interval_sec", 0.01)

    async def go():
        loop = asyncio.create_task(task.sheet_logging_task())
        async with asyncio.timeout(10):
            while not done():
                await asyncio.sleep(0.01)
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)

    asyncio.run(go())


@pytest.fixture
def exports(monkeypatch) -> MagicMock:
    mocks = MagicMock()
    mocks.expenses.return_value = {}
    mocks.income.return_value = {}
    monkeypatch.setattr(sheet_logging, "drain_pending", mocks.expenses)
    monkeypatch.setattr(task, "drain_income_pending", mocks.income)
    return mocks


def test_sweeps_retry_and_hold_both_exports(monkeypatch, exports):
    prepare = MagicMock(return_value=False)
    monkeypatch.setattr(sheet_logging, "prepare_spreadsheet", prepare)
    _sweep_until(monkeypatch, lambda: prepare.call_count >= 3)
    exports.expenses.assert_not_called()
    exports.income.assert_not_called()


def test_sweeps_export_once_the_spreadsheet_is_ready(monkeypatch, exports):
    monkeypatch.setattr(sheet_logging, "prepare_spreadsheet", lambda: True)
    _sweep_until(monkeypatch, lambda: exports.income.called)
    exports.expenses.assert_called()


def test_income_is_exported_after_a_permanent_layout_failure_while_expenses_back_off(
    spreadsheet,
    monkeypatch,
):
    spreadsheet.failures = [(_permanent_error(), False)] * 1000
    sheet_logging._backoff.activate()
    drain_income = MagicMock(return_value={})
    monkeypatch.setattr(task, "drain_income_pending", drain_income)

    _sweep_until(monkeypatch, lambda: drain_income.called)

    assert len(spreadsheet.failures) < 1000
    assert spreadsheet.batches == []
    assert sheet_logging.drain_pending() == {"backoff_active": True}


def test_startup_creates_the_layout_before_loading_the_map(monkeypatch):
    monkeypatch.setattr(settings, "sheet_logging_drain_interval_sec", 300)
    monkeypatch.setattr(settings, "warm_sheet_mapping_timeout_sec", 10)
    calls = MagicMock()
    calls.reload_now.return_value = {}
    monkeypatch.setattr(sheet_logging, "prepare_spreadsheet", calls.prepare)
    monkeypatch.setattr(task.sheet_mapping, "reload_now", calls.reload_now)

    asyncio.run(task.warm_sheet_mapping())

    assert [call[0] for call in calls.mock_calls] == ["prepare", "reload_now"]


def test_startup_survives_a_failed_layout(spreadsheet, monkeypatch):
    monkeypatch.setattr(settings, "sheet_logging_drain_interval_sec", 300)
    monkeypatch.setattr(settings, "warm_sheet_mapping_timeout_sec", 10)
    spreadsheet.failures = [(ConnectionError("down"), False)]
    failures_left_at_reload = []

    def reload_now():
        failures_left_at_reload.append(len(spreadsheet.failures))
        return {}

    monkeypatch.setattr(task.sheet_mapping, "reload_now", reload_now)

    asyncio.run(task.warm_sheet_mapping())

    sheet_logging.get_sheet.assert_called_once()
    assert failures_left_at_reload == [0]
    assert spreadsheet.batches == []
