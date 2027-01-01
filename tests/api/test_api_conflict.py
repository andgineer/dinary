"""POST ``/api/expenses`` conflict (409) detection: replays of the same
``client_expense_id`` with a modified amount / date / category must
surface the compare path's 409 rather than silently 200-duplicate.
"""

from unittest.mock import patch

import allure
import pytest

from _api_helpers import _mock_get_rate, db  # noqa: F401  (autouse + helper)


@allure.epic("Expenses")
@allure.feature("API")
class TestPostExpenseConflict:
    @patch("dinary.adapters.rates.service.get_rate", side_effect=_mock_get_rate)
    def test_conflict_on_modified_amount(self, _mock_convert_fn, client):
        base = {
            "client_expense_id": "e3",
            "amount": 50.0,
            "currency": "RSD",
            "category_id": 1,
            "comment": "",
            "expense_datetime": "2026-04-15T12:00:00+02:00",
        }
        assert client.post("/api/expenses", json=base).status_code == 200

        modified = {**base, "amount": 99.0}
        resp = client.post("/api/expenses", json=modified)
        assert resp.status_code == 409

    @patch("dinary.adapters.rates.service.get_rate", side_effect=_mock_get_rate)
    def test_conflict_on_modified_date(self, _mock_convert_fn, client):
        """Same ``client_expense_id``, different date is a conflict.
        With the single-DB refactor this replaces the old "cross-year
        registry reuse" path."""
        base = {
            "client_expense_id": "shared",
            "amount": 1.0,
            "currency": "RSD",
            "category_id": 1,
            "comment": "",
            "expense_datetime": "2026-01-15T12:00:00+02:00",
        }
        assert client.post("/api/expenses", json=base).status_code == 200

        modified = {**base, "expense_datetime": "2027-01-15T12:00:00+02:00"}
        resp = client.post("/api/expenses", json=modified)
        assert resp.status_code == 409

    @patch("dinary.adapters.rates.service.get_rate", side_effect=_mock_get_rate)
    def test_conflict_on_modified_category(self, _mock_convert_fn, client):
        """Replaying the same ``client_expense_id`` with a different
        category is a 409 conflict.

        Regression test for the pre-fix bug where ``_compare_payload``
        did not compare ``category_id`` and silently returned 200
        ``duplicate`` for a category-modified replay.
        """
        base = {
            "client_expense_id": "e_cat_change",
            "amount": 50.0,
            "currency": "RSD",
            "category_id": 1,
            "comment": "",
            "expense_datetime": "2026-04-15T12:00:00+02:00",
        }
        assert client.post("/api/expenses", json=base).status_code == 200

        modified = {**base, "category_id": 2}
        resp = client.post("/api/expenses", json=modified)
        assert resp.status_code == 409

    @pytest.mark.parametrize(
        ("change", "field"),
        [
            ({"amount": 99.0}, "amount_original"),
            ({"category_id": 2}, "category_id"),
            ({"event_id": 1}, "event_id"),
            ({"comment": "dinner"}, "comment"),
            ({"expense_datetime": "2026-04-16T12:00:00+02:00"}, "datetime"),
            ({"tag_ids": [1]}, "tag_ids"),
        ],
    )
    @patch("dinary.adapters.rates.service.get_rate", side_effect=_mock_get_rate)
    def test_conflict_names_only_the_changed_field(self, _mock_convert_fn, client, change, field):
        base = {
            "client_expense_id": "e_named",
            "amount": 50.0,
            "currency": "RSD",
            "category_id": 1,
            "comment": "lunch",
            "tag_ids": [1, 2],
            "expense_datetime": "2026-04-15T12:00:00+02:00",
        }
        assert client.post("/api/expenses", json=base).status_code == 200

        resp = client.post("/api/expenses", json={**base, **change})
        assert resp.status_code == 409
        diff = resp.json()["detail"].split("different data: ", 1)[1]
        named = [part.split(":", 1)[0] for part in diff.split("; ")]
        expected = ["amount", "amount_original"] if field == "amount_original" else [field]
        assert named == expected

    @patch("dinary.adapters.rates.service.get_rate", side_effect=_mock_get_rate)
    def test_reordered_tags_are_a_duplicate(self, _mock_convert_fn, client):
        base = {
            "client_expense_id": "e_tag_order",
            "amount": 50.0,
            "currency": "RSD",
            "category_id": 1,
            "comment": "",
            "tag_ids": [1, 2],
            "expense_datetime": "2026-04-15T12:00:00+02:00",
        }
        assert client.post("/api/expenses", json=base).status_code == 200

        resp = client.post("/api/expenses", json={**base, "tag_ids": [2, 1]})
        assert resp.status_code == 200
        assert resp.json()["status"] == "duplicate"
