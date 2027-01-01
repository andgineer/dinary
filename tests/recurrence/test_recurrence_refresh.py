import asyncio
import contextlib
import json
import logging
import os
import subprocess
import sys
import time
from datetime import date, timedelta
from unittest.mock import patch

import pytest
from _recurrence_ledger import (
    add_categories,
    days_ago,
    execute,
    published,
    query,
    scan,
    spend,
)

from dinary.background.recurrence import compute, signal, task
from dinary.background.recurrence.compute import (
    Inputs,
    load_inputs,
    wanted_labels,
)
from dinary.background.recurrence.signal import refresh_signal, request_refresh
from dinary.background.recurrence.task import recurrence_refresh_task
from dinary.config import settings
from dinary.db import storage
from dinary.db.recurrence_rules import insert_rule, list_rules
from dinary.local_day import local_today
from dinary.recurrence.evidence import DescriptionKey
from dinary.recurrence.matching import MatchRange
from dinary.recurrence.rules import Rule, RuleKind, Schedule


@pytest.fixture(autouse=True)
def ledger(db, monkeypatch):
    monkeypatch.setattr(settings, "recurrence_refresh_enabled", True)
    monkeypatch.setattr(task, "_COALESCE_SEC", 0.01)
    add_categories()


def fake_result(**fields):
    defaults = {
        "screen": {"marker": 1},
        "links": [],
        "hidden_links": [],
        "wanted_labels": [],
    }
    return defaults | fields


async def until(condition, seconds=20):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        await asyncio.sleep(0.01)


@contextlib.asynccontextmanager
async def running_task():
    background = asyncio.create_task(recurrence_refresh_task())
    try:
        yield
    finally:
        background.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await background


def count_runs(monkeypatch, runs, *, hold=None):
    lock = asyncio.Lock()

    async def run_compute(today):
        assert not lock.locked()
        async with lock:
            runs.append(today)
            if hold:
                await hold.wait()
        return fake_result()

    monkeypatch.setattr(task, "run_compute", run_compute)


def test_startup_publishes_a_result_from_the_real_process():
    for months_back in range(5):
        spend(days_ago(30 * months_back + 1), 3600)

    async def go():
        async with running_task():
            await until(lambda: published() and not refresh_signal.is_pending)

    asyncio.run(go())
    (row,) = published()["payments"] + published()["worth_checking"]
    assert row["category"] == "internet"


def test_result_can_be_rebuilt_after_it_was_lost():
    spend(days_ago(1))
    asyncio.run(task.refresh(local_today()))
    first = published()
    execute("DELETE FROM recurrence_results")
    asyncio.run(task.refresh(local_today()))
    assert published() == first


def test_concurrent_requests_share_one_following_refresh(monkeypatch):
    runs = []

    async def go():
        hold = asyncio.Event()
        count_runs(monkeypatch, runs, hold=hold)
        async with running_task():
            await until(lambda: len(runs) == 1)
            await asyncio.gather(*(asyncio.to_thread(request_refresh) for _ in range(20)))
            assert refresh_signal.is_pending
            hold.set()
            await until(lambda: len(runs) == 2 and not refresh_signal.is_pending)
            await asyncio.sleep(0.1)

    asyncio.run(go())
    assert len(runs) == 2


def test_a_new_local_day_triggers_a_refresh(monkeypatch):
    runs = []
    count_runs(monkeypatch, runs)
    today = local_today()
    monkeypatch.setattr(task, "_LONGEST_WAIT_SEC", 0.02)

    async def go():
        async with running_task():
            await until(lambda: runs and not refresh_signal.is_pending)
            await asyncio.sleep(0.1)
            assert len(runs) == 1
            monkeypatch.setattr(task, "local_today", lambda: today + timedelta(days=1))
            await until(lambda: len(runs) == 2)

    asyncio.run(go())


