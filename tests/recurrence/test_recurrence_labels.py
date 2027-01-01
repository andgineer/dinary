import asyncio
import contextlib
import json
from datetime import UTC, datetime

import llmbroker
import pytest
from _llmbroker_support import FakeProviders, completion, route_provider_http, seed_registry
from _recurrence_ledger import (
    CATEGORIES,
    add_categories,
    days_ago,
    execute,
    published,
    query,
    scan,
    spend,
)
from llmbroker import LLMConfig, NoLLMAvailableError

from dinary.background.recurrence import labels, task
from dinary.background.recurrence.labels import (
    Batch,
    load_batch,
    parse_answers,
    recurrence_labels_task,
    relevant_groups,
)
from dinary.background.recurrence.compute import load_inputs
from dinary.config import settings
from dinary.db import storage
from dinary.db.recurrence_labels import KnownGroup, WantedLabel, load_hints
from dinary.local_day import local_today
from dinary.recurrence.evidence import (
    DescriptionKey,
    ProductHint,
    RecurrenceType,
    group_evidence,
)

MILK = WantedLabel(DescriptionKey("milk", "groceries"), "Groceries", 0)
BREAD = WantedLabel(DescriptionKey("bread", "groceries"), "Groceries", 0)
SUPPLY = RecurrenceType.SUPPLY


@pytest.fixture(autouse=True)
def ledger(db, monkeypatch):
    monkeypatch.setattr(settings, "recurrence_labels_enabled", True)
    for name in ("_PAUSE_SEC", "_IDLE_SEC"):
        monkeypatch.setattr(labels, name, 0.01)
    add_categories()


class Reply:
    def __init__(self, text):
        self.text = text

    async def record_quality(self, score):
        raise AssertionError("labels are never rated")


class Broker:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    async def chat(self, messages, **options):
        self.calls.append((messages, options))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return Reply(reply)


def answer(number, group="milk", kind="supply"):
    return {"id": number, "group": group, "type": kind}


def refresh():
    asyncio.run(task.refresh(local_today()))


def label_once(broker):
    batch = load_batch()
    assert batch is not None
    return asyncio.run(labels.label_batch(broker, batch))


def stored():
    return query("SELECT name, product_group, type, attempts FROM recurrence_labels ORDER BY name")


def test_valid_answers_are_kept_and_the_rest_stays_open():
    for name in ("Apple", "Bread", "Milk"):
        scan(days_ago(1), name)
    refresh()
    reply = json.dumps([answer(1, " Apple  Fruit "), answer(2, "bread", "weekly"), answer(9)])
    assert label_once(Broker(reply)) == 1
    assert stored() == [
        ("apple", "apple fruit", "supply", 1),
        ("bread", None, None, 1),
        ("milk", None, None, 1),
    ]
    assert load_batch() is None
    execute("UPDATE recurrence_labels SET retry_after = ?", datetime.now(UTC).isoformat())
    assert [item.key.name for item in load_batch().items] == ["bread", "milk"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "{}",
        '{"id": 1, "group": "milk", "type": "supply"}',
        json.dumps([1, None, "milk", []]),
        json.dumps([answer(1), answer(1)]),
        json.dumps([answer("1")]),
        json.dumps([answer(True)]),
        json.dumps([answer(0)]),
        json.dumps([answer(2)]),
        json.dumps([answer(1, "")]),
        json.dumps([answer(1, None)]),
        json.dumps([answer(1, "x" * 61)]),
        json.dumps([answer(1, kind="weekly")]),
        json.dumps([answer(1, kind=None)]),
        json.dumps([answer(1, kind=["supply"])]),
        json.dumps([{"id": 1}]),
        "[" * 5000,
    ],
)
def test_invalid_answers_are_rejected(text):
    assert parse_answers(text, [MILK]) == {}


def test_a_fenced_answer_is_read():
    text = f"```json\n{json.dumps([answer(1), answer(2, 'bread', 'other')])}\n```"
    assert parse_answers(text, [MILK, BREAD]) == {
        MILK.key: ProductHint("milk", SUPPLY),
        BREAD.key: ProductHint("bread", RecurrenceType.OTHER),
    }


def test_retries_of_one_item_become_rare():
    scan(days_ago(1), "Milk")
    refresh()
    waits = []
    for _ in range(6):
        label_once(Broker("[]"))
        ((retry,),) = query("SELECT retry_after FROM recurrence_labels")
        waits.append(round((datetime.fromisoformat(retry) - datetime.now(UTC)).total_seconds()))
        execute("UPDATE recurrence_labels SET retry_after = NULL")
    month = 30 * 24 * 3600
    assert waits == [pytest.approx(w, abs=5) for w in (1800, 21600, 172800, month, month, month)]


