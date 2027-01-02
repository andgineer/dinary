"""Key-value store for dashboard selections and pinned views, backed by SQLite."""

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from dinary_analytics.paths import ANALYTICS_DB_PATH

_VIEW_PREFIX = "view:"


@contextmanager
def _transaction(db_path: Path | None) -> Iterator[sqlite3.Connection]:
    path = db_path or ANALYTICS_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        yield con


def get_config(key: str, db_path: Path | None = None) -> str | None:
    """Return the config value for key, or None if not set."""
    with _transaction(db_path) as con:
        row = con.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()
    return row[0] if row is not None else None


def set_config(key: str, value: str, db_path: Path | None = None) -> None:
    """Write a config value."""
    with _transaction(db_path) as con:
        con.execute("INSERT OR REPLACE INTO config (key, value) VALUES (?, ?)", (key, value))


def get_config_json(key: str, db_path: Path | None = None) -> object:
    """Return a JSON-decoded config value, or None if not set."""
    raw = get_config(key, db_path)
    return json.loads(raw) if raw is not None else None


def set_config_json(key: str, value: object, db_path: Path | None = None) -> None:
    """JSON-encode and store a config value."""
    set_config(key, json.dumps(value), db_path)


def list_view_ids(db_path: Path | None = None) -> list[str]:
    """Return IDs of all saved analytics views."""
    with _transaction(db_path) as con:
        keys = [key for (key,) in con.execute("SELECT key FROM config ORDER BY key")]
    return [key.removeprefix(_VIEW_PREFIX) for key in keys if key.startswith(_VIEW_PREFIX)]


def get_view(view_id: str, db_path: Path | None = None) -> dict | None:
    """Return the view config dict for view_id, or None if not found."""
    raw = get_config(_VIEW_PREFIX + view_id, db_path)
    return json.loads(raw) if raw is not None else None


def save_view(config: dict, db_path: Path | None = None) -> str:
    """Save a view config dict. Assigns a UUID if config has no 'id'. Returns the view ID."""
    view_id = config.get("id") or str(uuid.uuid4())
    config = {**config, "id": view_id}
    set_config(_VIEW_PREFIX + view_id, json.dumps(config), db_path)
    return view_id


def delete_view(view_id: str, db_path: Path | None = None) -> None:
    """Delete a saved view by ID. No-op if not found."""
    with _transaction(db_path) as con:
        con.execute("DELETE FROM config WHERE key = ?", (_VIEW_PREFIX + view_id,))