def test_a_failed_refresh_keeps_the_last_result_and_is_retried(monkeypatch):
    asyncio.run(task.refresh(local_today()))
    before = query("SELECT * FROM recurrence_results")
    monkeypatch.setattr(task, "_RETRY_DELAYS_SEC", (0.05,))
    attempts = []

    async def run_compute(today):
        attempts.append(today)
        if len(attempts) < 3:
            raise task.RefreshError("broken")
        return fake_result()

    monkeypatch.setattr(task, "run_compute", run_compute)

    async def go():
        async with running_task():
            await until(lambda: len(attempts) == 1 and refresh_signal.is_failing)
            assert refresh_signal.is_pending
            assert query("SELECT * FROM recurrence_results") == before
            await until(lambda: not refresh_signal.is_failing)

    asyncio.run(go())
    assert published() == {"marker": 1}


def test_a_crashing_process_is_reported(monkeypatch):
    crash = (sys.executable, "-c", "raise SystemExit(3)")
    monkeypatch.setattr(task, "COMPUTE_COMMAND", crash)
    with pytest.raises(task.RefreshError):
        asyncio.run(task.run_compute(local_today()))


def test_publishing_is_atomic(monkeypatch):
    asyncio.run(task.refresh(local_today()))
    before = published()
    with (
        patch.object(task, "replace_wanted", side_effect=RuntimeError),
        pytest.raises(RuntimeError),
    ):
        task.publish(fake_result(), local_today())
    assert published() == before


@pytest.mark.skipif(sys.platform == "win32", reason="process groups are POSIX-only")
def test_shutdown_stops_the_process_and_its_children(monkeypatch, tmp_path):
    pids = tmp_path / "pids"
    code = (
        "import os, subprocess, sys, time;"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
        f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{child.pid}}.');"
        "time.sleep(60)"
    )
    monkeypatch.setattr(task, "COMPUTE_COMMAND", (sys.executable, "-c", code))

    async def go():
        async with running_task():
            await until(lambda: pids.exists() and pids.read_text().endswith("."))
        assert not refresh_signal.is_attached

    started = time.monotonic()
    asyncio.run(go())
    assert time.monotonic() - started < 30
    for pid in pids.read_text().rstrip(".").split():
        deadline = time.monotonic() + 10
        with pytest.raises(ProcessLookupError):
            while time.monotonic() < deadline:
                os.kill(int(pid), 0)
                time.sleep(0.02)


def test_unlabelled_items_comments_and_unnamed_categories_are_queued():
    scan(days_ago(1), "Milk 1L")
    scan(days_ago(3), "Milk 1L")
    spend(days_ago(2), comment="Bread", category="groceries")
    spend(days_ago(2), category="groceries")
    inputs = load_inputs(str(storage.DB_PATH), task.ZoneInfo("Europe/Belgrade"), local_today())
    milk, bread = DescriptionKey("milk", "groceries"), DescriptionKey("bread", "groceries")
    groceries = DescriptionKey("", "groceries")
    assert wanted_labels(inputs) == {milk: 2, bread: 1, groceries: 1}
    asyncio.run(task.refresh(local_today()))
    assert query("SELECT name, priority FROM recurrence_labels ORDER BY name") == [
        ("", 1),
        ("bread", 1),
        ("milk", 2),
    ]


def test_deleted_items_leave_the_queue_but_answers_stay():
    scan(days_ago(1), "Milk")
    scan(days_ago(1), "Bread")
    asyncio.run(task.refresh(local_today()))
    execute(
        "UPDATE recurrence_labels SET product_group = 'bread', type = 'supply' WHERE name = 'bread'"
    )
    execute("DELETE FROM receipt_items")
    execute("DELETE FROM expenses")
    asyncio.run(task.refresh(local_today()))
    assert query("SELECT name FROM recurrence_labels") == [("bread",)]


def make_rule(expense, key, name=""):
    rule = Rule(
        0,
        "My milk",
        Schedule(RuleKind.INTERVAL, interval_days=7),
        days_ago(20),
        key,
        name,
        "groceries",
        expense,
        MatchRange(),
        expense_ids=(expense,),
    )
    with storage.connection() as con:
        return insert_rule(con, rule, "client", "{}").rule.id


