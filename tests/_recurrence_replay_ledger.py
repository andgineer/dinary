"""Write synthetic ledgers for the recurrence replay tests."""

import sqlite3
from datetime import date
from zoneinfo import ZoneInfo

from dinary_analytics.recurrence_replay import load_ledger

TZ = ZoneInfo("Europe/Belgrade")
END = date(2026, 12, 19)


class LedgerWriter:
    def __init__(self, path):
        self.con = sqlite3.connect(path)
        self.con.row_factory = sqlite3.Row
        self.con.execute("DELETE FROM categories")
        for number, code in enumerate(("internet", "groceries", "wellness"), 1):
            self.con.execute(
                "INSERT INTO categories (id, name, code) VALUES (?, ?, ?)", [number, code, code]
            )
        self.categories = {"internet": 1, "groceries": 2, "wellness": 3}

    def spend(self, moment, amount=100, category="internet", comment=None, **fields):
        row = {
            "client_expense_id": f"client-{self.con.total_changes}",
            "datetime": moment,
            "amount": amount,
            "amount_original": amount,
            "currency_original": "RSD",
            "category_id": self.categories[category],
            "comment": comment,
        } | fields
        columns, marks = ", ".join(row), ", ".join("?" * len(row))
        return self.con.execute(
            f"INSERT INTO expenses ({columns}) VALUES ({marks})", list(row.values())
        ).lastrowid

    def receipt(self, recorded_at):
        return self.con.execute(
            "INSERT INTO receipts (client_receipt_id, url, parsed_at) VALUES (?, '', ?)",
            [f"receipt-{self.con.total_changes}", recorded_at],
        ).lastrowid

    def scan(self, moment, name, *, recorded_at=None, category="groceries", **fields):
        receipt = self.receipt(recorded_at or moment)
        expense = self.spend(moment, category=category, receipt_id=receipt, **fields)
        self.con.execute(
            "INSERT INTO receipt_items (receipt_id, name_raw, quantity, total_price, expense_id)"
            " VALUES (?, ?, 1, 100, ?)",
            [receipt, name, expense],
        )
        return expense

    def rule(self, updated_at, source="user_correction"):
        return self.con.execute(
            "INSERT INTO classification_rules (item_name_normalized, category_id,"
            " confidence_level, source, updated_at) VALUES (?, 2, 4, ?, ?)",
            [f"rule {self.con.total_changes}", source, updated_at],
        ).lastrowid

    def load(self, end=END):
        self.con.commit()
        return load_ledger(self.con, TZ, end)
