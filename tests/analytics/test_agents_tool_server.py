"""The chat's tools over MCP: who may call them, on which thread, and until when."""

import threading
import urllib.error
from concurrent.futures import ThreadPoolExecutor

import allure
import pytest
from _fake_cli import call_tool

from dinary_analytics.agents.tool_server import ToolServer
from dinary_analytics.chat_tools import ChatTools

pytestmark = [allure.epic("Analytics"), allure.feature("Chat subscriptions")]


class _Draft:
    def __init__(self) -> None:
        self.changes: list[tuple[str, int]] = []

    def tools(self) -> ChatTools:
        def propose_view(name: str) -> str:
            self.changes.append((name, threading.get_ident()))
            return f"draft {name}"

        return ChatTools([propose_view])


@pytest.fixture
def draft() -> _Draft:
    return _Draft()


def _serve_until_done(server: ToolServer, request) -> None:
    while not request.done():
        server.run_next(0.05)


def test_a_call_runs_on_the_thread_that_serves_it(draft):
    with ToolServer(draft.tools()) as server, ThreadPoolExecutor() as pool:
        request = pool.submit(call_tool, server.url, server.token, "propose_view", {"name": "A"})
        _serve_until_done(server, request)
    assert request.result() == "draft A"
    assert draft.changes == [("A", threading.get_ident())]


def test_a_tool_error_is_an_answer_for_the_model(draft):
    with ToolServer(draft.tools()) as server, ThreadPoolExecutor() as pool:
        request = pool.submit(call_tool, server.url, server.token, "propose_view", {"wrong": 1})
        _serve_until_done(server, request)
    assert request.result().startswith("Tool propose_view failed:")


@pytest.mark.parametrize("token", ["", "wrong"])
def test_a_wrong_secret_is_refused(draft, token):
    with (
        ToolServer(draft.tools()) as server,
        pytest.raises(urllib.error.HTTPError) as refusal,
    ):
        call_tool(server.url, token, "propose_view", {"name": "A"})
    assert refusal.value.code == 401
    refusal.value.close()
    assert draft.changes == []


def test_every_server_has_its_own_secret_and_port(draft):
    with ToolServer(draft.tools()) as one, ToolServer(draft.tools()) as two:
        assert one.token != two.token
        assert one.url != two.url
        assert one.url.startswith("http://127.0.0.1:")


def test_a_call_left_when_the_turn_ends_is_refused(draft):
    with ThreadPoolExecutor() as pool:
        with ToolServer(draft.tools()) as server:
            late = pool.submit(call_tool, server.url, server.token, "propose_view", {"name": "A"})
            while server._calls.empty():
                assert not late.done()
        try:
            assert "turn is over" in late.result()
        except OSError:
            pass  # the connection may close before the refusal is sent
    assert draft.changes == []
    with pytest.raises(OSError):
        call_tool(server.url, server.token, "propose_view", {"name": "B"})
