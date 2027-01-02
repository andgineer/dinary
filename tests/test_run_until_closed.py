import sys

import allure
import pytest

from dinary import analytics_env
from dinary.analytics_env import run_until_closed

pytestmark = [allure.epic("Analytics"), allure.feature("Analytics command")]


class Process:
    def __init__(self, *waits):
        self.waits = list(waits)
        self.exit_code = None
        self.terminated = False

    def wait(self):
        result = self.waits.pop(0)
        if isinstance(result, BaseException):
            raise result
        self.exit_code = result
        return result

    def poll(self):
        return self.exit_code

    def terminate(self):
        self.terminated = True


@pytest.fixture
def started(monkeypatch):
    def start(*waits):
        process = Process(*waits)
        monkeypatch.setattr(analytics_env.subprocess, "Popen", lambda *_a, **_k: process)
        return process

    return start


def test_the_exit_code_passes_through():
    assert run_until_closed([sys.executable, "-c", "raise SystemExit(3)"]) == 3


def test_ctrl_c_waits_for_the_command_to_close(started):
    process = started(KeyboardInterrupt(), KeyboardInterrupt(), 130)
    assert run_until_closed(["dashboard"]) == 0
    assert process.waits == []
    assert not process.terminated


def test_a_killed_launcher_closes_the_command(started):
    process = started(SystemExit(143))
    with pytest.raises(SystemExit):
        run_until_closed(["dashboard"])
    assert process.terminated
