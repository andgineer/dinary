import os
import plistlib
import subprocess
import sys
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path

import allure
import pytest

from dinary.app_data import app_data_dir
from dinary_analytics import service

pytestmark = [allure.epic("Analytics"), allure.feature("Dinary AI Service")]

TARGET = f"gui/501/{service.LABEL}"


class System:
    """launchctl and schtasks over one fake service; `answers` is what the port says."""

    def __init__(self) -> None:
        self.commands: list[str] = []
        self.loaded = False
        self.task_xml: str | None = None
        self.running = False
        self.polls_to_stop = 0
        self.failing: set[str] = set()

    def run(self, command, **_kwargs):
        action = " ".join(command[:2])
        self.commands.append(action)
        if action in self.failing:
            return subprocess.CompletedProcess(command, 1, "", "Access is denied.")
        handler = getattr(self, command[1].strip("/"))
        return subprocess.CompletedProcess(command, 0 if handler(command) else 1, "", "")

    def answers(self) -> bool:
        if self.running and self.polls_to_stop:
            self.polls_to_stop -= 1
            self.running = self.polls_to_stop > 0
            return True
        return self.running

    def changes(self) -> list[str]:
        """The commands that change something, without the questions."""
        return [c for c in self.commands if c not in ("launchctl print", "schtasks /query")]

    def load(self, command):
        assert plistlib.loads(Path(command[2]).read_bytes())["Label"] == service.LABEL
        self.loaded = self.running = True
        return True

    def unload(self, command):
        assert Path(command[2]).exists()
        self.loaded = False
        self._stop()
        return True

    def print(self, command):
        assert command[2] == TARGET
        return self.loaded

    def kickstart(self, command):
        assert command[2:] == ("-k", TARGET)
        self.running = self.loaded
        return self.loaded

    def query(self, _command):
        return self.task_xml is not None

    def create(self, command):
        raw = Path(command[command.index("/xml") + 1]).read_bytes()
        assert raw.startswith((b"\xff\xfe", b"\xfe\xff"))
        assert command[-1] == "/f"
        self.task_xml = raw.decode("utf-16")
        return True

    def end(self, _command):
        was_running = self.running
        self._stop()
        return was_running

    def delete(self, command):
        assert command[-1] == "/f"
        self.task_xml = None
        return True

    def _stop(self):
        if not self.polls_to_stop:
            self.running = False


# `run` starts a scheduled task, but the name is taken by the subprocess replacement.
class Windows(System):
    def run(self, command, **kwargs):
        if command[1] != "/run":
            return super().run(command, **kwargs)
        self.commands.append("schtasks /run")
        self.running = self.task_xml is not None
        return subprocess.CompletedProcess(command, 0, "", "")


@pytest.fixture(autouse=True)
def _sandbox(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "R&D files"))
    monkeypatch.setattr(os, "getuid", lambda: 501, raising=False)
    monkeypatch.setattr(service, "_POLL_SECONDS", 0)
    monkeypatch.setattr(service, "_STOP_TIMEOUT_SECONDS", 0.05)


def _install(monkeypatch, system, platform):
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(service.subprocess, "run", system.run)
    monkeypatch.setattr(service, "answers", system.answers)
    return system


@pytest.fixture
def mac(monkeypatch):
    return _install(monkeypatch, System(), "darwin")


@pytest.fixture
def windows(monkeypatch):
    return _install(monkeypatch, Windows(), "win32")


@pytest.fixture(params=["darwin", "win32"])
def system(request, monkeypatch):
    fake = System() if request.param == "darwin" else Windows()
    return _install(monkeypatch, fake, request.param)


def _plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{service.LABEL}.plist"


def _use_another_copy(monkeypatch):
    monkeypatch.setattr(sys, "executable", "/another copy/python")


def test_macos_starts_this_python_at_login_and_keeps_it_alive(mac):
    service.ensure_running()

    definition = plistlib.loads(_plist().read_bytes())
    assert definition["ProgramArguments"] == [
        sys.executable,
        "-m",
        "dinary_analytics.ai_service",
        "--port",
        "8765",
    ]
    assert definition["WorkingDirectory"] == str(app_data_dir())
    assert definition["KeepAlive"] is True
    assert definition["RunAtLoad"] is True
    assert app_data_dir().is_dir()
    assert mac.changes() == ["launchctl load"]


