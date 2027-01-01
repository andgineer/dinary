"""API tests for GET/POST/PATCH/DELETE /api/incomes."""

from decimal import Decimal
from unittest.mock import MagicMock, patch

import allure
import pytest

from dinary.api import income as income_api
from dinary.config import settings
from dinary.db import storage

from _api_helpers import db  # noqa: F401


_CONVERT = "dinary.api.controllers.income.convert_to_accounting_amount"


def _mock_get_rate(con, rate_date, source, target, *, offline=False):
    return Decimal("120")


@allure.epic("Income")
@allure.feature("API")
class TestIncomeApi:
    def test_post_creates_204(self, client):
        with patch("dinary.adapters.rates.service.get_rate", side_effect=_mock_get_rate):
            resp = client.post(
                "/api/incomes",
                json={
                    "year": 2026,
                    "month": 5,
                    "income_date": "2026-05-15",
                    "amount_original": 540.0,
                    "currency_original": "EUR",
                },
            )
        assert resp.status_code == 204, resp.text
        item = client.get("/api/incomes?page=1&page_size=20").json()["items"][0]
        assert item["year"] == 2026
        assert item["month"] == 5
        assert item["income_date"] == "2026-05-15"
        assert item["amount"] > 0
        assert "id" in item

    def test_post_passthrough_accounting_currency(self, client, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "EUR")
        resp = client.post(
            "/api/incomes",
            json={
                "year": 2026,
                "month": 6,
                "income_date": "2026-06-01",
                "amount_original": 540.0,
                "currency_original": "EUR",
            },
        )
        assert resp.status_code == 204, resp.text
        item = client.get("/api/incomes?page=1&page_size=20").json()["items"][0]
        assert item["amount"] == pytest.approx(540.0)

    def test_post_with_comment(self, client, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "EUR")
        resp = client.post(
            "/api/incomes",
            json={
                "year": 2026,
                "month": 5,
                "income_date": "2026-05-15",
                "amount_original": 540.0,
                "currency_original": "EUR",
                "comment": "salary",
            },
        )
        assert resp.status_code == 204, resp.text
        item = client.get("/api/incomes?page=1&page_size=20").json()["items"][0]
        assert item["comment"] == "salary"

    def test_post_multiple_same_month_allowed(self, client, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "EUR")
        payload = {
            "year": 2026,
            "month": 5,
            "income_date": "2026-05-15",
            "amount_original": 540.0,
            "currency_original": "EUR",
        }
        assert client.post("/api/incomes", json=payload).status_code == 204
        payload2 = {
            "year": 2026,
            "month": 5,
            "income_date": "2026-05-20",
            "amount_original": 300.0,
            "currency_original": "EUR",
        }
        assert client.post("/api/incomes", json=payload2).status_code == 204

    def test_get_returns_items(self, client, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "EUR")
        client.post(
            "/api/incomes",
            json={
                "year": 2026,
                "month": 5,
                "income_date": "2026-05-15",
                "amount_original": 540.0,
                "currency_original": "EUR",
            },
        )
        resp = client.get("/api/incomes?page=1&page_size=20")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert "items" in data
        assert "has_more" in data
        assert len(data["items"]) == 1

    def test_patch_updates_amount(self, client, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "EUR")
        client.post(
            "/api/incomes",
            json={
                "year": 2026,
                "month": 5,
                "income_date": "2026-05-15",
                "amount_original": 540.0,
                "currency_original": "EUR",
            },
        )
        created_id = client.get("/api/incomes?page=1&page_size=20").json()["items"][0]["id"]
        resp = client.patch(
            f"/api/incomes/{created_id}",
            json={"amount_original": 600.0, "currency_original": "EUR"},
        )
        assert resp.status_code == 204, resp.text
        item = client.get("/api/incomes?page=1&page_size=20").json()["items"][0]
        assert item["amount"] == pytest.approx(600.0)

    def test_patch_updates_comment(self, client, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "EUR")
        client.post(
            "/api/incomes",
            json={
                "year": 2026,
                "month": 5,
                "income_date": "2026-05-15",
                "amount_original": 540.0,
                "currency_original": "EUR",
            },
        )
        created_id = client.get("/api/incomes?page=1&page_size=20").json()["items"][0]["id"]
        resp = client.patch(f"/api/incomes/{created_id}", json={"comment": "bonus"})
        assert resp.status_code == 204, resp.text
        item = client.get("/api/incomes?page=1&page_size=20").json()["items"][0]
        assert item["comment"] == "bonus"

    def test_patch_clears_comment(self, client, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "EUR")
        (income_id,) = _income_ids(client, "2026-05-15")
        url = f"/api/incomes/{income_id}"
        assert client.patch(url, json={"comment": "bonus"}).status_code == 204
        assert client.patch(url, json={"comment": ""}).status_code == 204
        item = client.get("/api/incomes?page=1&page_size=20").json()["items"][0]
        assert item["comment"] is None

    def test_patch_404_if_missing(self, client):
        resp = client.patch(
            "/api/incomes/9999", json={"amount_original": 600.0, "currency_original": "EUR"}
        )
        assert resp.status_code == 404

    def test_delete_removes_income(self, client, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "EUR")
        client.post(
            "/api/incomes",
            json={
                "year": 2026,
                "month": 5,
                "income_date": "2026-05-15",
                "amount_original": 540.0,
                "currency_original": "EUR",
            },
        )
        created_id = client.get("/api/incomes?page=1&page_size=20").json()["items"][0]["id"]
        assert client.delete(f"/api/incomes/{created_id}").status_code == 204
        assert len(client.get("/api/incomes?page=1&page_size=20").json()["items"]) == 0

    def test_delete_404_if_missing(self, client):
        assert client.delete("/api/incomes/9999").status_code == 404


