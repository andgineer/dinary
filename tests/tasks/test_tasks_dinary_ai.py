"""Tests for the inv tasks over the dinary-ai service."""

import allure
import pytest

from dinary_analytics import service
from tasks import dinary_ai

pytestmark = [allure.epic("Analytics"), allure.feature("Dinary AI Service")]


@pytest.fixture(autouse=True)
def _no_real_service(monkeypatch):
    def touched():
        pytest.fail("touched the real service")

    monkeypatch.setattr(service, "ensure_running", touched)
    monkeypatch.setattr(service, "uninstall", touched)


def _failing():
    raise service.ServiceError("not supported on linux")


def test_setup_starts_the_service(monkeypatch):
    calls = []
    monkeypatch.setattr(service, "ensure_running", lambda: calls.append("started"))
    dinary_ai.setup_dinary_ai.body(None)
    assert calls == ["started"]


@pytest.mark.parametrize(
    ("task", "function"),
    [
        (dinary_ai.setup_dinary_ai, "ensure_running"),
        (dinary_ai.uninstall_dinary_ai, "uninstall"),
    ],
)
def test_a_failure_ends_the_task_with_its_reason(monkeypatch, task, function):
    monkeypatch.setattr(service, function, _failing)
    with pytest.raises(SystemExit, match="not supported on linux"):
        task.body(None)


@pytest.mark.parametrize(("removed", "said"), [(True, "is removed"), (False, "No dinary-ai")])
def test_uninstall_says_what_it_did(monkeypatch, capsys, removed, said):
    monkeypatch.setattr(service, "uninstall", lambda: removed)
    dinary_ai.uninstall_dinary_ai.body(None)
    assert said in capsys.readouterr().out
