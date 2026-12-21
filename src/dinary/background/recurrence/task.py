"""Background task that keeps the prepared Recurring screen up to date."""

import asyncio
import contextlib
import json
import logging
import os
import signal
import sys
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from dinary.background.recurrence.signal import refresh_signal
from dinary.config import settings
from dinary.db import storage
from dinary.db.recurrence_hidden import relink_hidden_product
from dinary.db.recurrence_labels import replace_wanted
from dinary.db.recurrence_results import save_result
from dinary.db.recurrence_rules import relink_rule
from dinary.recurrence.evidence import DescriptionKey

logger = logging.getLogger(__name__)

COMPUTE_COMMAND = (sys.executable, "-m", "dinary.background.recurrence.compute")
_COMPUTE_TIMEOUT_SEC = 600.0
# Lets a burst of edits share one refresh.
_COALESCE_SEC = 1.0
# The wait is capped because a suspended machine does not count the time it slept.
_LONGEST_WAIT_SEC = 3600.0
_RETRY_DELAYS_SEC = (60.0, 300.0, 900.0, 3600.0)


class RefreshError(Exception):
    """The computing process failed. The published result stays as it was."""


def local_today() -> date:
    return datetime.now(ZoneInfo(settings.user_timezone)).date()


def _seconds_until_tomorrow() -> float:
    now = datetime.now(ZoneInfo(settings.user_timezone))
    midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), now.tzinfo)
    return max(1.0, midnight.timestamp() - now.timestamp())


def _kill_group(process: asyncio.subprocess.Process) -> None:
    """Stop the process together with any process it started."""
    if process.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        if sys.platform == "win32":
            process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)


async def run_compute(today: date) -> dict:
    process = await asyncio.create_subprocess_exec(
        *COMPUTE_COMMAND,
        "--database",
        str(storage.DB_PATH),
        "--timezone",
        settings.user_timezone,
        "--today",
        today.isoformat(),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    try:
        async with asyncio.timeout(_COMPUTE_TIMEOUT_SEC):
            output, errors = await process.communicate()
    except BaseException:
        _kill_group(process)
        await process.wait()
        raise
    if process.returncode:
        details = errors.decode(errors="replace")[-2000:]
        raise RefreshError(f"recurrence refresh exited with {process.returncode}: {details}")
    return json.loads(output)


def publish(result: dict, today: date) -> None:
    """Replace the prepared result and everything derived with it in one transaction."""
    with storage.connection() as con, storage.transaction(con):
        save_result(con, result["screen"], today, datetime.now(UTC))
        for rule_id, group_key, expense_ids in result["links"]:
            relink_rule(con, rule_id, group_key, expense_ids)
        for hidden_id, group_key, expense_ids in result["hidden_links"]:
            relink_hidden_product(con, hidden_id, group_key, expense_ids)
        replace_wanted(
            con,
            {
                DescriptionKey(name, category): priority
                for name, category, priority in result["wanted_labels"]
            },
        )


async def refresh(today: date) -> None:
    result = await run_compute(today)
    await asyncio.to_thread(publish, result, today)


async def recurrence_refresh_task() -> None:
    """Refresh at startup, after every requested change and when the local day changes."""
    if not settings.recurrence_refresh_enabled:
        return
    refresh_signal.attach()
    failures = 0
    refreshed_for: date | None = None
    try:
        refresh_signal.request()
        while True:
            if failures:
                await refresh_signal.wait(
                    _RETRY_DELAYS_SEC[min(failures, len(_RETRY_DELAYS_SEC)) - 1],
                )
            elif refreshed_for == local_today():
                await refresh_signal.wait(min(_LONGEST_WAIT_SEC, _seconds_until_tomorrow()))
            if not failures and not refresh_signal.is_pending and refreshed_for == local_today():
                continue
            await asyncio.sleep(_COALESCE_SEC)
            try:
                with refresh_signal.refreshing():
                    today = local_today()
                    await refresh(today)
                refreshed_for, failures = today, 0
            except asyncio.CancelledError:
                raise
            except Exception:
                failures += 1
                logger.exception("recurrence refresh failed, keeping the last result")
    finally:
        refresh_signal.detach()
