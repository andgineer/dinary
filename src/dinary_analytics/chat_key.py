"""Where the analytics chat gets its API key: this computer first, then the dinary server."""

import asyncio
import contextlib
import http.client
import json
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum

import llmbroker

from dinary.analytics_chat import key_ref, provider_label
from dinary_analytics.refresh import get_app_url

_REQUEST_TIMEOUT_SECONDS = 10


class KeySource(StrEnum):
    """Where a key was found."""

    LOCAL = "from this computer"
    SERVER = "from the server"


@dataclass(frozen=True)
class ChatKey:
    value: str = field(repr=False)
    source: KeySource


class ServerHasNoKeyError(Exception):
    """The server answered that it has no key for the chat."""


class ServerUnreachableError(Exception):
    """The server could not be asked for the key."""


_lock = threading.Lock()
# Keyed by server address, so a changed address is asked again.
_server_keys: dict[str, str] = {}


def local_key() -> str | None:
    """Return the key set on this computer, or None when it is absent or blank."""

    async def resolve() -> str | None:
        with contextlib.suppress(KeyError):
            return (await llmbroker.Secrets(".env").resolve(key_ref())).strip()
        return None

    # Marimo already runs an event loop on the calling thread.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(resolve())).result()


def _request_server_key(app_url: str) -> str:
    # The causes are dropped: a JSON error carries the whole response, key included.
    try:
        with urllib.request.urlopen(  # noqa: S310 - the address the user configured locally
            f"{app_url}/api/analytics/chat-key",
            timeout=_REQUEST_TIMEOUT_SECONDS,
        ) as resp:
            answer = json.loads(resp.read())
        ref, key = answer["key_ref"], answer["key"].strip()
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code == http.client.NOT_FOUND:
            raise ServerHasNoKeyError from None
        raise ServerUnreachableError from None
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
        raise ServerUnreachableError from None
    # A server on another catalog version may hold another provider's key.
    if ref != key_ref() or not key:
        raise ServerHasNoKeyError
    return key


def _server_key() -> str:
    app_url = get_app_url()
    if app_url is None:
        raise ServerUnreachableError
    with _lock:
        if app_url not in _server_keys:
            _server_keys[app_url] = _request_server_key(app_url)
        return _server_keys[app_url]


def resolve_chat_key() -> ChatKey:
    """Return the key for the next call; ask the server only when it is not known yet."""
    local = local_key()
    if local:
        return ChatKey(local, KeySource.LOCAL)
    return ChatKey(_server_key(), KeySource.SERVER)


def forget_server_key(rejected: ChatKey) -> None:
    """Make the next lookup ask the server again, unless a newer key is already known."""
    with _lock:
        for app_url, value in list(_server_keys.items()):
            if value == rejected.value:
                del _server_keys[app_url]


def key_label(source: KeySource) -> str:
    """Name the paid key from ``source`` for the user, without showing it."""
    return f"Paid API key · {provider_label()} · {source}"


def chat_badge() -> str:
    """Name the key the next question will use, without asking the server."""
    return key_label(KeySource.LOCAL if local_key() else KeySource.SERVER)
