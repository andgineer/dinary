import pytest

from dinary.api.controllers.rules import approve_rule_category, confirm_rules_bulk
from dinary.background.classification.examples import select_examples
from dinary.background.classification.receipt_classifier import load_categories
from dinary.db.classification_rules import ExampleRule, RuleSpec, create_or_update_rule
from dinary.db.storage import connection


@pytest.fixture
def history(db):
    with connection() as conn:
        conn.execute("INSERT INTO category_groups (id, name, sort_order) VALUES (1, 'Food', 1)")
        conn.executemany(
            "INSERT INTO categories (id, name, group_id, is_active, is_hidden, is_retired)"
            " VALUES (?, ?, 1, ?, ?, ?)",
            [
                (1, "Dairy", 1, 0, 0),
                (2, "Other", 1, 0, 0),
                (3, "Hidden", 1, 1, 0),
                (4, "Inactive", 0, 0, 0),
                (5, "Retired", 1, 0, 1),
            ],
        )
        conn.execute("INSERT INTO shop_chains (id, name) VALUES (1, 'Other shop')")
        yield conn


def test_examples_read_current_eligible_rules_across_chains(history):
    model = RuleSpec(1, 3, "llm")
    edited = create_or_update_rule(history, 1, "jogurt voćni", model)
    confirmed = create_or_update_rule(history, None, "jogurt grčki", model)
    create_or_update_rule(history, None, "jogurt kiseli", model)
    create_or_update_rule(history, None, "jogurt slab", RuleSpec(1, 1, "llm"))
    for category, name in enumerate(("jogurt skriven", "jogurt neaktivan", "jogurt star"), 3):
        create_or_update_rule(history, None, name, RuleSpec(category, 4, "llm"))
    create_or_update_rule(history, None, " \t", model)
    categories = load_categories(history)

    assert set(select_examples(["jogurt"], categories)) == {
        ExampleRule("jogurt voćni", 1, "llm"),
        ExampleRule("jogurt grčki", 1, "llm"),
        ExampleRule("jogurt kiseli", 1, "llm"),
    }

    approve_rule_category(edited, 2, history)
    confirm_rules_bulk(history, [confirmed])
    assert set(select_examples(["jogurt"], categories)) == {
        ExampleRule("jogurt voćni", 2, "user_correction"),
        ExampleRule("jogurt grčki", 1, "user_correction"),
        ExampleRule("jogurt kiseli", 1, "llm"),
    }


def test_empty_history_and_no_spelling_overlap(history):
    assert select_examples(["jogurt"], {1}) == []
    create_or_update_rule(history, None, "hleb", RuleSpec(1, 3, "llm"))
    assert select_examples(["jogurt", "123 !"], {1}) == []
    assert select_examples([" 123 "], {1}) == []


def test_serbian_spelling_keys_exclude_exact_matches_for_all_queued_items(history):
    rules = ["džem od šljiva", "čaj od đumbira", "džem od šljiva domaći", "čaj od đumbira bio"]
    for name in rules:
        create_or_update_rule(history, None, name, RuleSpec(1, 3, "llm"))

    assert select_examples(["ЏЕМ-ОД ШЉИВА 123", "ČAJ OD DJUMBIRA"], {1}) == [
        ExampleRule(rules[2], 1, "llm"),
        ExampleRule(rules[3], 1, "llm"),
    ]


def test_rare_product_word_outweighs_a_common_brand(history):
    for name in ("mega kakao", "tofu kocka", "mega sok", "mega biber", "mega ulje", "mega med"):
        create_or_update_rule(history, None, name, RuleSpec(1, 3, "llm"))

    # Both words have four letters and do not overlap. Only the brand occurs in five rules.
    examples = select_examples(["mega tofu"], {1})
    assert examples[0].item_name_normalized == "tofu kocka"
    assert len(examples) == 6


def test_round_robin_uses_stable_ties_and_skips_duplicate_rules_and_receipt_lines(history):
    for prefix in ("jogurt", "keks"):
        for index in range(1, 7):
            create_or_update_rule(history, None, f"{prefix} {index}", RuleSpec(1, 3, "llm"))
        create_or_update_rule(history, 1, f"{prefix} 1", RuleSpec(1, 3, "llm"))

    expected = [
        ExampleRule(f"{prefix} {index}", 1, "llm")
        for index in range(1, 5)
        for prefix in ("jogurt", "keks")
    ]
    assert select_examples(["jogurt bio", "jogurt bio", "keks veliki"], {1}) == expected
