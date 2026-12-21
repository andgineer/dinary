"""User reminders. They outlive every derived recurrence table."""

import json
import sqlite3
from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal

from dinary.recurrence.matching import MatchRange, day_in_month, month_index
from dinary.recurrence.rules import Rule, RuleKind, Schedule


@dataclass(frozen=True)
class StoredRule:
    rule: Rule
    client_rule_id: str
    #: Grows with every change by the user, so a prepared result can tell which one it saw.
    revision: int


def _decimal(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def _text(amount: Decimal | None) -> str | None:
    return None if amount is None else str(amount)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _month_text(month: int) -> str:
    return day_in_month(month, 1).strftime("%Y-%m")


def _month(text: str) -> int:
    return month_index(date.fromisoformat(f"{text}-01"))


def _stored(row: sqlite3.Row) -> StoredRule:
    kind = RuleKind(row["kind"])
    schedule = (
        Schedule(kind, day=row["day_of_month"], every_months=row["every_months"])
        if kind is RuleKind.CALENDAR
        else Schedule(kind, interval_days=row["interval_days"])
    )
    rule = Rule(
        id=row["id"],
        label=row["label"],
        schedule=schedule,
        start=date.fromisoformat(row["start_date"]),
        group_key=row["group_key"],
        source_name=row["source_name"],
        source_category=row["source_category"],
        source_expense_id=row["source_expense_id"],
        match=MatchRange(
            row["currency"],
            _decimal(row["amount_low"]),
            _decimal(row["amount_high"]),
        ),
        amount=_decimal(row["amount"]),
        remind_offset_days=row["remind_offset_days"],
        paused=bool(row["paused"]),
        expense_ids=tuple(json.loads(row["expense_ids_json"])),
        settled_months=frozenset(_month(text) for text in json.loads(row["settled_months_json"])),
    )
    return StoredRule(rule, row["client_rule_id"], row["revision"])


def list_rules(con: sqlite3.Connection) -> list[StoredRule]:
    rows = con.execute("SELECT * FROM recurrence_rules ORDER BY paused, label, id")
    return [_stored(row) for row in rows]


def get_rule(con: sqlite3.Connection, rule_id: int) -> StoredRule | None:
    row = con.execute("SELECT * FROM recurrence_rules WHERE id = ?", [rule_id]).fetchone()
    return _stored(row) if row else None


def find_created(con: sqlite3.Connection, client_rule_id: str) -> tuple[StoredRule, str] | None:
    """Return the rule created under a client id together with the original request."""
    row = con.execute(
        "SELECT * FROM recurrence_rules WHERE client_rule_id = ?",
        [client_rule_id],
    ).fetchone()
    return (_stored(row), row["creation_json"]) if row else None


def _editable(rule: Rule) -> dict:
    calendar = rule.schedule.kind is RuleKind.CALENDAR
    return {
        "kind": rule.schedule.kind,
        "label": rule.label,
        "currency": rule.match.currency,
        "amount": _text(rule.amount),
        "amount_low": _text(rule.match.low),
        "amount_high": _text(rule.match.high),
        "day_of_month": rule.schedule.day if calendar else None,
        "every_months": rule.schedule.every_months if calendar else None,
        "interval_days": None if calendar else rule.schedule.interval_days,
        "remind_offset_days": rule.remind_offset_days,
        "start_date": rule.start.isoformat(),
        "updated_at": _now(),
    }


def insert_rule(
    con: sqlite3.Connection,
    rule: Rule,
    client_rule_id: str,
    creation_json: str,
) -> StoredRule:
    """Store a new rule. The id of the given rule is ignored."""
    values = _editable(rule) | {
        "client_rule_id": client_rule_id,
        "creation_json": creation_json,
        "source_expense_id": rule.source_expense_id,
        "source_name": rule.source_name,
        "source_category": rule.source_category,
        "group_key": rule.group_key,
        "expense_ids_json": json.dumps(rule.expense_ids),
        "created_at": _now(),
    }
    cursor = con.execute(
        f"INSERT INTO recurrence_rules ({', '.join(values)})"  # noqa: S608
        f" VALUES ({', '.join('?' * len(values))})",
        list(values.values()),
    )
    return StoredRule(replace(rule, id=int(cursor.lastrowid or 0)), client_rule_id, 1)


def update_rule(con: sqlite3.Connection, rule: Rule) -> None:
    values = _editable(rule)
    con.execute(
        f"UPDATE recurrence_rules SET {', '.join(f'{name} = ?' for name in values)},"  # noqa: S608
        " revision = revision + 1 WHERE id = ?",
        [*values.values(), rule.id],
    )


def set_paused(con: sqlite3.Connection, rule_id: int, *, paused: bool) -> None:
    con.execute(
        "UPDATE recurrence_rules SET paused = ?, revision = revision + 1, updated_at = ?"
        " WHERE id = ? AND paused <> ?",
        [paused, _now(), rule_id, paused],
    )


def delete_rule(con: sqlite3.Connection, rule_id: int) -> bool:
    return con.execute("DELETE FROM recurrence_rules WHERE id = ?", [rule_id]).rowcount > 0


def relink_rule(
    con: sqlite3.Connection,
    rule_id: int,
    group_key: str,
    expense_ids: Collection[int],
) -> None:
    """Remember where the rule's product is now. This is not a change by the user."""
    con.execute(
        "UPDATE recurrence_rules SET group_key = ?, expense_ids_json = ? WHERE id = ?",
        [group_key, json.dumps(list(expense_ids)), rule_id],
    )


def set_settled(con: sqlite3.Connection, rule_id: int, month: int, *, settled: bool) -> None:
    """Mark one cycle as paid without a matching entry, or take the mark back."""
    row = con.execute(
        "SELECT settled_months_json FROM recurrence_rules WHERE id = ?",
        [rule_id],
    ).fetchone()
    if row is None:
        return
    months = set(json.loads(row["settled_months_json"]))
    text = _month_text(month)
    if (text in months) == settled:
        return
    months = months | {text} if settled else months - {text}
    con.execute(
        "UPDATE recurrence_rules SET settled_months_json = ?, revision = revision + 1,"
        " updated_at = ? WHERE id = ?",
        [json.dumps(sorted(months)), _now(), rule_id],
    )
