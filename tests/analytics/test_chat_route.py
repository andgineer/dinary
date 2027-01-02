"""The badge beside the chat input, and what each choice leads to."""

import urllib.request

import allure
import pytest

from dinary.analytics_chat import key_ref
from dinary_analytics.agents.access import SubscriptionAccess
from dinary_analytics.agents.cli_errors import CliError
from dinary_analytics.agents.clis import CLAUDE, CODEX
from dinary_analytics.chat_route import ROUTE_CLIS, Badge, Route, chat_badge, saved_route

pytestmark = [allure.epic("Analytics"), allure.feature("Chat subscriptions")]

_PAID = "Paid API key · OpenAI · from the server"


@pytest.fixture(autouse=True)
def _no_local_key(monkeypatch):
    monkeypatch.delenv(key_ref(), raising=False)

    def refuse(*_args, **_kwargs):
        pytest.fail("the badge must not ask the server")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


@pytest.fixture
def access(monkeypatch):
    def _with(codex: str | None, claude: str | None) -> SubscriptionAccess:
        monkeypatch.setattr(type(CODEX), "unavailable", lambda _self: codex)
        monkeypatch.setattr(type(CLAUDE), "unavailable", lambda _self: claude)
        known = SubscriptionAccess((CODEX, CLAUDE))
        known.login_problem(CODEX)
        known.login_problem(CLAUDE)
        return known

    return _with


@pytest.mark.parametrize(
    ("codex", "claude", "badge"),
    [
        (None, None, Badge("Codex subscription", paid=False)),
        ("not signed in", None, Badge("Claude subscription · Codex not signed in", paid=False)),
        (
            "not installed",
            "not signed in",
            Badge(f"{_PAID} · Codex not installed, Claude not signed in", paid=True),
        ),
    ],
)
def test_automatic_names_the_first_usable_route(access, codex, claude, badge):
    assert chat_badge(Route.AUTOMATIC, access(codex, claude)) == badge


def test_after_a_fallback_the_badge_gives_the_reason(access):
    known = access(None, "not signed in")
    known.failed(CODEX, CliError("limit reached"))
    assert chat_badge(Route.AUTOMATIC, known) == Badge(
        f"{_PAID} · Codex limit reached, Claude not signed in", paid=True
    )


def test_until_the_sign_in_is_known_the_badge_warns_of_the_paid_key():
    badge = chat_badge(Route.AUTOMATIC, SubscriptionAccess((CODEX, CLAUDE)))
    assert badge.paid
    assert badge.text.endswith(f"without one: {_PAID}")


def test_an_explicit_subscription_is_never_shown_as_paid(access):
    known = access("not signed in", None)
    assert chat_badge(Route.CODEX, known) == Badge(
        "Codex subscription · Codex not signed in", paid=False
    )
    assert chat_badge(Route.CLAUDE, known) == Badge("Claude subscription", paid=False)


def test_the_api_key_choice_names_where_the_key_is(access, monkeypatch):
    known = access(None, None)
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
