"""The dinary-ai background service: a launchd agent on macOS, a scheduled task on Windows."""

import getpass
import html
import http.client
import os
import plistlib
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from dinary.app_data import app_data_dir
from dinary_analytics.paths import MCP_PORT

LABEL = "dev.dinary.ai"
TASK_NAME = "dinary-ai"

_HEALTH_URL = f"http://127.0.0.1:{MCP_PORT}/health"
_POLL_SECONDS = 0.5
# launchd kills a service that ignores its stop signal after 20 seconds.
_STOP_TIMEOUT_SECONDS = 30


class ServiceError(Exception):
    """The service could not be started, stopped or removed."""


def service_command() -> list[str]:
    return [sys.executable, "-m", "dinary_analytics.ai_service", "--port", str(MCP_PORT)]


def working_dir() -> Path:
    folder = app_data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def answers() -> bool:
    try:
        with urllib.request.urlopen(_HEALTH_URL, timeout=2):  # noqa: S310
            return True
    except (OSError, http.client.HTTPException):
        return False


def _run(*command: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise ServiceError(f"{command[0]} did not start: {exc}") from exc


def _run_checked(*command: str) -> None:
    result = _run(*command)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise ServiceError(f"`{' '.join(command)}` failed: {detail}")


def _wait_until_stopped(still_running: Callable[[], bool]) -> None:
    """Without this the old process would pass for the new one."""
    deadline = time.monotonic() + _STOP_TIMEOUT_SECONDS
    while still_running():
        if time.monotonic() >= deadline:
            raise ServiceError(
                f"dinary-ai did not stop, or another program answers on port {MCP_PORT}. "
                "Stop that program and try again.",
            )
        time.sleep(_POLL_SECONDS)


class _LaunchAgent:
    def __init__(self) -> None:
        self._plist = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        self._target = f"gui/{os.getuid()}/{LABEL}"

    def _definition(self) -> bytes:
        return plistlib.dumps(
            {
                "Label": LABEL,
                "ProgramArguments": service_command(),
                "WorkingDirectory": str(working_dir()),
                "KeepAlive": True,
                "RunAtLoad": True,
            },
        )

    def _still_running(self) -> bool:
        return answers() or _run("launchctl", "print", self._target).returncode == 0

    def _load(self) -> None:
        _run_checked("launchctl", "load", str(self._plist))

    def ensure_running(self) -> None:
        definition = self._definition()
        if not self._plist.exists() or self._plist.read_bytes() != definition:
            self.stop()
            self._plist.parent.mkdir(parents=True, exist_ok=True)
            self._plist.write_bytes(definition)
            self._load()
        elif not answers() and _run("launchctl", "kickstart", "-k", self._target).returncode:
            self._load()

    def stop(self) -> None:
        if self._plist.exists():
            _run("launchctl", "unload", str(self._plist))
            _wait_until_stopped(self._still_running)

    def uninstall(self) -> bool:
        if not self._plist.exists():
            return False
        self.stop()
        self._plist.unlink()
        return True


def _windows_user() -> str:
    domain, user = os.environ.get("USERDOMAIN"), getpass.getuser()
    return f"{domain}\\{user}" if domain else user


class _ScheduledTask:
    def __init__(self) -> None:
        # Task Scheduler rewrites the XML it is given, so the original is kept to compare with.
        self._registered = app_data_dir() / "dinary-ai-task.xml"

    def _definition(self) -> str:
        command, *arguments = service_command()
        return (
            '<?xml version="1.0" encoding="UTF-16"?>\n'
            '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
            "  <Triggers>\n"
            "    <LogonTrigger>\n"
            "      <Enabled>true</Enabled>\n"
            # Only an administrator may register a trigger for every user's logon.
            f"      <UserId>{html.escape(_windows_user())}</UserId>\n"
            "    </LogonTrigger>\n"
            "  </Triggers>\n"
            "  <Settings>\n"
            # By default a task never starts on battery and is ended after three days.
            "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n"
            "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n"
            "    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>\n"
            "    <RestartOnFailure>\n"
            "      <Interval>PT1M</Interval>\n"
            "      <Count>3</Count>\n"
            "    </RestartOnFailure>\n"
            "  </Settings>\n"
            '  <Actions Context="Author">\n'
            "    <Exec>\n"
            f"      <Command>{html.escape(command)}</Command>\n"
            f"      <Arguments>{html.escape(subprocess.list2cmdline(arguments))}</Arguments>\n"
            f"      <WorkingDirectory>{html.escape(str(working_dir()))}</WorkingDirectory>\n"
            "    </Exec>\n"
            "  </Actions>\n"
            "</Task>\n"
        )

    def _exists(self) -> bool:
        return _run("schtasks", "/query", "/tn", TASK_NAME).returncode == 0

    def _is_registered(self, definition: str) -> bool:
        return (
            self._registered.exists()
            and self._registered.read_text(encoding="utf-8") == definition
            and self._exists()
        )

    def _register(self, definition: str) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "task.xml"
            path.write_text(definition, encoding="utf-16")
            _run_checked("schtasks", "/create", "/tn", TASK_NAME, "/xml", str(path), "/f")
        self._registered.write_text(definition, encoding="utf-8")

    def ensure_running(self) -> None:
        definition = self._definition()
        if not self._is_registered(definition):
            self.stop()
            self._register(definition)
        elif answers():
            return
        else:
            _run("schtasks", "/end", "/tn", TASK_NAME)
        _run_checked("schtasks", "/run", "/tn", TASK_NAME)

    def stop(self) -> None:
        if self._exists():
            # Fails when the task is not running.
            _run("schtasks", "/end", "/tn", TASK_NAME)
            _wait_until_stopped(answers)

    def uninstall(self) -> bool:
        installed = self._exists()
        if installed:
            self.stop()
            _run_checked("schtasks", "/delete", "/tn", TASK_NAME, "/f")
        self._registered.unlink(missing_ok=True)
        return installed


def _platform_service() -> _LaunchAgent | _ScheduledTask | None:
    if sys.platform == "darwin":
        return _LaunchAgent()
    if sys.platform == "win32":
        return _ScheduledTask()
    return None


def is_supported() -> bool:
    return sys.platform in ("darwin", "win32")


def ensure_running() -> None:
    """Start the service from this copy of dinary, replacing one that runs another copy."""
    service = _platform_service()
    if service is None:
        raise ServiceError(f"the dinary-ai service is not supported on {sys.platform}")
    service.ensure_running()


def stop() -> None:
    """Stop the service until the next ``ensure_running`` or login."""
    service = _platform_service()
    if service is not None:
        service.stop()


def uninstall() -> bool:
    """Stop and remove the service; False when there is none."""
    service = _platform_service()
    return service.uninstall() if service is not None else False
