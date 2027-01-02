"""Tests for ``inv analytics``: dinary-ai readiness check and LLM key export."""

import importlib
import time
import urllib.error
import urllib.request
from unittest.mock import MagicMock

import allure
import pytest

from dinary.analytics_chat import key_ref
from dinary_analytics.paths import MCP_PORT
from tasks.analytics import _ensure_dinary_ai, _llm_api_keys

# ``tasks.analytics`` the attribute is the Invoke Task named "analytics", so the
# module itself has to come from the import system for monkeypatching.
analytics_module = importlib.import_module("tasks.analytics")


class _FakeContext:
    """Minimal stand-in for an Invoke ``Context`` that records commands."""

    def __init__(self) -> None:
        self.commands: list[str] = []

    def run(self, cmd, **_kwargs):
        self.commands.append(cmd)
        return MagicMock(ok=True, failed=False, stdout="")


@allure.epic("Analytics")
@allure.feature("Analytics dashboard")
def test_ensure_dinary_ai_already_running(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_a, **_k: MagicMock())
    ctx = _FakeContext()

    _ensure_dinary_ai(ctx)

    assert ctx.commands == []


@allure.epic("Analytics")
@allure.feature("Analytics dashboard")
def test_ensure_dinary_ai_runs_setup_then_succeeds(monkeypatch):
    attempts = {"n": 0}

    def fake_urlopen(*_a, **_k):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise urllib.error.URLError("connection refused")
        return MagicMock()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    ctx = _FakeContext()

    _ensure_dinary_ai(ctx)

    assert ctx.commands == ["uv run inv setup-dinary-ai"]


@allure.epic("Analytics")
@allure.feature("Analytics dashboard")
def test_ensure_dinary_ai_gives_up_after_timeout(monkeypatch):
    def raising_urlopen(*_a, **_k):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", raising_urlopen)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    ctx = _FakeContext()

    with pytest.raises(SystemExit, match=f"dinary-ai did not start on port {MCP_PORT}"):
        _ensure_dinary_ai(ctx)

    assert ctx.commands == ["uv run inv setup-dinary-ai"]


def _write_env(tmp_path, monkeypatch, env_text: str):
    env_path = tmp_path / "deploy.env"
    env_path.write_text(env_text)
    monkeypatch.setattr(analytics_module, "LOCAL_ENV_PATH", str(env_path))
    monkeypatch.delenv(key_ref(), raising=False)
    monkeypatch.chdir(tmp_path)


@allure.epic("Analytics")
@allure.feature("Analytics dashboard")
def test_llm_api_keys_exports_the_key_under_its_own_name(tmp_path, monkeypatch):
    ref = key_ref()
    _write_env(tmp_path, monkeypatch, f"GROQ_API_KEY=free\n{ref}=paid\n")

    assert _llm_api_keys() == {ref: "paid"}


@allure.epic("Analytics")
@allure.feature("Analytics dashboard")
@pytest.mark.parametrize("exported", [None, "  "])
def test_a_missing_local_key_leaves_the_chat_to_the_server_key(
    tmp_path, monkeypatch, capsys, exported
):
    _write_env(tmp_path, monkeypatch, "GROQ_API_KEY=free\n")
    if exported is not None:
        monkeypatch.setenv(key_ref(), exported)

    assert _llm_api_keys() == {}
    printed = capsys.readouterr().out
    assert "will ask the server" in printed
    assert "Warning" not in printed


@allure.epic("Analytics")
@allure.feature("Analytics dashboard")
@pytest.mark.parametrize("line", ["", "=", '="   "'])
def test_a_key_exported_in_the_shell_passes_through_silently(tmp_path, monkeypatch, capsys, line):
    _write_env(tmp_path, monkeypatch, f"{key_ref()}{line}\n" if line else "")
    monkeypatch.setenv(key_ref(), "from-shell")

    assert _llm_api_keys() == {}
    assert capsys.readouterr().out == ""


@allure.epic("Analytics")
@allure.feature("Analytics dashboard")
def test_the_env_file_key_replaces_one_exported_in_the_shell(tmp_path, monkeypatch):
    ref = key_ref()
    _write_env(tmp_path, monkeypatch, f"{ref}=from-file\n")
    monkeypatch.setenv(ref, "from-shell")

    assert _llm_api_keys()[ref] == "from-file"
