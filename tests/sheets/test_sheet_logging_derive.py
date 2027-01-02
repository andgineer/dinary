import sqlite3
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import allure
import pytest

from dinary.background.sheet_logging import row_batches
from dinary.background.sheet_logging.row_batches import RateLookup, app_currency_amount
from dinary.config import settings

from _sheet_logging_helpers import (  # noqa: F401  (autouse + helper)
    _expense_row,
    _reset_backoff,
    data_dir,
)


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
class TestAppCurrencyAmount:
    @pytest.mark.parametrize(
        ("accounting", "original", "currency", "rate", "expected"),
        [
            pytest.param("EUR", "1500.00", "RSD", "117.0", "1500.00", id="typed-in-app-currency"),
            pytest.param("EUR", "1500.00", "RSD", None, "1500.00", id="typed-needs-no-rate"),
            pytest.param("EUR", "12.00", "USD", "117.0", "1170.00", id="converted"),
            pytest.param("EUR", "12.00", "USD", None, None, id="rate-missing"),
            pytest.param("RSD", "12.00", "EUR", None, "10.00", id="accounting-is-app-currency"),
        ],
    )
    def test_amount(self, monkeypatch, accounting, original, currency, rate, expected):
        monkeypatch.setattr(settings, "accounting_currency", accounting)
        expense = _expense_row(
            amount=Decimal("10.00"),
            amount_original=Decimal(original),
            currency_original=currency,
        )

        amount = app_currency_amount(expense, Decimal(rate) if rate else None)

        assert amount == (Decimal(expected) if expected else None)


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
class TestRateLookup:
    DAY = date(2026, 4, 14)

    def test_asks_for_the_accounting_to_app_rate_once_per_date(self, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "USD")
        with patch.object(row_batches, "get_rate", return_value=Decimal("108.5")) as get_rate:
            rates = RateLookup()
            assert rates.get(None, self.DAY) == Decimal("108.5")
            assert rates.get(None, self.DAY) == Decimal("108.5")
            rates.get(None, date(2026, 4, 15))
        assert [call.args[1:] for call in get_rate.call_args_list] == [
            (self.DAY, "USD", "RSD"),
            (date(2026, 4, 15), "USD", "RSD"),
        ]

    @pytest.mark.parametrize("error", [ValueError("no rate"), OSError("down")])
    def test_remembers_a_missing_rate(self, error):
        with patch.object(row_batches, "get_rate", side_effect=error) as get_rate:
            rates = RateLookup()
            assert rates.get(None, self.DAY) is None
            assert rates.get(None, self.DAY) is None
        get_rate.assert_called_once()

    def test_database_error_is_not_a_missing_rate(self):
        with patch.object(row_batches, "get_rate", side_effect=sqlite3.OperationalError("locked")):
            with pytest.raises(sqlite3.OperationalError):
                RateLookup().get(None, self.DAY)
