"""The chat's tools over MCP: who may call them, on which thread, and until when."""

import json
import socket
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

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


def _call_and_hang_up(server: ToolServer) -> None:
    """Do what a killed CLI does to a tool call that was still waiting."""
    address = urlsplit(server.url)
    params = {"name": "propose_view", "arguments": {"name": "A"}}
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
    request = (
        f"POST {address.path} HTTP/1.1\r\nHost: {address.netloc}\r\n"
        f"Authorization: Bearer {server.token}\r\nContent-Type: application/json\r\n"
        "Accept: application/json, text/event-stream\r\n"
        f"Content-Length: {len(body)}\r\n\r\n{body}"
    )
    deadline = time.monotonic() + 10
    with socket.create_connection((address.hostname, address.port)) as connection:
        connection.sendall(request.encode())
        while server._calls.empty():
            assert time.monotonic() < deadline
            time.sleep(0.01)
    while not server._calls.queue[0].answer.cancelled():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_a_call_given_up_by_a_killed_cli_does_not_stop_the_shutdown(draft):
    with ToolServer(draft.tools()) as server:
        _call_and_hang_up(server)
    assert not server._thread.is_alive()
    assert draft.changes == []


def test_the_server_shuts_down_even_when_refusing_the_calls_fails(draft, monkeypatch):
    def broken() -> None:
        raise ValueError("surprise")

    with pytest.raises(ValueError, match="surprise"), ToolServer(draft.tools()) as server:
        monkeypatch.setattr(server, "_refuse_waiting_calls", broken)
    assert not server._thread.is_alive()
    with pytest.raises(OSError):
        call_tool(server.url, server.token, "propose_view", {"name": "B"})
