"""LLM chat turn for the analytics dashboard.

Calls one paid model directly through the standalone ``llmbroker`` package.
Tool calling drives the draft view (propose_view, query_ledger, …).
"""

import functools
import inspect
import re
import typing
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import llmbroker

from dinary.analytics_chat import CHAT_ALIAS, key_ref
from dinary_analytics.chat_key import (
    ChatKey,
    KeySource,
    ServerHasNoKeyError,
    ServerUnreachableError,
    forget_server_key,
    key_label,
    resolve_chat_key,
)

_SERVER_HAS_NO_KEY = (
    "**The server has no key for the AI chat.** Add `{ref}` to `.deploy/.env` and deploy "
    "the server, then press 🔁 Retry."
)
_SERVER_UNREACHABLE = (
    "**The dinary server is unreachable, so the AI chat has no key.** Check that Tailscale is "
    "connected and the server is running, then press 🔁 Retry."
)
_KEY_REJECTED = {
    KeySource.LOCAL: (
        "**The AI model rejected the key from this computer.** Correct `{ref}` in "
        "`.deploy/.env`, or in your shell if that file does not set it, and restart "
        "`inv analytics`."
    ),
    KeySource.SERVER: (
        "**The AI model rejected the key from the server.** Replace `{ref}` in the server's "
        "`.deploy/.env` and deploy the server, then press 🔁 Retry."
    ),
}


@dataclass(frozen=True)
class ChatReply:
    """What the chat shows; ``answered_by`` is None when no model answered."""

    text: str
    answered_by: str | None = None


# First match wins, so a subclass has to precede its base.
_ERROR_REPLIES: tuple[tuple[type[Exception], str], ...] = (
    (
        llmbroker.ToolLoopLimitError,
        "**The model kept calling tools without answering.** Rephrase and retry.",
    ),
    (
        llmbroker.RateLimitError,
        "**The AI model is rate-limited right now.** Press 🔁 Retry in a moment.",
    ),
    (llmbroker.LLMTimeoutError, "**The AI model did not answer in time.** Press 🔁 Retry."),
    (llmbroker.LLMRequestError, "**AI model unavailable:** {detail}"),
)

_JSON_TYPES: dict[type, str] = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
}


# Functions defined inside Marimo cells get a `_cell_<id>_` prefix on __name__.
_CELL_PREFIX = re.compile(r"^_cell_[A-Za-z0-9]+_")


def tool_name(fn: Callable[..., object]) -> str:
    """Clean a Python tool callable's name into a stable LLM-facing tool name.

    Strips Marimo's cell prefix, leading/trailing underscores and a trailing `_fn`,
    so the names match what the system prompt references (e.g. propose_view).
    """
    name = _CELL_PREFIX.sub("", fn.__name__).strip("_")
    return name[:-3] if name.endswith("_fn") else name


def _json_type(annotation: object) -> dict:
    origin = typing.get_origin(annotation)
    if origin in (list, set, tuple):
        return {"type": "array", "items": {}}
    if origin is dict or annotation is dict:
        return {"type": "object"}
    if isinstance(annotation, type) and annotation in _JSON_TYPES:
        return {"type": _JSON_TYPES[annotation]}
    return {"type": "string"}


def _tool_schema(fn: Callable[..., object]) -> dict:
    properties: dict[str, dict] = {}
    required: list[str] = []
    for name, param in inspect.signature(fn).parameters.items():
        properties[name] = _json_type(param.annotation)
        if param.default is inspect.Parameter.empty:
            required.append(name)
    return {
        "type": "function",
        "function": {
            "name": tool_name(fn),
            "description": inspect.getdoc(fn) or "",
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


def _messages(
    system_prompt: str,
    history: Sequence[dict[str, str]],
    user_text: str,
) -> list[dict]:
    return [
        {"role": "system", "content": system_prompt},
        *(
            {"role": "assistant" if m["role"] == "model" else "user", "content": m["content"]}
            for m in history
        ),
        {"role": "user", "content": user_text},
    ]


@dataclass
class _Turn:
    messages: list[dict]
    tools: Sequence[Callable[..., object]]
    tool_has_run: bool = False

    def _tracked(self, fn: Callable[..., object]) -> Callable[..., object]:
        @functools.wraps(fn)
        def call(*args: object, **kwargs: object) -> object:
            self.tool_has_run = True
            return fn(*args, **kwargs)

        return call

    def ask(self, key: ChatKey) -> str:
        secrets = llmbroker.DictSecrets({key_ref(): key.value})
        with (
            llmbroker.Broker(direct=[CHAT_ALIAS], secrets=secrets) as llms,
            llms.direct(CHAT_ALIAS) as model,
        ):
            result = llmbroker.run_tool_loop(
                model,
                self.messages,
                tools=[_tool_schema(fn) for fn in self.tools],
                dispatch={tool_name(fn): self._tracked(fn) for fn in self.tools},
            )
        return result.text or "*(view updated — see the draft below)*"


def _changed_key(rejected: ChatKey) -> ChatKey | None:
    try:
        fresh = resolve_chat_key()
    except (ServerHasNoKeyError, ServerUnreachableError):
        return None
    if fresh.value == rejected.value:
        forget_server_key(fresh)
        return None
    return fresh


def _answer(turn: _Turn, key: ChatKey, *, may_retry: bool = True) -> ChatReply:
    try:
        return ChatReply(turn.ask(key), key_label(key.source))
    except llmbroker.AuthError:
        if key.source is KeySource.SERVER:
            forget_server_key(key)
            # Repeating a turn whose tools ran would change the draft twice.
            fresh = _changed_key(key) if may_retry and not turn.tool_has_run else None
            if fresh is not None:
                return _answer(turn, fresh, may_retry=False)
        return ChatReply(_KEY_REJECTED[key.source].format(ref=key_ref()))
    except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
        return ChatReply(_error_text(exc, key))


def run_chat_turn(
    system_prompt: str,
    tools: Sequence[Callable[..., object]],
    history: Sequence[dict[str, str]],
    user_text: str,
) -> ChatReply:
    """Send history + user_text to the chat model and return the reply.

    history items are {"role": "user"|"model", "content": str}. Provider/network
    errors (including rate limits) are returned as user-facing text, not raised.
    """
    try:
        key = resolve_chat_key()
    except ServerHasNoKeyError:
        return ChatReply(_SERVER_HAS_NO_KEY.format(ref=key_ref()))
    except ServerUnreachableError:
        return ChatReply(_SERVER_UNREACHABLE)
    return _answer(_Turn(_messages(system_prompt, history, user_text), tools), key)


def _error_text(exc: Exception, key: ChatKey) -> str:
    template = next(
        (text for kind, text in _ERROR_REPLIES if isinstance(exc, kind)),
        "**AI error:** {detail}",
    )
    # An HTTP client quotes a header it cannot send, and the key travels in one.
    return template.format(detail=str(exc).replace(key.value, "***")[:300])
