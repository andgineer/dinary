"""Propose the fields of a new reminder from one expense."""

import sqlite3
from dataclasses import replace
from datetime import timedelta
from zoneinfo import ZoneInfo

from dinary.api.controllers.recurring_shared import (
    PrefillSource,
    load_categories,
    parse_source,
    rule_json,
    source_purchase,
)
from dinary.background.recurrence.task import local_today
from dinary.config import settings
from dinary.db.recurrence_evidence import HISTORY_DAYS, load_purchases_since
from dinary.db.recurrence_labels import load_hints
from dinary.db.recurrence_rules import list_rules
from dinary.recurrence.evidence import (
    DescriptionKey,
    Evidence,
    ProductGroup,
    ProductHint,
    group_evidence,
    group_key,
)
from dinary.recurrence.rules import (
    Proposal,
    Rule,
    RuleKind,
    Schedule,
    can_stand_apart,
    find_rule,
    propose,
    separate,
    usual_range,
)


def _product_of(
    con: sqlite3.Connection,
    entry: Evidence,
    hints: dict[DescriptionKey, ProductHint],
) -> ProductGroup:
    """Load the history of one product only."""
    description = DescriptionKey(entry.name, entry.category)
    key = group_key(description, hints.get(description))
    categories = {entry.category} | {
        other.category for other, hint in hints.items() if group_key(other, hint) == key
    }
    history = load_purchases_since(
        con,
        ZoneInfo(settings.user_timezone),
        local_today() - timedelta(days=HISTORY_DAYS),
        categories,
    ).evidence
    if all(known.expense_id != entry.expense_id for known in history):
        history.append(entry)
    return next(group for group in group_evidence(history, hints) if group.key == key)


def _proposal_json(proposal: Proposal, label: str) -> dict:
    return {
        "kind": proposal.kind,
        "label": label,
        "currency": proposal.currency,
        "amount": float(proposal.amount),
        "amount_low": float(proposal.amount_low),
        "amount_high": float(proposal.amount_high),
        "day_of_month": proposal.day,
        "every_months": 1,
        "interval_days": proposal.interval_days,
        "remind_offset_days": 0,
    }


def _separate_proposal(
    entry: Evidence,
    group_rules: list[Rule],
    proposal: Proposal,
) -> Proposal:
    """Propose a payment of this expense's own amount beside the reminders of its product."""
    draft = Rule(
        id=0,
        label=proposal.label,
        schedule=Schedule(RuleKind.CALENDAR, day=proposal.day),
        start=entry.day,
        group_key="",
        match=usual_range(entry.amount, entry.currency),
        amount=entry.amount,
    )
    match = separate(draft, group_rules)[0].match
    return replace(
        proposal,
        kind=RuleKind.CALENDAR,
        amount=entry.amount,
        amount_low=match.low or entry.amount,
        amount_high=match.high or entry.amount,
    )


def prefill_rule(con: sqlite3.Connection, source: PrefillSource) -> dict:
    source, wanted = parse_source(source)
    entry = source_purchase(con, source).evidence
    group = _product_of(con, entry, load_hints(con))
    stored = {item.rule.id: item for item in list_rules(con)}
    existing = find_rule(entry, group.key, (item.rule for item in stored.values()))
    proposal = propose(entry, group, local_today(), wanted)
    row = con.execute(
        "SELECT e.client_expense_id, c.id AS category_id, c.name AS category_name"
        " FROM expenses e JOIN categories c ON c.id = e.category_id WHERE e.id = ?",
        [entry.expense_id],
    ).fetchone()
    label = proposal.label or row["category_name"]
    label = (label[:1].upper() + label[1:])[:80]
    apart = None
    if existing and can_stand_apart(existing, entry):
        group_rules = [item.rule for item in stored.values() if item.rule.group_key == group.key]
        apart = _proposal_json(_separate_proposal(entry, group_rules, proposal), label)
    return {
        "expense": {
            "id": entry.expense_id,
            "client_expense_id": row["client_expense_id"],
            "date": entry.day.isoformat(),
            "label": entry.name or None,
            "amount": float(entry.amount),
            "currency": entry.currency,
            "category_id": row["category_id"],
            "category_name": row["category_name"],
        },
        "existing_rule": (
            rule_json(stored[existing.id], load_categories(con)) if existing else None
        ),
        "proposal": _proposal_json(proposal, label),
        "separate_proposal": apart,
        "missing": list(proposal.missing),
    }
