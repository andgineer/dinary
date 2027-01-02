"""Sheet-logging job queue helpers.

All functions accept an open ``sqlite3.Connection`` (from ``db.get_connection()``).
"""

import sqlite3
from collections.abc import Iterable
from datetime import datetime

from dinary.db.storage import transaction


def has_logging_work(con: sqlite3.Connection) -> bool:
    """A poisoned job counts only while its batch may still turn out to have landed."""
    row = con.execute(
        "SELECT EXISTS (SELECT 1 FROM sheet_logging_jobs"
        " WHERE status != 'poisoned' OR claim_token IS NOT NULL)",
    ).fetchone()
    return bool(row[0])


def list_logging_jobs(con: sqlite3.Connection) -> list[int]:
    """Pending jobs, except those whose earlier batch is not reconciled yet."""
    rows = con.execute(
        "SELECT expense_id FROM sheet_logging_jobs"
        " WHERE status = 'pending' AND claim_token IS NULL ORDER BY expense_id",
    ).fetchall()
    return [int(r[0]) for r in rows]


def reconcile_logging_jobs(con: sqlite3.Connection, markers: set[str]) -> int:
    """Settle every claim left by earlier sweeps against the markers found in the sheet.

    Returns how many jobs were deleted because their expense is already there."""
    with transaction(con):
        rows = con.execute(
            "SELECT j.expense_id, j.claim_token, e.client_expense_id"
            " FROM sheet_logging_jobs j LEFT JOIN expenses e ON e.id = j.expense_id",
        ).fetchall()
        landed = [
            (expense_id,)
            for expense_id, claim_token, client_expense_id in rows
            if claim_token in markers or client_expense_id in markers
        ]
        con.executemany("DELETE FROM sheet_logging_jobs WHERE expense_id = ?", landed)
        con.execute(
            "UPDATE sheet_logging_jobs SET claim_token = NULL, claimed_at = NULL,"
            " status = CASE status WHEN 'poisoned' THEN 'poisoned' ELSE 'pending' END"
            " WHERE claim_token IS NOT NULL OR status = 'in_progress'",
        )
    return len(landed)


def claim_batch(con: sqlite3.Connection, batch_id: str, expense_ids: Iterable[int]) -> list[int]:
    """Claim the jobs that are still free and return the claimed expense IDs in order."""
    now = datetime.now()
    # A power loss must not undo the claim once its batch is in the sheet.
    con.execute("PRAGMA synchronous=FULL")
    with transaction(con):
        con.executemany(
            "UPDATE sheet_logging_jobs SET status = 'in_progress', claim_token = ?, claimed_at = ?"
            " WHERE expense_id = ? AND status = 'pending' AND claim_token IS NULL",
            [(batch_id, now, expense_id) for expense_id in expense_ids],
        )
        rows = con.execute(
            "SELECT expense_id FROM sheet_logging_jobs WHERE claim_token = ? ORDER BY expense_id",
            [batch_id],
        ).fetchall()
    return [int(r[0]) for r in rows]


def release_batch_member(con: sqlite3.Connection, batch_id: str, expense_id: int) -> None:
    """Only for a batch that was not handed to Sheets yet."""
    con.execute(
        "UPDATE sheet_logging_jobs SET status = 'pending', claim_token = NULL, claimed_at = NULL"
        " WHERE expense_id = ? AND claim_token = ?",
        [expense_id, batch_id],
    )


def clear_batch(con: sqlite3.Connection, batch_id: str) -> None:
    con.execute("DELETE FROM sheet_logging_jobs WHERE claim_token = ?", [batch_id])


def poison_batch(con: sqlite3.Connection, batch_id: str, error: str) -> None:
    """Keeps the batch ID: the next sweep uses it to check whether the write landed."""
    con.execute(
        "UPDATE sheet_logging_jobs SET status = 'poisoned', last_error = ? WHERE claim_token = ?",
        [error, batch_id],
    )


def poison_logging_job(con: sqlite3.Connection, expense_id: int, error: str) -> None:
    """Only for a job that was not handed to Sheets; see ``poison_batch`` otherwise."""
    con.execute(
        "UPDATE sheet_logging_jobs SET status = 'poisoned', last_error = ?,"
        " claim_token = NULL, claimed_at = NULL WHERE expense_id = ?",
        [error, expense_id],
    )


def delete_logging_job(con: sqlite3.Connection, expense_id: int) -> None:
    con.execute("DELETE FROM sheet_logging_jobs WHERE expense_id = ?", [expense_id])
