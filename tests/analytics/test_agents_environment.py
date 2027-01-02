"""The environment of the subscription CLIs: no paid key, no foreign session."""

import allure
import pytest

from dinary_analytics.agents.environment import agent_env

pytestmark = [allure.epic("Analytics"), allure.feature("Chat subscriptions")]


@pytest.mark.parametrize(
    "name",
    [
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "CLAUDECODE",
        "CLAUDE_CODE_SESSION_ID",
        "CLAUDE_CODE_USE_BEDROCK",
    ],
)
def test_keys_billing_switches_and_sessions_are_removed(monkeypatch, name):
    monkeypatch.setenv(name, "x")
    assert name not in agent_env()


@pytest.mark.parametrize("name", ["HOME_MARKER", "CODEX_HOME", "CLAUDE_CODE_OAUTH_TOKEN"])
def test_the_rest_and_the_subscription_token_stay(monkeypatch, name):
    monkeypatch.setenv(name, "x")
    assert agent_env()[name] == "x"
