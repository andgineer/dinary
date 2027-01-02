"""Which requests the layout of an empty spreadsheet consists of."""

import allure
import pytest

from dinary.config import settings
from dinary.sheets.sheet_layout import INCOME_TAB_HEADER, create_layout_if_empty
from dinary.sheets.sheet_mapping import MAP_TAB_HEADER, parse_rows

from _fake_spreadsheet import FakeSpreadsheet, FakeTab

pytestmark = [allure.epic("Sheets Sync"), allure.feature("Spreadsheet layout")]


@pytest.fixture
def created() -> FakeSpreadsheet:
    spreadsheet = FakeSpreadsheet()
    create_layout_if_empty(spreadsheet)
    return spreadsheet


def _requests(spreadsheet, kind, title) -> list[dict]:
    """Requests of one kind that target the tab."""
    sheet_id = spreadsheet.tab(title).id
    (batch,) = spreadsheet.batches
    found = [request[kind] for request in batch if kind in request]
    return [r for r in found if (r.get("range") or r.get("start"))["sheetId"] == sheet_id]


def _formats(spreadsheet, title) -> dict[tuple[int, int], str]:
    return {
        (r["range"]["startColumnIndex"], r["range"]["endColumnIndex"]): r["cell"][
            "userEnteredFormat"
        ]["numberFormat"]["pattern"]
        for r in _requests(spreadsheet, "repeatCell", title)
    }


def _hidden(spreadsheet, title) -> list[int]:
    return [
        r["range"]["startIndex"]
        for r in _requests(spreadsheet, "updateDimensionProperties", title)
        if r["properties"] == {"hiddenByUser": True}
    ]


def _pivots(spreadsheet) -> list[dict]:
    cells = [r["rows"][0]["values"][0] for r in _requests(spreadsheet, "updateCells", "Summary")]
    return [cell["pivotTable"] for cell in cells]


def test_empty_spreadsheet_gets_all_tabs_in_one_request(created):
    assert created.titles() == ["Expenses", "map", "Income", "Summary"]
    assert len(created.batches) == 1


def test_expenses_tab(created):
    tab = created.tab("Expenses")
    assert tab.id == 0
    assert tab.rows == [
        [
            "Month",
            "Amount, RSD",
            "Amount, EUR",
            "Category",
            "Envelope",
            "Comment",
            "Month number",
            "Rate",
            "",
            "Batch ID",
            *[""] * 16,
        ],
    ]
    assert _formats(created, "Expenses") == {
        (0, 1): "mmm yyyy",
        (1, 3): "0.00",
        (7, 8): "0.0000##",
    }
    assert _hidden(created, "Expenses") == [6, 9]


def test_income_tab(created):
    assert created.tab("Income").rows[0][:6] == INCOME_TAB_HEADER
    assert len(created.tab("Income").rows) == 1
    assert _formats(created, "Income") == {
        (0, 1): "mmm yyyy",
        (1, 3): "0.00",
        (3, 4): "0.0000##",
    }
    assert _hidden(created, "Income") == [5]


def test_map_examples_are_not_rules(created):
    rows = created.tab("map").rows
    assert rows[0][:5] == MAP_TAB_HEADER
    assert any(row[6] for row in rows[1:])
    assert parse_rows(rows[1:], cat_id_by_name={}, event_id_by_name={}, tag_id_by_name={}) == []


def test_summary_tables_read_whole_columns_without_blank_rows(created):
    monthly, by_category = _pivots(created)
    for pivot in (monthly, by_category):
        assert pivot["source"] == {"sheetId": 0, "startColumnIndex": 0, "endColumnIndex": 4}
        assert pivot["values"][0]["sourceColumnOffset"] == 1
        assert [group["sourceColumnOffset"] for group in pivot["rows"]] == [0]
        (blank_filter,) = pivot["filterSpecs"]
        assert blank_filter["columnOffsetIndex"] == 0
        assert blank_filter["filterCriteria"]["condition"] == {"type": "NOT_BLANK"}
    assert "columns" not in monthly
    assert [group["sourceColumnOffset"] for group in by_category["columns"]] == [3]


def test_chart_reads_the_monthly_table_without_a_grand_total(created):
    summary_id = created.tab("Summary").id
    (chart,) = [r["addChart"]["chart"] for r in created.batches[0] if "addChart" in r]
    spec = chart["spec"]["basicChart"]
    sources = [
        spec["domains"][0]["domain"]["sourceRange"]["sources"][0],
        spec["series"][0]["series"]["sourceRange"]["sources"][0],
    ]
    table = _requests(created, "updateCells", "Summary")[0]["start"]
    assert [s["startColumnIndex"] for s in sources] == [0, 1]
    assert {(s["sheetId"], s["startRowIndex"]) for s in sources} == {
        (summary_id, table["rowIndex"]),
    }
    assert _pivots(created)[0]["rows"][0]["showTotals"] is False


@pytest.mark.parametrize("cell", ["Date", 5, '=""', " "])
def test_spreadsheet_with_content_is_left_alone(cell):
    spreadsheet = FakeSpreadsheet(FakeTab(0, "Sheet1", [[], ["", cell]]))
    create_layout_if_empty(spreadsheet)
    assert spreadsheet.batches == []


def test_empty_tab_beside_another_tab_is_left_alone():
    spreadsheet = FakeSpreadsheet(FakeTab(0, "Sheet1"), FakeTab(1, "Sheet2"))
    create_layout_if_empty(spreadsheet)
    assert spreadsheet.batches == []


@pytest.mark.parametrize("sheet_id", [1, 3, 1234567])
def test_new_tabs_do_not_reuse_the_id_of_the_first_one(sheet_id):
    spreadsheet = FakeSpreadsheet(FakeTab(sheet_id, "Sheet1"))
    create_layout_if_empty(spreadsheet)
    assert spreadsheet.titles() == ["Expenses", "map", "Income", "Summary"]
    assert {pivot["source"]["sheetId"] for pivot in _pivots(spreadsheet)} == {sheet_id}


def test_map_tab_name_comes_from_the_settings(monkeypatch):
    monkeypatch.setattr(settings, "sheet_mapping_tab_name", "rules")
    spreadsheet = FakeSpreadsheet()
    create_layout_if_empty(spreadsheet)
    assert spreadsheet.titles() == ["Expenses", "rules", "Income", "Summary"]
