from unittest.mock import AsyncMock, MagicMock

from invoke import Context

from dinary.adapters.receipts.types import ParsedReceipt, ReceiptItem
from dinary.background.classification.examples import select_examples
from dinary.db.classification_rules import RuleSpec, create_or_update_rule
from dinary.db.storage import connection
from tasks import receipt as task_receipt


def test_classify_receipt_experiment_uses_shared_examples_and_prints_all_items(
    db, monkeypatch, capsys
):
    with connection() as conn:
        conn.execute("INSERT INTO category_groups (id, name, sort_order) VALUES (1, 'Food', 1)")
        conn.execute("INSERT INTO categories (id, name, group_id) VALUES (1, 'Dairy', 1)")
        create_or_update_rule(conn, None, "keks", RuleSpec(1, 4, "user_correction"))
        create_or_update_rule(conn, None, "jogurt bio", RuleSpec(1, 3, "llm"))

    parsed = ParsedReceipt(
        "Store",
        "123",
        30,
        "INV",
        [ReceiptItem("Jogurt", 10, 1, 10, ""), ReceiptItem("Keks", 20, 1, 20, "")],
        30,
        True,
    )
    monkeypatch.setattr(task_receipt, "parse_receipt", AsyncMock(return_value=parsed))
    broker = MagicMock()
    broker.__aenter__.return_value = broker
    result = MagicMock()
    result.text = (
        '[{"item":"jogurt","category_id":1,"confidence":3},'
        '{"item":"keks","category_id":1,"confidence":4}]'
    )
    broker.chat = AsyncMock(return_value=result)
    monkeypatch.setattr(task_receipt.llmbroker, "AsyncBroker", MagicMock(return_value=broker))
    selector = MagicMock(wraps=select_examples)
    monkeypatch.setattr(task_receipt, "select_examples", selector)

    task_receipt.classify_receipt(Context(), ["https://receipt.example"])

    selector.assert_called_once_with(["jogurt", "keks"], {1: "Food: Dairy"})
    broker.chat.assert_awaited_once()
    user_message = broker.chat.await_args.args[0][1]["content"]
    assert '- "jogurt bio" → 1 (model assigned)' in user_message
    assert '"keks" →' not in user_message
    assert user_message.endswith("Items:\n- jogurt\n- keks")
    output = capsys.readouterr().out
    assert "Jogurt" in output and "Keks" in output
    assert "CLASSIFIED TOTAL" in output and "30.00 RSD" in output
