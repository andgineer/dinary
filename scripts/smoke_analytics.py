"""Run the installed `dinary analytics` from start to uninstall on a clean machine, as in CI.

It installs and removes the real background service, so it refuses to run where one answers.
"""

import os
import signal
import subprocess
import sys
import time
import urllib.request

DASHBOARD_PORT = 2799
DASHBOARD = f"http://127.0.0.1:{DASHBOARD_PORT}/"
SERVICE = "http://127.0.0.1:8765/health"
START_TIMEOUT_SECONDS = 300
STOP_TIMEOUT_SECONDS = 30


def _answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2):  # noqa: S310
            return True
    except OSError:
        return False


def _wait_for_dashboard(process: subprocess.Popen) -> None:
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while not _answers(DASHBOARD):
        if process.poll() is not None:
            sys.exit(f"dinary analytics exited with {process.returncode}")
        if time.monotonic() > deadline:
            sys.exit("the dashboard did not open in time")
        time.sleep(0.5)


def _close(process: subprocess.Popen) -> None:
    if sys.platform == "win32":
        kill = ["taskkill", "/T", "/F", "/PID", str(process.pid)]
        subprocess.run(kill, check=True)  # noqa: S603
        process.wait(STOP_TIMEOUT_SECONDS)
        return
    # A terminal sends Ctrl+C to the whole group.
    os.killpg(process.pid, signal.SIGINT)
    if exit_code := process.wait(STOP_TIMEOUT_SECONDS):
        sys.exit(f"Ctrl+C ended dinary analytics with {exit_code}")


def _run_once(dinary: str) -> None:
    started = time.monotonic()
    process = subprocess.Popen(  # noqa: S603
        [dinary, "analytics", "--port", str(DASHBOARD_PORT)],
        start_new_session=sys.platform != "win32",
    )
    try:
        _wait_for_dashboard(process)
        if not _answers(SERVICE):
            sys.exit("the dashboard is open but the background service does not answer")
        print(f"OK: dashboard and service answered after {time.monotonic() - started:.0f} s")
    except BaseException:
        process.kill()
        raise
    _close(process)


def main() -> None:
    dinary = sys.argv[1]
    if _answers(SERVICE):
        sys.exit("a dinary-ai service already runs here; this check would replace it")
    _run_once(dinary)
    # The second start reuses the environment that the first one installed.
    _run_once(dinary)
    subprocess.run([dinary, "analytics", "--uninstall"], check=True)  # noqa: S603
    deadline = time.monotonic() + STOP_TIMEOUT_SECONDS
    while _answers(SERVICE):
        if time.monotonic() > deadline:
            sys.exit("the service still answers after --uninstall")
        time.sleep(0.5)
    print("OK: nothing is left running")


if __name__ == "__main__":
    main()
