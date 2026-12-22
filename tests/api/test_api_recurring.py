"""/api/recurring: the prepared screen, rule prefill and rule changes."""

import asyncio
import json
import time
from datetime import timedelta
from unittest.mock import patch

import pytest
from _recurrence_ledger import (
    add_categories,
    days_ago,
    execute,
    published,
    query,
    scan,
    spend,
)

from dinary.background.recurrence import task
from dinary.background.recurrence.signal import refresh_signal
from dinary.background.recurrence.task import local_today
from dinary.config import settings
from dinary.recurrence.rules import first_due

LISTS = (
    "payments",
    "worth_checking",
    "next_shopping",
    "also_consider",
    "discover_more",
    "rules",
    "hidden",
)


@pytest.fixture(autouse=True)
def ledger(db):
    add_categories()


@pytest.fixture
def requests(monkeypatch):
    """Collect refresh requests without running the task."""
    made = []
    monkeypatch.setattr(refresh_signal, "request", lambda: made.append(1))
    return made


def refresh():
    asyncio.run(task.refresh(local_today()))


def calendar(**fields):
    return {
        "client_rule_id": "rule-a",
        "kind": "calendar",
        "label": "Internet",
        "currency": "RSD",
        "amount": 3600,
        "amount_low": 3000,
        "amount_high": 4320,
        "day_of_month": 8,
        "every_months": 1,
    } | fields


def interval(**fields):
    return {"client_rule_id": "rule-b", "kind": "interval", "label": "Milk", "interval_days": 7} | (
        fields
    )


def client_id(expense):
    return query("SELECT client_expense_id FROM expenses WHERE id = ?", expense)[0][0]


