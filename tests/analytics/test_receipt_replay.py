import asyncio
import json
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from dinary.db import db_migrations, storage
from dinary.db.classification_feedback import Prediction, record_batch, record_prediction
from dinary_analytics.receipt_replay import (
    STRATEGIES,
    Batch,
    Product,
    Receipt,
    Review,
    Window,
    build_variants,
    contrasting_examples,
    development_reach,
    load_corpus,
)
from dinary_analytics.receipt_replay_metrics import Answer, summarize
from dinary_analytics.receipt_replay_run import Cost, _open_snapshot, load_types, run_comparisons

_NOW = datetime(2026, 6, 1, tzinfo=UTC)
_PROMPT = [{"role": "user", "content": "Original receipt prompt"}]


def _batch(id_=1, names=("apple green",), categories=(1, 2, 3)):
    return Batch(id_, id_, _NOW, 10, _PROMPT, frozenset(categories), names)


def _review(id_, name, *, chosen=2, **overrides):
    template = Review(id_, 1, name, None, 1, 1, chosen, _NOW, "approve", "rule")
    return replace(template, **overrides)


def test_contrast_uses_cross_name_pairs_before_cutoff():
    batch = _batch(names=("apple green", "apple yogurt", "mystery"))
    fruit, dairy = "fresh whole fruit", "yogurt"
    types = {
        "apple green": fruit,
        "apple yogurt": dairy,
        "mystery": None,
        "pear": fruit,
        "peach": fruit,
        "nectarine": fruit,
        "apricot": fruit,
    }
    reviews = [
        _review(1, "pear"),
        _review(2, "peach", chosen=1),
        _review(3, "nectarine", action="bulk"),
        _review(4, "apricot", target="expense"),
        _review(5, "pear", chosen=3, reviewed_at=_NOW + timedelta(microseconds=1)),
        _review(11, "pear", chosen=3),
    ]
    pairs = contrasting_examples(batch, reviews, types)
    assert pairs == {"apple green": (reviews[0], reviews[1])}
    variants = build_variants(batch, pairs, types)
    assert variants["spelling"] == _PROMPT
    assert '"product_type": "fresh whole fruit"' in variants["type"][0]["content"]
    assert "pear" not in variants["type"][0]["content"]
    assert '"item": "pear", "prediction": 1, "user_choice": 2' in variants["contrast"][0]["content"]
    assert (
        '"item": "peach", "prediction": 1, "user_choice": 1' in variants["contrast"][0]["content"]
    )
    assert "apple yogurt" not in variants["contrast"][0]["content"]


def test_superseded_conflicting_invisible_and_missing_reviews_leave_base_prompt():
    batch = _batch(categories=(1, 2))
    types = dict.fromkeys(("apple green", "pear", "peach", "plum", "apricot"), "fresh whole fruit")
    reviews = [
        _review(1, "pear"),
        _review(2, "pear", chosen=1, previous=2),
        _review(3, "peach", chosen=3),
        _review(4, "plum"),
        _review(5, "plum", chain_id=8, chosen=1),
        _review(6, "apricot", predicted=None),
        _review(7, "apple green", chosen=1),
    ]
    assert contrasting_examples(batch, reviews, types) == {}
    assert build_variants(batch, {}, types) == dict.fromkeys(STRATEGIES, _PROMPT)


def _make_corpus_batch(con, when, names):
    receipt_id = con.execute(
        "INSERT INTO receipts (client_receipt_id, url) VALUES (?, 'https://receipt.example')",
        [when.isoformat()],
    ).lastrowid
    items = [
        con.execute(
            "INSERT INTO receipt_items (receipt_id, name_raw) VALUES (?, ?)",
            [receipt_id, name],
        ).lastrowid
        for name in names
    ]
    batch_id = record_batch(
        con,
        (receipt_id, None),
        (when.isoformat(), 0),
        {
            "items": list(zip(items, names, strict=True)),
            "messages": _PROMPT,
            "categories": {1: "Food"},
        },
        ("model", "call"),
    )
    for item, name in zip(items, names, strict=True):
        expense = con.execute(
            "INSERT INTO expenses (client_expense_id, datetime, amount, amount_original,"
            " currency_original, category_id, receipt_id)"
            " VALUES (?, ?, 10, 10, 'RSD', 1, ?)",
            [f"expense-{item}", when.isoformat(), receipt_id],
        ).lastrowid
        record_prediction(
            con,
            batch_id,
            Prediction(item, expense, None, None, name, "inference", 1, "[2]", 3),
        )
    return batch_id


