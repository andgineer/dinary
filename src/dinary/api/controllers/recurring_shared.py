"""Source lookup and JSON shapes shared by the recurring screen, prefill and commands."""

import re
import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from dinary.config import settings
from dinary.db.recurrence_evidence import Purchase, load_purchase
from dinary.db.recurrence_rules import StoredRule
from dinary.recurrence.hidden import HiddenProduct
from dinary.recurrence.rules import RuleKind

_SUGGESTION_ID = re.compile(r"(calendar|interval)-(\d{1,18})")


@dataclass(frozen=True)
class PrefillSource:
    expense_id: int | None = None
    client_expense_id: str | None = None
    suggestion_id: str | None = None


def parse_source(source: PrefillSource) -> tuple[PrefillSource, RuleKind | None]:
    given = [source.expense_id, source.client_expense_id, source.suggestion_id]
    if sum(value is not None for value in given) != 1:
        raise HTTPException(
            status_code=422,
            detail="Give exactly one of expense_id, client_expense_id and suggestion_id",
        )
    if source.suggestion_id is None:
        return source, None
    parts = _SUGGESTION_ID.fullmatch(source.suggestion_id)
    if parts is None:
        raise HTTPException(status_code=422, detail="Unknown suggestion_id")
    return PrefillSource(expense_id=int(parts[2])), RuleKind(parts[1])


def _expense_id(con: sqlite3.Connection, source: PrefillSource) -> int:
    if source.expense_id is not None:
        return source.expense_id
    row = con.execute(
        "SELECT id FROM expenses WHERE client_expense_id = ?",
        [source.client_expense_id],
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    return int(row["id"])


def source_purchase(con: sqlite3.Connection, source: PrefillSource) -> Purchase:
    expense_id = _expense_id(con, source)
    purchase = load_purchase(con, ZoneInfo(settings.user_timezone), expense_id)
    if purchase is not None:
        return purchase
    if con.execute("SELECT 1 FROM expenses WHERE id = ?", [expense_id]).fetchone() is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    raise HTTPException(status_code=422, detail="This expense cannot start a reminder")


def load_categories(con: sqlite3.Connection) -> dict[str, tuple[int, str]]:
    rows = con.execute("SELECT id, name, COALESCE(code, name) AS key FROM categories")
    return {row["key"]: (row["id"], row["name"]) for row in rows}


def _float(amount: Decimal | None) -> float | None:
    return None if amount is None else float(amount)


def rule_json(
    stored: StoredRule,
    categories: dict[str, tuple[int, str]],
    state: dict | None = None,
) -> dict:
    """Describe a rule. State is unknown until a refresh has seen this revision."""
    rule = stored.rule
    _, category = categories.get(rule.source_category, (None, rule.source_category))
    calendar = rule.schedule.kind is RuleKind.CALENDAR
    if state is None or state["revision"] != stored.revision:
        state = {
            "status": "paused" if rule.paused else None,
            "cycle_date": None,
            "next_date": None,
            "last": None,
            "history": None,
            "candidates": [],
        }
    return {
        "id": rule.id,
        "client_rule_id": stored.client_rule_id,
        "kind": rule.schedule.kind,
        "label": rule.label,
        "paused": rule.paused,
        "currency": rule.match.currency,
        "amount": _float(rule.amount),
        "amount_low": _float(rule.match.low),
        "amount_high": _float(rule.match.high),
        "day_of_month": rule.schedule.day if calendar else None,
        "every_months": rule.schedule.every_months if calendar else None,
        "interval_days": None if calendar else rule.schedule.interval_days,
        "remind_offset_days": rule.remind_offset_days,
        "start_date": rule.start.isoformat(),
        "source_expense_id": rule.source_expense_id,
        "matches": {"name": rule.source_name or None, "category_name": category},
        "status": state["status"],
        "cycle_date": state["cycle_date"],
        "next_date": state["next_date"],
        "last": state["last"],
        "history": state["history"],
        "candidates": state["candidates"],
    }


def hidden_json(item: HiddenProduct, categories: dict[str, tuple[int, str]]) -> dict:
    _, category = categories.get(item.source_category, (None, item.source_category))
    return {"id": item.id, "label": item.label or category, "category_name": category}