def create(client, body):
    response = client.post("/api/recurring/rules", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_screen_is_empty_before_the_first_refresh(client):
    body = client.get("/api/recurring").json()
    assert (body["as_of"], body["refreshed_at"], body["stale"]) == (None, None, True)
    assert all(body[name] == [] for name in LISTS)
    assert set(body["receipts_queue"]) == {"pending", "sleeping", "in_progress", "poisoned"}


def test_the_screen_serves_the_prepared_result(client):
    for months_back in range(5):
        spend(days_ago(30 * months_back + 1), 3600)
    refresh()
    execute("UPDATE categories SET name = 'Home internet' WHERE code = 'internet'")
    with patch.object(task, "run_compute", side_effect=AssertionError):
        body = client.get("/api/recurring").json()
    assert body["as_of"] == local_today().isoformat()
    assert (body["stale"], body["refresh_pending"]) == (False, False)
    (row,) = body["payments"] + body["worth_checking"]
    assert (row["title"], row["category_name"], row["category_id"]) == (
        "Home internet",
        "Home internet",
        2,
    )
    assert row["expectations"][0]["label"] == "Home internet"
    assert "category" not in row
    assert "rule_states" not in body


def test_an_older_result_is_stale(client):
    refresh()
    execute("UPDATE recurrence_results SET computed_for = ?", days_ago(1).isoformat())
    assert client.get("/api/recurring").json()["stale"] is True


def test_a_result_of_another_format_is_not_served(client):
    refresh()
    execute("UPDATE recurrence_results SET format_version = 0")
    body = client.get("/api/recurring").json()
    assert (body["stale"], body["refreshed_at"]) == (True, None)


def test_prefill_for_the_last_saved_expense(client):
    for months_back in range(1, 4):
        spend(days_ago(30 * months_back), 3600)
    last = spend(days_ago(0), 3600)
    body = client.get("/api/recurring/prefill", params={"client_expense_id": client_id(last)})
    body = body.json()
    assert body["expense"]["id"] == last
    assert body["expense"]["category_name"] == "Internet"
    assert (body["existing_rule"], body["missing"]) == (None, [])
    proposal = body["proposal"]
    assert (proposal["kind"], proposal["label"]) == ("calendar", "Internet")
    assert (proposal["amount_low"], proposal["amount_high"]) == (2400.0, 5400.0)


def test_prefill_accepts_the_proposal_as_a_rule(client, requests):
    expense = scan(days_ago(3), "Milk")
    scan(days_ago(10), "Milk")
    execute(
        "INSERT INTO recurrence_labels (name, category, product_group, type)"
        " VALUES ('milk', 'groceries', 'milk', 'supply')",
    )
    body = client.get("/api/recurring/prefill", params={"expense_id": expense}).json()
    proposal = body["proposal"]
    assert (proposal["kind"], proposal["interval_days"]) == ("interval", 7)
    fields = {name: proposal[name] for name in ("kind", "label", "interval_days")}
    created = create(client, {"client_rule_id": "x", "expense_id": expense} | fields)
    again = client.get("/api/recurring/prefill", params={"expense_id": expense}).json()
    assert again["existing_rule"] == created["rule"]


def test_prefill_for_a_suggestion_from_the_screen(client):
    for months_back in range(5):
        spend(days_ago(30 * months_back + 1), 3600)
    refresh()
    body = client.get("/api/recurring").json()
    (row,) = body["payments"] + body["worth_checking"]
    suggestion = row["expectations"][0]["suggestion_id"]
    prefill = client.get("/api/recurring/prefill", params={"suggestion_id": suggestion}).json()
    assert (prefill["proposal"]["kind"], prefill["missing"]) == ("calendar", [])


def test_prefill_joins_products_across_categories(client):
    expense = scan(days_ago(1), "Fresh milk")
    scan(days_ago(6), "Whole milk", category="fruit")
    for name, category in (("fresh milk", "groceries"), ("whole milk", "fruit")):
        execute(
            "INSERT INTO recurrence_labels (name, category, product_group, type)"
            " VALUES (?, ?, 'milk', 'supply')",
            name,
            category,
        )
    proposal = client.get("/api/recurring/prefill", params={"expense_id": expense}).json()[
        "proposal"
    ]
    assert (proposal["label"], proposal["interval_days"]) == ("Milk", 5)


@pytest.mark.parametrize(
    ("params", "status"),
    [
        ({}, 422),
        ({"expense_id": 1, "client_expense_id": "x"}, 422),
        ({"suggestion_id": "calendar-"}, 422),
        ({"suggestion_id": "weekly-1"}, 422),
        ({"expense_id": 999}, 404),
        ({"client_expense_id": "unknown"}, 404),
        ({"suggestion_id": "interval-999"}, 404),
    ],
)
def test_prefill_errors(client, params, status):
    assert client.get("/api/recurring/prefill", params=params).status_code == status


def test_a_refund_cannot_start_a_rule(client):
    refund = spend(days_ago(1), -5)
    response = client.get("/api/recurring/prefill", params={"expense_id": refund})
    assert response.status_code == 422


def test_creation_is_idempotent(client, requests):
    expense = spend(days_ago(1), 3600)
    body = calendar(client_expense_id=client_id(expense))
    first, second = create(client, body), create(client, body)
    assert (first["status"], second["status"]) == ("ok", "duplicate")
    assert first["rule"] == second["rule"]
    assert query("SELECT COUNT(*) FROM recurrence_rules") == [(1,)]
    conflict = client.post("/api/recurring/rules", json=body | {"label": "Other"})
    assert conflict.status_code == 409


def test_a_late_retry_returns_the_rule_as_it_is_now(client, requests):
    expense = spend(days_ago(1), 3600)
    body = calendar(expense_id=expense)
    rule = create(client, body)["rule"]
    edited = {k: v for k, v in body.items() if k not in ("client_rule_id", "expense_id")}
    client.put(f"/api/recurring/rules/{rule['id']}", json=edited | {"label": "Fibre"})
    client.delete(f"/api/expenses/{expense}")
    retry = create(client, body)
    assert (retry["status"], retry["rule"]["label"]) == ("duplicate", "Fibre")


@pytest.mark.parametrize(
    "fields",
    [
        {"label": "  "},
        {"label": "x" * 81},
        {"kind": "weekly"},
        {"day_of_month": None},
        {"day_of_month": 0},
        {"day_of_month": 32},
        {"every_months": 0},
        {"every_months": 25},
        {"interval_days": 7},
        {"currency": "dinar"},
        {"currency": None},
        {"amount": -1},
        {"amount_low": 0},
        {"amount_low": 5000},
        {"amount": 5000},
        {"remind_offset_days": -8},
        {"remind_offset_days": 15},
        {"start_date": "soon"},
        {"amount_min": 5},
        {"client_rule_id": ""},
        {"expense_id": None},
        {"client_expense_id": "also"},
    ],
)
def test_invalid_calendar_rules_are_rejected(client, requests, fields):
    expense = spend(days_ago(1), 3600)
    body = calendar(expense_id=expense) | fields
    response = client.post("/api/recurring/rules", json=body)
    assert response.status_code == 422, response.text
    assert requests == []


@pytest.mark.parametrize(
    "fields",
    [
        {"interval_days": None},
        {"interval_days": 0},
        {"interval_days": 731},
        {"day_of_month": 5},
        {"every_months": 1},
        {"amount": 5, "currency": "RSD"},
        {"interval_days": 3, "remind_offset_days": -3},
    ],
)
def test_invalid_interval_rules_are_rejected(client, requests, fields):
    body = interval(expense_id=scan(days_ago(1), "Milk")) | fields
    assert client.post("/api/recurring/rules", json=body).status_code == 422


def test_a_rule_needs_an_existing_expense(client, requests):
    response = client.post("/api/recurring/rules", json=calendar(expense_id=999))
    assert (response.status_code, response.json()["detail"]) == (404, "Expense not found")


def test_editing_moves_the_first_due_date_with_the_day(client, requests):
    expense = spend(local_today().replace(day=1), 3600)
    body = calendar(expense_id=expense, day_of_month=1)
    rule = create(client, body)["rule"]
    assert rule["start_date"] == local_today().replace(day=1).isoformat()
    edited = {k: v for k, v in body.items() if k not in ("client_rule_id", "expense_id")}
    edited |= {"day_of_month": 3, "every_months": 2, "remind_offset_days": -1}
    response = client.put(f"/api/recurring/rules/{rule['id']}", json=edited)
    changed = response.json()["rule"]
    assert changed["start_date"] == local_today().replace(day=3).isoformat()
    assert (changed["every_months"], changed["remind_offset_days"]) == (2, -1)


def test_a_rule_can_change_its_type(client, requests):
    rule = create(client, calendar(expense_id=spend(days_ago(1), 3600)))["rule"]
    body = {"kind": "interval", "label": "Internet", "interval_days": 30}
    changed = client.put(f"/api/recurring/rules/{rule['id']}", json=body).json()["rule"]
    assert (changed["kind"], changed["interval_days"]) == ("interval", 30)
    assert (changed["day_of_month"], changed["amount"]) == (None, None)


def test_pause_and_resume_are_repeatable(client, requests):
    rule = create(client, calendar(expense_id=spend(days_ago(1), 3600)))["rule"]
    path = f"/api/recurring/rules/{rule['id']}"
    for action, paused in (("pause", True), ("pause", True), ("resume", False)):
        response = client.post(f"{path}/{action}")
        assert response.json()["rule"]["paused"] is paused
    assert query("SELECT revision FROM recurrence_rules") == [(3,)]


def test_deleting_a_rule(client, requests):
    rule = create(client, calendar(expense_id=spend(days_ago(1), 3600)))["rule"]
    path = f"/api/recurring/rules/{rule['id']}"
    assert client.delete(path).status_code == 204
    assert client.delete(path).status_code == 404
    assert client.put(path, json=interval() | {"client_rule_id": "x"}).status_code == 422
    body = {"kind": "interval", "label": "Milk", "interval_days": 3}
    assert client.put(path, json=body).status_code == 404
    assert client.post(f"{path}/pause").status_code == 404


def test_a_rule_says_which_expenses_it_follows(client, requests):
    named = create(client, calendar(expense_id=spend(days_ago(1), 600, comment="YouTube")))
    assert named["rule"]["matches"] == {"name": "youtube", "category_name": "Internet"}
    unnamed = calendar(client_rule_id="rule-c", expense_id=spend(days_ago(2), 100, "groceries"))
    assert create(client, unnamed)["rule"]["matches"] == {
        "name": None,
        "category_name": "Groceries",
    }
    execute("UPDATE categories SET name = 'Home internet' WHERE code = 'internet'")
    rules = client.get("/api/recurring").json()["rules"]
    assert {r["matches"]["category_name"] for r in rules} == {"Home internet", "Groceries"}


def test_paused_rules_stay_listed(client, requests):
    rule = create(client, calendar(expense_id=spend(days_ago(1), 3600)))["rule"]
    client.post(f"/api/recurring/rules/{rule['id']}/pause")
    refresh()
    body = client.get("/api/recurring").json()
    assert [(r["paused"], r["status"]) for r in body["rules"]] == [(True, "paused")]
    assert body["payments"] == body["worth_checking"] == []


def test_rule_status_waits_for_a_refresh_after_an_edit(client, requests):
    expense = spend(days_ago(1), 3600)
    body = calendar(expense_id=expense, day_of_month=days_ago(1).day)
    rule = create(client, body)["rule"]
    assert rule["status"] is None
    refresh()
    (listed,) = client.get("/api/recurring").json()["rules"]
    assert (listed["status"], listed["last"]["date"]) == ("recorded", days_ago(1).isoformat())
    edited = {k: v for k, v in body.items() if k not in ("client_rule_id", "expense_id")}
    client.put(f"/api/recurring/rules/{rule['id']}", json=edited)
    assert client.get("/api/recurring").json()["rules"][0]["status"] is None


def test_a_rule_never_books_an_expense(client, requests):
    create(client, calendar(expense_id=spend(days_ago(40), 3600)))
    refresh()
    assert query("SELECT COUNT(*) FROM expenses") == [(1,)]


def test_deleting_the_source_expense_keeps_the_rule(client, requests):
    expense = spend(days_ago(1), 3600)
    create(client, calendar(expense_id=expense))
    assert client.delete(f"/api/expenses/{expense}").status_code == 204
    assert client.get("/api/recurring").json()["rules"][0]["source_expense_id"] is None


def test_deleting_the_source_receipt_keeps_the_rule(client, requests):
    expense = scan(days_ago(1), "Milk")
    create(client, interval(expense_id=expense))
    refresh()
    ((receipt,),) = query("SELECT receipt_id FROM expenses WHERE id = ?", expense)
    assert client.delete(f"/api/receipts/{receipt}").status_code == 204
    refresh()
    (rule,) = client.get("/api/recurring").json()["rules"]
    assert (rule["source_expense_id"], rule["status"]) == (None, "expected")


def test_every_change_requests_a_refresh(client, requests):
    def made(call):
        before = len(requests)
        response = call()
        assert response.status_code < 300, response.text
        return len(requests) - before

    expense = {
        "client_expense_id": "new",
        "amount": 100,
        "currency": "EUR",
        "category_id": 1,
        "expense_datetime": f"{days_ago(1)}T12:00:00+02:00",
    }
    with patch("dinary.adapters.rates.service.get_rate", return_value=1):
        assert made(lambda: client.post("/api/expenses", json=expense)) == 1
        assert made(lambda: client.post("/api/expenses", json=expense)) == 0
    ((number,),) = query("SELECT id FROM expenses")
    assert made(lambda: client.patch(f"/api/expenses/{number}", json={"comment": "x"})) == 1
    category = f"/api/expenses/{number}/category"
    assert made(lambda: client.patch(category, json={"category_id": 2})) == 1
    body = calendar(expense_id=number)
    assert made(lambda: client.post("/api/recurring/rules", json=body)) == 1
    execute("DELETE FROM sheet_logging_jobs")
    assert made(lambda: client.delete(f"/api/expenses/{number}")) == 1
    scan(days_ago(1), "Milk")
    ((receipt,),) = query("SELECT id FROM receipts")
    assert made(lambda: client.delete(f"/api/receipts/{receipt}")) == 1


def test_a_failing_refresh_never_affects_saving(request, monkeypatch):
    monkeypatch.setattr(settings, "recurrence_refresh_enabled", True)
    monkeypatch.setattr(task, "_COALESCE_SEC", 0.0)
    monkeypatch.setattr(task, "COMPUTE_COMMAND", ("/nonexistent",))
    client = request.getfixturevalue("client")
    body = {
        "client_expense_id": "new",
        "amount": 100,
        "currency": "EUR",
        "category_id": 1,
        "expense_datetime": f"{days_ago(1)}T12:00:00+02:00",
    }
    assert client.post("/api/expenses", json=body).status_code == 200
    deadline = time.monotonic() + 10
    while not refresh_signal.is_failing and time.monotonic() < deadline:
        time.sleep(0.01)
    screen = client.get("/api/recurring").json()
    assert (screen["stale"], screen["refresh_pending"]) == (True, True)
    assert client.get("/api/health").status_code == 200


def test_the_running_server_publishes_a_change(request, monkeypatch):
    monkeypatch.setattr(settings, "recurrence_refresh_enabled", True)
    monkeypatch.setattr(task, "_COALESCE_SEC", 0.0)
    expense = spend(days_ago(1), 3600)
    client = request.getfixturevalue("client")
    rule = create(client, calendar(expense_id=expense, day_of_month=days_ago(1).day))["rule"]
    assert client.get("/api/recurring").json()["refresh_pending"] is True
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        body = client.get("/api/recurring").json()
        if not body["refresh_pending"]:
            break
        time.sleep(0.05)
    assert [(r["id"], r["status"]) for r in body["rules"]] == [(rule["id"], "recorded")]
    assert json.dumps(published())


@pytest.mark.parametrize("start", ["9999-12-31", "0001-01-01"])
def test_a_start_far_from_today_is_rejected(client, requests, start):
    body = calendar(expense_id=spend(days_ago(1), 3600), start_date=start)
    assert client.post("/api/recurring/rules", json=body).status_code == 422


def test_ids_beyond_the_database_range_are_rejected(client, requests):
    huge = 2**63
    assert client.get("/api/recurring/prefill", params={"expense_id": huge}).status_code == 422
    assert client.delete(f"/api/recurring/rules/{huge}").status_code == 422
    assert client.post(f"/api/recurring/rules/{2**70}/pause").status_code == 422
    body = interval(expense_id=2**64)
    assert client.post("/api/recurring/rules", json=body).status_code == 422


@pytest.mark.parametrize("label", ["\\ud83d", "Milk\\u0000", "Tab\\there"])
def test_text_that_cannot_be_stored_is_rejected(client, requests, label):
    expense = scan(days_ago(1), "Milk")
    raw = (
        '{"client_rule_id": "x", "expense_id": %d, "kind": "interval",'
        ' "label": "%s", "interval_days": 3}' % (expense, label)
    )
    response = client.post(
        "/api/recurring/rules",
        content=raw.encode(),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422
    assert query("SELECT COUNT(*) FROM recurrence_rules") == [(0,)]


def test_a_second_rule_for_the_same_product_is_refused(client, requests):
    first, second = scan(days_ago(8), "Milk"), scan(days_ago(1), "Milk")
    rule = create(client, interval(expense_id=first))["rule"]
    response = client.post(
        "/api/recurring/rules",
        json=interval(expense_id=second, client_rule_id="other"),
    )
    assert response.status_code == 409
    assert response.json()["detail"]["rule_id"] == rule["id"]


def prefill(client, expense):
    return client.get("/api/recurring/prefill", params={"expense_id": expense}).json()


def separate_body(client, expense, **fields):
    proposal = prefill(client, expense)["separate_proposal"]
    proposal.pop("interval_days")
    ids = {"client_rule_id": "separate", "expense_id": expense, "separate": True}
    return proposal | ids | fields


def mobile_rule(client):
    source = spend(days_ago(31), 1480)
    return create(
        client,
        calendar(
            expense_id=source,
            label="Mobile",
            amount=1480,
            amount_low=986.66,
            amount_high=2220,
            day_of_month=days_ago(31).day,
        ),
    )["rule"]


def test_a_cheaper_payment_gets_its_own_reminder(client, requests):
    first = mobile_rule(client)
    expense = spend(days_ago(0), 1000)
    refresh()
    (paid,) = client.get("/api/recurring").json()["rules"]
    assert (paid["status"], paid["last"]["totals"][0]["amount"]) == ("recorded", 1000.0)
    assert prefill(client, expense)["existing_rule"]["id"] == first["id"]

    created = create(client, separate_body(client, expense))
    assert (created["rule"]["amount"], created["rule"]["amount_high"]) == (1000.0, 1216.55)
    (adjusted,) = created["adjusted"]
    assert (adjusted["id"], adjusted["amount"]) == (first["id"], 1480.0)
    assert (adjusted["amount_low"], adjusted["amount_high"]) == (1216.56, 2220.0)

    refresh()
    rules = {rule["amount"]: rule for rule in client.get("/api/recurring").json()["rules"]}
    assert rules[1000.0]["status"] == "recorded"
    assert rules[1480.0]["status"] != "recorded"
    assert rules[1480.0]["last"]["totals"][0]["amount"] == 1480.0
    assert prefill(client, expense)["existing_rule"]["id"] == created["rule"]["id"]


def test_a_retried_separate_reminder_is_created_once(client, requests):
    mobile_rule(client)
    body = separate_body(client, spend(days_ago(0), 1000))
    created, again = create(client, body), create(client, body)
    assert (again["status"], again["rule"]) == ("duplicate", created["rule"])
    assert query("SELECT COUNT(*) FROM recurrence_rules") == [(2,)]


def test_the_source_expense_starts_only_one_reminder(client, requests):
    rule = mobile_rule(client)
    source = rule["source_expense_id"]
    assert prefill(client, source)["separate_proposal"] is None
    body = calendar(expense_id=source, client_rule_id="other", separate=True)
    response = client.post("/api/recurring/rules", json=body)
    assert response.status_code == 409
    assert response.json()["detail"]["rule_id"] == rule["id"]


def test_a_reminder_for_any_amount_cannot_be_split(client, requests):
    source, expense = spend(days_ago(31), 1480), spend(days_ago(0), 1000)
    rule = calendar(expense_id=source, day_of_month=days_ago(31).day)
    for name in ("currency", "amount", "amount_low", "amount_high"):
        rule.pop(name)
    create(client, rule)
    offered = prefill(client, expense)
    assert offered["existing_rule"] is not None
    assert offered["separate_proposal"] is None


def test_a_separate_reminder_needs_a_usual_amount(client, requests):
    expense = spend(days_ago(0), 1000)
    for body in (calendar(amount=None), interval()):
        response = client.post(
            "/api/recurring/rules",
            json=body | {"expense_id": expense, "separate": True},
        )
        assert response.status_code == 422


def test_a_timer_for_one_expense_does_not_own_its_category(client, requests):
    for months_back in range(1, 5):
        spend(days_ago(30 * months_back), 5200, "internet")
    bottle = spend(days_ago(2), 150)
    create(client, interval(expense_id=bottle, client_rule_id="bottle", interval_days=30))
    bill = spend(days_ago(1), 5200)
    prefill = client.get("/api/recurring/prefill", params={"expense_id": bill}).json()
    assert prefill["existing_rule"] is None
    create(client, calendar(expense_id=bill, client_rule_id="bill", amount_high=6000))


def test_a_new_day_without_the_source_expense_starts_from_today(client, requests):
    expense = spend(days_ago(40), 3600)
    rule = create(client, calendar(expense_id=expense, day_of_month=days_ago(40).day))["rule"]
    client.delete(f"/api/expenses/{expense}")
    body = {"kind": "calendar", "label": "Fibre", "day_of_month": 28, "currency": "RSD"}
    changed = client.put(f"/api/recurring/rules/{rule['id']}", json=body).json()["rule"]
    assert changed["start_date"] == first_due(local_today(), 28).isoformat()


def missed_rule(client):
    """Create a monthly reminder whose payment five days ago has no entry."""
    due = days_ago(5)
    body = calendar(expense_id=spend(days_ago(60), 3600), day_of_month=due.day)
    rule = create(client, body)["rule"]
    refresh()
    return rule, due


def test_a_missed_payment_can_be_marked_paid_and_unmarked(client, requests):
    rule, due = missed_rule(client)
    (listed,) = client.get("/api/recurring").json()["rules"]
    assert (listed["status"], listed["cycle_date"]) == ("missing", due.isoformat())
    path = f"/api/recurring/rules/{rule['id']}/settled/{due}"
    for _ in range(2):
        response = client.put(path)
        assert response.status_code == 200, response.text
        assert response.json()["rule"]["status"] is None
    assert query("SELECT revision, settled_months_json FROM recurrence_rules") == [
        (2, json.dumps([due.strftime("%Y-%m")])),
    ]
    refresh()
    body = client.get("/api/recurring").json()
    assert body["rules"][0]["status"] == "settled"
    for _ in range(2):
        assert client.delete(path).status_code == 200
    assert query("SELECT revision, settled_months_json FROM recurrence_rules") == [(3, "[]")]
    refresh()
    assert client.get("/api/recurring").json()["rules"][0]["status"] == "missing"
    assert len(requests) == 5


def test_only_a_past_due_date_of_a_payment_reminder_can_be_marked_paid(client, requests):
    rule, due = missed_rule(client)
    path = f"/api/recurring/rules/{rule['id']}/settled"
    next_due = first_due(due + timedelta(days=31), due.day)
    assert client.put(f"{path}/{due + timedelta(days=1)}").status_code == 422
    assert client.put(f"{path}/{next_due}").status_code == 422
    assert client.delete(f"{path}/{next_due}").status_code == 200
    assert client.put(f"{path}/not-a-date").status_code == 422
    assert client.put(f"/api/recurring/rules/999/settled/{due}").status_code == 404
    timer = create(client, interval(expense_id=spend(days_ago(3), 200)))["rule"]
    assert client.put(f"/api/recurring/rules/{timer['id']}/settled/{due}").status_code == 422
    assert query("SELECT settled_months_json FROM recurrence_rules") == [("[]",), ("[]",)]


def shown(body):
    return [row for section in LISTS[:5] for row in body[section]]


def test_a_product_can_be_hidden_and_shown_again(client, requests):
    for months_back in range(5):
        spend(days_ago(30 * months_back + 1), 3600)
    refresh()
    (row,) = shown(client.get("/api/recurring").json())
    request = {"suggestion_id": row["expectations"][0]["suggestion_id"]}
    for _ in range(2):
        response = client.post("/api/recurring/hidden", json=request)
        assert response.status_code == 200, response.text
    hidden = response.json()["hidden"]
    assert hidden["label"] == "Internet"
    # The prepared result still holds the suggestion until the refresh.
    body = client.get("/api/recurring").json()
    assert (shown(body), body["hidden"]) == ([], [hidden])
    refresh()
    assert shown(client.get("/api/recurring").json()) == []
    path = f"/api/recurring/hidden/{hidden['id']}"
    assert client.delete(path).status_code == 204
    assert client.delete(path).status_code == 404
    refresh()
    body = client.get("/api/recurring").json()
    assert (len(shown(body)), body["hidden"]) == (1, [])
    assert len(requests) == 3


def test_a_hidden_product_follows_its_new_group(client, requests):
    for days in range(1, 40, 3):
        last = scan(days_ago(days), "Bag")
    client.post("/api/recurring/hidden", json={"suggestion_id": f"interval-{last}"})
    execute(
        "INSERT INTO recurrence_labels (name, category, product_group, type)"
        " VALUES ('bag', 'groceries', 'bags', 'supply')",
    )
    refresh()
    body = client.get("/api/recurring").json()
    assert (shown(body), [item["label"] for item in body["hidden"]]) == ([], ["bag"])
    ((key,),) = query("SELECT group_key FROM recurrence_hidden")
    assert key.startswith("product:")


@pytest.mark.parametrize(("suggestion", "status"), [("weekly-1", 422), ("interval-999", 404)])
def test_only_a_known_suggestion_can_be_hidden(client, requests, suggestion, status):
    response = client.post("/api/recurring/hidden", json={"suggestion_id": suggestion})
    assert response.status_code == status
    assert requests == []
