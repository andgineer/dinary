"""Start the analytics dashboard together with the dinary-ai service that feeds it.

`dinary` also runs this module to stop or remove the service in an install without the
`analytics` extra, so it imports nothing from that extra.
"""

import argparse
import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping
from pathlib import Path

from dinary.analytics_env import DASHBOARD_PORT, run_until_closed
from dinary_analytics import service
from dinary_analytics.paths import MCP_PORT

_DASHBOARD = Path(__file__).parent / "notebooks" / "dashboard.py"
_START_TIMEOUT_SECONDS = 30
_CHILD_STOP_TIMEOUT_SECONDS = 10
_POLL_SECONDS = 0.5


def _wait_for_health(child: subprocess.Popen | None = None) -> None:
    deadline = time.monotonic() + _START_TIMEOUT_SECONDS
    while not service.answers():
        exited = child is not None and child.poll() is not None
        if exited or time.monotonic() >= deadline:
            raise service.ServiceError(f"dinary-ai did not start on port {MCP_PORT}")
        time.sleep(_POLL_SECONDS)


def _exit_on_signal(signum: int, _frame: object) -> None:
    raise SystemExit(128 + signum)


@contextlib.contextmanager
def _exiting_on_signals() -> Iterator[None]:
    """A closed terminal or a `kill` must not leave the child service behind."""
    signals = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]
    previous = {signum: signal.signal(signum, _exit_on_signal) for signum in signals}
    try:
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def _stop_child(child: subprocess.Popen) -> None:
    child.terminate()
    try:
        child.wait(_CHILD_STOP_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


@contextlib.contextmanager
def _child_service() -> Iterator[None]:
    folder = service.working_dir()
    log_path = folder / "dinary-ai.log"
    with _exiting_on_signals(), log_path.open("wb") as log:
        child = subprocess.Popen(
            service.service_command(),
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            # Ctrl+C must not stop it: the dashboard asks to confirm and may go on.
            start_new_session=True,
        )
        try:
            try:
                _wait_for_health(child)
            except service.ServiceError as exc:
                raise service.ServiceError(f"{exc}, see {log_path}") from exc
            yield
        finally:
            _stop_child(child)


@contextlib.contextmanager
def _running_service() -> Iterator[None]:
    if service.is_supported():
        service.ensure_running()
        _wait_for_health()
        yield
    elif service.answers():
        yield
    else:
        with _child_service():
            yield


def run(port: int, env: Mapping[str, str] | None = None) -> int:
    """Open the dashboard with ``env`` added to this environment; return its exit code."""
    command = [sys.executable, "-m", "marimo", "run", str(_DASHBOARD), "--port", str(port)]
    try:
        with _running_service():
            return run_until_closed(
                [*command, "--no-token", "--no-skew-protection"],
                {**os.environ, **(env or {})},
            )
    except KeyboardInterrupt:
        return 0
    except service.ServiceError as exc:
        print(exc, file=sys.stderr)
        return 1


def _manage(*, remove: bool) -> int:
    try:
        if not remove:
            service.stop()
        elif service.uninstall():
            print("The dinary-ai background service is removed.")
        else:
            print("No dinary-ai background service is installed.")
    except service.ServiceError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m dinary_analytics.launcher")
    parser.add_argument("--port", type=int, default=DASHBOARD_PORT)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--stop", action="store_true", help="stop the service, keep it installed")
    action.add_argument("--uninstall", action="store_true", help="stop and remove the service")
    args = parser.parse_args()
    if args.stop or args.uninstall:
        sys.exit(_manage(remove=args.uninstall))
    sys.exit(run(args.port))


if __name__ == "__main__":
    main()
