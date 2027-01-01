"""Tags an event adds to the expenses attached to it."""

import json
import logging
import sqlite3

logger = logging.getLogger(__name__)


def decode_auto_tags_value(raw: object, *, context: str = "") -> list[int]:
    """Shared by every reader of ``events.auto_tags``. Blank/NULL/malformed payloads
    degrade to ``[]`` (WARN-logged with ``context``) rather than wedging the read path."""
    if raw is None or raw == "":
        return []
    try:
        parsed = json.loads(raw if isinstance(raw, str) else str(raw))
    except json.JSONDecodeError:
        logger.warning(
            "events.auto_tags%s is not valid JSON (%r); treating as empty",
            f" for {context}" if context else "",
            raw,
        )
        return []
    if not isinstance(parsed, list):
        logger.warning(
            "events.auto_tags%s is not a JSON list (%r); treating as empty",
            f" for {context}" if context else "",
            raw,
        )
        return []
    ids: list[int] = []
    for elem in parsed:
        try:
            ids.append(int(elem))
        except (ValueError, TypeError):
            logger.warning(
                "events.auto_tags%s contains non-integer element %r; skipping",
                f" for {context}" if context else "",
                elem,
            )
    return ids


def load_event_auto_tag_ids(
    con: sqlite3.Connection,
    event_id: int,
) -> list[int]:
    """Return the JSON-decoded ``events.auto_tags`` integer id list for ``event_id``.

    Empty list when the event has no auto-tags, the column is blank, or
    the event does not exist.
    """
    row = con.execute(
        "SELECT auto_tags FROM events WHERE id = ?",
        [event_id],
    ).fetchone()
    if row is None:
        return []
    return decode_auto_tags_value(row[0], context=f"event_id={event_id}")


def resolve_effective_tag_ids(
    con: sqlite3.Connection,
    tag_ids: list[int],
    event_id: int | None,
) -> list[int]:
    """Dedupe ``tag_ids`` and append the event's auto-attach tags, if any."""
    effective_tag_ids: list[int] = list(dict.fromkeys(int(t) for t in tag_ids))
    if event_id is not None:
        for auto_id in load_event_auto_tag_ids(con, event_id):
            if auto_id not in effective_tag_ids:
                effective_tag_ids.append(auto_id)
    return effective_tag_ids
