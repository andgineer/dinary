"""Create, change and remove reminders and hidden products."""

import sqlite3
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Self
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from dinary.api.controllers.recurring_shared import (
    PrefillSource,
    hidden_json,
    load_categories,
    parse_source,
    rule_json,
    source_purchase,
)
from dinary.background.recurrence.task import local_today
from dinary.config import settings
from dinary.db.recurrence_evidence import load_purchase
from dinary.db.recurrence_hidden import delete_hidden, insert_hidden, list_hidden
from dinary.db.recurrence_labels import load_hints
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
from dinary.recurrence.evidence import DescriptionKey, group_key
from dinary.recurrence.hidden import HiddenProduct
from dinary.recurrence.matching import MatchRange, day_in_month, month_index
from dinary.recurrence.rules import (
    EARLIEST_REMINDER_DAYS,
    LATEST_REMINDER_DAYS,
    Rule,
    RuleKind,
    Schedule,
    can_stand_apart,
    find_rule,
    first_due,
    separate,
)

# SQLite integers are signed 64-bit.
MAX_ID = 2**63 - 1

# A start further away than this is a typing mistake, and would only push reminders off.
_START_DAYS = 3 * 366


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
                "rule": rule_json(stored, load_categories(con)),
                "adjusted": [],
            }
        source = PrefillSource(body.expense_id, body.client_expense_id)
        entry = source_purchase(con, source).evidence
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
        categories = load_categories(con)
        adjusted = [rule_json(_require_rule(con, other.id), categories) for other in changed]
    return {"status": "ok", "rule": rule_json(stored, categories), "adjusted": adjusted}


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
        return {"rule": rule_json(_require_rule(con, rule_id), load_categories(con))}


def pause_rule(con: sqlite3.Connection, rule_id: int, *, paused: bool) -> dict:
    with transaction(con):
        _require_rule(con, rule_id)
        set_paused(con, rule_id, paused=paused)
        return {"rule": rule_json(_require_rule(con, rule_id), load_categories(con))}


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
        return {"rule": rule_json(_require_rule(con, rule_id), load_categories(con))}


def remove_rule(con: sqlite3.Connection, rule_id: int) -> None:
    if not delete_rule(con, rule_id):
        raise HTTPException(status_code=404, detail="Rule not found")


def hide_product(con: sqlite3.Connection, suggestion_id: str) -> dict:
    """Never suggest the product of a suggestion again. Repeating it changes nothing."""
    source, _ = parse_source(PrefillSource(suggestion_id=suggestion_id))
    with transaction(con):
        entry = source_purchase(con, source).evidence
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
        return {"hidden": hidden_json(item, load_categories(con))}


def show_product(con: sqlite3.Connection, hidden_id: int) -> None:
    if not delete_hidden(con, hidden_id):
        raise HTTPException(status_code=404, detail="Hidden product not found")
