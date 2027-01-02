"""The badge beside the chat input, and what each choice leads to."""

import itertools
import urllib.request

import allure
import pytest

import dinary_analytics.llm as llm_module
from dinary.analytics_chat import key_ref
from dinary_analytics.agents.access import SubscriptionAccess
from dinary_analytics.agents.cli_errors import CliError
from dinary_analytics.agents.clis import CLAUDE, CODEX, SubscriptionCli
from dinary_analytics.chat_route import ROUTE_CLIS, Badge, Route, chat_badge, saved_route
from dinary_analytics.llm import ChatReply

pytestmark = [allure.epic("Analytics"), allure.feature("Chat subscriptions")]

_PAID = "Paid API key · OpenAI · from the server"


@pytest.fixture(autouse=True)
def _no_local_key(monkeypatch):
    monkeypatch.delenv(key_ref(), raising=False)

    def refuse(*_args, **_kwargs):
        pytest.fail("the badge must not ask the server")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


class _Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def access(monkeypatch):
    """Subscriptions in the given states, whose sign-ins stay as they are known."""
    problems: dict[str, str | None] = {}
    monkeypatch.setattr(SubscriptionCli, "unavailable", lambda cli: problems[cli.name])

    def _in_states(codex: str, claude: str) -> SubscriptionAccess:
        clock = _Clock()
        known = SubscriptionAccess((CODEX, CLAUDE), clock)
        states = {CODEX: codex, CLAUDE: claude}
        for cli, state in states.items():
            problems[cli.name] = "not signed in" if state == "signed out" else None
            if state != "unknown":
                known.login_problem(cli)
            if state == "expired":
                known.failed(cli, CliError("limit reached"))
        clock.now += 3600
        for cli, state in states.items():
            if state == "skipped":
                known.failed(cli, CliError("timed out"))
        return known

    return _in_states


def _answering_route(monkeypatch, known: SubscriptionAccess, route: Route, *, fail_first: bool):
    """Ask a real question and return what answered it: a subscription, "paid" or None."""
    asked: list[str] = []

    def ask(cli, _question, _tools) -> str:
        asked.append(cli.name)
        if fail_first and len(asked) == 1:
            raise CliError("failed")
        return "the answer"

    def pay(_turn) -> ChatReply:
        asked.append("paid")
        return ChatReply("the answer", "paid")

    monkeypatch.setattr(SubscriptionCli, "ask", ask)
    monkeypatch.setattr(llm_module, "_ask_api_key", pay)
    monkeypatch.setattr(llm_module, "subscriptions", known)
    reply = llm_module.run_chat_turn("system", [], [], "hi", route)
    return asked[-1] if reply.answered_by else None


_LOOKING = "Looking for a Codex subscription; if that fails: "
# Codex, Claude, the badge, whether it is highlighted, and what answers the next question
# when its first attempt succeeds and when it fails.
_AUTOMATIC = [
    ("usable", "usable", "Codex subscription · Claude subscription if it fails", False, "Codex", "Claude"),
    ("usable", "skipped", "Codex subscription · paid API key if it fails", False, "Codex", "paid"),
    ("usable", "expired", "Codex subscription · Claude or paid API key if it fails", False, "Codex", "Claude"),
    ("usable", "signed out", "Codex subscription · paid API key if it fails", False, "Codex", "paid"),
    ("usable", "unknown", "Codex subscription · Claude or paid API key if it fails", False, "Codex", "Claude"),
    ("skipped", "usable", "Claude subscription · Codex timed out · paid API key if it fails", False, "Claude", "paid"),
    ("skipped", "skipped", f"{_PAID} · Codex timed out, Claude timed out", True, "paid", "paid"),
    ("skipped", "expired", f"Trying Claude again; if that fails: {_PAID} · Codex timed out, Claude limit reached earlier", True, "Claude", "paid"),
    ("skipped", "signed out", f"{_PAID} · Codex timed out, Claude not signed in", True, "paid", "paid"),
    ("skipped", "unknown", f"Looking for a Claude subscription; if that fails: {_PAID} · Codex timed out", True, "Claude", "paid"),
    ("expired", "usable", "Trying Codex again; if that fails: Claude subscription · Codex limit reached earlier", False, "Codex", "Claude"),
    ("expired", "skipped", f"Trying Codex again; if that fails: {_PAID} · Codex limit reached earlier, Claude timed out", True, "Codex", "paid"),
    ("expired", "expired", f"Trying Codex or Claude again; if that fails: {_PAID} · Codex limit reached earlier, Claude limit reached earlier", True, "Codex", "Claude"),
    ("expired", "signed out", f"Trying Codex again; if that fails: {_PAID} · Codex limit reached earlier, Claude not signed in", True, "Codex", "paid"),
    ("expired", "unknown", f"Trying Codex again, looking for a Claude subscription; if that fails: {_PAID} · Codex limit reached earlier", True, "Codex", "Claude"),
    ("signed out", "usable", "Claude subscription · Codex not signed in · paid API key if it fails", False, "Claude", "paid"),
    ("signed out", "skipped", f"{_PAID} · Codex not signed in, Claude timed out", True, "paid", "paid"),
    ("signed out", "expired", f"Trying Claude again; if that fails: {_PAID} · Codex not signed in, Claude limit reached earlier", True, "Claude", "paid"),
    ("signed out", "signed out", f"{_PAID} · Codex not signed in, Claude not signed in", True, "paid", "paid"),
    ("signed out", "unknown", f"Looking for a Claude subscription; if that fails: {_PAID} · Codex not signed in", True, "Claude", "paid"),
    ("unknown", "usable", f"{_LOOKING}Claude subscription", False, "Codex", "Claude"),
    ("unknown", "skipped", f"{_LOOKING}{_PAID} · Claude timed out", True, "Codex", "paid"),
    ("unknown", "expired", f"Looking for a Codex subscription, trying Claude again; if that fails: {_PAID} · Claude limit reached earlier", True, "Codex", "Claude"),
    ("unknown", "signed out", f"{_LOOKING}{_PAID} · Claude not signed in", True, "Codex", "paid"),
    ("unknown", "unknown", f"Looking for a Codex or Claude subscription; if that fails: {_PAID}", True, "Codex", "Claude"),
]  # fmt: skip


