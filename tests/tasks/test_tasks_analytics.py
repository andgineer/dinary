"""Tests for ``inv analytics``: LLM key export and the start of the dashboard."""

import importlib

import allure
import pytest

from dinary.analytics_chat import key_ref
from dinary_analytics import launcher
from tasks.analytics import _llm_api_keys

# ``tasks.analytics`` the attribute is the Invoke Task named "analytics", so the
# module itself has to come from the import system for monkeypatching.
analytics_module = importlib.import_module("tasks.analytics")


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


@allure.epic("Analytics")
@allure.feature("Analytics dashboard")
@pytest.mark.parametrize("exit_code", [0, 3])
def test_it_starts_the_dashboard_with_the_key_and_passes_the_exit_code(
    tmp_path, monkeypatch, exit_code
):
    ref = key_ref()
    _write_env(tmp_path, monkeypatch, f"{ref}=from-file\n")
    started = []

    def run(port, env):
        started.append((port, env))
        return exit_code

    monkeypatch.setattr(launcher, "run", run)
    if exit_code:
        with pytest.raises(SystemExit) as exited:
            analytics_module.analytics.body(None, port=2800)
        assert exited.value.code == exit_code
    else:
        analytics_module.analytics.body(None, port=2800)

    assert started == [(2800, {ref: "from-file"})]
