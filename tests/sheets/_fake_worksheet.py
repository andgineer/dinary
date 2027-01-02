"""Underscore prefix keeps pytest from collecting this as a test module."""

import re
from datetime import date
from types import SimpleNamespace

from gspread.utils import ValueRenderOption, a1_to_rowcol

_SHEETS_EPOCH = date(1899, 12, 30)
_COLUMNS = 10
_SUM_FORMULA = re.compile(r"=[\d.]+(\+[\d.]+)*")
_BLANK_FORMULA = '=""'

COL_AMOUNT = 2
COL_COMMENT = 6
COL_RATE = 8
COL_MARKER = 10


def _typed(value):
    """What Sheets stores for a ``USER_ENTERED`` value."""
    if not isinstance(value, str):
        return value
    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        return value


def _unformatted(value):
    if isinstance(value, date):
        return (value - _SHEETS_EPOCH).days
    if value == _BLANK_FORMULA:
        return ""
    if isinstance(value, str) and _SUM_FORMULA.fullmatch(value):
        return sum(float(part) for part in value[1:].split("+"))
    return value


def _formatted(value) -> str:
    if isinstance(value, date):
        return f"{value:%b}-{value.day}"
    plain = _unformatted(value)
    if isinstance(plain, float) and plain == int(plain):
        return str(int(plain))
    return str(plain)


class FakeWorksheet:
    """Keeps cells in memory and records the calls the drain makes."""

    def __init__(self, rows=()):
        self.rows = [["Date", "", "Sum", "Category", "Group", "Comment", "Month", "Euro", "", ""]]
        self.rows += [[*row, *[""] * (_COLUMNS - len(row))] for row in rows]
        self.calls: list[str] = []
        self.row_writes = 0
        self._failures: list[tuple[Exception, bool]] = []
        self.before_row_write = lambda: None

    def fail_row_write(self, exc: Exception, *, landed: bool) -> None:
        self._failures.append((exc, landed))

    def as_spreadsheet(self):
        return SimpleNamespace(sheet1=self)

    def get_all_values(self, value_render_option=None):
        self.calls.append("get_all_values")
        if value_render_option == ValueRenderOption.formula:
            return [
                [cell if isinstance(cell, str) else _unformatted(cell) for cell in row]
                for row in self.rows
            ]
        return [[_formatted(cell) for cell in row] for row in self.rows]

    def batch_get(self, ranges, value_render_option=None):
        assert value_render_option == ValueRenderOption.unformatted
        if ":" in ranges[0]:
            self.calls.append("read_years")
            return [[[_unformatted(row[0])] if row[0] != "" else [] for row in self.rows]]
        self.calls.append("read_row")
        found = []
        for address in ranges:
            row, col = a1_to_rowcol(address)
            value = _unformatted(self.rows[row - 1][col - 1])
            found.append([[value]] if value != "" else [])
        return found

    def insert_rows(self, _values, row):
        self.calls.append("insert_row")
        self.rows.insert(row - 1, [""] * _COLUMNS)

    def batch_update(self, updates, value_input_option=None):  # noqa: ARG002
        if any(update["range"].startswith("A") for update in updates):
            self.calls.append("fill_row")
            self._store(updates)
            return
        self.calls.append("write_row")
        self.row_writes += 1
        self.before_row_write()
        exc, landed = self._failures.pop(0) if self._failures else (None, True)
        if landed:
            self._store(updates)
        if exc is not None:
            raise exc

    def _store(self, updates):
        for update in updates:
            row, col = a1_to_rowcol(update["range"])
            self.rows[row - 1][col - 1] = _typed(update["values"][0][0])

    def row_of(self, year: int, month: int, category: str, group: str = "Essentials"):
        found = [
            row
            for row in self.rows
            if row[0] == date(year, month, 1) and (row[3], row[4]) == (category, group)
        ]
        assert len(found) == 1, found
        return found[0]


def sheet_row(year, month, category, group="Essentials", *, amount="", comment="", rate="", j=""):
    day = date(year, month, 1)
    return [day, amount, "", category, group, comment, month, rate, "", j]