def test_rules_follow_regrouping_retraining_and_category_edits():
    first = scan(days_ago(16), "Milk")
    scan(days_ago(9), "Milk")
    make_rule(first, "name:groceries:milk", "milk")
    asyncio.run(task.refresh(local_today()))
    execute("UPDATE recurrence_labels SET product_group = 'dairy', type = 'supply'")
    # The source disappears at the same time as the group changes its key.
    execute("DELETE FROM receipt_items WHERE expense_id = ?", first)
    execute("DELETE FROM expenses WHERE id = ?", first)
    asyncio.run(task.refresh(local_today()))
    with storage.connection() as con:
        (stored,) = list_rules(con)
    assert (stored.rule.group_key, stored.rule.source_expense_id) == ("product:group:1:dairy", None)
    assert stored.revision == 1

    execute("UPDATE expenses SET category_id = 3")
    asyncio.run(task.refresh(local_today()))
    with storage.connection() as con:
        (stored,) = list_rules(con)
    assert stored.rule.group_key == "name:fruit:milk"
    assert published()["rule_states"][str(stored.rule.id)]["status"] == "due"


def test_requests_without_a_running_task_are_harmless():
    request_refresh()
    assert not signal.refresh_signal.is_pending


def test_a_disabled_task_does_nothing(monkeypatch):
    monkeypatch.setattr(settings, "recurrence_refresh_enabled", False)
    asyncio.run(recurrence_refresh_task())
    assert published() is None


_STRESS = """
import asyncio, random, sys, threading, time
from dinary.background.recurrence import signal, task
from dinary.config import settings

settings.recurrence_refresh_enabled = True
task._COALESCE_SEC = 0.005
runs = []


async def refresh(today):
    runs.append(today)
    await asyncio.sleep(random.random() * 0.01)


task.refresh = refresh


def handler():
    time.sleep(random.random() * 0.003)
    signal.request_refresh()


async def main():
    background = asyncio.create_task(task.recurrence_refresh_task())
    started = time.monotonic()
    while time.monotonic() - started < 3:
        await asyncio.gather(*(asyncio.to_thread(handler) for _ in range(random.randint(1, 4))))
        spin = time.perf_counter()
        while time.perf_counter() - spin < 0.001:
            pass
        await asyncio.sleep(random.random() * 0.01)
    for _ in range(200):
        if not signal.refresh_signal.is_pending:
            break
        await asyncio.sleep(0.01)
    assert not signal.refresh_signal.is_pending
    background.cancel()
    print(len(runs))


asyncio.run(main())
"""


def test_requests_from_threads_never_freeze_the_loop():
    # A frozen loop never finishes, so the process itself is the watchdog.
    for _ in range(3):
        done = subprocess.run(
            [sys.executable, "-c", _STRESS], capture_output=True, text=True, timeout=30, check=True
        )
        assert int(done.stdout) > 10


def test_a_request_during_a_refresh_is_not_lost():
    async def go():
        refresh_signal.attach()
        try:
            with refresh_signal.refreshing():
                await asyncio.to_thread(request_refresh)
            assert refresh_signal.is_pending
            await refresh_signal.wait(1)
            with refresh_signal.refreshing():
                pass
            assert not refresh_signal.is_pending
            # A wake-up left from a request already covered costs one pass, never a spin.
            started = time.monotonic()
            await refresh_signal.wait(0.2)
            assert time.monotonic() - started >= 0.15
        finally:
            refresh_signal.detach()

    asyncio.run(go())


def test_a_refresh_that_ends_after_midnight_runs_again_for_the_new_day(monkeypatch):
    days = [date(2026, 12, 15)]
    runs = []

    async def refresh(today):
        runs.append(today)
        days[0] = date(2026, 12, 16)

    monkeypatch.setattr(task, "local_today", lambda: days[0])
    monkeypatch.setattr(task, "refresh", refresh)
    monkeypatch.setattr(task, "_seconds_until_tomorrow", lambda: 86000.0)

    async def go():
        async with running_task():
            await until(lambda: len(runs) == 2, seconds=5)

    asyncio.run(go())
    assert runs == [date(2026, 12, 15), date(2026, 12, 16)]