_REPLAYED = {
    "client_income_id": "draft-1",
    "year": 2026,
    "month": 5,
    "income_date": "2026-05-15",
    "amount_original": 540.5,
    "currency_original": "EUR",
    "comment": None,
}


def _items(client):
    return client.get("/api/incomes?page=1&page_size=20").json()["items"]


@allure.epic("Income")
@allure.feature("API")
@allure.story("Repeated POST /api/incomes")
class TestIncomeReplay:
    @pytest.fixture(autouse=True)
    def accounting_currency(self, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "EUR")

    def test_replay_answers_as_the_first_did_and_stores_one_income(self, client):
        first = client.post("/api/incomes", json=_REPLAYED)
        second = client.post("/api/incomes", json=_REPLAYED)
        assert (first.status_code, first.content) == (204, b"")
        assert (second.status_code, second.content) == (204, b"")
        assert len(_items(client)) == 1

    def test_replay_needs_no_exchange_rate(self, client):
        body = {**_REPLAYED, "currency_original": "usd"}
        with patch("dinary.adapters.rates.service.get_rate", side_effect=_mock_get_rate):
            assert client.post("/api/incomes", json=body).status_code == 204
        with patch("dinary.adapters.rates.service.get_rate", side_effect=ValueError("no rate")):
            assert client.post("/api/incomes", json=body).status_code == 204
        assert len(_items(client)) == 1

    @pytest.mark.parametrize(
        "change",
        [
            {"year": 2025},
            {"month": 4},
            {"income_date": "2026-05-16"},
            {"amount_original": 541},
            {"currency_original": "USD"},
            {"comment": "salary"},
        ],
    )
    def test_changed_replay_is_refused_with_the_stored_income(self, client, change):
        assert client.post("/api/incomes", json=_REPLAYED).status_code == 204
        resp = client.post("/api/incomes", json={**_REPLAYED, **change})
        assert resp.status_code == 409
        detail = resp.json()["detail"]
        assert detail["message"] == "This income is already saved with different data"
        assert [detail["income"]] == _items(client)
        assert detail["income"]["amount_original"] == 540.5

    def test_replay_after_an_edit_does_not_undo_it(self, client):
        client.post("/api/incomes", json=_REPLAYED)
        (item,) = _items(client)
        client.patch(f"/api/incomes/{item['id']}", json={"amount_original": 600})
        assert client.post("/api/incomes", json=_REPLAYED).status_code == 409
        assert [i["amount_original"] for i in _items(client)] == [600]

    def test_two_requests_at_once_store_one_income(self, client):
        def convert(con, amount, *_):
            with patch(_CONVERT, return_value=amount):
                assert client.post("/api/incomes", json=_REPLAYED).status_code == 204
            return amount

        with patch(_CONVERT, side_effect=convert):
            assert client.post("/api/incomes", json=_REPLAYED).status_code == 204
        assert len(_items(client)) == 1

    def test_requests_with_another_id_or_none_are_separate_incomes(self, client):
        without_id = {k: v for k, v in _REPLAYED.items() if k != "client_income_id"}
        for body in (
            _REPLAYED,
            {**_REPLAYED, "client_income_id": "draft-2"},
            without_id,
            without_id,
        ):
            assert client.post("/api/incomes", json=body).status_code == 204
        assert len(_items(client)) == 4

    def test_empty_id_is_rejected(self, client):
        resp = client.post("/api/incomes", json={**_REPLAYED, "client_income_id": ""})
        assert resp.status_code == 422


