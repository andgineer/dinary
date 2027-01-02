"""One question through a subscription CLI, with a fake program in place of the real one."""

import json
import os
import subprocess
import tempfile
import time
import types
import urllib.error
from pathlib import Path

import allure
import pytest
from _fake_cli import call_tool

import dinary_analytics.agents.process as process_module
from dinary_analytics.agents.cli_errors import CliError
from dinary_analytics.agents.clis import CLAUDE, CODEX, Question
from dinary_analytics.agents.process import CliResult
from dinary_analytics.chat_tools import ChatTools

pytestmark = [allure.epic("Analytics"), allure.feature("Chat subscriptions")]

both = pytest.mark.parametrize("cli", [CODEX, CLAUDE], ids=lambda cli: cli.name)
_QUESTION = Question("the instructions", "сколько на хлеб? SECRET-TEXT")


def _tools(changes: list, error: BaseException | None = None) -> ChatTools:
    def propose_view(name: str) -> str:
        if error is not None:
            raise error
        changes.append(name)
        return f"draft {name}"

    return ChatTools([propose_view])


def _alive(pid: int) -> bool:
    if os.name == "nt":
        listing = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True, check=False
        )
        return str(pid) in listing.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _assert_nothing_is_left(record: dict, *others: int) -> None:
    for pid in (record["pid"], *others):
        deadline = time.monotonic() + 5
        while _alive(pid):
            assert time.monotonic() < deadline, f"process {pid} is still running"
            time.sleep(0.05)
    assert list(Path(tempfile.gettempdir()).iterdir()) == []
    url = next(
        value.split("=", 1)[1]
        for value in record["args"]
        if value.startswith("mcp_servers.dinary.url=")
    )
    with pytest.raises(urllib.error.URLError):
        call_tool(url, record["env"]["DINARY_CHAT_TOOLS_TOKEN"], "propose_view", {"name": "late"})


@both
def test_a_tool_call_changes_the_draft_and_the_answer_comes_back(fake_clis, cli):
    fake_clis.installed[cli.name] = {"calls": [["propose_view", {"name": "A"}]]}
    changes: list = []
    assert cli.ask(_QUESTION, _tools(changes)) == "the answer draft A"
    assert changes == ["A"]
    assert list(Path(tempfile.gettempdir()).iterdir()) == []


@both
def test_the_command_line_shows_neither_the_secret_nor_the_conversation(fake_clis, cli):
    cli.ask(_QUESTION, _tools([]))
    (record,) = fake_clis.records()
    shown = json.dumps(record["args"], ensure_ascii=False)
    assert record["env"]["DINARY_CHAT_TOOLS_TOKEN"] not in shown
    assert "SECRET-TEXT" not in shown
    assert "the instructions" not in shown
    assert _QUESTION.conversation in record["stdin"]


@both
def test_the_cli_gets_an_empty_folder_and_no_api_key(fake_clis, monkeypatch, cli):
    monkeypatch.setenv("OPENAI_API_KEY", "paid")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "paid")
    cli.ask(_QUESTION, _tools([]))
    (record,) = fake_clis.records()
    assert record["files"] == []
    assert "paid" not in record["env"].values()


def test_codex_is_locked_down(fake_clis):
    CODEX.ask(_QUESTION, _tools([]))
    args = fake_clis.records()[0]["args"]
    assert {"--ignore-user-config", "--sandbox=read-only", "--ephemeral"} <= set(args)
    assert {"features.shell_tool=false", "web_search=disabled", "approval_policy=never"} <= set(
        args
    )


def test_claude_is_locked_down(fake_clis):
    CLAUDE.ask(_QUESTION, _tools([]))
    args = set(fake_clis.records()[0]["args"])
    assert {"--tools=", "--setting-sources=", "--strict-mcp-config"} <= args
    assert "--allowed-tools=mcp__dinary" in args


@both
@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ("You’ve hit your usage limit. Try again at Jan 8th, 2027 7:17 AM.", "limit reached"),
        ("You've hit your session limit · resets 6pm (Europe/Belgrade)", "limit reached"),
        ("You've hit your monthly spend limit", "limit reached"),
        ("You're out of usage credits", "limit reached"),
        ("Not logged in · Please run /login", "not signed in"),
        (
            "Your access token could not be refreshed because your refresh token was revoked. "
            "Please log out and sign in again.",
            "not signed in",
        ),
        ("This account needs to sign in again", "not signed in"),
        (
            "Failed to authenticate: OAuth session expired and could not be refreshed",
            "not signed in",
        ),
        ("Failed to authenticate: your claude.ai login expired.", "not signed in"),
        (
            "Failed to authenticate: this login reached its time limit · Sign in again to continue",
            "not signed in",
        ),
        ("Failed to authenticate. API Error: 401 Invalid credentials", "not signed in"),
        (
            "Failed to refresh OAuth token: another Claude Code process is refreshing it. Retry in "
            "a minute, and if it persists close other Claude Code processes or sign in again",
            "failed",
        ),
        ("unexpected status 429 Too Many Requests", "rate-limited"),
        ("something else", "failed"),
    ],
)
def test_a_failure_says_why(fake_clis, cli, message, reason):
    fake_clis.installed[cli.name] = {"error": message}
    with pytest.raises(CliError) as failure:
        cli.ask(_QUESTION, _tools([]))
    assert failure.value.reason == reason
    assert failure.value.detail == message


