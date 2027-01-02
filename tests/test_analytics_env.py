import subprocess
import sys
from pathlib import Path

import allure
import pytest

from dinary import analytics_env
from dinary.app_data import app_data_dir

pytestmark = [allure.epic("Analytics"), allure.feature("Analytics command")]

UV = "/tools/uv"


class Programs:
    """Replaces every subprocess: records the commands and creates what uv would."""

    def __init__(self) -> None:
        self.commands: list[list[str]] = []
        self.folders: list[Path | None] = []
        self.exit_codes: dict[str, int] = {}
        self.interrupt: str | None = None

    def run(self, command, cwd=None, check=False):  # noqa: ARG002
        command = [str(part) for part in command]
        self.commands.append(command)
        self.folders.append(cwd)
        action = self._action(command)
        if action == self.interrupt:
            raise KeyboardInterrupt
        exit_code = self.exit_codes.get(action, 0)
        if action == "venv" and not exit_code:
            python = analytics_env._env_python()
            python.parent.mkdir(parents=True)
            python.write_text("")
        return subprocess.CompletedProcess(command, exit_code)

    @staticmethod
    def _action(command: list[str]) -> str:
        return command[1] if command[0] == UV else command[-1]

    @property
    def actions(self) -> list[str]:
        return [self._action(command) for command in self.commands]


