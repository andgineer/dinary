import shutil
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

import allure
import pytest

from dinary.background.sheet_logging import income_sheet_logging
from dinary.background.sheet_logging.income_sheet_logging import drain_income_pending
from dinary.config import settings
from dinary.db import storage
from dinary.db.income import IncomeData, insert_income, update_income


@pytest.fixture(autouse=True)
def _setup(tmp_path, monkeypatch, blank_db):
    shutil.copy(blank_db, tmp_path / "dinary.db")
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "dinary.db")
    monkeypatch.setattr(settings, "sheet_logging_spreadsheet", "test-ss-id")
    monkeypatch.setattr(settings, "accounting_currency", "EUR")
    monkeypatch.setattr(settings, "app_currency", "EUR")
    con = storage.get_connection()
    insert_income(
        con,
        IncomeData(
            year=2026,
            month=5,
            income_date=date(2026, 5, 15),
            amount=540.0,
            amount_original=540.0,
            currency_original="EUR",
        ),
        enqueue_logging=True,
    )
    con.close()
    income_sheet_logging._backoff.reset()


def _make_ws(all_values=None):
    ws = MagicMock()
    ws.get_all_values.return_value = all_values or [
        ["Date", "Amount", "EUR", "Rate", "Month", "Key"]
    ]
    ws.batch_get.return_value = [[[""]]]
    return ws


def _make_ss(ws=None, has_income_ws=True):
    ss = MagicMock()
    income_ws = ws or _make_ws()
    income_ws.title = "Income"
    if has_income_ws:
        ss.worksheets.return_value = [income_ws]
    else:
        ss.worksheets.return_value = []
        ss.add_worksheet.return_value = income_ws
    return ss, income_ws


@allure.epic("Income")
@allure.feature("Sheets")
class TestIncomeDrain:
    def test_append_new_row(self):
        ss, ws = _make_ss()
        ws.get_all_values.return_value = [["Date", "Amount", "EUR", "Rate", "Month", "Key"]]
        with patch(
            "dinary.background.sheet_logging.income_sheet_logging.fetch_row_years",
            return_value=[None],
        ):
            with patch(
                "dinary.background.sheet_logging.income_sheet_logging.get_sheet", return_value=ss
            ):
                result = drain_income_pending()
        ws.append_row.assert_called_once()
        assert result.get("appended", 0) == 1

    def test_update_existing_row(self):
        existing = ["2026-05-01", "500", '=IF(D2="","",B2/D2)', "1.0", "5", "2026-5-old"]
        ss, ws = _make_ss()
        ws.get_all_values.return_value = [
            ["Date", "Amount", "EUR", "Rate", "Month", "Key"],
            existing,
        ]
        with patch(
            "dinary.background.sheet_logging.income_sheet_logging.fetch_row_years",
            return_value=[None, 2026],
        ):
            with patch(
                "dinary.background.sheet_logging.income_sheet_logging.get_sheet", return_value=ss
            ):
                result = drain_income_pending()
        ws.batch_update.assert_called()
        assert result.get("updated", 0) == 1

    def test_idempotency_skip(self):
        existing = ["2026-05-01", "540.0", '=IF(D2="","",B2/D2)', "1.0", "5", "2026-5"]
        ss, ws = _make_ss()
        ws.get_all_values.return_value = [
            ["Date", "Amount", "EUR", "Rate", "Month", "Key"],
            existing,
        ]
        with patch(
            "dinary.background.sheet_logging.income_sheet_logging.fetch_row_years",
            return_value=[None, 2026],
        ):
            with patch(
                "dinary.background.sheet_logging.income_sheet_logging.get_sheet", return_value=ss
            ):
                result = drain_income_pending()
        ws.append_row.assert_not_called()
        assert result.get("skipped", 0) == 1

    def test_creates_worksheet_if_absent(self):
        ss, ws = _make_ss(has_income_ws=False)
        ws.get_all_values.return_value = [["Date", "Amount", "EUR", "Rate", "Month", "Key"]]
        with patch(
            "dinary.background.sheet_logging.income_sheet_logging.fetch_row_years",
            return_value=[None],
        ):
            with patch(
                "dinary.background.sheet_logging.income_sheet_logging.get_sheet", return_value=ss
            ):
                drain_income_pending()
        ss.add_worksheet.assert_called_once()


_HEADER = ["Date", "Amount", "EUR", "Rate", "Month", "Key"]


def _jobs() -> dict[tuple[int, int], str]:
    with storage.connection() as con:
        rows = con.execute("SELECT year, month, status FROM income_logging_jobs").fetchall()
    return {(r[0], r[1]): r[2] for r in rows}


def _income_data(year: int, month: int, amount: float) -> IncomeData:
    return IncomeData(
        year=year,
        month=month,
        income_date=date(year, month, 15),
        amount=amount,
        amount_original=amount,
        currency_original="EUR",
    )


def _claim(claimed_at: datetime) -> None:
    with storage.connection() as con:
        con.execute(
            "UPDATE income_logging_jobs SET status = 'in_progress', claimed_at = ?",
            [claimed_at],
        )


def _edit_income(amount: float) -> None:
    with storage.connection() as con:
        income_id = con.execute("SELECT id FROM income").fetchone()[0]
        update_income(con, income_id, _income_data(2026, 5, amount))


@pytest.fixture
def ws(monkeypatch):
    ss, ws = _make_ss()
    ws.get_all_values.return_value = [_HEADER]
    monkeypatch.setattr(income_sheet_logging, "get_sheet", MagicMock(return_value=ss))
    monkeypatch.setattr(income_sheet_logging, "fetch_row_years", lambda *_: [None])
    return ws


