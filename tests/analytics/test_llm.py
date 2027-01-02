"""Tests for the analytics LLM chat turn (dinary_analytics.llm)."""

import json

import allure
import httpx
import llmbroker
import pytest
from llmbroker.direct import DirectClient

import dinary_analytics.chat_key as chat_key_module
import dinary_analytics.llm as llm_module
from dinary.analytics_chat import CHAT_ALIAS, key_ref
from dinary_analytics.chat_key import ServerHasNoKeyError, ServerUnreachableError
from dinary_analytics.llm import ChatReply, _tool_schema, run_chat_turn, tool_name


class _Reply:
    def __init__(self, text: str) -> None:
        self.text = text


class _StubClient:
    def __init__(self) -> None:
        self.closed = False

    def __enter__(self) -> "_StubClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.closed = True


class _StubBroker:
    """A zero-config ``Broker`` reads and caches the curated catalog in llmbroker's
    own directory — the operator's real one. These tests stub it, so all it has to do
    is hand out the direct client and record how it was used."""

    def __init__(self, client: object) -> None:
        self.client = client
        self.declared: list[str] = []
        self.requested: list[str] = []
        self.keys: list[str] = []
        self.closed = False

    def direct(self, alias: str) -> object:
        self.requested.append(alias)
        return self.client

    def __enter__(self) -> "_StubBroker":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.closed = True


@pytest.fixture
def broker(monkeypatch):
    stub = _StubBroker(_StubClient())

    def _build(*, direct, secrets):
        stub.declared = list(direct)
        stub.keys.append(secrets._mapping[key_ref()])
        return stub

    monkeypatch.setattr(llm_module.llmbroker, "Broker", _build)
    return stub


def _with_key(monkeypatch):
    monkeypatch.setenv(key_ref(), "k1")


@allure.epic("Analytics")
@allure.feature("Chat")
def test_tool_name_cleans_python_names():
    def _query_ledger_fn(sql: str) -> str:
        return ""

    def _propose_view(baskets: list[dict], default_basket: str) -> str:
        return ""

    assert tool_name(_query_ledger_fn) == "query_ledger"
    assert tool_name(_propose_view) == "propose_view"

    # Marimo prefixes cell-defined functions with `_cell_<id>_`; it must be stripped.
    _query_ledger_fn.__name__ = "_cell_nHfw_query_ledger_fn"
    _propose_view.__name__ = "_cell_nHfw_propose_view"
    assert tool_name(_query_ledger_fn) == "query_ledger"
    assert tool_name(_propose_view) == "propose_view"


@allure.epic("Analytics")
@allure.feature("Chat")
def test_tool_schema_types_and_required():
    def _propose_view(baskets: list[dict], default_basket: str, chart_type: str = "bar") -> str:
        """Propose a view."""
        return ""

    schema = _tool_schema(_propose_view)
    fn = schema["function"]
    assert fn["name"] == "propose_view"
    assert fn["description"] == "Propose a view."
    props = fn["parameters"]["properties"]
    assert props["baskets"]["type"] == "array"
    assert props["default_basket"]["type"] == "string"
    # chart_type has a default -> not required
    assert set(fn["parameters"]["required"]) == {"baskets", "default_basket"}


class _ServerKeys:
    """Hands out ``answers`` in order, one per request to the server."""

    def __init__(self, *answers: str | Exception) -> None:
        self.answers = list(answers)
        self.requests = 0

    def __call__(self, _app_url: str) -> str:
        self.requests += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def server_keys(tmp_path, monkeypatch):
    monkeypatch.delenv(key_ref(), raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(chat_key_module, "_server_keys", {})
    monkeypatch.setattr(chat_key_module, "get_app_url", lambda: "https://dinary-host.ts.net")

    def _serve(*answers: str | Exception) -> _ServerKeys:
        keys = _ServerKeys(*answers)
        monkeypatch.setattr(chat_key_module, "_request_server_key", keys)
        return keys

    return _serve


def _reject(monkeypatch, broker, *rejected: str, tool_first: bool = False):
    """Make the provider refuse the ``rejected`` keys, after one tool call if asked."""

    def _loop(_llms, _messages, *, tools, dispatch):  # noqa: ARG001
        if tool_first:
            dispatch["change_draft"]()
        if broker.keys[-1] in rejected:
            raise llmbroker.AuthError("401", status=401)
        return _Reply("the answer")

    monkeypatch.setattr(llm_module.llmbroker, "run_tool_loop", _loop)


@allure.epic("Analytics")
@allure.feature("Chat")
@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (ServerHasNoKeyError(), "The server has no key"),
        (ServerUnreachableError(), "server is unreachable"),
    ],
)
def test_run_chat_turn_without_a_key_says_why(server_keys, broker, failure, expected):
    server_keys(failure)
    reply = run_chat_turn("system", [], [], "hi")
    assert expected in reply.text
    assert reply.answered_by is None
    assert broker.requested == []


