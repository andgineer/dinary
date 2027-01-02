"""Where the analytics chat key comes from: this computer, else the dinary server."""

import asyncio
import http.client
import io
import json
import logging
import traceback
import urllib.error
import urllib.request

import allure
import pytest

import dinary_analytics.chat_key as chat_key_module
from dinary.analytics_chat import key_ref
from dinary_analytics.chat_key import (
    ChatKey,
    KeySource,
    ServerHasNoKeyError,
    ServerUnreachableError,
    chat_badge,
    forget_server_key,
    resolve_chat_key,
)

pytestmark = [allure.epic("Analytics"), allure.feature("Chat key")]

_FAKE_KEY = "fake-server-key-5c1d"
_SERVER = "https://dinary-host.ts.net"


class _Server:
    """Answers the chat-key request with ``answer``: a body to send or an error to raise."""

    def __init__(self) -> None:
        self.urls: list[str] = []
        self.answer: bytes | Exception = self.key(_FAKE_KEY)

    @staticmethod
    def key(value: str, ref: str | None = None) -> bytes:
        return json.dumps({"key_ref": ref or key_ref(), "key": value}).encode()

    def urlopen(self, url, timeout=None):
        assert timeout is not None
        self.urls.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        return io.BytesIO(self.answer)


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(_SERVER, code, "", http.client.HTTPMessage(), io.BytesIO())


@pytest.fixture
def server(monkeypatch, tmp_path) -> _Server:
    monkeypatch.delenv(key_ref(), raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(chat_key_module, "_server_keys", {})
    monkeypatch.setattr(chat_key_module, "get_app_url", lambda: _SERVER)
    fake = _Server()
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    return fake


def test_the_local_key_wins_and_the_server_is_not_asked(server, monkeypatch):
    monkeypatch.setenv(key_ref(), "local")
    assert resolve_chat_key() == ChatKey("local", KeySource.LOCAL)
    assert server.urls == []


def test_a_dotenv_beside_the_cwd_is_a_local_key(server, tmp_path):
    (tmp_path / ".env").write_text(f"{key_ref()}=from-file\n")
    assert resolve_chat_key() == ChatKey("from-file", KeySource.LOCAL)


@pytest.mark.parametrize("line", ["=\n", '="   "\n'])
def test_a_blank_local_key_is_no_key(server, monkeypatch, tmp_path, line):
    monkeypatch.setenv(key_ref(), "  ")
    monkeypatch.setenv(f"{key_ref()}_OTHER", "unrelated")
    (tmp_path / ".env").write_text(key_ref() + line)
    assert resolve_chat_key().source is KeySource.SERVER


def test_the_local_key_is_found_inside_a_running_event_loop(server, monkeypatch):
    """Marimo runs its cells inside one."""
    monkeypatch.setenv(key_ref(), "local")

    async def check() -> ChatKey:
        return resolve_chat_key()

    assert asyncio.run(check()).value == "local"


def test_one_request_serves_several_questions(server):
    for _ in range(3):
        assert resolve_chat_key() == ChatKey(_FAKE_KEY, KeySource.SERVER)
    assert server.urls == [f"{_SERVER}/api/analytics/chat-key"]


def test_another_server_address_is_asked_for_its_own_key(server, monkeypatch):
    resolve_chat_key()
    monkeypatch.setattr(chat_key_module, "get_app_url", lambda: "https://other.ts.net")
    server.answer = server.key("other-key")
    assert resolve_chat_key().value == "other-key"


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (_http_error(404), ServerHasNoKeyError),
        (_Server.key("  "), ServerHasNoKeyError),
        (_Server.key("anthropic", ref="ANOTHER_KEY"), ServerHasNoKeyError),
        (_http_error(500), ServerUnreachableError),
        (urllib.error.URLError("refused"), ServerUnreachableError),
        (TimeoutError("slow"), ServerUnreachableError),
        (http.client.RemoteDisconnected("gone"), ServerUnreachableError),
        (http.client.IncompleteRead(b""), ServerUnreachableError),
        (b"<html>captive portal</html>", ServerUnreachableError),
        (b"[]", ServerUnreachableError),
        (b'{"key_ref": "X", "key": null}', ServerUnreachableError),
    ],
)
def test_a_failure_is_told_apart_and_not_remembered(server, answer, error):
    server.answer = answer
    with pytest.raises(error):
        resolve_chat_key()

    server.answer = server.key(_FAKE_KEY)
    assert resolve_chat_key().value == _FAKE_KEY
    assert len(server.urls) == 2


def test_without_a_server_address_there_is_nobody_to_ask(server, monkeypatch):
    monkeypatch.setattr(chat_key_module, "get_app_url", lambda: None)
    with pytest.raises(ServerUnreachableError):
        resolve_chat_key()
    assert server.urls == []


def test_forgetting_a_rejected_key_keeps_a_newer_one(server):
    rejected = resolve_chat_key()
    forget_server_key(rejected)
    server.answer = server.key("newer")
    newer = resolve_chat_key()
    forget_server_key(rejected)
    assert resolve_chat_key() == newer
    assert len(server.urls) == 2


def test_the_key_is_not_logged_shown_or_written(server, tmp_path, caplog):
    with caplog.at_level(logging.DEBUG):
        key = resolve_chat_key()
    assert _FAKE_KEY not in repr(key) + caplog.text + chat_badge()

    server.answer = server.key(_FAKE_KEY)[:-1]
    forget_server_key(key)
    with pytest.raises(ServerUnreachableError) as failure:
        resolve_chat_key()
    exc = failure.value
    assert exc.__cause__ is None
    assert exc.__suppress_context__
    assert _FAKE_KEY not in "".join(traceback.format_exception(exc))
    written = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert not any(_FAKE_KEY.encode() in path.read_bytes() for path in written)


def test_the_badge_names_the_source_without_asking_the_server(server, monkeypatch):
    assert chat_badge() == "Paid API key · OpenAI · from the server"
    monkeypatch.setenv(key_ref(), "local")
    assert chat_badge() == "Paid API key · OpenAI · from this computer"
    assert server.urls == []
