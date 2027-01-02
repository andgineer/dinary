"""``add_batch_to_row``: the single read and write that add a batch to a row."""

from decimal import Decimal
from unittest.mock import MagicMock

import allure
import pytest

from dinary.background.sheet_logging.sheets_write import (
    RowAddition,
    UnreadableAmountError,
    add_batch_to_row,
)

from _fake_worksheet import COL_AMOUNT, COL_COMMENT, COL_MARKER, COL_RATE, FakeWorksheet, sheet_row


def _add(ws, amount="100", comments=(), rate=None) -> list:
    add_batch_to_row(
        ws,
        2,
        batch_id="batch-1",
        addition=RowAddition(
            amount=Decimal(amount), comments=list(comments), rate=rate and Decimal(rate)
        ),
    )
    return ws.rows[1]


@allure.epic("Sheets Sync")
@allure.feature("Google Sheets API")
class TestAddBatchToRow:
    @pytest.mark.parametrize(
        ("stored", "added", "expected"),
        [
            pytest.param("", "100", 100, id="empty"),
            pytest.param(" ", "100", 100, id="blank"),
            pytest.param(0, "100", 100, id="zero"),
            pytest.param("=100+50.5", "9.5", 160, id="old-formula"),
            pytest.param(0.1, "0.2", 0.3, id="fractions"),
            pytest.param(0.1 + 0.2, "0.3", 0.6, id="inexact-stored-value"),
            pytest.param("12,50", "1", 13.5, id="numeric-text"),
            pytest.param(100, "-30.25", 69.75, id="refund"),
        ],
    )
    def test_amount_becomes_a_plain_number(self, stored, added, expected):
        row = _add(FakeWorksheet([sheet_row(2026, 4, "Food", amount=stored)]), added)
        assert row[COL_AMOUNT - 1] == expected
        assert not isinstance(row[COL_AMOUNT - 1], str)
        assert row[COL_MARKER - 1] == "batch-1"

    @pytest.mark.parametrize("stored", ["#REF!", "abc", "nan", "inf", True])
    def test_unreadable_amount_is_left_as_is(self, stored):
        ws = FakeWorksheet([sheet_row(2026, 4, "Food", amount=stored, j="old")])
        with pytest.raises(UnreadableAmountError, match="B2"):
            _add(ws)
        assert ws.rows[1][COL_AMOUNT - 1] is stored
        assert ws.rows[1][COL_MARKER - 1] == "old"
        assert ws.row_writes == 0

    @pytest.mark.parametrize(
        ("stored", "added", "expected"),
        [
            pytest.param("", ["a", "", "b"], "a; b", id="first-comments"),
            pytest.param("old", ["a"], "old; a", id="appended"),
            pytest.param(12, ["a"], "12; a", id="numeric-comment"),
            pytest.param("old", ["", ""], "old", id="nothing-to-add"),
        ],
    )
    def test_comments(self, stored, added, expected):
        row = _add(
            FakeWorksheet([sheet_row(2026, 4, "Food", comment=stored)]),
            comments=added,
        )
        assert row[COL_COMMENT - 1] == expected

    @pytest.mark.parametrize(
        ("stored", "rate", "expected"),
        [("", "117.5", 117.5), (118, "117.5", 118), ("", None, "")],
    )
    def test_rate_is_set_only_when_empty(self, stored, rate, expected):
        row = _add(FakeWorksheet([sheet_row(2026, 4, "Food", rate=stored)]), rate=rate)
        assert row[COL_RATE - 1] == expected

    def test_rate_is_sent_as_a_number(self):
        ws = MagicMock()
        ws.batch_get.return_value = [[], [], []]
        add_batch_to_row(
            ws,
            2,
            batch_id="batch-1",
            addition=RowAddition(amount=Decimal(1), comments=[], rate=Decimal("117.5")),
        )
        sent = {u["range"]: u["values"][0][0] for u in ws.batch_update.call_args.args[0]}
        assert sent["H2"] == 117.5
        assert isinstance(sent["H2"], float)
