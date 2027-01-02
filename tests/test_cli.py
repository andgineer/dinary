import sys

import allure
import pytest

from dinary import __version__, analytics_env, cli, demo

pytestmark = [allure.epic("Infrastructure"), allure.feature("Command line")]


@pytest.fixture
def started(monkeypatch):
    calls = []

    def record(name, exit_code):
        def start(*args):
            calls.append((name, *args))
            return exit_code

        return start

    monkeypatch.setattr(demo, "run", record("demo", 11))
    monkeypatch.setattr(analytics_env, "run", record("analytics", 12))
    monkeypatch.setattr(analytics_env, "uninstall", record("uninstall", 13))
    return calls


def _main(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["dinary", *args])
    with pytest.raises(SystemExit) as exited:
        cli.main()
    return exited.value.code


@pytest.mark.parametrize(
    ("args", "call", "exit_code"),
    [
        ([], ("demo", 8000), 11),
        (["--port", "8001"], ("demo", 8001), 11),
        (["analytics"], ("analytics", 2718), 12),
        (["analytics", "--port", "2800"], ("analytics", 2800), 12),
        (["analytics", "--uninstall"], ("uninstall",), 13),
    ],
)
def test_each_command_gets_its_own_port_and_returns_its_exit_code(
    monkeypatch, started, args, call, exit_code
):
    assert _main(monkeypatch, *args) == exit_code
    assert started == [call]


def test_a_port_before_the_command_is_refused_not_ignored(monkeypatch, started, capsys):
    assert _main(monkeypatch, "--port", "2800", "analytics") == 2
    assert "dinary analytics --port 2800" in capsys.readouterr().err
    assert started == []


def test_it_shows_the_version(monkeypatch, started, capsys):
    assert _main(monkeypatch, "--version") == 0
    assert capsys.readouterr().out.strip() == __version__
    assert started == []
