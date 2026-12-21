"""Seed the test ledger with synthetic purchases for the recurrence tests."""

import itertools
import json
from datetime import datetime, timedelta

from dinary.background.recurrence.task import local_today
from dinary.db import storage

CATEGORIES = {"groceries": 1, "internet": 2, "fruit": 3}
_numbers = itertools.count(1)


def days_ago(days):
    return local_today() - timedelta(days=days)


def add_categories():
    with storage.connection() as con:
        con.execute("INSERT INTO category_groups (id, name, sort_order) VALUES (1, 'Home', 1)")
        for code, number in CATEGORIES.items():
            con.execute(
                "INSERT INTO categories (id, name, group_id, code) VALUES (?, ?, 1, ?)",
                [number, code.title(), code],
            )


def spend(day, amount=100, category="internet", comment=None, **fields):
    number = next(_numbers)
    row = {
        "client_expense_id": f"client-{number}",
        "datetime": datetime(day.year, day.month, day.day, 12).isoformat() + "+02:00",
        "amount": amount,
        "amount_original": amount,
        "currency_original": "RSD",
        "category_id": CATEGORIES[category],
        "comment": comment,
    } | fields
    with storage.connection() as con:
        return con.execute(
            f"INSERT INTO expenses ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            list(row.values()),
        ).lastrowid


def scan(day, name, amount=100, category="groceries"):
    number = next(_numbers)
    with storage.connection() as con:
        receipt = con.execute(
            "INSERT INTO receipts (client_receipt_id, url) VALUES (?, 'https://x')",
            [f"receipt-{number}"],
        ).lastrowid
    expense = spend(day, amount, category, receipt_id=receipt)
    with storage.connection() as con:
        con.execute(
            "INSERT INTO receipt_items (receipt_id, name_raw, quantity, total_price, expense_id)"
            " VALUES (?, ?, 1, ?, ?)",
            [receipt, name, amount, expense],
        )
    return expense


def query(sql, *parameters):
    with storage.connection() as con:
        return [tuple(row) for row in con.execute(sql, parameters)]


def execute(sql, *parameters):
    with storage.connection() as con:
        con.execute(sql, parameters)


def published():
    rows = query("SELECT payload_json FROM recurrence_results")
    return json.loads(rows[0][0]) if rows else None
