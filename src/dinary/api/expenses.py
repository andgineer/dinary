"""Expenses API: POST /api/expenses, GET /api/expenses, GET /api/expenses/comments,
PATCH /api/expenses/{id}, DELETE /api/expenses/{id}"""

import asyncio
import sqlite3

from fastapi import APIRouter, Depends, Query, Request, Response

from dinary.api.controllers.correction_ratings import record_correction_ratings
from dinary.api.controllers.expense_comments import CommentVocabulary, comment_vocabulary_sync
from dinary.api.controllers.expense_creation import (
    ExpenseRequest,
    ExpenseResponse,
    create_expense_sync,
)
from dinary.api.controllers.expense_editing import (
    ExpenseEditRequest,
    delete_expense_sync,
    edit_expense_sync,
)
from dinary.api.controllers.expense_listing import list_expenses_sync
from dinary.background.recurrence.signal import request_refresh
from dinary.background.sheet_logging.sheet_logging import notify_new_work
from dinary.config import settings
from dinary.db.storage import get_db

router = APIRouter()


@router.post("/api/expenses", response_model=ExpenseResponse)
def create_expense(
    req: ExpenseRequest,
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> ExpenseResponse:
    resp = create_expense_sync(req, con)
    if resp.status == "ok":
        request_refresh()
        if settings.sheet_logging_enabled:
            notify_new_work()
    return resp


@router.get("/api/expenses")
def get_expenses(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> dict:
    return list_expenses_sync(con, page, page_size)


@router.get("/api/expenses/comments", response_model=CommentVocabulary)
def get_expense_comments(
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> CommentVocabulary:
    return comment_vocabulary_sync(con)


@router.patch("/api/expenses/{expense_id}", status_code=204)
async def patch_expense(
    expense_id: int,
    req: ExpenseEditRequest,
    request: Request,
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> Response:
    pending_ratings: list[tuple[str, float]] = []
    # Offload the blocking sqlite work to a thread so this async handler does not
    # run it on the event loop; every other DB endpoint is sync `def` and gets
    # the same threadpool offload from Starlette automatically.
    await asyncio.to_thread(
        edit_expense_sync,
        expense_id,
        req,
        con,
        pending_ratings=pending_ratings,
    )
    request_refresh()
    await record_correction_ratings(request.app.state.llms, pending_ratings)
    return Response(status_code=204)


@router.delete("/api/expenses/{expense_id}", status_code=204)
def delete_expense(
    expense_id: int,
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> Response:
    delete_expense_sync(expense_id, con)
    request_refresh()
    return Response(status_code=204)
