"""Tabs, headings and formats that an empty logging spreadsheet gets.
See ``specs/reference/sheets.md``.
"""

import logging
from typing import Any

import gspread
from gspread.utils import ValueRenderOption

from dinary.config import settings
from dinary.sheets.sheet_mapping import MAP_TAB_HEADER

logger = logging.getLogger(__name__)

EXPENSES_TAB_TITLE = "Expenses"
INCOME_TAB_TITLE = "Income"
SUMMARY_TAB_TITLE = "Summary"

INCOME_TAB_HEADER: list[str] = ["Date", "Amount", "EUR", "Rate", "Month", "Key"]

_MAP_TAB_EXAMPLES: list[list[str]] = [
    ["How to fill columns A-E. Everything from column G on is only help and is never read."],
    ["Each row is a rule. Rules are checked from top to bottom."],
    ["An empty cell or * in category, event or tags matches every expense."],
    ["Several tags are separated by commas or spaces; the expense must have all of them."],
    ["The first matching rule with a sheet_category sets it. The same goes for envelope."],
    ["An empty cell or * in sheet_category or envelope leaves the choice to the rules below."],
    ["Without a rule the expense keeps its own category name and gets no envelope."],
    ["Category, event and tag names must be written exactly as in the app."],
    [],
    ["Examples:"],
    [*MAP_TAB_HEADER, "meaning"],
    ["groceries", "*", "*", "Food", "Essentials", "Groceries are added to Food, Essentials"],
    ["*", "*", "dog", "Pets", "*", "Everything tagged dog is added to Pets"],
    ["*", "vacation", "*", "*", "Travel", "Expenses of this event get the envelope Travel"],
]
_MAP_TAB_EXAMPLES_COLUMN = 6

_ROWS = 1000
_COLUMNS = 26
_EXPENSES_COLUMNS = 10

# A chart floats over the cells, so the tables start below it.
_SUMMARY_TABLES_ROW = 21
_SUMMARY_TABLE_COLUMN = 3
_SUMMARY_COLUMNS = 100
_CHART_WIDTH_PX = 900
_CHART_HEIGHT_PX = 400

_MONTH_FORMAT = {"type": "DATE", "pattern": "mmm yyyy"}
# No thousands separator: the income export compares the displayed amount with its own.
_AMOUNT_FORMAT = {"type": "NUMBER", "pattern": "0.00"}
_RATE_FORMAT = {"type": "NUMBER", "pattern": "0.0000##"}

type _Request = dict[str, Any]


def _expenses_header() -> list[str]:
    return [
        "Month",
        f"Amount, {settings.app_currency.upper()}",
        f"Amount, {settings.accounting_currency.upper()}",
        "Category",
        "Envelope",
        "Comment",
        "Month number",
        "Rate",
        "",
        "Batch ID",
    ]


def _columns(sheet_id: int, start: int, end: int) -> dict[str, int]:
    return {"sheetId": sheet_id, "startColumnIndex": start, "endColumnIndex": end}


def _text_cell(text: str, *, bold: bool) -> dict[str, Any]:
    if not text:
        return {}
    cell: dict[str, Any] = {"userEnteredValue": {"stringValue": text}}
    if bold:
        cell["userEnteredFormat"] = {"textFormat": {"bold": True}}
    return cell


def _write_text(
    sheet_id: int,
    rows: list[list[str]],
    *,
    column: int = 0,
    bold: bool = False,
) -> _Request:
    return {
        "updateCells": {
            "start": {"sheetId": sheet_id, "rowIndex": 0, "columnIndex": column},
            "rows": [{"values": [_text_cell(text, bold=bold) for text in row]} for row in rows],
            "fields": "userEnteredValue,userEnteredFormat.textFormat.bold",
        },
    }


def _format_column(sheet_id: int, column: int, number_format: dict[str, str]) -> _Request:
    return _format_columns(sheet_id, column, column + 1, number_format)


def _format_columns(
    sheet_id: int,
    start: int,
    end: int,
    number_format: dict[str, str],
) -> _Request:
    return {
        "repeatCell": {
            "range": _columns(sheet_id, start, end),
            "cell": {"userEnteredFormat": {"numberFormat": number_format}},
            "fields": "userEnteredFormat.numberFormat",
        },
    }


def _hide_column(sheet_id: int, column: int) -> _Request:
    return {
        "updateDimensionProperties": {
            "range": {
                "sheetId": sheet_id,
                "dimension": "COLUMNS",
                "startIndex": column,
                "endIndex": column + 1,
            },
            "properties": {"hiddenByUser": True},
            "fields": "hiddenByUser",
        },
    }


def _add_tab(
    sheet_id: int,
    title: str,
    *,
    columns: int = _COLUMNS,
    frozen_rows: int = 1,
) -> _Request:
    return {
        "addSheet": {
            "properties": {
                "sheetId": sheet_id,
                "title": title,
                "gridProperties": {
                    "rowCount": _ROWS,
                    "columnCount": columns,
                    "frozenRowCount": frozen_rows,
                },
            },
        },
    }


def _expenses_requests(tab: gspread.Worksheet) -> list[_Request]:
    return [
        {
            "updateSheetProperties": {
                "properties": {
                    "sheetId": tab.id,
                    "title": EXPENSES_TAB_TITLE,
                    "gridProperties": {
                        "rowCount": max(tab.row_count, _ROWS),
                        "columnCount": max(tab.col_count, _EXPENSES_COLUMNS),
                        "frozenRowCount": 1,
                    },
                },
                "fields": "title,gridProperties(rowCount,columnCount,frozenRowCount)",
            },
        },
        _write_text(tab.id, [_expenses_header()], bold=True),
        _format_column(tab.id, 0, _MONTH_FORMAT),
        _format_columns(tab.id, 1, 3, _AMOUNT_FORMAT),
        _format_column(tab.id, 7, _RATE_FORMAT),
        _hide_column(tab.id, 6),
        _hide_column(tab.id, 9),
    ]


