"""Assemble the recurring screen from the prepared result and the stored rules."""

import sqlite3

from dinary.api.controllers.recurring_shared import hidden_json, load_categories, rule_json
from dinary.background.recurrence.signal import refresh_signal
from dinary.background.recurrence.task import local_today
from dinary.db.receipts import classification_job_counts
from dinary.db.recurrence_hidden import list_hidden
from dinary.db.recurrence_results import load_result
from dinary.db.recurrence_rules import list_rules

_SECTIONS = ("payments", "worth_checking", "next_shopping", "also_consider", "discover_more")


def _drop_hidden(payload: dict, hidden: set[str]) -> None:
    """Leave out what was hidden after the result was prepared."""
    for section in _SECTIONS:
        kept = []
        for item in payload[section]:
            if "expectations" in item:
                shown = [e for e in item["expectations"] if e.pop("product") not in hidden]
                if not shown:
                    continue
                item |= {"expectations": shown, "status": shown[0]["status"]}  # noqa: PLW2901
            elif item.pop("product") in hidden:
                continue
            kept.append(item)
        payload[section] = kept


def _name_categories(payload: dict, categories: dict[str, tuple[int, str]]) -> None:
    """Use current names, because renaming a category does not change the prepared result."""
    for section in _SECTIONS:
        for item in payload[section]:
            key = item.pop("category")
            item["category_id"], item["category_name"] = categories.get(key, (None, key))
            for part in (item, *item.get("expectations", ())):
                for name in ("title", "label"):
                    if name in part:
                        part[name] = part[name] or item["category_name"]


def build_recurring_screen(con: sqlite3.Connection) -> dict:
    # Read before the result: a refresh that ends in between costs one more request,
    # while the opposite order would pass an old result for a current one.
    pending, failing = refresh_signal.is_pending, refresh_signal.is_failing
    receipts_queue = classification_job_counts(con)
    result = load_result(con)
    payload: dict = dict.fromkeys(_SECTIONS, ()) | (result.payload if result else {})
    states = payload.pop("rule_states", {})
    hidden = list_hidden(con)
    categories = load_categories(con)
    _drop_hidden(payload, {item.group_key for item in hidden})
    _name_categories(payload, categories)
    return {
        "as_of": result.computed_for.isoformat() if result else None,
        "refreshed_at": result.published_at if result else None,
        "refresh_pending": pending,
        "stale": failing or result is None or result.computed_for != local_today(),
        "receipts_queue": receipts_queue,
        **payload,
        "hidden": [hidden_json(item, categories) for item in hidden],
        "rules": [
            rule_json(stored, categories, states.get(str(stored.rule.id)))
            for stored in list_rules(con)
        ],
    }
