"""Recurring screen, rule prefill and rule changes."""

import re
import sqlite3
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Self
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from dinary.background.recurrence.signal import refresh_signal
from dinary.background.recurrence.task import local_today
from dinary.config import settings
from dinary.db.receipts import classification_job_counts
from dinary.db.recurrence_evidence import (
    HISTORY_DAYS,
    Purchase,
    load_purchase,
    load_purchases_since,
)
from dinary.db.recurrence_hidden import delete_hidden, insert_hidden, list_hidden
from dinary.db.recurrence_labels import load_hints
from dinary.db.recurrence_results import load_result
from dinary.db.recurrence_rules import (
    StoredRule,
    delete_rule,
    find_created,
    get_rule,
    insert_rule,
    list_rules,
    set_paused,
    set_settled,
    update_rule,
)
from dinary.db.storage import transaction
from dinary.recurrence.evidence import (
    DescriptionKey,
    Evidence,
    ProductGroup,
    ProductHint,
    group_evidence,
    group_key,
)
from dinary.recurrence.hidden import HiddenProduct
from dinary.recurrence.matching import MatchRange, day_in_month, month_index
from dinary.recurrence.rules import (
    EARLIEST_REMINDER_DAYS,
    LATEST_REMINDER_DAYS,
    Proposal,
    Rule,
    RuleKind,
    Schedule,
    can_stand_apart,
    find_rule,
    first_due,
    propose,
    separate,
    usual_range,
)

# SQLite integers are signed 64-bit.
MAX_ID = 2**63 - 1
# A start further away than this is a typing mistake, and would only push reminders off.
_START_DAYS = 3 * 366
_SECTIONS = ("payments", "worth_checking", "next_shopping", "also_consider", "discover_more")
_SUGGESTION_ID = re.compile(r"(calendar|interval)-(\d{1,18})")


