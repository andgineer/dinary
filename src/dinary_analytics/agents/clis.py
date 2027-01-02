"""The subscription CLIs that can answer a chat question: Codex and Claude."""

import abc
import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from dinary_analytics.agents.cli_errors import NOT_SIGNED_IN, CliError, cli_error
from dinary_analytics.agents.environment import agent_env
from dinary_analytics.agents.process import CliCommand, CliResult, run_cli
from dinary_analytics.agents.tool_server import ToolServer, ToolServerError
from dinary_analytics.chat_tools import ChatTools

_LOGIN_TIMEOUT_SECONDS = 30
_ANSWER_TIMEOUT_SECONDS = 180
_TOOL_WAIT_SECONDS = 0.1
_TOKEN_VARIABLE = "DINARY_CHAT_TOOLS_TOKEN"  # noqa: S105 - a variable name
_TOOLS = "dinary"

_NOT_INSTALLED = "not installed"
_USES_API_KEY = "signed in with an API key"
_LOGIN_UNKNOWN = "sign-in could not be checked"


@dataclass(frozen=True)
class Question:
    """What the model is asked: its instructions, then the conversation ending in the question."""

    instructions: str
    conversation: str


class SubscriptionCli(abc.ABC):
    """One vendor's CLI, used only while it is signed in with a subscription."""

    name: ClassVar[str]
    command: ClassVar[str]
    login_arguments: ClassVar[tuple[str, ...]]

    @abc.abstractmethod
    def login_problem(self, output: str) -> str | None:
        """Read the CLI's login report; None means a subscription is signed in."""

    @abc.abstractmethod
    def _arguments(self, question: Question, url: str, private: Path) -> list[str]:
        """Options of one locked-down run whose only tools are those served at ``url``."""

    @abc.abstractmethod
    def _stdin(self, question: Question) -> str: ...

    @abc.abstractmethod
    def _answer(self, question: Question, result: CliResult, private: Path) -> str:
        """Return the final reply, or raise CliError."""

    def launcher(self) -> list[str]:
        """Return the start of the command line, or raise CliError without the CLI."""
        found = shutil.which(self.command)
        if found is None:
            raise CliError(_NOT_INSTALLED)
        return [found]

    def unavailable(self) -> str | None:
        """Say why this subscription cannot be used, or None when it can."""
        try:
            done = subprocess.run(  # noqa: S603
                [*self.launcher(), *self.login_arguments],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_LOGIN_TIMEOUT_SECONDS,
                env=agent_env(),
                stdin=subprocess.DEVNULL,
                check=False,
            )
        except CliError as exc:
            return exc.reason
        except (OSError, subprocess.TimeoutExpired):
            return _LOGIN_UNKNOWN
        return self.login_problem(f"{done.stdout}\n{done.stderr}")

    def ask(self, question: Question, tools: ChatTools) -> str:
        """Answer in one CLI run; the tools run on the calling thread."""
        launcher = self.launcher()
        try:
            with (
                tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder,
                ToolServer(tools) as server,
            ):
                private = Path(folder).resolve()
                empty = private / "empty"
                empty.mkdir()
                result = run_cli(
                    CliCommand(
                        arguments=[*launcher, *self._arguments(question, server.url, private)],
                        env={**agent_env(), _TOKEN_VARIABLE: server.token},
                        folder=empty,
                        stdin=self._stdin(question),
                        timeout=_ANSWER_TIMEOUT_SECONDS,
                    ),
                    serve=lambda: server.run_next(_TOOL_WAIT_SECONDS),
                )
                if result.stopped is not None:
                    raise CliError(result.stopped)
                return self._answer(question, result, private)
        except (OSError, ToolServerError) as exc:
            raise CliError("failed to start", str(exc)) from exc