def test_comments_are_labelled_without_amounts_dates_or_ids():
    expense = spend(days_ago(1), 4321.5, "groceries", comment="Streaming plan")
    scan(days_ago(1), "Milk 1L", 1234.5)
    refresh()
    broker = Broker("[]")
    label_once(broker)
    ((messages, options),) = broker.calls
    sent = json.dumps([messages, options], ensure_ascii=False).lower()
    assert '\\"item\\": \\"milk\\", \\"category\\": \\"groceries\\"}' in sent
    assert '\\"item\\": \\"streaming plan\\", \\"category\\": \\"groceries\\"}' in sent
    for private in ("4321", "1234", days_ago(1).isoformat(), f"client-{expense}"):
        assert private not in sent
    assert options["operation"] == "recurrence_labels"
    assert options["wait"] <= 30


def test_the_prompt_keeps_different_services_apart():
    system = labels.label_messages(Batch((MILK,), ()))[0]["content"]
    assert "note the user typed" in system
    assert "two different services never do" in system


def test_a_comment_reuses_the_answer_for_the_same_receipt_item():
    spend(days_ago(9), category="groceries", comment="Milk")
    scan(days_ago(2), "Milk")
    refresh()
    label_once(Broker(json.dumps([answer(1, "dairy")])))
    refresh()
    with storage.connection() as con:
        hints = labels.known_groups(con)
    assert hints == [KnownGroup("dairy", "groceries", "group:1")]
    assert query("SELECT COUNT(*) FROM recurrence_labels") == [(1,)]


def test_existing_groups_are_offered_by_shared_words_then_category():
    known = [
        KnownGroup("coffee", "groceries"),
        KnownGroup("milk", "fruit"),
        KnownGroup("soap", "hygiene"),
    ]
    assert relevant_groups([MILK], known) == ("milk", "coffee")


def test_a_waiting_receipt_stops_labelling():
    scan(days_ago(1), "Milk")
    refresh()
    execute("INSERT INTO receipts (id, client_receipt_id, url) VALUES (99, 'new', 'https://x')")
    execute("INSERT INTO receipt_classification_jobs (receipt_id) VALUES (99)")
    assert load_batch() is None
    execute("UPDATE receipt_classification_jobs SET status = 'in_progress'")
    assert load_batch() is None
    execute("UPDATE receipt_classification_jobs SET status = 'poisoned'")
    assert load_batch() is not None


async def run_until(broker, condition):
    background = asyncio.create_task(recurrence_labels_task(broker))
    try:
        async with asyncio.timeout(10):
            while not condition():
                await asyncio.sleep(0.01)
    finally:
        background.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await background


def test_an_outage_does_not_count_against_items(monkeypatch):
    monkeypatch.setattr(labels, "_OUTAGE_DELAYS_SEC", (0.02,))
    requests = []
    monkeypatch.setattr(labels, "request_refresh", lambda: requests.append(1))
    scan(days_ago(1), "Milk")
    refresh()
    outage = NoLLMAvailableError("none", reason="all_disabled")
    broker = Broker(outage, RuntimeError("storage"), json.dumps([answer(1)]))
    asyncio.run(run_until(broker, lambda: bool(requests)))
    assert stored() == [("milk", "milk", "supply", 1)]
    assert requests == [1]


def test_an_outage_slows_further_calls(monkeypatch):
    monkeypatch.setattr(labels, "_OUTAGE_DELAYS_SEC", (60.0,))
    scan(days_ago(1), "Milk")
    refresh()
    broker = Broker(*[NoLLMAvailableError("none", reason="no_keys")] * 50)

    async def go():
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(0.5):
                await recurrence_labels_task(broker)

    asyncio.run(go())
    assert len(broker.calls) == 1


def test_a_disabled_provider_is_never_called(monkeypatch):
    monkeypatch.setenv("TEST_KEY", "secret")
    providers = FakeProviders()
    providers.reply = lambda _body: completion(json.dumps([answer(1)]))
    route_provider_http(monkeypatch, providers)
    configs = [
        LLMConfig(
            name=name,
            base_url=f"https://{name}.example/v1",
            model=name,
            api_key_ref="TEST_KEY",
        )
        for name in ("first", "second")
    ]
    seed_registry(configs, [("TEST_KEY", "secret")])

    async def go():
        broker = llmbroker.AsyncBroker(f"sqlite://{storage.DB_PATH}", sync=None, sync_interval=None)
        try:
            await broker.ensure_pool()
            await broker.disable_llm("first")
            return await labels.label_batch(broker, Batch((MILK,), ()))
        finally:
            await broker.aclose()

    assert asyncio.run(go()) == 1
    assert set(providers.hosts) == {"second.example"}


def test_a_label_alone_creates_no_reminder():
    scan(days_ago(1), "Streaming")
    refresh()
    label_once(Broker(json.dumps([answer(1, "streaming", "calendar_payment")])))
    refresh()
    assert not any(published().values())


def test_disabled_labelling_sends_nothing(monkeypatch):
    monkeypatch.setattr(settings, "recurrence_labels_enabled", False)
    asyncio.run(recurrence_labels_task(Broker()))


@pytest.mark.parametrize(
    "group",
    [
        "tea\x00bag",
        "tea\u200bbag",
        "unknown",
        "Other.",
        "n/a",
        "ostalo",
        "razno",
        "прочее",
        "разное",
        "x" * 61,
    ],
)
def test_unusable_group_names_are_rejected(group):
    assert parse_answers(json.dumps([answer(1, group)]), [MILK]) == {}


