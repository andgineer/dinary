"""Serves one chat turn's tools over MCP to the CLI that answers it."""

import asyncio
import contextlib
import hmac
import http
import queue
import secrets
import socket
import threading
import time
from collections.abc import AsyncIterator
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Self

import uvicorn
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Mount
from starlette.types import Receive, Scope, Send

from dinary_analytics.chat_tools import ChatTools

_START_TIMEOUT_SECONDS = 10
_STOP_TIMEOUT_SECONDS = 5
_TURN_IS_OVER = "this chat turn is over"


class ToolServerError(Exception):
    """The tool server did not start."""


@dataclass
class _Call:
    name: str
    arguments: dict
    answer: Future[str] = field(default_factory=Future)


class ToolServer:
    """Listens on a free local port for as long as the ``with`` block runs.

    A request only queues the call: Marimo state can be changed only on the chat's own
    thread, which runs the queued calls through ``run_next``.
    """

    def __init__(self, tools: ChatTools) -> None:
        self.token = secrets.token_urlsafe(32)
        self.url = ""
        self._tools = tools
        self._calls: queue.Queue[_Call] = queue.Queue()
        self._closed = False
        self._lock = threading.Lock()
        self._manager = StreamableHTTPSessionManager(self._mcp(), stateless=True)
        app = Starlette(routes=[Mount("/mcp", app=self._authorized)], lifespan=self._lifespan)
        self._server = uvicorn.Server(
            uvicorn.Config(
                app,
                # Marimo runs in this process and owns the logging setup.
                log_config=None,
                timeout_graceful_shutdown=1,
                ws="none",
            ),
        )
        self._socket = socket.socket()
        self._thread = threading.Thread(
            target=self._server.run,
            kwargs={"sockets": [self._socket]},
            daemon=True,
        )

    def _mcp(self) -> Server:
        server: Server = Server("dinary-chat")

        @server.list_tools()
        async def list_tools() -> list[types.Tool]:
            return [
                types.Tool(
                    name=schema["function"]["name"],
                    description=schema["function"]["description"],
                    inputSchema=schema["function"]["parameters"],
                )
                for schema in self._tools.schemas
            ]

        # Wrong arguments reach the tool, so the model reads the same error on every route.
        @server.call_tool(validate_input=False)
        async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
            call = _Call(name, arguments)
            with self._lock:
                if self._closed:
                    raise RuntimeError(_TURN_IS_OVER)
                self._calls.put(call)
            return [types.TextContent(type="text", text=await asyncio.wrap_future(call.answer))]

        return server

    @contextlib.asynccontextmanager
    async def _lifespan(self, _app: Starlette) -> AsyncIterator[None]:
        async with self._manager.run():
            yield

    async def _authorized(self, scope: Scope, receive: Receive, send: Send) -> None:
        given = dict(scope["headers"]).get(b"authorization", b"")
        if hmac.compare_digest(given, f"Bearer {self.token}".encode()):
            await self._manager.handle_request(scope, receive, send)
        else:
            refusal = PlainTextResponse("wrong secret", status_code=http.HTTPStatus.UNAUTHORIZED)
            await refusal(scope, receive, send)

    def __enter__(self) -> Self:
        try:
            self._socket.bind(("127.0.0.1", 0))
            self.url = f"http://127.0.0.1:{self._socket.getsockname()[1]}/mcp/"
            self._thread.start()
            deadline = time.monotonic() + _START_TIMEOUT_SECONDS
            while not self._server.started:
                if not self._thread.is_alive() or time.monotonic() > deadline:
                    raise ToolServerError("the chat's tool server did not start")
                time.sleep(0.01)
        except BaseException:
            self._close()
            raise
        return self

    def __exit__(self, *_exc: object) -> None:
        self._close()

    def _close(self) -> None:
        with self._lock:
            self._closed = True
        try:
            self._refuse_waiting_calls()
        finally:
            self._server.should_exit = True
            if self._thread.ident is not None:
                self._thread.join(_STOP_TIMEOUT_SECONDS)
            self._socket.close()

    def _refuse_waiting_calls(self) -> None:
        with contextlib.suppress(queue.Empty):
            while True:
                answer = self._calls.get_nowait().answer
                # False when the CLI has already given up on this call.
                if answer.set_running_or_notify_cancel():
                    answer.set_exception(RuntimeError(_TURN_IS_OVER))

    def run_next(self, timeout: float) -> None:
        """Wait up to ``timeout`` seconds for a tool call and run it on this thread."""
        try:
            call = self._calls.get(timeout=timeout)
        except queue.Empty:
            return
        # False when the CLI has already given up on this call.
        if call.answer.set_running_or_notify_cancel():
            call.answer.set_result(self._tools.call(call.name, call.arguments))
