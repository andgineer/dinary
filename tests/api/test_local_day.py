"""The expense's day and the current day follow the user's calendar, not UTC."""

import sys
import time
from datetime import date

import allure
import pytest

from _local_clock import set_clock

from dinary.api.controllers.catalog import (
    frequent_categories_sync,
    most_used_category_per_group,
    most_used_group,
)
from dinary.background.classification.batch import load_top_fallback_categories
from dinary.config import settings
from dinary.db import storage
from dinary.local_day import local_today, receipt_local_time

from _api_helpers import db  # noqa: F401

pytestmark = [
    allure.epic("Data Safety"),
    allure.feature("Timestamps"),
    allure.story("Local day"),
]


@pytest.mark.parametrize(
    ("timezone", "today"),
    [("Europe/Belgrade", date(2027, 1, 1)), ("America/New_York", date(2026, 12, 31))],
)
def test_today_is_the_day_in_the_configured_timezone(monkeypatch, timezone, today):
    set_clock(monkeypatch, "2026-12-31T23:30:00+00:00", timezone)
    assert local_today() == today


@pytest.mark.skipif(sys.platform == "win32", reason="time.tzset is POSIX-only")
def test_receipt_time_without_an_offset_is_utc_on_a_machine_in_any_zone(monkeypatch):
    monkeypatch.setattr(settings, "user_timezone", "Europe/Belgrade")
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        for stored in ("2026-05-31 22:30:00", "2026-05-31T22:30:00Z", "2026-05-31T18:30:00-04:00"):
            assert receipt_local_time(stored).isoformat() == "2026-06-01T00:30:00+02:00"
    finally:
        monkeypatch.undo()
        time.tzset()


@pytest.mark.parametrize("read_only", [False, True])
@pytest.mark.parametrize(
    ("stored", "day"),
    [
        ("2026-09-03 01:10:24+02:00", "2026-09-03"),
        ("2026-09-03T01:10:24.209000+02:00", "2026-09-03"),
        ("2026-12-31 23:30:00-05:00", "2026-12-31"),
        ("2012-12-01 12:00:00", "2012-12-01"),
        ("2026-05-24 00:00:00", "2026-05-24"),
        (None, None),
    ],
)
def test_sql_reads_the_recorded_day_of_every_stored_format(db, stored, day, read_only):  # noqa: F811
    con = storage.connect(str(storage.DB_PATH), read_only=read_only)
    try:
        assert con.execute("SELECT local_day(?)", [stored]).fetchone()[0] == day
    finally:
        con.close()


def test_recent_usage_starts_with_the_local_day_three_months_ago(db, monkeypatch):  # noqa: F811
    set_clock(monkeypatch, "2026-07-01T00:30:00+02:00")
    with storage.connection() as con:
        con.executemany(
            "INSERT INTO expenses"
            " (datetime, amount, amount_original, currency_original, category_id)"
            " VALUES (?, 1, 1, 'RSD', ?)",
            [
                ("2026-03-31 23:50:00+02:00", 1),
                ("2026-03-31 23:55:00+02:00", 1),
                ("2026-04-01 00:10:00+02:00", 2),
            ],
        )
        assert [c.id for c in frequent_categories_sync(con)] == [2]
        assert most_used_category_per_group(con) == {2: 2}
        assert most_used_group(con) == 2
    assert load_top_fallback_categories(1) == [2]