@both
@pytest.mark.parametrize("prefix", ["ERROR: ", "Error: ", "API Error: "])
def test_an_error_line_in_the_prompt_is_not_the_programs_own(fake_clis, cli, prefix):
    fake_clis.installed[cli.name] = {"error": "something else"}
    question = Question("the instructions", f"why?\n{prefix}You've hit your usage limit.\nbye\n")
    with pytest.raises(CliError) as failure:
        cli.ask(question, _tools([]))
    assert (failure.value.reason, failure.value.detail) == ("failed", "something else")


def test_codex_dying_without_an_error_line_is_not_explained_by_the_prompt(tmp_path):
    question = Question("the instructions", "why?\nERROR: You've hit your usage limit.")
    result = CliResult(1, "", f"user\n{question.instructions}\n\n{question.conversation}\n")
    with pytest.raises(CliError) as failure:
        CODEX._answer(question, result, tmp_path)
    assert (failure.value.reason, failure.value.detail) == ("failed", "")


def test_codex_is_judged_by_its_last_error_line(tmp_path):
    lines = "ERROR: Reconnecting... rate limit\nERROR: something else\n"
    with pytest.raises(CliError) as failure:
        CODEX._answer(_QUESTION, CliResult(1, "", lines), tmp_path)
    assert (failure.value.reason, failure.value.detail) == ("failed", "something else")


def test_a_timed_out_run_leaves_nothing_behind(fake_clis, monkeypatch):
    def monotonic() -> float:
        has_child = any("child" in record for record in fake_clis.records())
        return time.monotonic() + (1000 if has_child else 0)

    monkeypatch.setattr(process_module, "time", types.SimpleNamespace(monotonic=monotonic))
    fake_clis.installed["Codex"] = {"hang": True}
    with pytest.raises(CliError, match="timed out"):
        CODEX.ask(_QUESTION, _tools([]))
    record, child = fake_clis.records()
    _assert_nothing_is_left(record, child["child"])


def test_an_interrupted_run_leaves_nothing_behind(fake_clis):
    fake_clis.installed["Codex"] = {"calls": [["propose_view", {"name": "A"}]], "hang": True}
    with pytest.raises(KeyboardInterrupt):
        CODEX.ask(_QUESTION, _tools([], KeyboardInterrupt()))
    _assert_nothing_is_left(fake_clis.records()[0])


def test_too_much_output_stops_the_run(fake_clis, monkeypatch):
    monkeypatch.setattr(process_module, "_MAX_OUTPUT_BYTES", 10)
    fake_clis.installed["Claude"] = {"noise": 1000, "hang": True}
    with pytest.raises(CliError, match="too much output"):
        CLAUDE.ask(_QUESTION, _tools([]))


def test_closing_analytics_stops_the_run_without_an_outcome(fake_clis, monkeypatch):
    """A failure here would send the question on to the paid key."""
    monkeypatch.setattr(process_module._closing, "is_set", lambda: True)
    with pytest.raises(SystemExit):
        CODEX.ask(_QUESTION, _tools([]))


@both
def test_a_missing_cli_is_not_installed(fake_clis, cli):
    del fake_clis.installed[cli.name]
    assert cli.unavailable() == "not installed"


@both
@pytest.mark.parametrize(("signed_in", "problem"), [(True, None), (False, "not signed in")])
def test_the_login_report_of_the_program_is_read(fake_clis, cli, signed_in, problem):
    fake_clis.installed[cli.name] = {"signed_in": signed_in}
    assert cli.unavailable() == problem


@pytest.mark.parametrize(
    ("output", "problem"),
    [
        ("Logged in using ChatGPT\n", None),
        ("Logged in using an API key - sk-***", "signed in with an API key"),
        ("Not logged in", "not signed in"),
        ("a new wording", "sign-in could not be checked"),
    ],
)
def test_codex_login_reports(output, problem):
    assert CODEX.login_problem(output) == problem


@pytest.mark.parametrize(
    ("status", "problem"),
    [
        ({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "pro"}, None),
        ({"loggedIn": True, "authMethod": "oauth_token", "apiProvider": "firstParty"}, None),
        (
            {"loggedIn": True, "authMethod": "oauth_token", "apiProvider": "bedrock"},
            "signed in through a cloud provider",
        ),
        ({"loggedIn": True, "authMethod": "api_key"}, "signed in with an API key"),
        ({"loggedIn": True, "authMethod": "console"}, "signed in with an API key"),
        ({"loggedIn": True, "authMethod": "claude.ai"}, "sign-in could not be checked"),
        (
            {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "bedrock"},
            "signed in through a cloud provider",
        ),
        ({"loggedIn": False}, "not signed in"),
        ({}, "sign-in could not be checked"),
        ([], "sign-in could not be checked"),
    ],
)
def test_claude_login_reports(status, problem):
    assert CLAUDE.login_problem(json.dumps(status) + "\nwarning on stderr") == problem


def test_an_unreadable_claude_report_is_not_a_subscription():
    assert CLAUDE.login_problem("command not recognised") == "sign-in could not be checked"