def test_windows_starts_this_python_at_login_and_restarts_it(windows, monkeypatch):
    monkeypatch.setattr(sys, "executable", r"C:\R&D files\python.exe")
    monkeypatch.setenv("USERDOMAIN", "R&D")
    monkeypatch.setattr(service.getpass, "getuser", lambda: "ana")
    service.ensure_running()

    task = ET.fromstring(windows.task_xml.split("\n", 1)[1])
    values = {element.tag.split("}")[1]: element.text for element in task.iter()}
    assert values["Command"] == r"C:\R&D files\python.exe"
    assert values["Arguments"] == "-m dinary_analytics.ai_service --port 8765"
    assert values["WorkingDirectory"] == str(app_data_dir())
    assert (values["Interval"], values["Count"]) == ("PT1M", "3")
    assert values["DisallowStartIfOnBatteries"] == "false"
    assert values["ExecutionTimeLimit"] == "PT0S"
    assert "LogonTrigger" in values
    assert values["UserId"] == r"R&D\ana"
    assert windows.changes() == ["schtasks /create", "schtasks /run"]


def test_a_healthy_service_of_this_copy_is_left_alone(system):
    service.ensure_running()
    system.commands.clear()
    service.ensure_running()
    assert system.changes() == []


def test_another_copy_is_replaced_after_the_old_process_is_gone(system, monkeypatch):
    service.ensure_running()
    system.commands.clear()
    system.polls_to_stop = 3
    _use_another_copy(monkeypatch)

    service.ensure_running()
    assert system.changes() in (
        ["launchctl unload", "launchctl load"],
        ["schtasks /end", "schtasks /create", "schtasks /run"],
    )
    assert system.polls_to_stop == 0
    assert system.running


def test_an_old_process_that_does_not_stop_is_not_taken_for_the_new_one(system, monkeypatch):
    service.ensure_running()
    system.polls_to_stop = 10**9
    _use_another_copy(monkeypatch)
    with pytest.raises(service.ServiceError, match="answers on port 8765"):
        service.ensure_running()


def test_a_crashed_service_is_restarted(system):
    service.ensure_running()
    system.commands.clear()
    system.running = False
    service.ensure_running()
    assert system.running
    assert system.changes() in (["launchctl kickstart"], ["schtasks /end", "schtasks /run"])


def test_a_stopped_service_stays_installed_and_starts_again(system):
    service.ensure_running()
    service.stop()
    assert not system.running

    system.commands.clear()
    service.ensure_running()
    assert system.running
    assert "schtasks /create" not in system.commands


def test_a_task_deleted_by_hand_is_registered_again(windows):
    service.ensure_running()
    windows.task_xml = None
    windows.running = False
    service.ensure_running()
    assert windows.running


def test_uninstall_stops_it_and_removes_the_definition(system):
    service.ensure_running()
    assert service.uninstall() is True
    assert not system.running
    assert not _plist().exists()
    assert system.task_xml is None
    assert list(app_data_dir().iterdir()) == []
    assert service.uninstall() is False


def test_a_refused_removal_is_reported(windows):
    service.ensure_running()
    windows.failing.add("schtasks /delete")
    with pytest.raises(service.ServiceError, match="Access is denied"):
        service.uninstall()
    assert windows.task_xml is not None


def test_a_refused_installation_is_reported_and_tried_again(windows):
    windows.failing.add("schtasks /create")
    with pytest.raises(service.ServiceError, match="Access is denied"):
        service.ensure_running()
    windows.failing.clear()
    service.ensure_running()
    assert windows.running


def test_linux_has_no_service(monkeypatch):
    system = _install(monkeypatch, System(), "linux")
    assert not service.is_supported()
    with pytest.raises(service.ServiceError, match="not supported on linux"):
        service.ensure_running()
    service.stop()
    assert service.uninstall() is False
    assert system.commands == []


def test_a_missing_system_program_is_reported(mac, monkeypatch):  # noqa: ARG001
    def missing(*_args, **_kwargs):
        raise FileNotFoundError("no such file")

    monkeypatch.setattr(service.subprocess, "run", missing)
    with pytest.raises(service.ServiceError, match="launchctl did not start"):
        service.ensure_running()


def test_a_port_nobody_listens_on_does_not_answer(monkeypatch):
    def refused(*_args, **_kwargs):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(service.urllib.request, "urlopen", refused)
    assert service.answers() is False
