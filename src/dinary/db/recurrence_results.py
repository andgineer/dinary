"""The last successful recurrence refresh."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime

#: Raise when the prepared payload changes shape, so an older one is rebuilt instead of served.
FORMAT_VERSION = 3


@dataclass(frozen=True)
class PreparedResult:
    computed_for: date
    published_at: str
    payload: dict


def load_result(con: sqlite3.Connection) -> PreparedResult | None:
    row = con.execute(
        "SELECT * FROM recurrence_results WHERE format_version = ?",
        [FORMAT_VERSION],
    ).fetchone()
    if row is None:
        return None
    return PreparedResult(
        date.fromisoformat(row["computed_for"]),
        row["published_at"],
        json.loads(row["payload_json"]),
    )


def save_result(
    con: sqlite3.Connection,
    payload: dict,
    computed_for: date,
    published_at: datetime,
) -> None:
    con.execute(
        "INSERT OR REPLACE INTO recurrence_results"
        " (id, format_version, computed_for, published_at, payload_json) VALUES (1, ?, ?, ?, ?)",
        [
            FORMAT_VERSION,
            computed_for.isoformat(),
            published_at.isoformat(),
            json.dumps(payload, ensure_ascii=False),
        ],
    )
