"""Recurring payments and supplies API: /api/recurring/*"""

import sqlite3
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from dinary.api.controllers.recurring_commands import (
    MAX_ID,
    HideRequest,
    RuleCreateRequest,
    RuleFields,
    create_rule,
    edit_rule,
    hide_product,
    pause_rule,
    remove_rule,
    settle_cycle,
    show_product,
)
from dinary.api.controllers.recurring_prefill import prefill_rule
from dinary.api.controllers.recurring_screen import build_recurring_screen
from dinary.api.controllers.recurring_shared import PrefillSource
from dinary.background.recurrence.signal import request_refresh
from dinary.db.storage import get_db

router = APIRouter()


@router.get("/api/recurring")
def get_recurring(con: sqlite3.Connection = Depends(get_db)) -> dict:  # noqa: B008
    return build_recurring_screen(con)


@router.get("/api/recurring/prefill")
def get_prefill(
    expense_id: int | None = Query(None, ge=1, le=MAX_ID),
    client_expense_id: str | None = Query(None, max_length=100),
    suggestion_id: str | None = Query(None, max_length=40),
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> dict:
    return prefill_rule(con, PrefillSource(expense_id, client_expense_id, suggestion_id))


@router.post("/api/recurring/rules")
def post_rule(
    body: RuleCreateRequest,
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> dict:
    result = create_rule(con, body)
    request_refresh()
    return result


@router.put("/api/recurring/rules/{rule_id}")
def put_rule(
    rule_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    body: RuleFields,
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> dict:
    result = edit_rule(con, rule_id, body)
    request_refresh()
    return result


@router.post("/api/recurring/rules/{rule_id}/pause")
def post_pause(
    rule_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> dict:
    result = pause_rule(con, rule_id, paused=True)
    request_refresh()
    return result


@router.post("/api/recurring/rules/{rule_id}/resume")
def post_resume(
    rule_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> dict:
    result = pause_rule(con, rule_id, paused=False)
    request_refresh()
    return result


@router.put("/api/recurring/rules/{rule_id}/settled/{due_date}")
def put_settled(
    rule_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    due_date: date,
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> dict:
    result = settle_cycle(con, rule_id, due_date, settled=True)
    request_refresh()
    return result


@router.delete("/api/recurring/rules/{rule_id}/settled/{due_date}")
def delete_settled(
    rule_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    due_date: date,
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> dict:
    result = settle_cycle(con, rule_id, due_date, settled=False)
    request_refresh()
    return result


@router.delete("/api/recurring/rules/{rule_id}", status_code=204)
def delete_rule_route(
    rule_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> Response:
    remove_rule(con, rule_id)
    request_refresh()
    return Response(status_code=204)


@router.post("/api/recurring/hidden")
def post_hidden(
    body: HideRequest,
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> dict:
    result = hide_product(con, body.suggestion_id)
    request_refresh()
    return result


@router.delete("/api/recurring/hidden/{hidden_id}", status_code=204)
def delete_hidden_route(
    hidden_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    con: sqlite3.Connection = Depends(get_db),  # noqa: B008
) -> Response:
    show_product(con, hidden_id)
    request_refresh()
    return Response(status_code=204)