@allure.epic("Analytics")
@allure.feature("Chat")
def test_every_answer_names_the_key_that_paid_for_it(server_keys, monkeypatch, broker):
    _reject(monkeypatch, broker)
    server_keys("from-server")
    reply = run_chat_turn("system", [], [], "hi")
    assert reply == ChatReply("the answer", "Paid API key · OpenAI · from the server")

    _with_key(monkeypatch)
    reply = run_chat_turn("system", [], [], "hi")
    assert reply == ChatReply("the answer", "Paid API key · OpenAI · from this computer")
    assert broker.keys == ["from-server", "k1"]


@allure.epic("Analytics")
@allure.feature("Chat")
def test_a_rejected_server_key_is_replaced_once(server_keys, monkeypatch, broker):
    keys = server_keys("old", "new")
    _reject(monkeypatch, broker, "old")
    assert run_chat_turn("system", [], [], "hi").text == "the answer"
    assert run_chat_turn("system", [], [], "again").text == "the answer"
    assert broker.keys == ["old", "new", "new"]
    assert keys.requests == 2


@allure.epic("Analytics")
@allure.feature("Chat")
@pytest.mark.parametrize(
    ("answers", "sent"),
    [
        (("old", "old"), ["old"]),
        (("old", "new"), ["old", "new"]),
        (("old", ServerUnreachableError()), ["old"]),
        (("old", ServerHasNoKeyError()), ["old"]),
    ],
)
def test_a_server_key_that_stays_rejected_is_reported(
    server_keys, monkeypatch, broker, answers, sent
):
    keys = server_keys(*answers, "fixed")
    _reject(monkeypatch, broker, "old", "new")
    reply = run_chat_turn("system", [], [], "hi")
    assert "rejected the key from the server" in reply.text
    assert reply.answered_by is None
    assert broker.keys == sent
    assert keys.requests == 2

    # The rejected key is not kept, so a repaired server is picked up by the next question.
    assert run_chat_turn("system", [], [], "again").text == "the answer"
    assert broker.keys == [*sent, "fixed"]


@allure.epic("Analytics")
@allure.feature("Chat")
def test_a_turn_whose_tool_ran_is_not_repeated(server_keys, monkeypatch, broker):
    calls = []

    def change_draft() -> str:
        calls.append("changed")
        return "ok"

    keys = server_keys("old", "new")
    _reject(monkeypatch, broker, "old", tool_first=True)
    reply = run_chat_turn("system", [change_draft], [], "hi")
    assert "rejected the key from the server" in reply.text
    assert calls == ["changed"]
    assert keys.requests == 1


@allure.epic("Analytics")
@allure.feature("Chat")
def test_a_rejected_local_key_points_to_the_local_file(server_keys, monkeypatch, broker):
    keys = server_keys("unused")
    _with_key(monkeypatch)
    _reject(monkeypatch, broker, "k1")
    reply = run_chat_turn("system", [], [], "hi")
    assert "rejected the key from this computer" in reply.text
    assert key_ref() in reply.text
    assert ".deploy/.env" in reply.text
    assert "shell" in reply.text
    assert broker.keys == ["k1"]
    assert keys.requests == 0


