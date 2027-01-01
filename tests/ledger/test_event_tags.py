"""Tags an event adds to the expenses attached to it."""

import allure
import pytest

from dinary.db import storage
from dinary.db.event_tags import load_event_auto_tag_ids, resolve_effective_tag_ids

from _ledger_repo_helpers import (  # noqa: F401  (autouse + fixtures)
    data_dir,
    fresh_db,
)


@pytest.fixture(autouse=True)
def event_and_tags(fresh_db):  # noqa: F811
    con = storage.get_connection()
    try:
        con.execute(
            "INSERT INTO events (id, name, date_from, date_to, auto_attach_enabled, is_active)"
            " VALUES (1, 'vacation-2026', '2026-01-01', '2026-04-20', TRUE, TRUE)",
        )
        con.execute(
            "INSERT INTO tags (id, name, is_active)"
            " VALUES (1, 'dog', TRUE), (2, 'anna', TRUE), (3, 'travel', TRUE)",
        )
    finally:
        con.close()


@allure.epic("Expenses")
@allure.feature("Event tags")
class TestEventAutoTags:
    def test_load_returns_stored_tag_ids(self):
        con = storage.get_connection()
        try:
            con.execute("UPDATE events SET auto_tags = '[3]' WHERE id = 1")
            ids = load_event_auto_tag_ids(con, 1)
        finally:
            con.close()
        assert ids == [3]

    def test_missing_event_returns_empty(self):
        con = storage.get_connection()
        try:
            assert load_event_auto_tag_ids(con, 999) == []
        finally:
            con.close()

    def test_malformed_json_is_treated_as_empty(self):
        con = storage.get_connection()
        try:
            con.execute("UPDATE events SET auto_tags = 'not-json' WHERE id = 1")
            assert load_event_auto_tag_ids(con, 1) == []
        finally:
            con.close()

    def test_unknown_tag_ids_are_returned(self):
        con = storage.get_connection()
        try:
            con.execute("UPDATE events SET auto_tags = '[3, 9999]' WHERE id = 1")
            ids = load_event_auto_tag_ids(con, 1)
        finally:
            con.close()
        assert ids == [3, 9999]

    def test_inactive_tag_id_still_resolves(self):
        con = storage.get_connection()
        try:
            con.execute("UPDATE tags SET is_active = FALSE WHERE id = 3")
            con.execute("UPDATE events SET auto_tags = '[3]' WHERE id = 1")
            ids = load_event_auto_tag_ids(con, 1)
        finally:
            con.close()
        assert ids == [3]


@allure.epic("Expenses")
@allure.feature("Event tags")
class TestEffectiveTags:
    def test_event_tags_follow_given_tags_without_duplicates(self):
        con = storage.get_connection()
        try:
            con.execute("UPDATE events SET auto_tags = '[3, 1]' WHERE id = 1")
            assert resolve_effective_tag_ids(con, [2, 1, 2], 1) == [2, 1, 3]
        finally:
            con.close()

    def test_without_event_only_dedupes(self):
        con = storage.get_connection()
        try:
            con.execute("UPDATE events SET auto_tags = '[3]' WHERE id = 1")
            assert resolve_effective_tag_ids(con, [2, 1, 2], None) == [2, 1]
        finally:
            con.close()