def test_group_name_with_a_lone_surrogate_is_rejected():
    # Built here, not parametrized: the test report cannot encode a lone surrogate.
    group = "tea " + chr(0xD83D)
    assert parse_answers(json.dumps([answer(1, group)]), [MILK]) == {}


def test_a_deeply_nested_reply_counts_as_no_answer():
    assert parse_answers("[" * 100000 + "]" * 100000, [MILK]) == {}


def test_a_reply_that_cannot_be_stored_still_counts_against_its_items(monkeypatch):
    scan(days_ago(1), "Milk")
    refresh()

    def broken(*args):
        raise RecursionError

    monkeypatch.setattr(labels, "parse_answers", broken)
    assert label_once(Broker("[]")) == 0
    ((attempts, retry),) = query("SELECT attempts, retry_after FROM recurrence_labels")
    assert (attempts, retry is not None) == (1, True)
    assert load_batch() is None


def test_long_numbers_never_reach_the_broker():
    scan(days_ago(1), "Dopuna 064 123-4567 mts")
    scan(days_ago(1), "Kafa 250g 2x")
    refresh()
    broker = Broker("[]")
    label_once(broker)
    sent = broker.calls[0][0][1]["content"]
    assert "123" not in sent
    assert "dopuna # mts" in sent
    assert "kafa 250g 2x" in sent


def add_category(monkeypatch, code, group):
    monkeypatch.setitem(CATEGORIES, code, 10 + group)
    execute(
        "INSERT OR IGNORE INTO category_groups (id, name, sort_order) VALUES (?, 'G', ?)",
        group,
        group,
    )
    execute(
        "INSERT INTO categories (id, name, group_id, code) VALUES (?, ?, ?, ?)",
        10 + group,
        code.title(),
        group,
        code,
    )


def test_groups_join_products_only_within_one_category_group(monkeypatch):
    add_category(monkeypatch, "cosmetics", 2)
    for name, category in (
        ("Milk", "groceries"),
        ("Oat drink", "fruit"),
        ("Body milk", "cosmetics"),
    ):
        scan(days_ago(1), name, category=category)
    refresh()
    reply = json.dumps([answer(number, "milk") for number in (1, 2, 3)])
    assert label_once(Broker(reply)) == 3
    with storage.connection() as con:
        hints = load_hints(con)
        offered = labels.relevant_groups(
            [WantedLabel(DescriptionKey("lotion", "cosmetics"), "Cosmetics", 0, "group:2")],
            labels.known_groups(con),
        )
    inputs = load_inputs(str(storage.DB_PATH), task.ZoneInfo("Europe/Belgrade"), local_today())
    loaded = [purchase.evidence for purchase in inputs.purchases]
    keys = {group.key: len(group.evidence) for group in group_evidence(loaded, hints)}
    assert keys == {"product:group:1:milk": 2, "product:group:2:milk": 1}
    assert offered == ("milk",)


def test_an_uncertain_answer_does_not_join_other_items():
    for name in ("Gift card", "Voucher", "Milk"):
        scan(days_ago(1), name)
    refresh()
    reply = [answer(1, "milk", "uncertain"), answer(2, "milk"), answer(3, "card", "uncertain")]
    assert label_once(Broker(json.dumps(reply))) == 3
    assert stored() == [
        ("gift card", None, "uncertain", 1),
        ("milk", "milk", "supply", 1),
        ("voucher", "card", "uncertain", 1),
    ]


def test_an_unnamed_expense_asks_for_the_type_of_its_category():
    spend(days_ago(1), 4321.5, "groceries")
    refresh()
    broker = Broker(json.dumps([{"id": 1, "group": "groceries", "type": "other"}]))
    assert label_once(broker) == 1
    ((messages, _),) = broker.calls
    sent = json.dumps(messages, ensure_ascii=False)
    assert '\\"item\\": null, \\"category\\": \\"Groceries\\"' in sent
    assert "4321" not in sent
    assert stored() == [("", None, "other", 1)]


def test_a_category_answer_needs_only_a_type():
    groceries = WantedLabel(DescriptionKey("", "groceries"), "Groceries", 0)
    reply = json.dumps([{"id": 1, "group": None, "type": "supply"}, {"id": 2, "type": "x"}])
    assert parse_answers(reply, [groceries, MILK]) == {
        groceries.key: ProductHint(None, SUPPLY),
    }


def test_a_category_label_types_unnamed_expenses_without_joining_them():
    spend(days_ago(40), 900, "groceries")
    scan(days_ago(2), "Milk")
    refresh()
    execute("UPDATE recurrence_labels SET type = 'calendar_payment' WHERE name = ''")
    with storage.connection() as con:
        hints = load_hints(con)
    inputs = load_inputs(str(storage.DB_PATH), task.ZoneInfo("Europe/Belgrade"), days_ago(0))
    groups = group_evidence([p.evidence for p in inputs.purchases], hints)
    assert {g.key: g.type for g in groups} == {
        "category:groceries": RecurrenceType.CALENDAR,
        "name:groceries:milk": RecurrenceType.UNCERTAIN,
    }
