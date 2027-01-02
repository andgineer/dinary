"""What is remembered about the subscriptions between questions."""

import threading

import allure
import pytest

from dinary_analytics.agents.access import SubscriptionAccess
from dinary_analytics.agents.cli_errors import CliError

pytestmark = [allure.epic("Analytics"), allure.feature("Chat subscriptions")]


class _Cli:
    def __init__(self, name: str, problem: str | None = None) -> None:
        self.name = name
        self.problem = problem
        self.checks = 0
        self.checked = threading.Event()
        self.may_answer = threading.Event()
        self.may_answer.set()

    def unavailable(self) -> str | None:
        self.may_answer.wait(10)
        self.checks += 1
        self.checked.set()
        return self.problem


class _Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


def _wait(access: SubscriptionAccess) -> None:
    while access._checking:
        threading.Event().wait(0.01)


def test_the_background_check_does_not_hold_up_the_caller(clock):
    cli = _Cli("Codex", "not signed in")
    cli.may_answer.clear()
    access = SubscriptionAccess([cli], clock)
    access.start_check()
    access.start_check()
    assert not access.is_known(cli)
    cli.may_answer.set()
    _wait(access)
    assert access.known_problem(cli) == "not signed in"
    assert cli.checks == 1


def test_a_sign_in_is_looked_up_again_only_when_it_is_old(clock):
    cli = _Cli("Codex")
    access = SubscriptionAccess([cli], clock)
    for seconds, checks in ((0, 1), (599, 1), (1, 2)):
        clock.now += seconds
        access.start_check()
        _wait(access)
        assert cli.checks == checks


def test_a_reloaded_page_looks_the_sign_in_up_at_once(clock):
    cli = _Cli("Codex", "not signed in")
    access = SubscriptionAccess([cli], clock)
    access.login_problem(cli)
    cli.problem = None
    access.page_loaded()
    _wait(access)
    assert access.known_problem(cli) is None


@pytest.mark.parametrize(("reason", "seconds"), [("limit reached", 3600), ("timed out", 600)])
def test_a_failure_counts_for_a_while(clock, reason, seconds):
    cli = _Cli("Codex")
    access = SubscriptionAccess([cli], clock)
    access.failed(cli, CliError(reason))
    clock.now += seconds - 1
    assert access.known_problem(cli) == reason
    clock.now += 1
    assert access.known_problem(cli) is None
    assert access.unanswered_failure(cli) == reason


@pytest.mark.parametrize(
    ("reason", "seconds"), [("not signed in", 0), ("limit reached", 3600), ("timed out", 600)]
)
def test_a_reloaded_page_ends_only_the_wait_for_a_new_sign_in(clock, reason, seconds):
    cli = _Cli("Codex")
    access = SubscriptionAccess([cli], clock)
    access.failed(cli, CliError(reason))
    access.page_loaded()
    _wait(access)
    if seconds:
        clock.now += seconds - 1
        assert access.known_problem(cli) == reason
        clock.now += 1
    assert access.known_problem(cli) is None
    assert access.unanswered_failure(cli) == reason


def test_an_answer_ends_an_earlier_failure(clock):
    cli = _Cli("Codex")
    access = SubscriptionAccess([cli], clock)
    access.failed(cli, CliError("limit reached"))
    access.answered(cli)
    assert access.recent_failure(cli) is None
    assert access.unanswered_failure(cli) is None
