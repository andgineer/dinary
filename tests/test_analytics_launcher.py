import signal
import subprocess
import sys
from pathlib import Path

import allure
import pytest

from dinary.app_data import app_data_dir
from dinary_analytics import launcher, service

pytestmark = [allure.epic("Analytics"), allure.feature("Analytics dashboard")]


class Child:
    """The dinary-ai process that the launcher starts where there is no service."""

    def __init__(self) -> None:
        self.options: dict = {}
        self.command: list[str] | None = None
        self.exit_code = None
        self.stubborn = False
        self.calls: list[str] = []

    def start(self, command, **options):
        self.command = command
        self.options = options
        return self

    def poll(self):
        return self.exit_code

    def terminate(self):
        self.calls.append("terminate")

    def kill(self):
        self.calls.append("kill")
        self.stubborn = False

    def wait(self, timeout=None):
        if self.stubborn:
            raise subprocess.TimeoutExpired("dinary-ai", timeout)
        self.calls.append("gone")


class State:
    def __init__(self) -> None:
        self.supported = True
        self.health = [True]
        self.calls: list[str] = []
        self.dashboards: list[tuple[list[str], dict]] = []
        self.dashboard = lambda: 0
        self.child = Child()

    def answers(self) -> bool:
        return self.health.pop(0) if len(self.health) > 1 else self.health[0]

    def open_dashboard(self, command, env):
        self.dashboards.append((command, env))
        return self.dashboard()


@pytest.fixture(autouse=True)
def state(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    fake = State()
    monkeypatch.setattr(service, "is_supported", lambda: fake.supported)
    monkeypatch.setattr(service, "answers", fake.answers)
    monkeypatch.setattr(service, "ensure_running", lambda: fake.calls.append("ensure"))
    monkeypatch.setattr(service, "stop", lambda: fake.calls.append("stop"))
    monkeypatch.setattr(service, "uninstall", lambda: fake.calls.append("uninstall") or True)
    monkeypatch.setattr(launcher.subprocess, "Popen", fake.child.start)
    monkeypatch.setattr(launcher, "run_until_closed", fake.open_dashboard)
    monkeypatch.setattr(launcher, "_POLL_SECONDS", 0)
    monkeypatch.setattr(launcher, "_START_TIMEOUT_SECONDS", 0.05)
    return fake


@pytest.fixture
def linux(state):
    state.supported = False
    state.health = [False, False, True]
    return state


def _raising(error):
    def dashboard():
        raise error

    return dashboard


def test_it_opens_the_packaged_dashboard_once_the_service_answers(state, monkeypatch):
    monkeypatch.setenv("FROM_SHELL", "kept")
    state.health = [False, False, True]
    state.dashboard = lambda: 3

    assert launcher.run(2800, {"KEY": "paid"}) == 3
    assert state.calls == ["ensure"]
    ((command, env),) = state.dashboards
    assert command[:4] == [sys.executable, "-m", "marimo", "run"]
    assert Path(command[4]).is_absolute()
    assert Path(command[4]).is_file()
    assert command[5:] == ["--port", "2800", "--no-token", "--no-skew-protection"]
    assert env["KEY"] == "paid"
    assert env["FROM_SHELL"] == "kept"
    assert state.child.command is None


def test_a_service_that_never_answers_opens_nothing(state, capsys):
    state.health = [False]
    assert launcher.run(2718) == 1
    assert "dinary-ai did not start on port 8765" in capsys.readouterr().err
    assert state.dashboards == []


def test_a_service_error_is_shown_without_a_traceback(monkeypatch, capsys):
    monkeypatch.setattr(service, "ensure_running", _raising(service.ServiceError("denied")))
    assert launcher.run(2718) == 1
    assert capsys.readouterr().err == "denied\n"


def test_ctrl_c_while_the_service_starts_is_clean(monkeypatch):
    monkeypatch.setattr(service, "ensure_running", _raising(KeyboardInterrupt()))
    assert launcher.run(2718) == 0


def test_linux_runs_the_service_only_while_the_dashboard_is_open(linux):
    linux.dashboard = lambda: linux.child.calls.append("dashboard closed") or 0

    assert launcher.run(2718) == 0
    assert linux.child.command == service.service_command()
    assert linux.child.options["cwd"] == app_data_dir()
    assert linux.child.options["start_new_session"] is True
    assert linux.child.calls == ["dashboard closed", "terminate", "gone"]
    assert linux.calls == []


def test_linux_uses_a_service_that_already_answers(linux):
    linux.health = [True]
    assert launcher.run(2718) == 0
    assert linux.child.command is None
    assert len(linux.dashboards) == 1


@pytest.mark.parametrize("error", [KeyboardInterrupt(), SystemExit(143), OSError("no marimo")])
def test_linux_never_leaves_the_child_behind(linux, error):
    linux.dashboard = _raising(error)
    if isinstance(error, KeyboardInterrupt):
        assert launcher.run(2718) == 0
    else:
        with pytest.raises(type(error)):
            launcher.run(2718)
    assert linux.child.calls == ["terminate", "gone"]


def test_linux_kills_a_child_that_ignores_the_stop(linux):
    linux.child.stubborn = True
    assert launcher.run(2718) == 0
    assert linux.child.calls == ["terminate", "kill", "gone"]


@pytest.mark.parametrize("exit_code", [None, 1])
def test_linux_reports_a_child_that_does_not_start(linux, capsys, exit_code):
    linux.health = [False]
    linux.child.exit_code = exit_code
    assert launcher.run(2718) == 1
    said = capsys.readouterr().err
    assert "did not start on port 8765" in said
    assert "dinary-ai.log" in said
    assert linux.child.calls == ["terminate", "gone"]


def test_a_kill_signal_closes_the_child_and_restores_the_handlers(linux):
    before = signal.getsignal(signal.SIGTERM)

    def killed():
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)

    linux.dashboard = killed
    with pytest.raises(SystemExit) as exited:
        launcher.run(2718)
    assert exited.value.code == 128 + signal.SIGTERM
    assert linux.child.calls == ["terminate", "gone"]
    assert signal.getsignal(signal.SIGTERM) is before


def _main(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["launcher", *args])
    with pytest.raises(SystemExit) as exited:
        launcher.main()
    return exited.value.code


@pytest.mark.parametrize("option", ["stop", "uninstall"])
def test_managing_the_service_opens_no_dashboard(state, monkeypatch, option):
    assert _main(monkeypatch, f"--{option}") == 0
    assert state.calls == [option]
    assert state.dashboards == []


@pytest.mark.parametrize("option", ["stop", "uninstall"])
def test_a_failure_to_manage_the_service_is_returned(monkeypatch, capsys, option):
    monkeypatch.setattr(service, option, _raising(service.ServiceError("denied")))
    assert _main(monkeypatch, f"--{option}") == 1
    assert capsys.readouterr().err == "denied\n"


def test_uninstall_without_a_service_is_fine(monkeypatch, capsys):
    monkeypatch.setattr(service, "uninstall", lambda: False)
    assert _main(monkeypatch, "--uninstall") == 0
    assert "No dinary-ai background service" in capsys.readouterr().out


def test_the_port_reaches_the_dashboard(state, monkeypatch):
    assert _main(monkeypatch, "--port", "2801") == 0
    assert state.dashboards[0][0][6] == "2801"