def test_corpus_first_seen_and_individual_review_windows(tmp_path):
    path = tmp_path / "ledger.db"
    db_migrations.migrate_db(path)
    with storage.connect(path) as con:
        con.execute("INSERT INTO category_groups (id, name, sort_order) VALUES (1, 'Food', 1)")
        con.execute("INSERT INTO categories (id, name, group_id) VALUES (1, 'Produce', 1)")
        _make_corpus_batch(con, _NOW - timedelta(days=1), ("older item",))
        batch_id = _make_corpus_batch(con, _NOW, ("older item", "pear", "pear", "unreviewed"))
        prediction_id = con.execute(
            "SELECT MAX(id) FROM classification_predictions WHERE batch_id = ? AND product = ?",
            [batch_id, "pear"],
        ).fetchone()[0]
        for category, action, days_after in [
            (1, "bulk", 0),
            (2, "approve", 0),
            (3, "approve", 1),
            (1, "approve", 3),
        ]:
            con.execute(
                "INSERT INTO classification_reviews"
                " (prediction_id, product, previous_category_id, chosen_category_id, reviewed_at,"
                " action, scope, target) VALUES (?, 'pear', 1, ?, ?, ?, 'all', 'rule')",
                [prediction_id, category, (_NOW + timedelta(days=days_after)).isoformat(), action],
            )
        window = Window(_NOW, _NOW + timedelta(days=2))
        receipts, reviews = load_corpus(con, window)

    assert len(receipts) == 1
    pear, unreviewed = receipts[0].products
    assert (pear.index, pear.name, pear.review.chosen) == (1, "pear", 2)
    assert (pear.bulk_reviews, pear.later_reviews) == (1, 1)
    assert unreviewed.review is None
    assert len(reviews) == 3
    reach = development_reach(receipts, {batch_id: {}})
    assert (reach["errors"], reach["targeted_errors"], reach["shortfall"]) == (1, 0, 0.05)
    assert development_reach(receipts, {batch_id: {"pear": (reviews[1], reviews[1])}})[
        "eligible_to_compare"
    ]


def test_paired_metrics_average_two_passes_cluster_receipts_and_keep_unchanged():
    a = Receipt(
        _batch(1, ("apple", "tea", "unreviewed")),
        (
            Product(0, "apple", 1, "inference", _review(1, "apple"), 0, 0),
            Product(1, "tea", 1, "inference", _review(2, "tea", chosen=1), 1, 1),
            Product(2, "unreviewed", 1, "inference", None, 0, 0),
        ),
    )
    b = Receipt(
        _batch(2, ("soap",)),
        (Product(0, "soap", 1, "inference", _review(3, "soap", chosen=1), 0, 0),),
    )
    c = Receipt(
        _batch(3, ("rice",)),
        (Product(0, "rice", 1, "inference", _review(4, "rice", chosen=1), 0, 0),),
    )
    spelling = Answer("model-a", (1, 1, 1), ((2,), (), ()))
    unchanged = Answer("model-a", (1,), ((),))
    answers = {
        1: {
            "spelling": [spelling, spelling],
            "type": [spelling, spelling],
            "contrast": [
                Answer("model-b", (2, 2, 1), ((), (1,), ())),
                Answer("model-a", (2, 1, 1), ((), (), ())),
            ],
        },
        2: dict.fromkeys(STRATEGIES, [unchanged, unchanged]),
        3: {
            "spelling": [unchanged, unchanged],
            "type": [unchanged, unchanged],
            "contrast": [None, unchanged],
        },
    }
    result = summarize([a, b, c], {1: {"apple"}, 2: set(), 3: set()}, answers, 7)
    assert result["review_rate"] == 4 / 5
    assert (result["bulk_confirmations"], result["later_individual_revisions"]) == (1, 1)
    assert result["missing_batch_passes"] == {"spelling": 0, "type": 0, "contrast": 1}
    assert result["missing_products"] == 1
    all_results = result["free_pool"]["contrast_vs_spelling"]
    overall = all_results["overall"]
    assert (overall["products"], overall["receipts"]) == (3, 2)
    assert overall["gain"] == pytest.approx(1 / 6)
    assert overall["correct_count_delta_by_pass"] == [0, 1]
    assert overall["paired_95_interval"] == [0, 0.25]
    assert overall["average_counts"]["errors_fixed"] == 1
    assert overall["average_counts"]["errors_introduced"] == 0.5
    assert overall["average_counts"]["baseline_alternative_coverage"] == 1
    assert all_results["outside_common_category"]["gain"] == 1
    assert all_results["other_items_on_affected_receipts"]["gain"] == -0.5
    assert result["same_model"]["contrast_vs_spelling"]["overall"]["products"] == 1


def test_comparisons_share_unchanged_prompts_per_pass():
    receipt = Receipt(_batch(), ())
    ask = AsyncMock(return_value=(Answer("model-a", (1,), ((),)), Cost(1, 10, 1, 0.25)))
    variants = {1: dict.fromkeys(STRATEGIES, _PROMPT)}
    answers, cost = asyncio.run(run_comparisons([receipt], variants, ask, 7))
    assert ask.await_count == 2
    assert len(answers[1]["spelling"]) == 2
    assert answers[1]["type"] == answers[1]["spelling"] == answers[1]["contrast"]
    assert cost["actual_shared_total"] == {
        "calls": 2,
        "tokens": 20,
        "calls_with_token_counts": 2,
        "seconds": 0.5,
    }
    assert cost["contrast_minus_spelling"]["calls"] == 0


def test_product_type_cache_stores_nulls_and_only_sends_names(tmp_path):
    broker = MagicMock()
    model = MagicMock()
    broker.direct = AsyncMock(return_value=model)
    model.chat = AsyncMock(return_value=MagicMock(text='["Fresh whole fruit", null]', usage=None))
    cache = tmp_path / "types.db"
    expected = {"pear": "fresh whole fruit", "unknown": None}
    types, cost = asyncio.run(load_types(broker, cache, "fixture", set(expected)))
    assert types == expected
    assert cost.calls == 1
    assert json.loads(model.chat.await_args.args[0][1]["content"]) == ["pear", "unknown"]
    assert asyncio.run(load_types(broker, cache, "fixture", set(expected))) == (expected, Cost())
    model.chat.assert_awaited_once()


def test_snapshot_is_read_only(tmp_path):
    path = tmp_path / "ledger.db"
    db_migrations.migrate_db(path)
    with _open_snapshot(path) as con:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            con.execute("CREATE TABLE other (id)")