@pytest.fixture(autouse=True)
def programs(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    fake = Programs()
    monkeypatch.setattr(analytics_env.subprocess, "run", fake.run)
    monkeypatch.setattr(analytics_env.shutil, "which", lambda _: UV)
    monkeypatch.setattr(analytics_env, "run_until_closed", lambda command: fake.launched(command))
    fake.launches = []
    fake.launched = lambda command: fake.launches.append(command) or 7
    return fake


@pytest.fixture(autouse=True)
def release(monkeypatch):
    """Dinary installed from PyPI; call it to change the version or the origin."""

    def install(version="1.2.3", origin=None, digest=""):
        monkeypatch.setattr(analytics_env, "__version__", version)
        monkeypatch.setattr(analytics_env, "install_origin", lambda: origin)
        monkeypatch.setattr(analytics_env, "installed_files_digest", lambda: digest)

    install()
    return install


def test_the_first_start_installs_this_version_and_opens_the_dashboard(programs, capsys):
    assert analytics_env.run(2800) == 7

    python = str(analytics_env._env_python())
    env = str(app_data_dir() / "analytics-env")
    assert programs.commands == [
        [UV, "venv", "--clear", "--python", sys.executable, env],
        [UV, "pip", "install", "--python", python, "dinary[analytics]==1.2.3"],
    ]
    assert programs.folders == [app_data_dir(), app_data_dir()]
    assert programs.launches == [[python, "-m", "dinary_analytics.launcher", "--port", "2800"]]
    assert "400 MB" in capsys.readouterr().out


def test_the_next_start_runs_nothing_but_the_dashboard(programs, monkeypatch):
    analytics_env.run(2718)
    programs.commands.clear()
    monkeypatch.setattr(analytics_env.shutil, "which", lambda _: None)

    assert analytics_env.run(2718) == 7
    assert programs.commands == []
    assert len(programs.launches) == 2


def test_a_new_version_stops_the_service_before_it_is_installed(programs, release, capsys):
    analytics_env.run(2718)
    programs.commands.clear()
    release(version="1.3.0")

    analytics_env.run(2718)
    assert programs.actions == ["--stop", "pip"]
    assert programs.commands[0] == [sys.executable, "-m", "dinary_analytics.launcher", "--stop"]
    assert programs.commands[1][-1] == "dinary[analytics]==1.3.0"
    assert "Updating analytics to 1.3.0" in capsys.readouterr().out

    programs.commands.clear()
    analytics_env.run(2718)
    assert programs.commands == []


@pytest.mark.parametrize("failing", ["--stop", "pip"])
def test_a_failed_update_starts_the_earlier_version_and_is_retried(
    programs, release, capsys, failing
):
    analytics_env.run(2718)
    release(version="1.3.0")
    programs.exit_codes[failing] = 1

    assert analytics_env.run(2718) == 7
    assert "was not updated" in capsys.readouterr().err

    programs.commands.clear()
    programs.exit_codes.clear()
    analytics_env.run(2718)
    assert programs.actions == ["--stop", "pip"]


@pytest.mark.parametrize("failing", ["venv", "pip"])
def test_a_failed_first_install_opens_nothing_and_is_retried(programs, failing):
    programs.exit_codes[failing] = 1
    with pytest.raises(SystemExit, match="was not installed"):
        analytics_env.run(2718)
    assert programs.launches == []

    programs.exit_codes.clear()
    assert analytics_env.run(2718) == 7
    assert programs.actions[-1] == "pip"


def test_an_environment_whose_python_is_gone_is_created_again(programs):
    analytics_env.run(2718)
    programs.commands.clear()
    python = analytics_env._env_python()
    python.unlink()
    python.parent.rmdir()

    analytics_env.run(2718)
    assert programs.actions == ["--stop", "venv", "pip"]


def test_without_uv_it_says_where_to_get_it(programs, monkeypatch):
    monkeypatch.setattr(analytics_env.shutil, "which", lambda _: None)
    with pytest.raises(SystemExit, match="docs.astral.sh/uv/getting-started/installation"):
        analytics_env.run(2718)
    assert programs.commands == []


def test_ctrl_c_during_the_install_leaves_it_unfinished(programs):
    programs.interrupt = "pip"
    assert analytics_env.run(2718) == 130
    assert programs.launches == []
    assert analytics_env._installed_stamp() is None


REINSTALL = ("--reinstall-package", "dinary")


@pytest.mark.parametrize(
    ("origin", "requirement"),
    [
        (
            {"url": "file:///w/dinary-1.2.3-py3-none-any.whl", "archive_info": {}},
            "dinary[analytics] @ file:///w/dinary-1.2.3-py3-none-any.whl",
        ),
        ({"url": "file:///src/dinary", "dir_info": {}}, "dinary[analytics] @ file:///src/dinary"),
        (
            {
                "url": "https://github.com/andgineer/dinary",
                "vcs_info": {"vcs": "git", "commit_id": "abc", "requested_revision": "main"},
            },
            "dinary[analytics] @ git+https://github.com/andgineer/dinary@abc",
        ),
    ],
)
def test_a_copy_not_from_pypi_is_installed_from_the_same_place(release, origin, requirement):
    release(origin=origin)
    assert analytics_env.analytics_source().arguments == (*REINSTALL, requirement)


def test_a_package_rebuilt_under_the_same_name_is_installed_again(release):
    origin = {"url": "file:///w/dinary-1.2.3-py3-none-any.whl", "archive_info": {}}
    release(origin=origin, digest="one")
    first = analytics_env.analytics_source()
    release(origin=origin, digest="two")
    assert analytics_env.analytics_source().stamp != first.stamp


def test_an_editable_install_follows_its_checkout_without_reinstalling(release, tmp_path):
    checkout = tmp_path / "source checkout"
    checkout.mkdir()
    project = checkout / "pyproject.toml"
    project.write_text("dependencies = []")
    origin = {"url": checkout.as_uri(), "dir_info": {"editable": True}}
    release(version="1.2.3+gabc", origin=origin)
    first = analytics_env.analytics_source()
    assert first.arguments == (*REINSTALL, "-e", f"{checkout}[analytics]")

    release(version="1.2.3+gdef.dirty", origin=origin)
    assert analytics_env.analytics_source() == first

    project.write_text("dependencies = ['new']")
    assert analytics_env.analytics_source().stamp != first.stamp


def test_windows_keeps_python_in_another_folder(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert analytics_env._env_python().parts[-3:] == ("analytics-env", "Scripts", "python.exe")
    monkeypatch.setattr(sys, "platform", "linux")
    assert analytics_env._env_python().parts[-3:] == ("analytics-env", "bin", "python")


def test_uninstall_deletes_only_the_environment(programs, capsys):
    analytics_env.run(2718)
    programs.commands.clear()
    charts = app_data_dir() / "analytics.sqlite"
    charts.write_text("charts")

    assert analytics_env.uninstall() == 0
    assert programs.commands == [[sys.executable, "-m", "dinary_analytics.launcher", "--uninstall"]]
    assert not (app_data_dir() / "analytics-env").exists()
    assert charts.read_text() == "charts"
    said = capsys.readouterr().out
    assert "pinned charts, the settings and the local copy of the ledger" in said
    assert str(app_data_dir()) in said


def test_uninstall_keeps_the_environment_of_a_service_that_was_not_removed(programs):
    analytics_env.run(2718)
    programs.exit_codes["--uninstall"] = 1
    assert analytics_env.uninstall() == 1
    assert analytics_env._installed_stamp() is not None


def test_uninstall_with_nothing_installed_is_fine(capsys):
    assert analytics_env.uninstall() == 0
    said = capsys.readouterr().out
    assert "no installed analytics" in said
    assert str(app_data_dir()) not in said


def test_a_half_deleted_environment_is_not_used_again(monkeypatch, capsys):
    analytics_env.run(2718)

    def in_use(_folder):
        raise PermissionError("in use")

    monkeypatch.setattr(analytics_env.shutil, "rmtree", in_use)
    assert analytics_env.uninstall() == 1
    assert "Close the analytics dashboard" in capsys.readouterr().err
    assert analytics_env._installed_stamp() is None
