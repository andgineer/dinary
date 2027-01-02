"""Tests for PATCH /api/expenses/{id}."""

import json
import logging
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import allure
import pytest

from dinary.config import settings
from dinary.db import storage

from _api_helpers import _mock_get_rate, db  # noqa: F401


def _insert_expense(con, eid, cid, *, client_expense_id=None, days_ago=0, receipt_id=None):
    eid_str = client_expense_id or f"e{eid}"
    dt_expr = f"datetime('now', '-{days_ago} days')"
    if receipt_id is not None:
        con.execute(
            f"INSERT INTO expenses (id, client_expense_id, datetime, amount,"  # noqa: S608
            f" amount_original, currency_original, category_id, receipt_id)"
            f" VALUES ({eid}, '{eid_str}', {dt_expr}, 10.0, 10.0, 'RSD', {cid}, {receipt_id})",
        )
    else:
        con.execute(
            f"INSERT INTO expenses (id, client_expense_id, datetime, amount,"  # noqa: S608
            f" amount_original, currency_original, category_id)"
            f" VALUES ({eid}, '{eid_str}', {dt_expr}, 10.0, 10.0, 'RSD', {cid})",
        )


@allure.epic("Expenses")
@allure.feature("API")
@allure.story("PATCH /api/expenses/{id}")
class TestPatchExpense:
    def _seed_receipt_expense(self, con, expense_id=1, category_id=1):
        con.execute("INSERT OR IGNORE INTO shop_chains (id, name) VALUES (1, 'Lidl')")
        con.execute("INSERT INTO stores (id, name, chain_id, pib) VALUES (1, 'Lidl', 1, '100')")
        con.execute(
            "INSERT INTO receipts (id, client_receipt_id, url, store_id)"
            " VALUES (1, 'pe-r1', 'https://x', 1)"
        )
        con.execute(
            f"INSERT INTO expenses (id, client_expense_id, datetime, amount,"  # noqa: S608
            f" amount_original, currency_original, category_id, confidence_level, receipt_id, store_id)"
            f" VALUES ({expense_id}, 'pe-e{expense_id}', '2026-05-01T10:00:00', 100.0, 100.0,"
            f" 'RSD', {category_id}, 3, 1, 1)",
        )
        con.execute(
            f"INSERT INTO receipt_items"
            f" (id, receipt_id, name_raw, name_normalized, total_price, quantity, unit_price,"
            f"  expense_id)"
            f" VALUES (1, 1, 'hleb raw', 'hleb', 100.0, 1, 100.0, {expense_id})",
        )

    def test_not_found_returns_404(self, client, db):  # noqa: ARG002
        resp = client.patch("/api/expenses/9999", json={})
        assert resp.status_code == 404

    def test_category_update(self, client, db):  # noqa: ARG002
        con = storage.get_connection()
        try:
            self._seed_receipt_expense(con)
        finally:
            con.close()

        resp = client.patch("/api/expenses/1", json={"category_id": 2})
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            row = con.execute("SELECT category_id FROM expenses WHERE id = 1").fetchone()
        finally:
            con.close()
        assert row[0] == 2

    def test_tag_update(self, client, db):  # noqa: ARG002
        con = storage.get_connection()
        try:
            self._seed_receipt_expense(con)
        finally:
            con.close()

        resp = client.patch("/api/expenses/1", json={"tag_ids": [1, 2]})
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            tag_ids = sorted(
                r[0]
                for r in con.execute(
                    "SELECT tag_id FROM expense_tags WHERE expense_id = 1"
                ).fetchall()
            )
        finally:
            con.close()
        assert tag_ids == [1, 2]

    def test_event_update(self, client, db):  # noqa: ARG002
        con = storage.get_connection()
        try:
            self._seed_receipt_expense(con)
        finally:
            con.close()

        resp = client.patch("/api/expenses/1", json={"event_id": 1})
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            row = con.execute("SELECT event_id FROM expenses WHERE id = 1").fetchone()
        finally:
            con.close()
        assert row[0] == 1

    def test_clear_event(self, client, db):  # noqa: ARG002
        con = storage.get_connection()
        try:
            self._seed_receipt_expense(con)
            con.execute("UPDATE expenses SET event_id = 1 WHERE id = 1")
        finally:
            con.close()

        resp = client.patch("/api/expenses/1", json={"clear_event": True})
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            row = con.execute("SELECT event_id FROM expenses WHERE id = 1").fetchone()
        finally:
            con.close()
        assert row[0] is None

    def test_update_rule_false_does_not_touch_rules(self, client, db):  # noqa: ARG002
        """PATCH with only tag changes and update_rule=False must not create any rules."""
        con = storage.get_connection()
        try:
            self._seed_receipt_expense(con)
        finally:
            con.close()

        # Only change tags, no category_id → correct_category_sync is NOT called,
        # update_rule=False → the rule upsert block is also skipped.
        resp = client.patch("/api/expenses/1", json={"tag_ids": [1], "update_rule": False})
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            rule_count = con.execute("SELECT COUNT(*) FROM classification_rules").fetchone()[0]
        finally:
            con.close()
        assert rule_count == 0, (
            "update_rule=False must not create or modify any classification rules"
        )

    def test_update_rule_true_updates_existing_rule(self, client, db):  # noqa: ARG002
        """PATCH with update_rule=True updates an existing classification rule."""
        con = storage.get_connection()
        try:
            self._seed_receipt_expense(con)
            con.execute(
                "INSERT INTO classification_rules"
                " (item_name_normalized, chain_id, category_id, confidence_level, source)"
                " VALUES ('hleb', 1, 1, 3, 'llm')"
            )
            rule_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
            con.execute("UPDATE expenses SET rule_id = ? WHERE id = 1", [rule_id])
        finally:
            con.close()

        resp = client.patch("/api/expenses/1", json={"tag_ids": [1], "update_rule": True})
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            rule = con.execute(
                "SELECT category_id, source FROM classification_rules"
                " WHERE item_name_normalized = 'hleb'"
            ).fetchone()
        finally:
            con.close()
        assert rule is not None, "rule must still exist after update"
        assert rule[0] == 1  # expense category_id=1
        assert rule[1] == "user_correction"

    def test_update_rule_true_cascades_to_all_linked_expenses(self, client, db):  # noqa: ARG002
        """update_rule=True propagates the new category to ALL expenses sharing the same rule_id."""
        con = storage.get_connection()
        try:
            self._seed_receipt_expense(con)
            con.execute(
                "INSERT INTO classification_rules"
                " (item_name_normalized, chain_id, category_id, confidence_level, source)"
                " VALUES ('hleb', 1, 1, 3, 'llm')"
            )
            rule_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
            con.execute("UPDATE expenses SET rule_id = ? WHERE id = 1", [rule_id])
            # Second expense linked to the same rule (different receipt)
            con.execute(
                "INSERT INTO receipts (id, client_receipt_id, url, store_id)"
                " VALUES (2, 'pe-r2', 'https://y', 1)"
            )
            con.execute(
                "INSERT INTO expenses (id, client_expense_id, datetime, amount,"
                " amount_original, currency_original, category_id, confidence_level,"
                " receipt_id, store_id, rule_id)"
                f" VALUES (2, 'pe-e2', '2026-05-02T10:00:00', 80.0, 80.0,"
                f" 'RSD', 1, 3, 2, 1, {rule_id})"
            )
        finally:
            con.close()

        resp = client.patch("/api/expenses/1", json={"category_id": 2, "update_rule": True})
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            exp2 = con.execute(
                "SELECT category_id, confidence_level FROM expenses WHERE id = 2"
            ).fetchone()
        finally:
            con.close()

        assert exp2[0] == 2, "sibling expense must receive the new category"
        assert exp2[1] == 4, "sibling expense confidence must be set to 4"

    def test_update_rule_true_logs_error_when_no_rule_exists(self, client, db, caplog):  # noqa: ARG002
        """update_rule=True on a receipt expense with no pre-existing rule logs an error and skips."""
        con = storage.get_connection()
        try:
            self._seed_receipt_expense(con)
        finally:
            con.close()

        with caplog.at_level(logging.ERROR, logger="dinary.api.controllers.expense_editing"):
            resp = client.patch("/api/expenses/1", json={"update_rule": True})
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            rule_count = con.execute("SELECT COUNT(*) FROM classification_rules").fetchone()[0]
        finally:
            con.close()
        assert rule_count == 0, "no rule must be created when none exists"
        assert any("rule_id is not set" in r.message for r in caplog.records)

    def test_update_rule_true_no_rule_for_non_receipt_expense(self, client, db):  # noqa: ARG002
        """PATCH with update_rule=True on a non-receipt expense creates no rules."""
        con = storage.get_connection()
        try:
            _insert_expense(con, 1, 1)
        finally:
            con.close()

        resp = client.patch("/api/expenses/1", json={"tag_ids": [1], "update_rule": True})
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            rule_count = con.execute("SELECT COUNT(*) FROM classification_rules").fetchone()[0]
        finally:
            con.close()
        assert rule_count == 0, "non-receipt expense has no receipt_items → no rule created"

    def test_comment_update(self, client, db):  # noqa: ARG002
        con = storage.get_connection()
        try:
            self._seed_receipt_expense(con)
        finally:
            con.close()

        resp = client.patch("/api/expenses/1", json={"comment": "updated comment"})
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            row = con.execute("SELECT comment FROM expenses WHERE id = 1").fetchone()
        finally:
            con.close()
        assert row[0] == "updated comment"

    def test_comment_omitted_leaves_existing_value_untouched(self, client, db):  # noqa: ARG002
        con = storage.get_connection()
        try:
            self._seed_receipt_expense(con)
            con.execute("UPDATE expenses SET comment = 'original' WHERE id = 1")
        finally:
            con.close()

        resp = client.patch("/api/expenses/1", json={"category_id": 2})
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            row = con.execute("SELECT comment FROM expenses WHERE id = 1").fetchone()
        finally:
            con.close()
        assert row[0] == "original"

    def test_category_and_update_rule_true_writes_rule_once_with_tags(self, client, db):  # noqa: ARG002
        """PATCH with category_id + update_rule=True writes the rule once, carrying tag_ids."""
        con = storage.get_connection()
        try:
            self._seed_receipt_expense(con)
            con.execute(
                "INSERT INTO classification_rules"
                " (item_name_normalized, chain_id, category_id, confidence_level, source)"
                " VALUES ('hleb', 1, 1, 3, 'llm')"
            )
            rule_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
            con.execute("UPDATE expenses SET rule_id = ? WHERE id = 1", [rule_id])
        finally:
            con.close()

        resp = client.patch(
            "/api/expenses/1",
            json={"category_id": 2, "tag_ids": [1], "update_rule": True},
        )
        assert resp.status_code == 204

        con = storage.get_connection()
        try:
            rows = con.execute(
                "SELECT category_id, tag_ids FROM classification_rules"
                " WHERE item_name_normalized = 'hleb'"
            ).fetchall()
        finally:
            con.close()

        assert len(rows) == 1, "exactly one rule row — no duplicate upsert"
        assert rows[0][0] == 2, "rule must reflect the new category"
        assert json.loads(rows[0][1]) == [1], "rule must carry the supplied tag_ids"


