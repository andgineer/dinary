"""Sheet logging row operations: insert a row and add a batch of expenses to it."""

import dataclasses
import logging
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import gspread
from gspread.utils import ValueInputOption, ValueRenderOption

from dinary.sheets.sheets import (
    _find_insertion_row,
    _is_numeric,
    find_category_row,
)

logger = logging.getLogger(__name__)

# 1-indexed columns, see specs/reference/sheets.md "Logging column layout".
COL_DATE = 1
COL_AMOUNT_APP = 2
COL_COMMENT = 6
COL_RATE = 8
COL_MARKER = 10


def insert_logging_row(
    ws: gspread.Worksheet,
    insert_at: int,
    expense_date: date,
    month: int,
    category: str,
    group: str,
    *,
    rate: Decimal | None = None,
) -> None:
    """H is written as an explicit empty string when *rate* is None, enabling
    ``add_batch_to_row``'s set-if-missing backfill path."""
    ws.insert_rows([[]], row=insert_at)
    r = insert_at
    # Every spreadsheet locale accepts ";" between arguments; decimal-comma ones reject ",".
    eur_formula = f'=IF(H{r}="";"";B{r}/H{r})'
    date_str = expense_date.replace(day=1).strftime("%Y-%m-%d")
    ws.batch_update(
        [
            {"range": f"A{r}", "values": [[date_str]]},
            {"range": f"B{r}", "values": [[""]]},
            {"range": f"C{r}", "values": [[eur_formula]]},
            {"range": f"D{r}", "values": [[category]]},
            {"range": f"E{r}", "values": [[group]]},
            {"range": f"F{r}", "values": [[""]]},
            {"range": f"G{r}", "values": [[str(month)]]},
            {"range": f"H{r}", "values": [["" if rate is None else float(rate)]]},
            {"range": f"J{r}", "values": [[""]]},
        ],
        value_input_option=ValueInputOption.user_entered,
    )
    logger.info("Inserted logging row at %d for month %d (%s/%s)", r, month, category, group)


def ensure_category_row(
    ws: gspread.Worksheet,
    all_values: list[list[str]],
    target_month: int,
    category: str,
    group: str,
    expense_date: date,
    *,
    years_by_row: list[int | None] | None = None,
    rate: Decimal | None = None,
) -> tuple[int, list[list[str]]]:
    """Return ``(row_index, refreshed_values)`` for ``(year?, month, cat, grp)``.

    If the row exists return it unchanged. Otherwise insert at the position that
    maintains ``(year, month, category, group)`` sort order and return the
    refreshed grid.
    """
    target_year = expense_date.year if years_by_row is not None else None
    target_row = find_category_row(
        all_values,
        target_month,
        category,
        group,
        target_year=target_year,
        years_by_row=years_by_row,
    )
    if target_row is not None:
        return target_row, all_values

    insert_at = _find_insertion_row(
        all_values,
        target_month,
        category,
        group,
        target_year=target_year,
        years_by_row=years_by_row,
    )
    insert_logging_row(ws, insert_at, expense_date, target_month, category, group, rate=rate)
    refreshed = ws.get_all_values()
    return insert_at, refreshed


class UnreadableAmountError(ValueError):
    """Column B holds something the batch cannot be added to without losing it."""


@dataclasses.dataclass(frozen=True, slots=True)
class RowAddition:
    amount: Decimal
    comments: list[str]
    rate: Decimal | None


def _first_cell(cell_range: Sequence[Sequence[object]]) -> object:
    """Returns "" for an empty cell, which the API sends as a missing one."""
    if not cell_range or not cell_range[0] or cell_range[0][0] is None:
        return ""
    return cell_range[0][0]


def _stored_amount(value: object, address: str) -> Decimal:
    if isinstance(value, str) and not value.strip():
        return Decimal(0)
    amount: Decimal | None = None
    if isinstance(value, int | float) and not isinstance(value, bool):
        amount = Decimal(str(value))
    elif isinstance(value, str) and _is_numeric(value):
        amount = Decimal(value.replace(",", ".").replace(" ", ""))
    if amount is None or not amount.is_finite():
        msg = f"Cell {address} holds {value!r}, which is not a number; fix it and requeue"
        raise UnreadableAmountError(msg)
    return amount


def add_batch_to_row(
    ws: gspread.Worksheet,
    row: int,
    *,
    batch_id: str,
    addition: RowAddition,
) -> None:
    """The amount and the batch ID must stay in one request: the ID is the only proof
    that the amount landed, see ``specs/reference/sheets.md``."""
    amount_addr = gspread.utils.rowcol_to_a1(row, COL_AMOUNT_APP)
    comment_addr = gspread.utils.rowcol_to_a1(row, COL_COMMENT)
    rate_addr = gspread.utils.rowcol_to_a1(row, COL_RATE)
    marker_addr = gspread.utils.rowcol_to_a1(row, COL_MARKER)

    fetched = ws.batch_get(
        [amount_addr, comment_addr, rate_addr],
        value_render_option=ValueRenderOption.unformatted,
    )
    stored_amount, stored_comment, stored_rate = (_first_cell(cell) for cell in fetched)
    total = (_stored_amount(stored_amount, amount_addr) + addition.amount).quantize(
        Decimal("0.01"),
    )

    updates: list[dict[str, Any]] = [
        {"range": amount_addr, "values": [[float(total)]]},
        {"range": marker_addr, "values": [[batch_id]]},
    ]
    comments = [comment for comment in addition.comments if comment]
    if comments:
        stored = [str(stored_comment)] if stored_comment != "" else []
        updates.append({"range": comment_addr, "values": [["; ".join(stored + comments)]]})
    if addition.rate is not None and stored_rate == "":
        updates.append({"range": rate_addr, "values": [[float(addition.rate)]]})

    ws.batch_update(updates, value_input_option=ValueInputOption.user_entered)
