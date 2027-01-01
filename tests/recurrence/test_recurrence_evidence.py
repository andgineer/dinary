from datetime import date
from zoneinfo import ZoneInfo

import pytest
from _recurrence_ledger import add_categories, execute, query, scan, spend

from dinary.db import storage
from dinary.db.receipts import JOURNAL_CORRECTION_COMMENT
from dinary.db.recurrence_evidence import (
    load_all_purchases,
    load_purchase,
    load_purchases_since,
)

TZ = ZoneInfo("Europe/Belgrade")
DAY = date(2026, 6, 1)


@pytest.fixture(autouse=True)
def ledger(db):
    add_categories()


def load(loader=load_all_purchases, *args):
    with storage.connection() as con:
        return loader(con, TZ, *args)


def test_only_positive_single_purchases_are_evidence():
    kept = scan(DAY, "MILK 1L")
    spend(DAY, client_expense_id=None)
    spend(DAY, -50)
    (receipt,) = query("SELECT receipt_id FROM expenses WHERE id = ?", kept)[0]
    spend(DAY, comment=JOURNAL_CORRECTION_COMMENT, receipt_id=receipt)
    double = scan(DAY, "bread")
    execute(
        "INSERT INTO receipt_items (receipt_id, name_raw, expense_id) VALUES (?, 'x', ?)",
        receipt,
        double,
    )
    loaded = load()
    assert [entry.expense_id for entry in loaded.evidence] == [kept]
    assert loaded.excluded == {
        "aggregate_imports": 1,
        "refunds": 1,
        "receipt_adjustments": 1,
        "several_items": 1,
    }
    assert load(load_purchase, double) is None


@pytest.mark.parametrize(
    "stored",
    [
        "2026-06-01 00:30:00+02:00",
        "2026-06-01 12:00:00",
        # Recorded while New York was the configured timezone; 2 June in Belgrade.
        "2026-06-01 23:30:00-04:00",
    ],
)
def test_purchase_day_is_the_recorded_one(stored):
    expense = spend(DAY, datetime=stored)
    assert load().evidence[0].day == DAY
    assert [e.expense_id for e in load(load_purchases_since, DAY).evidence] == [expense]
    assert load(load_purchases_since, date(2026, 6, 2)).evidence == []


def test_comments_and_receipt_items_are_named():
    spend(DAY, comment="Streaming plan")
    scan(DAY, "Milk")
    assert [entry.name for entry in load().evidence] == ["streaming plan", "milk"]


def test_history_is_limited_by_day_and_category():
    spend(date(2025, 1, 1), category="groceries")
    recent = spend(DAY, category="groceries")
    spend(DAY, category="fruit")
    loaded = load(load_purchases_since, date(2026, 1, 1), ["groceries"])
    assert [entry.expense_id for entry in loaded.evidence] == [recent]