@allure.epic("Analytics")
@allure.feature("Chat")
def test_an_error_that_quotes_the_key_is_masked(monkeypatch, broker):  # noqa: ARG001
    monkeypatch.setenv(key_ref(), "secret-marker")

    def _raise(*_a, **_k):
        raise ValueError("Illegal header value b'Bearer secret-marker'")

    monkeypatch.setattr(llm_module.llmbroker, "run_tool_loop", _raise)
    reply = run_chat_turn("system", [], [], "hi")
    assert "Illegal header value" in reply.text
    assert "secret-marker" not in reply.text


@allure.epic("Analytics")
@allure.feature("Chat")
def test_run_chat_turn_drives_the_direct_client(monkeypatch, broker):
    _with_key(monkeypatch)
    captured = {}

    def _fake_loop(llms, messages, *, tools, dispatch):
        captured["llms"] = llms
        captured["messages"] = messages
        return _Reply("the answer")

    monkeypatch.setattr(llm_module.llmbroker, "run_tool_loop", _fake_loop)
    reply = run_chat_turn("system", [], [{"role": "model", "content": "earlier"}], "now")

    assert reply.text == "the answer"
    assert broker.declared == [CHAT_ALIAS]
    assert broker.requested == [CHAT_ALIAS]
    assert captured["llms"] is broker.client
    assert captured["messages"][0] == {"role": "system", "content": "system"}
    assert captured["messages"][1] == {"role": "assistant", "content": "earlier"}
    assert captured["messages"][-1] == {"role": "user", "content": "now"}
    assert broker.client.closed
    assert broker.closed


@allure.epic("Analytics")
@allure.feature("Chat")
def test_run_chat_turn_round_trips_tool_calls(monkeypatch, broker):
    """The real tool loop over a real direct client: the tools reach the request, the
    model's tool call runs through dispatch, and its result goes back to the model."""
    _with_key(monkeypatch)
    bodies: list[dict] = []

    def _provider(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:
            call = {
                "id": "c1",
                "type": "function",
                "function": {"name": "add", "arguments": '{"a": 2, "b": 3}'},
            }
            message = {"role": "assistant", "content": None, "tool_calls": [call]}
        else:
            message = {"role": "assistant", "content": f"sum is {body['messages'][-1]['content']}"}
        return httpx.Response(
            200, json={"choices": [{"message": message, "finish_reason": "stop"}]}
        )

    broker.client = DirectClient(
        base_url="https://llm.test/v1",
        model="test-model",
        api_key="k1",
        client=httpx.Client(transport=httpx.MockTransport(_provider)),
    )

    def add(a: int, b: int) -> int:
        """Add two numbers."""
        return a + b

    reply = run_chat_turn("system", [add], [], "2+3?")

    assert reply.text == "sum is 5"
    assert len(bodies) == 2
    assert bodies[0]["tools"][0]["function"]["name"] == "add"
    assert bodies[1]["messages"][-1] == {"role": "tool", "tool_call_id": "c1", "content": "5"}


@allure.epic("Analytics")
@allure.feature("Chat")
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (llmbroker.RateLimitError("429", status=429), "rate-limited"),
        (llmbroker.LLMTimeoutError("slow"), "did not answer in time"),
        (llmbroker.AuthError("401", status=401), "rejected the key"),
        (llmbroker.ProviderError("500 boom", status=500), "AI model unavailable:** 500 boom"),
        (llmbroker.ToolLoopLimitError("8 steps"), "without answering"),
        (ValueError("bad"), "AI error:** bad"),
    ],
)
def test_run_chat_turn_reports_errors_as_text(monkeypatch, broker, error, expected):
    _with_key(monkeypatch)

    def _raise(*_a, **_k):
        raise error

    monkeypatch.setattr(llm_module.llmbroker, "run_tool_loop", _raise)
    reply = run_chat_turn("system", [], [], "now")
    assert expected in reply.text
    assert reply.answered_by is None
    assert broker.closed


@allure.epic("Analytics")
@allure.feature("Chat")
def test_run_chat_turn_empty_reply_falls_back(monkeypatch, broker):  # noqa: ARG001
    _with_key(monkeypatch)
    monkeypatch.setattr(llm_module.llmbroker, "run_tool_loop", lambda *_a, **_k: _Reply(""))
    reply = run_chat_turn("system", [], [], "now")
    assert "view updated" in reply.text
