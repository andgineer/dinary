from datetime import date, timedelta
from decimal import Decimal
from itertools import count

from dinary.recurrence.evidence import Evidence, Measure
from dinary.recurrence.supplies import combine_days

_ids = count(1)


def spend(day, amount=100, *, currency="RSD", category="internet", name="", measure=None, id_=None):
    return Evidence(
        id_ or next(_ids),
        date.fromisoformat(day) if isinstance(day, str) else day,
        Decimal(str(amount)),
        currency,
        category,
        name,
        measure,
    )


def every(start, gaps, **fields):
    """Buy on a start day and again after each gap."""
    days = [date.fromisoformat(start)]
    for gap in gaps:
        days.append(days[-1] + timedelta(days=gap))
    return [spend(day, category="groceries", name="milk", **fields) for day in days]


def history(start, gaps, key="milk", **fields):
    return combine_days(key, every(start, gaps, **fields))


def kilograms(value):
    return Measure(Decimal(str(value)), "kg")