def _map_requests(sheet_id: int) -> list[_Request]:
    return [
        _add_tab(sheet_id, settings.sheet_mapping_tab_name),
        _write_text(sheet_id, [MAP_TAB_HEADER], bold=True),
        _write_text(sheet_id, _MAP_TAB_EXAMPLES, column=_MAP_TAB_EXAMPLES_COLUMN),
    ]


def _income_requests(sheet_id: int) -> list[_Request]:
    return [
        _add_tab(sheet_id, INCOME_TAB_TITLE),
        _write_text(sheet_id, [INCOME_TAB_HEADER], bold=True),
        _format_column(sheet_id, 0, _MONTH_FORMAT),
        _format_columns(sheet_id, 1, 3, _AMOUNT_FORMAT),
        _format_column(sheet_id, 3, _RATE_FORMAT),
        _hide_column(sheet_id, 5),
    ]


def _pivot(
    sheet_id: int,
    expenses_id: int,
    *,
    column: int,
    groups: dict[str, Any],
) -> _Request:
    pivot = {
        "source": _columns(expenses_id, 0, 4),
        "values": [{"sourceColumnOffset": 1, "summarizeFunction": "SUM", "name": "Total"}],
        "valueLayout": "HORIZONTAL",
        "filterSpecs": [
            {
                "columnOffsetIndex": 0,
                "filterCriteria": {
                    "visibleByDefault": True,
                    "condition": {"type": "NOT_BLANK"},
                },
            },
        ],
        **groups,
    }
    return {
        "updateCells": {
            "start": {
                "sheetId": sheet_id,
                "rowIndex": _SUMMARY_TABLES_ROW,
                "columnIndex": column,
            },
            "rows": [{"values": [{"pivotTable": pivot}]}],
            "fields": "pivotTable",
        },
    }


def _chart_column(sheet_id: int, column: int) -> dict[str, Any]:
    source = {
        **_columns(sheet_id, column, column + 1),
        "startRowIndex": _SUMMARY_TABLES_ROW,
        "endRowIndex": _ROWS,
    }
    return {"sourceRange": {"sources": [source]}}


def _monthly_chart(sheet_id: int) -> _Request:
    return {
        "addChart": {
            "chart": {
                "spec": {
                    "title": f"Expenses by month, {settings.app_currency.upper()}",
                    "basicChart": {
                        "chartType": "COLUMN",
                        "legendPosition": "NO_LEGEND",
                        "headerCount": 1,
                        "domains": [{"domain": _chart_column(sheet_id, 0)}],
                        "series": [
                            {"series": _chart_column(sheet_id, 1), "targetAxis": "LEFT_AXIS"},
                        ],
                    },
                },
                "position": {
                    "overlayPosition": {
                        "anchorCell": {"sheetId": sheet_id, "rowIndex": 0, "columnIndex": 0},
                        "widthPixels": _CHART_WIDTH_PX,
                        "heightPixels": _CHART_HEIGHT_PX,
                    },
                },
            },
        },
    }


def _summary_requests(sheet_id: int, expenses_id: int) -> list[_Request]:
    """A chart cannot aggregate rows itself, and the total column of the category table moves
    with every new category, so the chart reads its own two-column table."""
    month = {"sourceColumnOffset": 0, "sortOrder": "ASCENDING"}
    category = {"sourceColumnOffset": 3, "sortOrder": "ASCENDING", "showTotals": True}
    table = _SUMMARY_TABLE_COLUMN
    return [
        _add_tab(sheet_id, SUMMARY_TAB_TITLE, columns=_SUMMARY_COLUMNS, frozen_rows=0),
        _format_column(sheet_id, 0, _MONTH_FORMAT),
        _format_column(sheet_id, 1, _AMOUNT_FORMAT),
        _format_column(sheet_id, table, _MONTH_FORMAT),
        _format_columns(sheet_id, table + 1, _SUMMARY_COLUMNS, _AMOUNT_FORMAT),
        _pivot(
            sheet_id,
            expenses_id,
            column=0,
            groups={"rows": [{**month, "showTotals": False}]},
        ),
        _pivot(
            sheet_id,
            expenses_id,
            column=table,
            groups={"rows": [{**month, "showTotals": True}], "columns": [category]},
        ),
        _monthly_chart(sheet_id),
    ]


def _layout_requests(tab: gspread.Worksheet) -> list[_Request]:
    map_id, income_id, summary_id = [number for number in range(1, 5) if number != tab.id][:3]
    return [
        *_expenses_requests(tab),
        *_map_requests(map_id),
        *_income_requests(income_id),
        *_summary_requests(summary_id, tab.id),
    ]


def _is_empty(tab: gspread.Worksheet) -> bool:
    # A formula may display nothing, but it is still content.
    rows = tab.get_all_values(value_render_option=ValueRenderOption.formula)
    return all(cell == "" for row in rows for cell in row)


def create_layout_if_empty(spreadsheet: gspread.Spreadsheet) -> None:
    first, *others = spreadsheet.worksheets()
    if others or not _is_empty(first):
        return
    spreadsheet.batch_update({"requests": _layout_requests(first)})
    logger.info("Created the layout of the empty logging spreadsheet")