@allure.epic("Expenses")
@allure.feature("API")
@allure.story("PATCH /api/expenses/{id}")
class TestPatchExpenseKeepsTheRule:
    def _seed(self, con):
        TestPatchExpense()._seed_receipt_expense(con)
        con.execute(
            "INSERT INTO classification_rules"
            " (id, item_name_normalized, chain_id, category_id, confidence_level, source,"
            "  tag_ids, alternative_category_ids, llm_call_id)"
            " VALUES (5, 'hleb', 1, 1, 3, 'llm', '[2]', '[2]', 'call-1')"
        )
        con.execute("UPDATE expenses SET rule_id = 5 WHERE id = 1")

    def _sheet_payload(self, **changes):
        return {
            "category_id": 1,
            "category_selected": False,
            "tag_ids": [1],
            "event_id": None,
            "clear_event": True,
            "scope": "single",
            "update_rule": False,
            "comment": "for the picnic",
            **changes,
        }

    def test_comment_and_tag_edit_leaves_rule_and_category_alone(self, client, db):  # noqa: ARG002
        with storage.connection() as con:
            self._seed(con)
            before = tuple(con.execute("SELECT * FROM classification_rules").fetchone())

        resp = client.patch("/api/expenses/1", json=self._sheet_payload())

        assert resp.status_code == 204
        with storage.connection() as con:
            assert tuple(con.execute("SELECT * FROM classification_rules").fetchone()) == before
            expense = con.execute(
                "SELECT category_id, confidence_level, comment FROM expenses WHERE id = 1"
            ).fetchone()
            tags = con.execute("SELECT tag_id FROM expense_tags WHERE expense_id = 1").fetchall()
            reviews = con.execute("SELECT COUNT(*) FROM classification_reviews").fetchone()[0]
        assert tuple(expense) == (1, 3, "for the picnic")
        assert [row[0] for row in tags] == [1]
        assert reviews == 0

    @pytest.mark.parametrize("category_id", [1, 2])
    def test_picked_category_teaches_the_rule_and_keeps_its_tags(self, client, db, category_id):  # noqa: ARG002
        with storage.connection() as con:
            self._seed(con)

        resp = client.patch(
            "/api/expenses/1",
            json=self._sheet_payload(category_id=category_id, category_selected=True),
        )

        assert resp.status_code == 204
        with storage.connection() as con:
            rule = con.execute(
                "SELECT category_id, confidence_level, source, tag_ids FROM classification_rules"
            ).fetchone()
            review = con.execute(
                "SELECT previous_category_id, chosen_category_id FROM classification_reviews"
            ).fetchall()
        assert tuple(rule) == (category_id, 4, "user_correction", "[2]")
        assert [tuple(row) for row in review] == [(1, category_id)]


