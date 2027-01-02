"""Which route answers a chat turn: subscriptions first, the paid key as backup."""

import allure
import pytest

import dinary_analytics.llm as llm_module
from dinary.analytics_chat import key_ref
from dinary_analytics.agents.access import SubscriptionAccess
from dinary_analytics.agents.clis import CLAUDE, CODEX
from dinary_analytics.chat_route import Route
from dinary_analytics.llm import ChatReply, run_chat_turn

pytestmark = [allure.epic("Analytics"), allure.feature("Chat subscriptions")]

_LIMIT = "You've hit your usage limit."
_CHANGE = [["propose_view", {"name": "A"}]]
_READ = [["query_ledger", {"sql": "SELECT 1"}]]
_PAID = "Paid API key · OpenAI · from this computer"


class _Chat:
    def __init__(self) -> None:
        self.changes: list[str] = []
        self.paid = 0

    def ask(self, route: Route = Route.AUTOMATIC, history=()) -> ChatReply:
        def propose_view(name: str) -> str:
            self.changes.append(name)
            return "draft set"

        def query_ledger(sql: str) -> str:
            return f"ran {sql}"

        return run_chat_turn("system", [propose_view, query_ledger], history, "hi", route)

    def pay(self, _key) -> str:
        self.paid += 1
        return "paid answer"


@pytest.fixture
def chat(monkeypatch, fake_clis) -> _Chat:  # noqa: ARG001
    monkeypatch.setenv(key_ref(), "k1")
    monkeypatch.setattr(llm_module, "subscriptions", SubscriptionAccess((CODEX, CLAUDE)))
    chat = _Chat()
    monkeypatch.setattr(llm_module._Turn, "ask", chat.pay)
    return chat


def test_automatic_prefers_codex(chat):
    assert chat.ask() == ChatReply("the answer", "Codex subscription")
    assert chat.paid == 0


def test_automatic_moves_on_to_claude_and_remembers_why(chat, fake_clis):
    fake_clis.installed["Codex"] = {"error": _LIMIT, "calls": _READ}
    for _ in range(2):
        assert chat.ask().answered_by == "Claude subscription · Codex limit reached"
    assert len([r for r in fake_clis.records() if "exec" in r["args"]]) == 1
    assert chat.paid == 0


def test_automatic_ends_at_the_paid_key_and_says_why(chat, fake_clis):
    fake_clis.installed = {"Codex": {"error": _LIMIT}, "Claude": {"signed_in": False}}
    assert chat.ask() == ChatReply(
        "paid answer", f"{_PAID} · Codex limit reached, Claude not signed in"
    )


def test_a_failure_after_a_draft_change_is_shown_and_not_repeated(chat, fake_clis):
    fake_clis.installed["Codex"] = {"error": _LIMIT, "calls": _CHANGE}
    reply = chat.ask()
    assert reply.answered_by is None
    assert "Codex limit reached" in reply.text
    assert "already changed the draft" in reply.text
    assert chat.changes == ["A"]
    assert chat.paid == 0
    assert len(fake_clis.records()) == 1


@pytest.mark.parametrize(
    ("route", "scenario", "expected"),
    [
        (Route.CODEX, {"error": _LIMIT}, "Codex limit reached"),
        (Route.CLAUDE, {"error": _LIMIT}, "Claude limit reached"),
        (Route.CODEX, {"signed_in": False}, "Codex not signed in"),
        (Route.CLAUDE, None, "Claude not installed"),
    ],
)
def test_an_explicit_subscription_never_uses_the_paid_key(
    chat, fake_clis, route, scenario, expected
):
    fake_clis.installed = {route.value: scenario} if scenario is not None else {}
    reply = chat.ask(route)
    assert expected in reply.text
    assert reply.answered_by is None
    assert chat.paid == 0


def test_an_explicit_subscription_is_tried_again_after_a_failure(chat, fake_clis):
    fake_clis.installed["Codex"] = {"error": _LIMIT}
    chat.ask(Route.CODEX)
    fake_clis.installed["Codex"] = {}
    assert chat.ask(Route.CODEX).answered_by == "Codex subscription"
    assert chat.ask().answered_by == "Codex subscription"


def test_the_api_key_choice_starts_no_cli(chat, fake_clis):
    assert chat.ask(Route.API_KEY) == ChatReply("paid answer", _PAID)
    assert fake_clis.records() == []


@pytest.mark.parametrize(
    ("calls", "answered_by"),
    [(_CHANGE, "Codex subscription"), ([], "Claude subscription · Codex gave no answer")],
)
def test_an_empty_answer_counts_only_when_the_draft_changed(
    chat, monkeypatch, fake_clis, calls, answered_by
):
    real_answer = type(CODEX)._answer
    monkeypatch.setattr(type(CODEX), "_answer", lambda *args: real_answer(*args) and "")
    fake_clis.installed["Codex"] = {"calls": calls}
    assert chat.ask().answered_by == answered_by


def test_an_unexpected_error_is_a_failure_of_that_subscription(chat, monkeypatch):
    def broken(*_args):
        raise ValueError("surprise")

    monkeypatch.setattr(type(CODEX), "ask", broken)
    assert chat.ask().answered_by == "Claude subscription · Codex failed"


def test_without_any_route_the_reply_names_every_reason(chat, fake_clis, monkeypatch):
    fake_clis.installed = {}
    no_key = ChatReply("no key")
    monkeypatch.setattr(llm_module, "_ask_api_key", lambda _turn: no_key)
    assert chat.ask().text == "no key\n\nSubscriptions: Codex not installed, Claude not installed."


@pytest.mark.parametrize("route", [Route.CODEX, Route.CLAUDE])
def test_the_conversation_reaches_the_cli(chat, fake_clis, route):
    history = [{"role": "user", "content": "сколько?"}, {"role": "model", "content": "42"}]
    chat.ask(route, history)
    stdin = fake_clis.records()[0]["stdin"]
    assert "User: сколько?\n\nAnalyst: 42" in stdin
    assert stdin.endswith("hi")
