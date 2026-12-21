"""GET /api/expenses/comments — the ranked vocabulary behind the comment suggestions."""

from datetime import date, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import allure

from _api_helpers import _mock_get_rate, db  # noqa: F401
from dinary.api.controllers.expense_comments import (
    HALF_LIFE_DAYS,
    comment_vocabulary_sync,
    rank_comments,
)
from dinary.config import settings
from dinary.db import storage
from dinary.db.receipts import JOURNAL_CORRECTION_COMMENT

TODAY = date(2026, 6, 1)


def _user_today() -> date:
    return datetime.now(ZoneInfo(settings.user_timezone)).date()


def _day(days_ago: int) -> str:
    return (TODAY - timedelta(days=days_ago)).isoformat()


def _post(client, n: int, comment: str, *, category_id: int = 1, days_ago: int = 0) -> None:
    day = _user_today() - timedelta(days=days_ago)
    payload = {
        "client_expense_id": f"c{n}",
        "amount": 100.0,
        "currency": "RSD",
        "category_id": category_id,
        "comment": comment,
        "expense_datetime": f"{day.isoformat()}T12:00:00+02:00",
    }
    with patch("dinary.adapters.rates.service.get_rate", side_effect=_mock_get_rate):
        resp = client.post("/api/expenses", json=payload)
    assert resp.status_code == 200, resp.text


@allure.epic("Expenses")
@allure.feature("Comment suggestions")
class TestRankComments:
    def test_recent_frequent_beats_old_frequent(self):
        rows = [("old favourite", 1, _day(730)) for _ in range(20)]
        rows += [("lately", 1, _day(5)) for _ in range(3)]
        texts = [c.text for c in rank_comments(sorted(rows, key=lambda r: r[2]), TODAY)]
        assert texts == ["lately", "old favourite"]

    def test_weight_halves_every_half_life(self):
        [entry] = rank_comments([("x", 1, _day(HALF_LIFE_DAYS))], TODAY)
        assert entry.score == 0.5

    def test_case_and_whitespace_variants_merge_with_latest_spelling(self):
        rows = [("youtube ", 1, _day(30)), ("YouTube", 2, _day(10)), ("  you   tube", 1, _day(1))]
        result = rank_comments(rows, TODAY)
        texts = {c.text for c in result}
        assert texts == {"YouTube", "you tube"}
        youtube = next(c for c in result if c.text == "YouTube")
        assert youtube.uses == 2
        assert youtube.last_used == _day(10)
        assert set(youtube.categories) == {1, 2}

    def test_category_scores_split_the_total(self):
        rows = [("taxi", 1, _day(0)), ("taxi", 2, _day(0)), ("taxi", 2, _day(0))]
        [entry] = rank_comments(rows, TODAY)
        assert entry.categories == {1: 1.0, 2: 2.0}
        assert entry.score == 3.0

    def test_future_dates_count_as_today(self):
        [entry] = rank_comments([("later", 1, (TODAY + timedelta(days=3)).isoformat())], TODAY)
        assert entry.score == 1.0

    def test_blank_after_normalising_is_skipped(self):
        assert rank_comments([("   ", 1, _day(0))], TODAY) == []

    def test_output_is_bounded(self):
        rows = [(f"c{i}", 1, _day(i)) for i in range(10)]
        result = rank_comments(sorted(rows, key=lambda r: r[2]), TODAY, limit=3)
        assert [c.text for c in result] == ["c0", "c1", "c2"]


@allure.epic("Expenses")
@allure.feature("Comment suggestions")
class TestCommentVocabularyQuery:
    def test_excludes_empty_comments_and_the_correction_marker(self, db):  # noqa: F811
        con = storage.get_connection()
        try:
            for i, comment in enumerate([None, "", "  ", JOURNAL_CORRECTION_COMMENT, "kept"]):
                con.execute(
                    "INSERT INTO expenses (client_expense_id, datetime, amount, amount_original,"
                    " currency_original, category_id, comment) VALUES (?, ?, 1, 1, 'RSD', 1, ?)",
                    [f"q{i}", f"{_day(1)} 10:00:00+02:00", comment],
                )
            vocab = comment_vocabulary_sync(con, TODAY)
        finally:
            con.close()
        assert [c.text for c in vocab.comments] == ["kept"]
        assert vocab.as_of == TODAY.isoformat()
        assert vocab.half_life_days == HALF_LIFE_DAYS


@allure.epic("Expenses")
@allure.feature("Comment suggestions")
class TestGetExpenseComments:
    def test_returns_ranked_vocabulary(self, client):
        _post(client, 1, "Lunch", days_ago=3)
        _post(client, 2, "lunch", days_ago=1)
        _post(client, 3, "metro card", category_id=2, days_ago=0)
        resp = client.get("/api/expenses/comments")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["as_of"] == _user_today().isoformat()
        first = data["comments"][0]
        assert first["text"] == "lunch"
        assert first["uses"] == 2
        assert first["categories"] == {"1": first["score"]}
        assert data["comments"][1]["text"] == "metro card"
        assert data["comments"][1]["categories"].keys() == {"2"}

    def test_empty_database(self, client):
        resp = client.get("/api/expenses/comments")
        assert resp.status_code == 200
        assert resp.json()["comments"] == []
