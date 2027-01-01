"""Classification rules engine: (chain_id, item_name_normalized) → category.

Chain-specific rules take precedence over generic rules (chain_id IS NULL).
User corrections always store confidence_level=4.
"""

import dataclasses
import json
import logging
import sqlite3
from collections import Counter
from datetime import UTC, datetime

logger = logging.getLogger(__name__)


@dataclasses.dataclass(frozen=True, slots=True)
class RuleHit:
    """Result of a successful rule lookup."""

    rule_id: int
    category_id: int
    confidence_level: int
    tag_ids: list[int]
    source: str
    alternatives_json: str = "[]"


@dataclasses.dataclass(frozen=True, slots=True)
class RuleSpec:
    """Classification assignment for one item."""

    category_id: int
    confidence_level: int
    source: str
    alternative_category_ids: tuple[int, ...] = ()
    tag_ids: tuple[int, ...] = ()
    llm_call_id: str | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class ExampleRule:
    item_name_normalized: str
    category_id: int
    source: str
    rule_id: int | None = dataclasses.field(default=None, compare=False)


def list_example_rules(conn: sqlite3.Connection) -> list[ExampleRule]:
    """Read current assignments across chains in stable rule order."""
    rows = conn.execute(
        """
        SELECT item_name_normalized, category_id, source, id
          FROM classification_rules
         WHERE confidence_level > 1 AND TRIM(item_name_normalized) <> ''
         ORDER BY id
        """,
    )
    return [ExampleRule(*row) for row in rows]


def _decode_rule_tag_ids(rule_id: int, raw: str | None) -> list[int]:
    if not raw:
        return []
    try:
        return [int(t) for t in json.loads(raw)]
    except (json.JSONDecodeError, ValueError, TypeError):
        logger.warning("corrupt tag_ids for rule %s: %r", rule_id, raw)
        return []


def count_rule_tag_references(conn: sqlite3.Connection) -> Counter[int]:
    """Number of rules that carry each tag."""
    counts: Counter[int] = Counter()
    for rule_id, raw in conn.execute(
        "SELECT id, tag_ids FROM classification_rules WHERE tag_ids <> '[]'",
    ):
        counts.update(set(_decode_rule_tag_ids(rule_id, raw)))
    return counts


def classify_by_rules(
    conn: sqlite3.Connection,
    chain_id: int | None,
    item_name_normalized: str,
) -> RuleHit | None:
    """Return a RuleHit from stored rules, or None on miss.

    Chain-specific rule (chain_id IS NOT NULL) beats generic (chain_id IS NULL)
    for the same item name. Returns the stored confidence unchanged — no source
    penalty because no LLM call is involved.
    """
    row = conn.execute(
        """
        SELECT id, category_id, confidence_level, source, tag_ids, alternative_category_ids
          FROM classification_rules
         WHERE (chain_id = ? OR chain_id IS NULL)
           AND item_name_normalized = ?
         ORDER BY chain_id NULLS LAST
         LIMIT 1
        """,
        [chain_id, item_name_normalized],
    ).fetchone()
    if row is None:
        return None
    return RuleHit(
        rule_id=int(row["id"]),
        category_id=int(row["category_id"]),
        confidence_level=int(row["confidence_level"]),
        tag_ids=_decode_rule_tag_ids(row["id"], row["tag_ids"]),
        source=str(row["source"]),
        alternatives_json=row["alternative_category_ids"] or "[]",
    )


def _find_rule_id(
    conn: sqlite3.Connection,
    chain_id: int | None,
    item_name_normalized: str,
) -> int | None:
    row = conn.execute(
        "SELECT id FROM classification_rules WHERE chain_id IS ? AND item_name_normalized = ?",
        [chain_id, item_name_normalized],
    ).fetchone()
    return None if row is None else int(row["id"])


def confirm_rule(
    conn: sqlite3.Connection,
    rule_id: int,
    category_id: int,
    tag_ids: list[int] | None = None,
) -> None:
    """Record the user's category on a rule. ``tag_ids=None`` keeps the rule's tags."""
    conn.execute(
        """
        UPDATE classification_rules
           SET category_id = ?, confidence_level = 4, source = 'user_correction',
               alternative_category_ids = '[]', llm_call_id = NULL,
               tag_ids = COALESCE(?, tag_ids), updated_at = ?
         WHERE id = ?
        """,
        [
            category_id,
            None if tag_ids is None else json.dumps(list(dict.fromkeys(tag_ids))),
            datetime.now(UTC).isoformat(),
            rule_id,
        ],
    )


def confirm_rule_for_item(
    conn: sqlite3.Connection,
    chain_id: int | None,
    item_name_normalized: str,
    category_id: int,
) -> int:
    """Record the user's category for a product, creating its rule when there is none."""
    rule_id = _find_rule_id(conn, chain_id, item_name_normalized)
    if rule_id is None:
        return create_or_update_rule(
            conn,
            chain_id,
            item_name_normalized,
            RuleSpec(category_id, 4, "user_correction"),
        )
    confirm_rule(conn, rule_id, category_id)
    return rule_id


def create_or_update_rule(
    conn: sqlite3.Connection,
    chain_id: int | None,
    item_name_normalized: str,
    spec: RuleSpec,
) -> int:
    """Upsert a classification rule.

    ``spec.source`` must be 'llm' or 'user_correction'.
    User corrections always set confidence_level=4 regardless of what is passed.
    Both sources persist alternative_category_ids and tag_ids from spec.
    """
    category_id = spec.category_id
    confidence_level = spec.confidence_level
    source = spec.source
    if source == "user_correction":
        confidence_level = 4

    now = datetime.now(UTC).isoformat()

    existing_id = _find_rule_id(conn, chain_id, item_name_normalized)
    if existing_id is not None:
        conn.execute(
            """
            UPDATE classification_rules
               SET category_id = ?, confidence_level = ?, source = ?,
                   alternative_category_ids = ?, tag_ids = ?, llm_call_id = ?, updated_at = ?
             WHERE id = ?
            """,
            [
                category_id,
                confidence_level,
                source,
                json.dumps(list(spec.alternative_category_ids)),
                json.dumps(list(spec.tag_ids)),
                spec.llm_call_id,
                now,
                existing_id,
            ],
        )
        return existing_id
    conn.execute(
        """
            INSERT INTO classification_rules
                   (chain_id, item_name_normalized, category_id,
                    confidence_level, source, alternative_category_ids, tag_ids,
                    llm_call_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
        [
            chain_id,
            item_name_normalized,
            category_id,
            confidence_level,
            source,
            json.dumps(list(spec.alternative_category_ids)),
            json.dumps(list(spec.tag_ids)),
            spec.llm_call_id,
            now,
            now,
        ],
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
