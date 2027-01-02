"""The analytics chat on the real llmbroker ``Broker``, only provider HTTP and curated-list
downloads answered locally — the unit tests in ``test_llm.py`` stub the broker out."""

import logging

import allure
import httpx
import llmbroker
import pytest

import dinary_analytics.chat_key as chat_key_module
from dinary.analytics_chat import CHAT_ALIAS, key_ref
from dinary_analytics.chat_route import Route
from dinary_analytics.llm import run_chat_turn

from _llmbroker_support import FakeProviders, response, route_provider_http, serve_bundled_presets


@pytest.fixture
def providers(monkeypatch, tmp_path) -> FakeProviders:
    for ref in [*llmbroker.curated_pool().keys, key_ref()]:
        monkeypatch.delenv(ref, raising=False)
    monkeypatch.setenv(key_ref(), "fake-openai")
    monkeypatch.chdir(tmp_path)
    fake = FakeProviders()
    route_provider_http(monkeypatch, fake, blocking_clients=True)
    serve_bundled_presets(monkeypatch)
    return fake


def _add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


def _tool_then_answer(body: dict) -> httpx.Response:
    last = body["input"][-1]
    if last.get("type") == "function_call_output":
        return response(f"sum is {last['output']}")
    return response(None, [{"call_id": "c1", "name": "add", "arguments": '{"a": 2, "b": 3}'}])


@allure.epic("Analytics")
@allure.feature("llmbroker contract")
def test_a_chat_turn_runs_its_tools_on_the_chat_model(providers, caplog):
    providers.reply = _tool_then_answer
    chat_model = next(row for row in llmbroker.curated_paid() if row.alias == CHAT_ALIAS)

    with caplog.at_level(logging.INFO, logger="llmbroker"):
        reply = run_chat_turn("Use add.", [_add], [], "2+3?", Route.API_KEY)

    assert reply.text == "sum is 5"
    assert len(providers.bodies) == 2
    for body in providers.bodies:
        assert body["model"] == chat_model.model
        assert body["tools"][0]["name"] == "add"
    assert providers.bodies[1]["input"][-1] == {
        "type": "function_call_output",
        "call_id": "c1",
        "output": "5",
    }
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


@allure.epic("Analytics")
@allure.feature("llmbroker contract")
@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(429, text="slow down"), "rate-limited"),
        (httpx.Response(401, text="bad key"), "rejected the key"),
        (httpx.Response(500, text="boom"), "AI model unavailable"),
    ],
)
def test_a_provider_failure_reaches_the_user_as_text(providers, response, expected):
    providers.reply = lambda _body: response

    assert expected in run_chat_turn("system", [_add], [], "2+3?", Route.API_KEY).text


@allure.epic("Analytics")
@allure.feature("llmbroker contract")
def test_the_server_key_reaches_the_provider_and_no_file(providers, monkeypatch, tmp_path, caplog):
    monkeypatch.delenv(key_ref(), raising=False)
    monkeypatch.setattr(chat_key_module, "_server_keys", {})
    monkeypatch.setattr(chat_key_module, "get_app_url", lambda: "https://dinary-host.ts.net")
    monkeypatch.setattr(chat_key_module, "_request_server_key", lambda _url: "fake-from-server")
    providers.reply = lambda _body: response("hello")

    with caplog.at_level(logging.DEBUG):
        reply = run_chat_turn("system", [], [], "hi", Route.API_KEY)

    assert reply.text == "hello"
    assert providers.authorizations == ["Bearer fake-from-server"]
    assert "fake-from-server" not in caplog.text
    written = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert not any(b"fake-from-server" in path.read_bytes() for path in written)