class RuleFields(BaseModel):
    """Everything the user can change. Omitted amounts accept any amount."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: RuleKind
    label: str = Field(min_length=1, max_length=80)
    currency: str | None = Field(None, pattern=r"^[A-Z]{3}$")
    amount: Decimal | None = Field(None, gt=Decimal(0), max_digits=12, decimal_places=2)
    amount_low: Decimal | None = Field(None, gt=Decimal(0), max_digits=12, decimal_places=2)
    amount_high: Decimal | None = Field(None, gt=Decimal(0), max_digits=12, decimal_places=2)
    day_of_month: int | None = Field(None, ge=1, le=31)
    every_months: int | None = Field(None, ge=1, le=24)
    interval_days: int | None = Field(None, ge=1, le=730)
    remind_offset_days: int = Field(0, ge=EARLIEST_REMINDER_DAYS, le=LATEST_REMINDER_DAYS)
    start_date: date | None = None

    @field_validator("label", mode="after")
    @classmethod
    def _check_label(cls, label: str) -> str:
        return _printable(label)

    @field_validator("start_date", mode="after")
    @classmethod
    def _check_start(cls, start: date | None) -> date | None:
        today = local_today()
        span = timedelta(days=_START_DAYS)
        if start is not None and not today - span <= start <= today + span:
            raise ValueError("start_date must be within three years of today")
        return start

    @model_validator(mode="after")
    def _check_schedule(self) -> Self:
        if self.kind is RuleKind.CALENDAR:
            if self.day_of_month is None:
                raise ValueError("A calendar rule needs day_of_month")
            if self.interval_days is not None:
                raise ValueError("interval_days belongs to an interval rule")
            return self
        if self.interval_days is None:
            raise ValueError("An interval rule needs interval_days")
        if self.day_of_month is not None or self.every_months is not None:
            raise ValueError("day_of_month and every_months belong to a calendar rule")
        if self.amount is not None:
            raise ValueError("An interval rule takes only amount_low and amount_high")
        if self.interval_days + self.remind_offset_days < 1:
            raise ValueError("The reminder must come after the last purchase")
        return self

    @model_validator(mode="after")
    def _check_amounts(self) -> Self:
        bounds = [a for a in (self.amount_low, self.amount, self.amount_high) if a is not None]
        if bounds and self.currency is None:
            raise ValueError("An amount needs a currency")
        if bounds != sorted(bounds):
            raise ValueError("Amounts must satisfy amount_low <= amount <= amount_high")
        return self


def _printable(text: str) -> str:
    try:
        text.encode()
    except UnicodeEncodeError:
        raise ValueError("The text is not valid Unicode") from None
    if any(char < " " or char == "\x7f" for char in text):
        raise ValueError("The text must not contain control characters")
    return text


class RuleCreateRequest(RuleFields):
    client_rule_id: str = Field(min_length=1, max_length=100)
    expense_id: int | None = Field(None, ge=1, le=MAX_ID)
    client_expense_id: str | None = Field(None, min_length=1, max_length=100)
    #: The expense fits another reminder, but the user wants one more for a different payment.
    separate: bool = False

    @field_validator("client_rule_id", "client_expense_id", mode="after")
    @classmethod
    def _check_ids(cls, value: str | None) -> str | None:
        return value if value is None else _printable(value)

    @model_validator(mode="after")
    def _check_source(self) -> Self:
        if (self.expense_id is None) == (self.client_expense_id is None):
            raise ValueError("Give either expense_id or client_expense_id")
        if self.separate and (self.kind is not RuleKind.CALENDAR or self.amount is None):
            raise ValueError("A separate reminder must be a payment with a usual amount")
        return self


class HideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suggestion_id: str = Field(max_length=40)


@dataclass(frozen=True)
class PrefillSource:
    expense_id: int | None = None
    client_expense_id: str | None = None
    suggestion_id: str | None = None


def _float(amount: Decimal | None) -> float | None:
    return None if amount is None else float(amount)


def _rule_json(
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


def _load_categories(con: sqlite3.Connection) -> dict[str, tuple[int, str]]:
    rows = con.execute("SELECT id, name, COALESCE(code, name) AS key FROM categories")
    return {row["key"]: (row["id"], row["name"]) for row in rows}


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


def _hidden_json(item: HiddenProduct, categories: dict[str, tuple[int, str]]) -> dict:
    _, category = categories.get(item.source_category, (None, item.source_category))
    return {"id": item.id, "label": item.label or category, "category_name": category}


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
    categories = _load_categories(con)
    _drop_hidden(payload, {item.group_key for item in hidden})
    _name_categories(payload, categories)
    return {
        "as_of": result.computed_for.isoformat() if result else None,
        "refreshed_at": result.published_at if result else None,
        "refresh_pending": pending,
        "stale": failing or result is None or result.computed_for != local_today(),
        "receipts_queue": receipts_queue,
        **payload,
        "hidden": [_hidden_json(item, categories) for item in hidden],
        "rules": [
            _rule_json(stored, categories, states.get(str(stored.rule.id)))
            for stored in list_rules(con)
        ],
    }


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


def _source_purchase(con: sqlite3.Connection, source: PrefillSource) -> Purchase:
    expense_id = _expense_id(con, source)
    purchase = load_purchase(con, ZoneInfo(settings.user_timezone), expense_id)
    if purchase is not None:
        return purchase
    if con.execute("SELECT 1 FROM expenses WHERE id = ?", [expense_id]).fetchone() is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    raise HTTPException(status_code=422, detail="This expense cannot start a reminder")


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


def _parse_source(source: PrefillSource) -> tuple[PrefillSource, RuleKind | None]:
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
    source, wanted = _parse_source(source)
    entry = _source_purchase(con, source).evidence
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
            _rule_json(stored[existing.id], _load_categories(con)) if existing else None
        ),
        "proposal": _proposal_json(proposal, label),
        "separate_proposal": apart,
        "missing": list(proposal.missing),
    }


def _apply(fields: RuleFields, rule: Rule, source_day: date) -> Rule:
    """Derive omitted dates from the day of the source expense."""
    if fields.kind is RuleKind.CALENDAR:
        day = fields.day_of_month or source_day.day
        schedule = Schedule(fields.kind, day=day, every_months=fields.every_months or 1)
        start = fields.start_date or first_due(source_day, day)
    else:
        schedule = Schedule(fields.kind, interval_days=fields.interval_days or 1)
        start = fields.start_date or source_day
    return replace(
        rule,
        label=fields.label,
        schedule=schedule,
        start=start,
        match=MatchRange(fields.currency, fields.amount_low, fields.amount_high),
        amount=fields.amount,
        remind_offset_days=fields.remind_offset_days,
    )


def create_rule(con: sqlite3.Connection, body: RuleCreateRequest) -> dict:
    # Left out when unused, so that a retry still equals a request stored without it.
    request = body.model_dump_json(exclude=None if body.separate else {"separate"})
    with transaction(con):
        if created := find_created(con, body.client_rule_id):
            stored, original = created
            if original != request:
                raise HTTPException(
                    status_code=409,
                    detail="client_rule_id already exists with different data",
                )
            return {
                "status": "duplicate",
                "rule": _rule_json(stored, _load_categories(con)),
                "adjusted": [],
            }
        source = PrefillSource(body.expense_id, body.client_expense_id)
        entry = _source_purchase(con, source).evidence
        description = DescriptionKey(entry.name, entry.category)
        key = group_key(description, load_hints(con).get(description))
        rules = [item.rule for item in list_rules(con)]
        existing = find_rule(entry, key, rules)
        if existing and not (body.separate and can_stand_apart(existing, entry)):
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "This expense already has a reminder",
                    "rule_id": existing.id,
                },
            )
        blank = Rule(
            id=0,
            label=body.label,
            schedule=Schedule(body.kind),
            start=entry.day,
            group_key=key,
            source_name=entry.name,
            source_category=entry.category,
            source_expense_id=entry.expense_id,
            expense_ids=(entry.expense_id,),
        )
        rule, changed = _apply(body, blank, entry.day), []
        if body.separate:
            rule, changed = separate(rule, [known for known in rules if known.group_key == key])
        for other in changed:
            update_rule(con, other)
        stored = insert_rule(con, rule, body.client_rule_id, request)
        categories = _load_categories(con)
        adjusted = [_rule_json(_require_rule(con, other.id), categories) for other in changed]
    return {"status": "ok", "rule": _rule_json(stored, categories), "adjusted": adjusted}


def _require_rule(con: sqlite3.Connection, rule_id: int) -> StoredRule:
    stored = get_rule(con, rule_id)
    if stored is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    return stored


def edit_rule(con: sqlite3.Connection, rule_id: int, fields: RuleFields) -> dict:
    with transaction(con):
        rule = _require_rule(con, rule_id).rule
        source = None
        if rule.source_expense_id is not None:
            source = load_purchase(con, ZoneInfo(settings.user_timezone), rule.source_expense_id)
        # Without the source, the old start would put the first reminder in the past.
        base = source.evidence.day if source else max(rule.start, local_today())
        update_rule(con, _apply(fields, rule, base))
        return {"rule": _rule_json(_require_rule(con, rule_id), _load_categories(con))}


def pause_rule(con: sqlite3.Connection, rule_id: int, *, paused: bool) -> dict:
    with transaction(con):
        _require_rule(con, rule_id)
        set_paused(con, rule_id, paused=paused)
        return {"rule": _rule_json(_require_rule(con, rule_id), _load_categories(con))}


def _is_due_date(rule: Rule, due: date) -> bool:
    month = month_index(due)
    return (
        rule.schedule.kind is RuleKind.CALENDAR
        and due >= day_in_month(month_index(rule.start), rule.schedule.day)
        and (month - month_index(rule.start)) % rule.schedule.every_months == 0
        and due == day_in_month(month, rule.schedule.day)
    )


def settle_cycle(con: sqlite3.Connection, rule_id: int, due: date, *, settled: bool) -> dict:
    """Treat one cycle of a payment reminder as paid without a matching entry, or undo that."""
    with transaction(con):
        rule = _require_rule(con, rule_id).rule
        if not _is_due_date(rule, due):
            raise HTTPException(status_code=422, detail="Not a due date of this reminder")
        if settled and due > local_today():
            raise HTTPException(status_code=422, detail="This payment is not due yet")
        set_settled(con, rule_id, month_index(due), settled=settled)
        return {"rule": _rule_json(_require_rule(con, rule_id), _load_categories(con))}


def remove_rule(con: sqlite3.Connection, rule_id: int) -> None:
    if not delete_rule(con, rule_id):
        raise HTTPException(status_code=404, detail="Rule not found")


def hide_product(con: sqlite3.Connection, suggestion_id: str) -> dict:
    """Never suggest the product of a suggestion again. Repeating it changes nothing."""
    source, _ = _parse_source(PrefillSource(suggestion_id=suggestion_id))
    with transaction(con):
        entry = _source_purchase(con, source).evidence
        description = DescriptionKey(entry.name, entry.category)
        hint = load_hints(con).get(description)
        key = group_key(description, hint)
        item = next((known for known in list_hidden(con) if known.group_key == key), None)
        if item is None:
            label = (hint.group if hint and entry.name else None) or entry.name
            blank = HiddenProduct(
                id=0,
                label=label,
                source_name=entry.name,
                source_category=entry.category,
                group_key=key,
                expense_ids=(entry.expense_id,),
            )
            item = insert_hidden(con, blank)
        return {"hidden": _hidden_json(item, _load_categories(con))}


def show_product(con: sqlite3.Connection, hidden_id: int) -> None:
    if not delete_hidden(con, hidden_id):
        raise HTTPException(status_code=404, detail="Hidden product not found")
