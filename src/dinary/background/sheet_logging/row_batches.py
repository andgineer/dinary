"""What one queued expense contributes to which spreadsheet row."""

import dataclasses
import logging
import sqlite3
from datetime import date
from decimal import Decimal

from dinary.adapters.rates.service import get_rate
from dinary.config import settings
from dinary.db.catalog import logging_projection
from dinary.db.expenses import ExpenseRow, get_expense_by_id, get_expense_tags

logger = logging.getLogger(__name__)


class UnexportableExpenseError(ValueError):
    """Retrying cannot help: the expense itself has no place in the spreadsheet."""


@dataclasses.dataclass(frozen=True, slots=True)
class RowKey:
    year: int
    month: int
    sheet_category: str
    sheet_group: str


@dataclasses.dataclass(frozen=True, slots=True)
class RowTarget:
    key: RowKey
    expense: ExpenseRow


@dataclasses.dataclass(frozen=True, slots=True)
class RowContribution:
    key: RowKey
    day: date
    amount: Decimal | None
    comment: str
    rate: Decimal | None


class RateLookup:
    """One lookup per date, failures included, so a backlog without rates does not
    repeat the network calls."""

    def __init__(self) -> None:
        self._rates: dict[date, Decimal | None] = {}

    def get(self, con: sqlite3.Connection, day: date) -> Decimal | None:
        if day not in self._rates:
            try:
                self._rates[day] = get_rate(
                    con,
                    day,
                    settings.accounting_currency.upper(),
                    settings.app_currency.upper(),
                )
            except (ValueError, OSError):
                logger.warning("No exchange rate on %s", day)
                self._rates[day] = None
        return self._rates[day]


def app_currency_amount(expense: ExpenseRow, rate: Decimal | None) -> Decimal | None:
    """Returns None when the amount needs a rate that is unavailable."""
    app_currency = settings.app_currency.upper()
    if (expense.currency_original or "").upper() == app_currency:
        return expense.amount_original
    if settings.accounting_currency.upper() == app_currency:
        return expense.amount
    if rate is None:
        return None
    return (expense.amount * rate).quantize(Decimal("0.01"))


def resolve_target(con: sqlite3.Connection, expense_id: int) -> RowTarget | None:
    """Returns None when the expense no longer exists."""
    expense = get_expense_by_id(con, expense_id)
    if expense is None:
        return None
    if expense.client_expense_id is None:
        # Only an expense imported from a spreadsheet has none, so it is already in one.
        msg = f"Runtime expense pk={expense_id} has no client_expense_id"
        raise UnexportableExpenseError(msg)
    projection = logging_projection(
        con,
        category_id=expense.category_id,
        event_id=expense.event_id,
        tag_ids=get_expense_tags(con, expense_id),
    )
    if projection is None:
        msg = f"No sheet_mapping fallback possible for category_id={expense.category_id}"
        raise UnexportableExpenseError(msg)
    sheet_category, sheet_group = projection
    return RowTarget(
        key=RowKey(expense.datetime.year, expense.datetime.month, sheet_category, sheet_group),
        expense=expense,
    )


def resolve_contribution(
    con: sqlite3.Connection,
    expense_id: int,
    rates: RateLookup,
) -> RowContribution | None:
    """Returns None when the expense no longer exists."""
    target = resolve_target(con, expense_id)
    if target is None:
        return None
    day = target.expense.datetime.date()
    rate = rates.get(con, day)
    return RowContribution(
        key=target.key,
        day=day,
        amount=app_currency_amount(target.expense, rate),
        comment=target.expense.comment or "",
        rate=rate,
    )
