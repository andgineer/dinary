import subprocess
import sys

import allure
import pytest

from dinary import demo

pytestmark = [allure.epic("Infrastructure"), allure.feature("Docker demo")]


class _Container:
    def __init__(self, *, exit_code=None, interrupted=False):
        self.exit_code = exit_code
        self.interrupted = interrupted
        self.waits = 0

    def poll(self):
        return self.exit_code

    def wait(self):
        self.waits += 1
        if self.interrupted and self.waits == 1:
            raise KeyboardInterrupt
        return self.exit_code or 0


@pytest.fixture
def docker(monkeypatch):
    """Docker that records its commands; the app answers at once."""
    calls = {"commands": [], "opened": [], "container": _Container()}

    def popen(command, stdout, **_kwargs):
        calls["commands"].append(command)
        stdout.write(b"what the container says")
        return calls["container"]

    monkeypatch.setattr(demo.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(demo, "_port_is_free", lambda _: True)
    monkeypatch.setattr(demo, "_answers", lambda _: True)
    monkeypatch.setattr(
        demo.subprocess, "run", lambda command, **_: calls["commands"].append(command)
    )
    monkeypatch.setattr(demo.subprocess, "Popen", popen)
    monkeypatch.setattr(demo.webbrowser, "open", calls["opened"].append)
    return calls


def test_it_updates_runs_and_opens_the_published_image(docker, capfd):
    assert demo.run(8123) == 0

    pull, run = docker["commands"]
    assert pull == ["docker", "pull", "andgineer/dinary:latest"]
    assert run[-1] == "andgineer/dinary:latest"
    assert "127.0.0.1:8123:8000" in run
    assert "dinary-data:/app/data" in run
    assert "DINARY_LLM_KEY_ENTRY=true" in run
    assert docker["opened"] == ["http://localhost:8123"]
    assert "what the container says" not in "".join(capfd.readouterr())


def test_ctrl_c_waits_for_the_container_to_stop(docker):
    docker["container"] = _Container(interrupted=True)

    assert demo.run(8000) == 0
    assert docker["container"].waits == 2


def test_a_container_that_does_not_start_is_reported_and_opens_nothing(docker, capfd):
    docker["container"] = _Container(exit_code=125)

    assert demo.run(8000) == 125
    assert docker["opened"] == []
    assert "what the container says" in capfd.readouterr().err


def test_without_docker_it_says_where_to_get_it(docker, monkeypatch):
    monkeypatch.setattr(demo.shutil, "which", lambda _: None)
    with pytest.raises(SystemExit, match="Install Docker"):
        demo.run(8000)


def test_a_busy_port_names_the_way_out(docker, monkeypatch):
    monkeypatch.setattr(demo, "_port_is_free", lambda _: False)
    with pytest.raises(SystemExit, match="--port 8001"):
        demo.run(8000)
    assert docker["commands"] == []


@pytest.mark.parametrize("module", ["dinary.demo", "dinary.cli"])
def test_the_command_does_not_load_the_server(module):
    code = f"import sys, {module}; sys.exit('dinary.config' in sys.modules)"
    subprocess.run([sys.executable, "-c", code], check=True)
