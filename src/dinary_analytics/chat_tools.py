"""The chat's Python tools as a model sees them, and a record of what they did."""

import functools
import inspect
import json
import re
import typing
from collections.abc import Callable, Mapping, Sequence

from llmbroker.tool_loop import execute_tool_calls

_JSON_TYPES: dict[type, str] = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
}

# Functions defined inside Marimo cells get a `_cell_<id>_` prefix on __name__.
_CELL_PREFIX = re.compile(r"^_cell_[A-Za-z0-9]+_")

# A tool missing here counts as one that changes the draft or the saved views.
HARMLESS_TOOLS = frozenset({"query_ledger", "query_summary", "suggest_next"})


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


def tool_schema(fn: Callable[..., object]) -> dict:
    """Describe a tool callable in the chat-completions function format."""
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


class ChatTools:
    """The tools of one attempt to answer, remembering which kinds have run."""

    def __init__(self, tools: Sequence[Callable[..., object]]) -> None:
        self.schemas = [tool_schema(fn) for fn in tools]
        self.dispatch = {tool_name(fn): self._tracked(fn) for fn in tools}
        self.has_run = False
        self.may_have_changed_views = False

    def _tracked(self, fn: Callable[..., object]) -> Callable[..., object]:
        @functools.wraps(fn)
        def call(*args: object, **kwargs: object) -> object:
            self.has_run = True
            if tool_name(fn) not in HARMLESS_TOOLS:
                self.may_have_changed_views = True
            return fn(*args, **kwargs)

        return call

    def call(self, name: str, arguments: Mapping[str, object]) -> str:
        """Run one tool the way llmbroker's tool loop does, its errors included."""
        request = {"function": {"name": name, "arguments": json.dumps(arguments)}}
        return execute_tool_calls([request], self.dispatch)[0]["content"]
