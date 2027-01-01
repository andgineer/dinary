"""FastAPI application for dinary."""

import asyncio
import contextlib
import json
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import llmbroker
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from dinary import __version__
from dinary.api import (
    analytics,
    catalog,
    category_templates,
    currencies,
    expense_corrections,
    expenses,
    income,
    llm,
    receipts,
    recurring,
    rules,
)
from dinary.background.classification.task import receipt_classification_task
from dinary.background.rate_prefetch.task import rate_prefetch_task
from dinary.background.recurrence.labels import recurrence_labels_task
from dinary.background.recurrence.task import recurrence_refresh_task
from dinary.background.sheet_logging.task import sheet_logging_task, warm_sheet_mapping
from dinary.config import settings
from dinary.db import category_seed, storage

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_STATIC_DIR = _PROJECT_ROOT / "_static"


def _read_deployed_version() -> str:
    """Return the version recorded by the last static build, else the package version."""
    ver_file = _PROJECT_ROOT / "data" / ".deployed_version"
    if ver_file.exists():
        v = ver_file.read_text().strip()
        if v:
            return v
    return __version__


_DEPLOYED_VERSION: str = _read_deployed_version()


def _setup_logging() -> None:
    fmt = (
        '{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}'
        if settings.log_json
        else "%(asctime)s %(levelname)-8s %(name)s — %(message)s"
    )
    logging.basicConfig(
        level=settings.log_level.upper(),
        format=fmt,
        stream=sys.stdout,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


async def _sync_llm_pool(llms: llmbroker.AsyncBroker) -> None:
    """Merge the curated model list into the DB registry and provision the pool.

    Neither half may stop the server: a deployment with no keys, no network and an
    empty registry still has to serve everything that is not classification.
    """
    # An explicit sync() is never gated by llmbroker's own refresh clock, so the
    # interval has to gate it here — otherwise an installation configured to open
    # no connection of its own still fetches on every restart.
    follows_a_list = settings.llm_sync_source is not None
    may_fetch = settings.llm_sync_interval_sec is not None
    if follows_a_list and may_fetch:
        try:
            await llms.sync()
        except Exception:
            logger.exception("llm model-list sync failed — serving the stored registry")
    try:
        await llms.ensure_pool()
    except Exception:
        # Not just the empty registry llmbroker names: provisioning reads the
        # secrets and registry tables, so a locked database reaches here too.
        logger.exception("llm pool not provisioned — classification is disabled")


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    storage.init_db()
    with storage.connection() as con:
        category_seed.bootstrap_categories(con)
    # Before the broker: the model-list merge seeds a key the database cannot yet
    # resolve from its env var, and a key already stored stays authoritative.
    load_dotenv(_PROJECT_ROOT / ".deploy" / ".env", override=False)
    opt = llmbroker.Optimizer()
    llms = llmbroker.AsyncBroker(
        f"sqlite://{storage.DB_PATH}",
        optimize=opt,
        sync=settings.llm_sync_source,
        sync_interval=settings.llm_sync_interval_sec,
    )
    _app.state.llms = llms
    _app.state.llm_optimizer = opt
    await _sync_llm_pool(llms)
    await warm_sheet_mapping()
    sheet_logging_bg = asyncio.create_task(sheet_logging_task(), name="sheet-logging-task")
    rate_prefetch_bg = asyncio.create_task(rate_prefetch_task(), name="rate-prefetch-task")
    receipt_classification_bg = asyncio.create_task(
        receipt_classification_task(llms),
        name="receipt-classification-task",
    )
    recurrence_bg = [
        asyncio.create_task(recurrence_refresh_task(), name="recurrence-refresh-task"),
        asyncio.create_task(recurrence_labels_task(llms), name="recurrence-labels-task"),
    ]
    try:
        yield
    finally:
        sheet_logging_bg.cancel()
        rate_prefetch_bg.cancel()
        receipt_classification_bg.cancel()
        for task in recurrence_bg:
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sheet_logging_bg
        with contextlib.suppress(asyncio.CancelledError):
            await rate_prefetch_bg
        with contextlib.suppress(asyncio.CancelledError):
            await receipt_classification_bg
        await asyncio.gather(*recurrence_bg, return_exceptions=True)
        await llms.aclose()
        _app.state.llms = None
        _app.state.llm_optimizer = None


async def _validation_error(_request: Request, exc: Exception) -> Response:
    """Answer 422 even when the rejected input holds text that UTF-8 cannot encode."""
    errors = exc.errors() if isinstance(exc, RequestValidationError) else []
    body = json.dumps({"detail": jsonable_encoder(errors)}, ensure_ascii=True)
    return Response(body, status_code=422, media_type="application/json")


def create_app() -> FastAPI:
    _setup_logging()

    app = FastAPI(
        title="dinary",
        version=__version__,
        lifespan=_lifespan,
    )
    app.state.llms = None
    app.state.llm_optimizer = None
    app.add_exception_handler(RequestValidationError, _validation_error)

    app.include_router(analytics.router)
    app.include_router(expenses.router)
    app.include_router(expense_corrections.router)
    app.include_router(income.router)
    app.include_router(catalog.router)
    app.include_router(category_templates.router)
    app.include_router(currencies.router)
    app.include_router(receipts.router)
    app.include_router(recurring.router)
    app.include_router(rules.router)
    app.include_router(llm.router)

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "version": _DEPLOYED_VERSION}

    @app.get("/api/version")
    def api_version() -> dict:
        return {"version": _DEPLOYED_VERSION}

    class NoCacheSW(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):  # noqa: ANN001
            response: Response = await call_next(request)
            if request.url.path == "/sw.js":
                response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            return response

    app.add_middleware(NoCacheSW)

    if _STATIC_DIR.is_dir():
        app.mount("/", StaticFiles(directory=str(_STATIC_DIR), html=True), name="static")

    return app


app = create_app()


def main() -> None:
    """Entry point for ``dinary`` CLI command — runs uvicorn with auto-reload for local dev."""
    uvicorn.run(
        "dinary.main:app",
        host="127.0.0.1",
        port=settings.port,
        log_level=settings.log_level,
        reload=True,
    )


if __name__ == "__main__":
    main()
