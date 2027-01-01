"""A user's decision about a classification rule."""

import sqlite3

from dinary.api.controllers.correction_ratings import pending_rating_for_rule
from dinary.db.classification_rules import confirm_rule


def apply_rule_decision(
    con: sqlite3.Connection,
    rule_id: int,
    category_id: int,
    tag_ids: list[int] | None,
    pending_ratings: list[tuple[str, float]] | None,
) -> int:
    """Return the number of linked expenses. ``tag_ids=None`` keeps the rule's tags."""
    # Confirming the rule hides which model made it, so the verdict is read first.
    rating = pending_rating_for_rule(con, rule_id, category_id)
    if rating is not None and pending_ratings is not None:
        pending_ratings.append(rating)
    confirm_rule(con, rule_id, category_id, tag_ids)
    return con.execute(
        "UPDATE expenses SET category_id = ?, confidence_level = 4 WHERE rule_id = ?",
        [category_id, rule_id],
    ).rowcount
