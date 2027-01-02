"""Runs one CLI to its end and leaves no process behind."""

import atexit
import contextlib
import os
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import IO

_MAX_OUTPUT_BYTES = 8 * 1024 * 1024
_STOP_GRACE_SECONDS = 2

_running: set[subprocess.Popen[bytes]] = set()
_closing = threading.Event()


class Stopped(StrEnum):
    """Why a CLI was stopped before it ended by itself."""

    TIMEOUT = "timed out"
    OUTPUT = "wrote too much output"


@dataclass(frozen=True)
class CliResult:
    exit_code: int
    stdout: str
    stderr: str
    stopped: Stopped | None = None


@dataclass(frozen=True)
class CliCommand:
    """What to start: the prompt travels on stdin, where other local users cannot read it."""

    arguments: Sequence[str]
    env: Mapping[str, str]
    folder: Path
    stdin: str
    timeout: float


def _signal_group(process: subprocess.Popen[bytes], number: int) -> None:
    with contextlib.suppress(OSError):
        os.killpg(process.pid, number)


def _stop_tree(process: subprocess.Popen[bytes]) -> None:
    """Stop the CLI together with everything it started."""
    if os.name == "nt":
        if process.poll() is None:
            subprocess.run(  # noqa: S603
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],  # noqa: S607
                capture_output=True,
                check=False,
            )
    else:
        if process.poll() is None:
            _signal_group(process, signal.SIGTERM)
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(_STOP_GRACE_SECONDS)
        _signal_group(process, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(_STOP_GRACE_SECONDS)


@atexit.register
def _stop_all() -> None:
    _closing.set()
    for process in list(_running):
        _stop_tree(process)


def _size(*files: IO[bytes]) -> int:
    return sum(os.fstat(file.fileno()).st_size for file in files)


def _text(file: IO[bytes]) -> str:
    file.seek(0)
    return file.read(_MAX_OUTPUT_BYTES).decode("utf-8", errors="replace")


def run_cli(command: CliCommand, serve: Callable[[], None]) -> CliResult:
    """Run the CLI, calling ``serve`` on this thread over and over until it ends.

    ``serve`` has to return within a moment when there is nothing to do.
    """
    with (
        tempfile.TemporaryFile() as stdin,
        tempfile.TemporaryFile() as stdout,
        tempfile.TemporaryFile() as stderr,
    ):
        stdin.write(command.stdin.encode("utf-8"))
        stdin.seek(0)
        process = subprocess.Popen(  # noqa: S603
            list(command.arguments),
            env=dict(command.env),
            cwd=command.folder,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            start_new_session=True,
        )
        _running.add(process)
        stopped = None
        deadline = time.monotonic() + command.timeout
        try:
            while process.poll() is None and stopped is None:
                serve()
                if time.monotonic() > deadline:
                    stopped = Stopped.TIMEOUT
                elif _size(stdout, stderr) > _MAX_OUTPUT_BYTES:
                    stopped = Stopped.OUTPUT
        finally:
            _stop_tree(process)
            _running.discard(process)
        if _closing.is_set():
            # Any other outcome would send the question on to the paid key.
            raise SystemExit
        return CliResult(process.returncode or 0, _text(stdout), _text(stderr), stopped)