def _rate_by_day(_con, amount: Decimal, currency: str, expense_date: date) -> Decimal:
    if currency == "EUR":
        return amount * Decimal(expense_date.day)
    return amount


@allure.epic("Expenses")
@allure.feature("API")
@allure.story("PATCH /api/expenses/{id} date")
@patch(
    "dinary.api.controllers.expense_editing.convert_to_accounting_amount", side_effect=_rate_by_day
)
class TestPatchExpenseDate:
    def _seed_manual(self, *, receipt_id=None):
        con = storage.get_connection()
        try:
            if receipt_id is not None:
                con.execute(
                    "INSERT INTO receipts (id, client_receipt_id, url)"
                    f" VALUES ({receipt_id}, 'pd-r1', 'https://x')"  # noqa: S608
                )
            con.execute(
                "INSERT INTO expenses (id, client_expense_id, datetime, amount,"
                " amount_original, currency_original, category_id, receipt_id)"
                " VALUES (1, 'pd-e1', '2026-05-10 18:45:12+02:00', 30.0, 3.0, 'EUR', 1, ?)",
                [receipt_id],
            )
        finally:
            con.close()

    def _row(self):
        con = storage.get_connection()
        try:
            return con.execute(
                "SELECT datetime, amount, amount_original, currency_original"
                " FROM expenses WHERE id = 1"
            ).fetchone()
        finally:
            con.close()

    def test_date_change_keeps_time_and_offset(self, _convert, client, db):  # noqa: ARG002
        self._seed_manual()
        resp = client.patch("/api/expenses/1", json={"expense_date": "2026-05-03"})
        assert resp.status_code == 204
        assert str(self._row()[0]) == "2026-05-03 18:45:12+02:00"

    @pytest.mark.parametrize(
        ("stored", "day", "moved"),
        [
            ("2026-07-14 00:30:00+02:00", "2026-01-20", "2026-01-20 00:30:00+01:00"),
            ("2026-01-20 23:30:00+01:00", "2026-07-14", "2026-07-14 23:30:00+02:00"),
        ],
    )
    def test_date_change_across_a_clock_change_takes_the_offset_of_the_new_day(
        self,
        _convert,
        client,
        db,
        monkeypatch,
        stored,
        day,
        moved,  # noqa: ARG002
    ):
        monkeypatch.setattr(settings, "user_timezone", "Europe/Belgrade")
        self._seed_manual()
        with storage.connection() as con:
            con.execute("UPDATE expenses SET datetime = ? WHERE id = 1", [stored])
        resp = client.patch("/api/expenses/1", json={"expense_date": day})
        assert resp.status_code == 204
        assert str(self._row()[0]) == moved

    def test_date_change_reconverts_amount_at_new_date(self, _convert, client, db):  # noqa: ARG002
        self._seed_manual()
        resp = client.patch("/api/expenses/1", json={"expense_date": "2026-05-03"})
        assert resp.status_code == 204
        row = self._row()
        assert float(row[1]) == 9.0
        assert float(row[2]) == 3.0
        assert row[3] == "EUR"

    def test_amount_and_date_together_use_new_date(self, _convert, client, db):  # noqa: ARG002
        self._seed_manual()
        resp = client.patch(
            "/api/expenses/1",
            json={"expense_date": "2026-05-04", "amount_original": "5", "currency_original": "EUR"},
        )
        assert resp.status_code == 204
        row = self._row()
        assert str(row[0]).startswith("2026-05-04 ")
        assert float(row[1]) == 20.0
        assert float(row[2]) == 5.0

    def test_receipt_backed_expense_rejects_date(self, _convert, client, db):  # noqa: ARG002
        self._seed_manual(receipt_id=1)
        resp = client.patch(
            "/api/expenses/1",
            json={"expense_date": "2026-05-03", "comment": "changed", "category_id": 2},
        )
        assert resp.status_code == 409
        con = storage.get_connection()
        try:
            row = con.execute(
                "SELECT datetime, comment, category_id FROM expenses WHERE id = 1"
            ).fetchone()
        finally:
            con.close()
        assert str(row[0]) == "2026-05-10 18:45:12+02:00"
        assert row[1] != "changed"
        assert row[2] == 1

    def test_missing_rate_rejects_edit_before_any_write(self, _convert, client, db):  # noqa: ARG002
        self._seed_manual()
        _convert.side_effect = ValueError("no rate for 2026-05-03")
        resp = client.patch(
            "/api/expenses/1",
            json={"expense_date": "2026-05-03", "category_id": 2, "comment": "changed"},
        )
        assert resp.status_code == 422
        con = storage.get_connection()
        try:
            row = con.execute(
                "SELECT datetime, amount, category_id, comment FROM expenses WHERE id = 1"
            ).fetchone()
        finally:
            con.close()
        assert str(row[0]) == "2026-05-10 18:45:12+02:00"
        assert float(row[1]) == 30.0
        assert row[2] == 1
        assert row[3] != "changed"

    def test_date_change_on_naive_datetime_stays_naive(self, _convert, client, db):  # noqa: ARG002
        con = storage.get_connection()
        try:
            con.execute(
                "INSERT INTO expenses (id, client_expense_id, datetime, amount,"
                " amount_original, currency_original, category_id)"
                " VALUES (1, 'pd-naive', '2012-12-01 12:00:00', 3.0, 3.0, 'EUR', 1)",
            )
        finally:
            con.close()
        resp = client.patch("/api/expenses/1", json={"expense_date": "2012-12-05"})
        assert resp.status_code == 204
        row = self._row()
        assert str(row[0]) == "2012-12-05 12:00:00"
        assert float(row[1]) == 15.0

    def test_absent_date_leaves_datetime_and_amount(self, _convert, client, db):  # noqa: ARG002
        self._seed_manual()
        resp = client.patch("/api/expenses/1", json={"comment": "x"})
        assert resp.status_code == 204
        row = self._row()
        assert str(row[0]) == "2026-05-10 18:45:12+02:00"
        assert float(row[1]) == 30.0
        _convert.assert_not_called()

    def test_invalid_date_is_rejected(self, _convert, client, db):  # noqa: ARG002
        self._seed_manual()
        resp = client.patch("/api/expenses/1", json={"expense_date": "2026-02-30"})
        assert resp.status_code == 422


@allure.epic("Expenses")
@allure.feature("API")
@allure.story("POST /api/expenses")
class TestPostExpenseResponse:
    @patch("dinary.adapters.rates.service.get_rate", side_effect=_mock_get_rate)
    def test_response_includes_frequent_categories(self, _mock_get_rate_fn, client, db):  # noqa: ARG002
        resp = client.post(
            "/api/expenses",
            json={
                "client_expense_id": "fc-test-1",
                "amount": "50.00",
                "category_id": 1,
                "expense_datetime": "2026-05-01T12:00:00+02:00",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "frequent_categories" in data
        assert isinstance(data["frequent_categories"], list)
