import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from dinary.config import settings
from dinary.db.receipts import JOURNAL_CORRECTION_COMMENT

HALF_LIFE_DAYS = 90
MAX_COMMENTS = 300


class CommentSuggestion(BaseModel):
    text: str
    score: float
    uses: int
    last_used: str
    categories: dict[int, float]


class CommentVocabulary(BaseModel):
    as_of: str
    half_life_days: int
    comments: list[CommentSuggestion]


@dataclass
class _Tally:
    text: str
    last_used: str
    score: float = 0.0
    uses: int = 0
    categories: dict[int, float] = field(default_factory=dict)


def normalize_comment(text: str) -> str:
    return " ".join(text.split())


def _decay(day: str, today: date) -> float:
    age = max(0, (today - date.fromisoformat(day)).days)
    return 0.5 ** (age / HALF_LIFE_DAYS)


def rank_comments(
    rows: Iterable[tuple[str, int, str]],
    today: date,
    limit: int = MAX_COMMENTS,
) -> list[CommentSuggestion]:
    """Rows are (comment, category_id, YYYY-MM-DD) in chronological order."""
    tallies: dict[str, _Tally] = {}
    for raw, category_id, day in rows:
        text = normalize_comment(raw)
        if not text:
            continue
        weight = _decay(day, today)
        tally = tallies.setdefault(text.casefold(), _Tally(text=text, last_used=day))
        if day >= tally.last_used:
            tally.text = text
            tally.last_used = day
        tally.score += weight
        tally.uses += 1
        tally.categories[category_id] = tally.categories.get(category_id, 0.0) + weight
    ranked = sorted(tallies.values(), key=lambda t: (-t.score, -t.uses, t.text))
    return [
        CommentSuggestion(
            text=t.text,
            score=round(t.score, 4),
            uses=t.uses,
            last_used=t.last_used,
            categories={cid: round(s, 4) for cid, s in t.categories.items()},
        )
        for t in ranked[:limit]
    ]


def comment_vocabulary_sync(
    con: sqlite3.Connection,
    today: date | None = None,
) -> CommentVocabulary:
    as_of = today or datetime.now(ZoneInfo(settings.user_timezone)).date()
    rows = con.execute(
        """
        SELECT comment, category_id, substr(datetime, 1, 10)
          FROM expenses
         WHERE comment IS NOT NULL AND TRIM(comment) <> '' AND comment <> ?
         ORDER BY datetime, id
        """,
        [JOURNAL_CORRECTION_COMMENT],
    ).fetchall()
    return CommentVocabulary(
        as_of=as_of.isoformat(),
        half_life_days=HALF_LIFE_DAYS,
        comments=rank_comments(((str(r[0]), int(r[1]), str(r[2])) for r in rows), as_of),
    )