def _income_ids(client, *dates):
    for day in dates:
        resp = client.post(
            "/api/incomes",
            json={
                "year": 2026,
                "month": int(day[5:7]),
                "income_date": day,
                "amount_original": 540.0,
                "currency_original": "EUR",
            },
        )
        assert resp.status_code == 204, resp.text
    items = client.get("/api/incomes?page=1&page_size=20").json()["items"]
    return [item["id"] for item in items]


def _finish_exports():
    with storage.connection() as con:
        con.execute("DELETE FROM income_logging_jobs")


def _queued_months():
    with storage.connection() as con:
        rows = con.execute("SELECT month FROM income_logging_jobs ORDER BY month").fetchall()
    return [r[0] for r in rows]


@allure.epic("Income")
@allure.feature("API")
class TestExportQueueAfterRowLeavesMonth:
    @pytest.fixture(autouse=True)
    def notify(self, monkeypatch):
        monkeypatch.setattr(settings, "accounting_currency", "EUR")
        monkeypatch.setattr(settings, "sheet_logging_spreadsheet", "test-ss-id")
        notify = MagicMock()
        monkeypatch.setattr(income_api, "notify_new_work", notify)
        return notify

    def test_delete_requeues_exported_month_and_wakes_the_drain(self, client, notify):
        income_id, _ = _income_ids(client, "2026-05-15", "2026-05-20")
        _finish_exports()
        notify.reset_mock()

        assert client.delete(f"/api/incomes/{income_id}").status_code == 204

        assert _queued_months() == [5]
        notify.assert_called_once_with()

    def test_move_requeues_both_months(self, client):
        income_id, _ = _income_ids(client, "2026-05-15", "2026-05-20")
        _finish_exports()

        resp = client.patch(
            f"/api/incomes/{income_id}", json={"month": 6, "income_date": "2026-06-01"}
        )

        assert resp.status_code == 204, resp.text
        assert _queued_months() == [5, 6]

    def test_logging_disabled_queues_nothing(self, client, notify, monkeypatch):
        monkeypatch.setattr(settings, "sheet_logging_spreadsheet", "")
        deleted, moved, _ = _income_ids(client, "2026-05-15", "2026-05-18", "2026-05-20")

        assert client.delete(f"/api/incomes/{deleted}").status_code == 204
        resp = client.patch(f"/api/incomes/{moved}", json={"month": 6, "income_date": "2026-06-01"})

        assert resp.status_code == 204, resp.text
        assert _queued_months() == []
        notify.assert_not_called()
