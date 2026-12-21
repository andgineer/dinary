"""Cached product groups and recurrence types, and the queue of receipt items without one."""

import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from dinary.recurrence.evidence import DescriptionKey, ProductHint, RecurrenceType

# Groups join products only within one category group. A category outside any group
# is a scope of its own.
_SCOPE = "COALESCE('group:' || c.group_id, 'category:' || l.category)"
_CATEGORY = "LEFT JOIN categories c ON COALESCE(c.code, c.name) = l.category"


@dataclass(frozen=True)
class WantedLabel:
    key: DescriptionKey
    category_name: str
    attempts: int
    scope: str = ""


@dataclass(frozen=True)
class KnownGroup:
    name: str
    category: str
    scope: str = ""


def load_hints(con: sqlite3.Connection) -> dict[DescriptionKey, ProductHint]:
    rows = con.execute(
        f"""
        SELECT l.name, l.category, l.product_group, l.type, MIN({_SCOPE}) AS scope
          FROM recurrence_labels l {_CATEGORY}
         WHERE l.type IS NOT NULL
         GROUP BY l.name, l.category
        """,  # noqa: S608
    )
    return {
        DescriptionKey(row["name"], row["category"]): ProductHint(
            row["product_group"],
            RecurrenceType(row["type"]),
            row["scope"],
        )
        for row in rows
    }


def replace_wanted(con: sqlite3.Connection, wanted: Mapping[DescriptionKey, int]) -> None:
    """Queue the receipt items that still need a label, keeping their earlier attempts."""
    stale = [
        (row["name"], row["category"])
        for row in con.execute("SELECT name, category FROM recurrence_labels WHERE type IS NULL")
        if DescriptionKey(row["name"], row["category"]) not in wanted
    ]
    con.executemany("DELETE FROM recurrence_labels WHERE name = ? AND category = ?", stale)
    con.executemany(
        """
        INSERT INTO recurrence_labels (name, category, priority) VALUES (?, ?, ?)
        ON CONFLICT (name, category) DO UPDATE SET priority = excluded.priority
         WHERE type IS NULL AND priority <> excluded.priority
        """,
        [(key.name, key.category, priority) for key, priority in wanted.items()],
    )


def next_wanted(con: sqlite3.Connection, now: datetime, limit: int) -> list[WantedLabel]:
    rows = con.execute(
        f"""
        SELECT l.name, l.category, l.attempts, MIN(c.name) AS category_name,
               MIN({_SCOPE}) AS scope
          FROM recurrence_labels l
          JOIN categories c ON COALESCE(c.code, c.name) = l.category
         WHERE l.type IS NULL AND (l.retry_after IS NULL OR l.retry_after <= ?)
         GROUP BY l.name, l.category
         ORDER BY l.attempts, l.priority DESC, l.name, l.category
         LIMIT ?
        """,  # noqa: S608
        [now.isoformat(), limit],
    )
    return [
        WantedLabel(
            DescriptionKey(row["name"], row["category"]),
            row["category_name"],
            row["attempts"],
            row["scope"],
        )
        for row in rows
    ]


def known_groups(con: sqlite3.Connection) -> list[KnownGroup]:
    """Return established groups, the most used first."""
    rows = con.execute(
        f"""
        SELECT l.product_group, l.category, MIN({_SCOPE}) AS scope
          FROM recurrence_labels l {_CATEGORY}
         WHERE l.product_group IS NOT NULL
         GROUP BY l.product_group, l.category
         ORDER BY COUNT(*) DESC, l.product_group, l.category
        """,  # noqa: S608
    )
    return [KnownGroup(row["product_group"], row["category"], row["scope"]) for row in rows]


def save_answers(
    con: sqlite3.Connection,
    answers: Mapping[DescriptionKey, ProductHint],
    unanswered: Iterable[tuple[DescriptionKey, datetime]],
    now: datetime,
) -> None:
    con.executemany(
        """
        UPDATE recurrence_labels
           SET product_group = ?, type = ?, labelled_at = ?, retry_after = NULL,
               attempts = attempts + 1
         WHERE name = ? AND category = ?
        """,
        [
            (hint.group, hint.type, now.isoformat(), key.name, key.category)
            for key, hint in answers.items()
        ],
    )
    con.executemany(
        """
        UPDATE recurrence_labels SET attempts = attempts + 1, retry_after = ?
         WHERE name = ? AND category = ? AND type IS NULL
        """,
        [(retry.isoformat(), key.name, key.category) for key, retry in unanswered],
    )
