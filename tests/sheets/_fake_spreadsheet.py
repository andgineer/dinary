"""Underscore prefix keeps pytest from collecting this as a test module."""

import copy

from _fake_worksheet import FakeWorksheet


class FakeTab(FakeWorksheet):
    def __init__(self, sheet_id, title, rows=()):
        super().__init__()
        self.id = sheet_id
        self.title = title
        self.row_count = 1000
        self.col_count = 26
        self.rows = [[*row, *[""] * (26 - len(row))] for row in rows]


class FakeSpreadsheet:
    """Applies the tab and text requests of a ``batchUpdate``, all of them or none."""

    def __init__(self, *tabs):
        self.tabs = list(tabs) or [FakeTab(0, "Sheet1")]
        self.batches = []
        self.failures = []

    @property
    def sheet1(self):
        return self.tabs[0]

    def worksheets(self):
        return list(self.tabs)

    def titles(self):
        return [tab.title for tab in self.tabs]

    def tab(self, title):
        return next(tab for tab in self.tabs if tab.title == title)

    def batch_update(self, body):
        exc, landed = self.failures.pop(0) if self.failures else (None, True)
        if landed:
            tabs = copy.deepcopy(self.tabs)
            for request in body["requests"]:
                _apply(tabs, request)
            self.tabs = tabs
            self.batches.append(body["requests"])
        if exc is not None:
            raise exc


def _apply(tabs, request):
    (kind, args) = next(iter(request.items()))
    if kind == "addSheet":
        new = args["properties"]
        assert new["sheetId"] not in {tab.id for tab in tabs}
        assert new["title"].casefold() not in {tab.title.casefold() for tab in tabs}
        tabs.append(FakeTab(new["sheetId"], new["title"]))
    elif kind == "updateSheetProperties":
        changed = args["properties"]
        _by_id(tabs, changed["sheetId"]).title = changed["title"]
        assert len({tab.title.casefold() for tab in tabs}) == len(tabs)
    elif kind == "updateCells":
        _store_text(_by_id(tabs, args["start"]["sheetId"]), args)


def _by_id(tabs, sheet_id):
    return next(tab for tab in tabs if tab.id == sheet_id)


def _store_text(tab, args):
    start = args["start"]
    for i, row in enumerate(args["rows"], start=start["rowIndex"]):
        for j, cell in enumerate(row["values"], start=start["columnIndex"]):
            text = cell.get("userEnteredValue", {}).get("stringValue")
            if text is None:
                continue
            while len(tab.rows) <= i:
                tab.rows.append([""] * 26)
            tab.rows[i][j] = text