@allure.epic("Income")
@allure.feature("Sheets")
class TestMissingRate:
    def test_month_waits_for_rate_while_another_is_exported(self, ws, monkeypatch):
        monkeypatch.setattr(settings, "app_currency", "RSD")
        with storage.connection() as con:
            insert_income(con, _income_data(2026, 4, 100.0))
        known = {date(2026, 4, 1): Decimal(117)}

        def get_rate(_con, for_date, _source, _target):
            if for_date not in known:
                raise ValueError("no rate")
            return known[for_date]

        monkeypatch.setattr(income_sheet_logging, "get_rate", get_rate)

        summary = drain_income_pending()

        assert (summary["appended"], summary["failed"], summary["poisoned"]) == (1, 1, 0)
        assert [c.args[0][1] for c in ws.append_row.call_args_list] == [11700.0]
        assert _jobs() == {(2026, 5): "pending"}

        known[date(2026, 5, 1)] = Decimal(118)
        ws.append_row.reset_mock()

        assert drain_income_pending()["appended"] == 1
        row = ws.append_row.call_args.args[0]
        assert row[1] == 63720.0
        assert row[2] == '=IF(D2="";"";B2/D2)'
        assert row[3] == 118
        assert isinstance(row[3], float)
        assert _jobs() == {}


@allure.epic("Income")
@allure.feature("Sheets")
class TestInterruptedClaims:
    def test_stale_claim_is_exported(self, ws):
        _claim(datetime.now() - storage.default_claim_stale_timeout() - timedelta(seconds=1))

        assert drain_income_pending()["appended"] == 1
        assert _jobs() == {}

    def test_fresh_claim_is_left_alone(self, ws):
        _claim(datetime.now())

        assert drain_income_pending()["attempted"] == 0
        ws.append_row.assert_not_called()
        assert _jobs() == {(2026, 5): "in_progress"}


@allure.epic("Income")
@allure.feature("Sheets")
class TestEditDuringExport:
    def test_successful_write_keeps_the_edited_month_queued(self, ws):
        ws.append_row.side_effect = lambda *_, **__: _edit_income(700.0)

        drain_income_pending()
        assert _jobs() == {(2026, 5): "pending"}

        ws.append_row.side_effect = None
        drain_income_pending()
        assert ws.append_row.call_args.args[0][1] == 700.0
        assert _jobs() == {}

    @pytest.mark.parametrize("error", [ValueError("bad row"), ConnectionError("reset")])
    def test_failed_write_keeps_the_edited_month_queued(self, ws, error):
        def edit_then_fail(*_, **__):
            _edit_income(700.0)
            raise error

        ws.append_row.side_effect = edit_then_fail

        summary = drain_income_pending()

        assert (summary["failed"], summary["poisoned"]) == (1, 0)
        assert _jobs() == {(2026, 5): "pending"}


@allure.epic("Income")
@allure.feature("Sheets")
class TestFailedWrite:
    def test_permanent_error_poisons_and_continues(self, ws):
        with storage.connection() as con:
            insert_income(con, _income_data(2026, 4, 100.0))
        ws.append_row.side_effect = [ValueError("bad row"), None]

        summary = drain_income_pending()

        assert (summary["appended"], summary["poisoned"]) == (1, 1)
        with storage.connection() as con:
            rows = con.execute(
                "SELECT month, status, last_error FROM income_logging_jobs"
            ).fetchall()
        assert [tuple(r) for r in rows] == [(5, "poisoned", "ValueError: bad row")]

    def test_transient_error_releases_and_backs_off(self, ws):
        ws.append_row.side_effect = ConnectionError("reset")

        assert drain_income_pending()["failed"] == 1
        assert _jobs() == {(2026, 5): "pending"}
        assert drain_income_pending() == {"backoff_active": True}


@allure.epic("Income")
@allure.feature("Sheets")
def test_missing_rate_of_an_existing_row_is_sent_as_a_number(ws, monkeypatch):
    monkeypatch.setattr(settings, "app_currency", "RSD")
    monkeypatch.setattr(income_sheet_logging, "get_rate", lambda *_: Decimal("117.5"))
    monkeypatch.setattr(income_sheet_logging, "fetch_row_years", lambda *_: [None, 2026])
    ws.get_all_values.return_value = [_HEADER, ["May 2026", "1.00", "", "", "5", "2026-5"]]

    assert drain_income_pending()["updated"] == 1

    sent = {u["range"]: u["values"][0][0] for u in ws.batch_update.call_args.args[0]}
    assert sent["D2"] == 117.5
    assert isinstance(sent["D2"], float)


@allure.epic("Income")
@allure.feature("Sheets")
@pytest.mark.parametrize("app_entry", ["RSD", "rsd"])
def test_app_currency_income_is_exported_as_entered(ws, monkeypatch, app_entry):
    monkeypatch.setattr(settings, "app_currency", "RSD")
    monkeypatch.setattr(income_sheet_logging, "get_rate", lambda *_: Decimal("117.644"))
    with storage.connection() as con:
        for day, entered, stored in ((20, 150000.75, 1273.51), (21, 1000.0, 8.49)):
            insert_income(
                con,
                IncomeData(
                    year=2026,
                    month=6,
                    income_date=date(2026, 6, day),
                    amount=stored,
                    amount_original=entered,
                    currency_original=app_entry,
                ),
                enqueue_logging=True,
            )
        insert_income(con, _income_data(2026, 6, 10.0), enqueue_logging=True)

    assert drain_income_pending()["appended"] == 2

    amounts = {c.args[0][0]: c.args[0][1] for c in ws.append_row.call_args_list}
    # 151000.75 as entered + 10 EUR * 117.644; May holds 540 EUR only.
    assert amounts == {"2026-06-01": 152177.19, "2026-05-01": 63527.76}