def test_the_process_messages_are_logged_only_on_failure(monkeypatch, caplog):
    talk = "import sys; sys.stderr.write('chatter'); print('{}'); raise SystemExit(CODE)"
    caplog.set_level(logging.WARNING)
    monkeypatch.setattr(task, "COMPUTE_COMMAND", (sys.executable, "-c", talk.replace("CODE", "0")))
    assert asyncio.run(task.run_compute(local_today())) == {}
    assert "chatter" not in caplog.text
    monkeypatch.setattr(task, "COMPUTE_COMMAND", (sys.executable, "-c", talk.replace("CODE", "4")))
    with pytest.raises(task.RefreshError, match="chatter"):
        asyncio.run(task.run_compute(local_today()))


def test_a_rule_that_cannot_be_evaluated_is_left_out(caplog):
    good = make_rule(scan(days_ago(3), "Milk"), "name:groceries:milk", "milk")
    broken = Rule(
        good + 1,
        "Broken",
        Schedule(RuleKind.CALENDAR, day=31),
        date(9999, 12, 31),
        "category:internet",
    )
    loaded = load_inputs(str(storage.DB_PATH), task.ZoneInfo("Europe/Belgrade"), local_today())
    inputs = Inputs(
        loaded.purchases,
        loaded.hints,
        (*loaded.rules, broken),
        {good: 1, broken.id: 1},
    )
    alone = Inputs(loaded.purchases, loaded.hints, (broken,), {broken.id: 1})
    assert compute.compute(alone, local_today())["screen"]["rule_states"] == {}
    screen = compute.compute(inputs, local_today())["screen"]
    assert list(screen["rule_states"]) == [str(good)]
    assert f"[{broken.id}]" in caplog.text


def test_the_process_gives_way_to_requests(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "nice", lambda step: calls.append(("nice", step)), raising=False)
    monkeypatch.setattr(compute, "load_inputs", lambda *args: calls.append("load"))
    monkeypatch.setattr(compute, "compute", lambda *args, **kwargs: {"ok": 1})
    arguments = ["compute", "--database", "x", "--timezone", "UTC", "--today", "2026-12-15"]
    monkeypatch.setattr(sys, "argv", arguments)
    compute.main()
    assert calls == [("nice", 10), "load"]
    assert json.loads(capsys.readouterr().out) == {"ok": 1}


def test_the_process_runs_without_niceness_on_windows(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(os, "nice", lambda step: calls.append(("nice", step)), raising=False)
    monkeypatch.setattr(compute, "load_inputs", lambda *args: calls.append("load"))
    monkeypatch.setattr(compute, "compute", lambda *args, **kwargs: {"ok": 1})
    arguments = ["compute", "--database", "x", "--timezone", "UTC", "--today", "2026-12-15"]
    monkeypatch.setattr(sys, "argv", arguments)
    compute.main()
    assert calls == ["load"]


class _Running:
    pid = 4321
    returncode = None

    def __init__(self):
        self.killed = False

    def kill(self):
        self.killed = True


@pytest.mark.skipif(sys.platform == "win32", reason="process groups are POSIX-only")
def test_a_stuck_refresh_is_killed_with_its_children(monkeypatch):
    groups = []
    monkeypatch.setattr(os, "killpg", lambda pid, sig: groups.append(pid))
    process = _Running()
    task._kill_group(process)
    assert groups == [4321]
    assert not process.killed


def test_a_stuck_refresh_is_killed_on_windows(monkeypatch):
    groups = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(os, "killpg", lambda pid, sig: groups.append(pid), raising=False)
    process = _Running()
    task._kill_group(process)
    assert groups == []
    assert process.killed


def test_links_stay_while_no_entry_of_the_group_matches():
    rule = Rule(
        1,
        "Water",
        Schedule(RuleKind.INTERVAL, interval_days=7),
        date(2026, 12, 1),
        "name:groceries:water",
        match=MatchRange("EUR"),
        expense_ids=(5, 6),
    )
    scan(days_ago(2), "Water")
    loaded = load_inputs(str(storage.DB_PATH), task.ZoneInfo("Europe/Belgrade"), local_today())
    groups = compute.group_evidence([purchase.evidence for purchase in loaded.purchases], {})
    (relinked,) = compute.relink([rule], groups)
    assert relinked.expense_ids == (5, 6)