class Codex(SubscriptionCli):
    name = "Codex"
    command = "codex"
    login_arguments = ("login", "status")

    _MODEL = "gpt-6.1-sol"
    # Codex ignores feature names it does not know.
    _FEATURES_OFF = (
        "apps",
        "goals",
        "hooks",
        "image_generation",
        "memories",
        "multi_agent",
        "plugins",
        "shell_snapshot",
        "shell_tool",
        "sleep_tool",
        "tool_suggest",
        "unified_exec",
        "view_image",
    )
    _ERROR_LINE = re.compile(r"^ERROR: (.*)$", re.MULTILINE)

    def login_problem(self, output: str) -> str | None:
        if "Logged in using ChatGPT" in output:
            return None
        if "api key" in output.lower():
            return _USES_API_KEY
        return NOT_SIGNED_IN if "Not logged in" in output else _LOGIN_UNKNOWN

    def _arguments(self, question: Question, url: str, private: Path) -> list[str]:  # noqa: ARG002
        # Unquoted values are read as plain strings and survive a Windows .cmd launcher.
        settings = (
            "approval_policy=never",
            "model_reasoning_effort=low",
            "project_doc_max_bytes=0",
            "web_search=disabled",
            "agents.enabled=false",
            *(f"features.{feature}=false" for feature in self._FEATURES_OFF),
            f"mcp_servers.{_TOOLS}.url={url}",
            f"mcp_servers.{_TOOLS}.bearer_token_env_var={_TOKEN_VARIABLE}",
            f"mcp_servers.{_TOOLS}.default_tools_approval_mode=approve",
            f"mcp_servers.{_TOOLS}.tool_timeout_sec={_ANSWER_TIMEOUT_SECONDS}",
        )
        return [
            "exec",
            # The user's own MCP servers are in that config; the login is not.
            "--ignore-user-config",
            "--ignore-rules",
            "--skip-git-repo-check",
            "--ephemeral",
            "--color=never",
            "--sandbox=read-only",
            f"--model={self._MODEL}",
            *(part for setting in settings for part in ("-c", setting)),
            "--output-last-message",
            str(private / "answer.txt"),
            "-",
        ]

    def _stdin(self, question: Question) -> str:
        return f"{question.instructions}\n\n{question.conversation}"

    def _answer(self, question: Question, result: CliResult, private: Path) -> str:
        if result.exit_code != 0:
            # Codex repeats the prompt before its own lines; only its last error is final.
            own_lines = result.stderr.rpartition(self._stdin(question).strip())[2]
            raise cli_error(self._ERROR_LINE.findall(own_lines)[-1:])
        answer = private / "answer.txt"
        return answer.read_text("utf-8", errors="replace").strip() if answer.is_file() else ""


class Claude(SubscriptionCli):
    name = "Claude"
    command = "claude"
    login_arguments = ("auth", "status", "--json")

    _MODEL = "claude-opus-5-5"
    _ERROR_LINE = re.compile(r"^((?:API )?Error\b.*)$", re.MULTILINE)

    def login_problem(self, output: str) -> str | None:
        try:
            status, _end = json.JSONDecoder().raw_decode(output.lstrip())
        except ValueError:
            return _LOGIN_UNKNOWN
        if not isinstance(status, dict) or "loggedIn" not in status:
            return _LOGIN_UNKNOWN
        if not status["loggedIn"]:
            return NOT_SIGNED_IN
        if status.get("apiProvider", "firstParty") != "firstParty":
            return "signed in through a cloud provider"
        method = str(status.get("authMethod") or "")
        # "oauth_token" is a login from `claude setup-token`; its report names no plan.
        if method == "oauth_token" or (method == "claude.ai" and status.get("subscriptionType")):
            return None
        return _USES_API_KEY if "key" in method.lower() or method == "console" else _LOGIN_UNKNOWN

    def _arguments(self, question: Question, url: str, private: Path) -> list[str]:
        server = {
            "type": "http",
            "url": url,
            "headers": {"Authorization": f"Bearer ${{{_TOKEN_VARIABLE}}}"},
        }
        servers = private / "servers.json"
        servers.write_text(json.dumps({"mcpServers": {_TOOLS: server}}), "utf-8")
        instructions = private / "instructions.txt"
        instructions.write_text(question.instructions, "utf-8")
        return [
            "-p",
            "--output-format=json",
            "--no-session-persistence",
            f"--model={self._MODEL}",
            "--effort=low",
            "--tools=",
            "--setting-sources=",
            "--disable-slash-commands",
            "--strict-mcp-config",
            f"--mcp-config={servers}",
            f"--allowed-tools=mcp__{_TOOLS}",
            f"--system-prompt-file={instructions}",
        ]

    def _stdin(self, question: Question) -> str:
        return question.conversation

    def _answer(self, question: Question, result: CliResult, private: Path) -> str:  # noqa: ARG002
        try:
            envelope = json.loads(result.stdout)
        except ValueError:
            envelope = None
        if not isinstance(envelope, dict):
            raise cli_error(self._ERROR_LINE.findall(f"{result.stderr}\n{result.stdout}"))
        answer = str(envelope.get("result") or "").strip()
        if result.exit_code or envelope.get("is_error") or envelope.get("subtype") != "success":
            raise cli_error([answer or str(envelope.get("subtype") or "")])
        return answer


CODEX = Codex()
CLAUDE = Claude()