@pytest.mark.parametrize(
    ("codex", "claude", "text", "paid", "succeeds", "fails"),
    _AUTOMATIC,
    ids=[f"{codex}-{claude}" for codex, claude, *_ in _AUTOMATIC],
)
def test_the_automatic_badge_tells_what_really_answers_next(
    access, monkeypatch, codex, claude, text, paid, succeeds, fails
):
    assert chat_badge(Route.AUTOMATIC, access(codex, claude)) == Badge(text, paid)
    for fail_first, expected in ((False, succeeds), (True, fails)):
        known = access(codex, claude)
        answered = _answering_route(monkeypatch, known, Route.AUTOMATIC, fail_first=fail_first)
        assert answered == expected
        assert answered.lower() in text.lower()


def test_the_automatic_table_is_complete():
    states = ("usable", "skipped", "expired", "signed out", "unknown")
    assert [row[:2] for row in _AUTOMATIC] == list(itertools.product(states, states))


@pytest.mark.parametrize("route", [Route.CODEX, Route.CLAUDE])
@pytest.mark.parametrize(
    ("state", "reason", "answers"),
    [
        ("usable", "", True),
        ("expired", "", True),
        ("unknown", "", True),
        ("skipped", "timed out", True),
        ("signed out", "not signed in", False),
    ],
)
def test_an_explicit_subscription_never_mentions_the_paid_key(
    access, monkeypatch, route, state, reason, answers
):
    text = f"{route} subscription" + (f" · {route} {reason}" if reason else "")
    assert chat_badge(route, access(state, state)) == Badge(text, paid=False)
    for fail_first in (False, True):
        known = access(state, state)
        answered = _answering_route(monkeypatch, known, route, fail_first=fail_first)
        assert answered == (route if answers and not fail_first else None)


def test_the_warning_stays_until_the_subscription_answers(access, monkeypatch):
    known = access("expired", "signed out")
    assert chat_badge(Route.AUTOMATIC, known).paid
    _answering_route(monkeypatch, known, Route.AUTOMATIC, fail_first=False)
    assert chat_badge(Route.AUTOMATIC, known) == Badge(
        "Codex subscription · paid API key if it fails", paid=False
    )


def test_a_reload_after_a_refused_sign_in_tries_the_subscription_again(access, monkeypatch):
    known = access("usable", "signed out")
    known.failed(CODEX, CliError("not signed in"))
    assert chat_badge(Route.AUTOMATIC, known) == Badge(
        f"{_PAID} · Codex not signed in, Claude not signed in", paid=True
    )
    known.page_loaded()
    assert chat_badge(Route.AUTOMATIC, known) == Badge(
        f"Trying Codex again; if that fails: {_PAID} · Codex not signed in earlier, "
        "Claude not signed in",
        paid=True,
    )
    assert _answering_route(monkeypatch, known, Route.AUTOMATIC, fail_first=False) == "Codex"


def test_a_reload_elsewhere_does_not_disturb_a_running_question(access, monkeypatch):
    known = access("usable", "signed out")
    asked: list[str] = []

    def ask(cli, _question, _tools) -> str:
        asked.append(cli.name)
        known.page_loaded()
        raise CliError("not signed in")

    monkeypatch.setattr(SubscriptionCli, "ask", ask)
    monkeypatch.setattr(llm_module, "_ask_api_key", lambda _turn: ChatReply("the answer", "paid"))
    monkeypatch.setattr(llm_module, "subscriptions", known)
    for _ in range(2):
        reply = llm_module.run_chat_turn("system", [], [], "hi")
        assert reply.answered_by == "paid · Codex not signed in, Claude not signed in"
        assert chat_badge(Route.AUTOMATIC, known) == Badge(
            f"{_PAID} · Codex not signed in, Claude not signed in", paid=True
        )
    assert asked == ["Codex"]


def test_the_api_key_choice_names_where_the_key_is(access, monkeypatch):
    known = access("usable", "usable")
    assert chat_badge(Route.API_KEY, known) == Badge(_PAID, paid=True)
    monkeypatch.setenv(key_ref(), "local")
    assert chat_badge(Route.API_KEY, known) == Badge(
        "Paid API key · OpenAI · from this computer", paid=True
    )


def test_what_each_choice_tries():
    assert ROUTE_CLIS == {
        Route.AUTOMATIC: (CODEX, CLAUDE),
        Route.CODEX: (CODEX,),
        Route.CLAUDE: (CLAUDE,),
        Route.API_KEY: (),
    }


@pytest.mark.parametrize("value", [None, "", "Gemini", 5, ["Codex"]])
def test_an_unknown_saved_choice_means_automatic(value):
    assert saved_route(value) is Route.AUTOMATIC
