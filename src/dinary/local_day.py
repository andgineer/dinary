"""The day an expense belongs to and the current day; see specs/reference/timestamps.md."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from dinary.config import settings


def local_today() -> date:
    return datetime.now(ZoneInfo(settings.user_timezone)).date()


def recorded_day(stored: str | None) -> str | None:
    """SQL ``local_day()``. SQLite's own ``date()`` would convert the stored offset to UTC."""
    return None if stored is None else stored[:10]


def receipt_local_time(stored: str) -> datetime:
    """A receipt's stored time. SQLite writes the scan time in UTC without an offset."""
    parsed = datetime.fromisoformat(stored)
    aware = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return aware.astimezone(ZoneInfo(settings.user_timezone))
