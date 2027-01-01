"""A fixed moment for everything that asks ``local_today`` for the current day."""

from datetime import datetime

from dinary import local_day
from dinary.config import settings


def set_clock(monkeypatch, moment: str, timezone: str = "Europe/Belgrade") -> None:
    now = datetime.fromisoformat(moment)

    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(settings, "user_timezone", timezone)
    monkeypatch.setattr(local_day, "datetime", _FixedDatetime)
