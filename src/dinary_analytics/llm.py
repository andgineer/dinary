"""LLM chat turn for the analytics dashboard.

Asks a signed-in Codex or Claude subscription through its CLI, or one paid model directly
through the standalone ``llmbroker`` package. Tool calling drives the draft view
(propose_view, query_ledger, …).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import llmbroker

from dinary.analytics_chat import CHAT_ALIAS, key_ref
from dinary_analytics.agents.access import subscriptions
from dinary_analytics.agents.cli_errors import CliError
from dinary_analytics.agents.clis import Question, SubscriptionCli
from dinary_analytics.chat_key import (
    ChatKey,
    KeySource,
    ServerHasNoKeyError,
    ServerUnreachableError,
    forget_server_key,
    key_label,
    resolve_chat_key,
)
from dinary_analytics.chat_route import (
    ROUTE_CLIS,
    Route,
    skipped_label,
    subscription_label,
    with_reasons,
)
from dinary_analytics.chat_tools import ChatTools

_NO_TEXT = "*(view updated — see the draft below)*"
_CLI_INSTRUCTIONS = (
    "You answer inside the dinary analytics page. Your only tools are those of the `dinary` "
    "MCP server, under the names used above; you have no files, shell or web access."
)
_CHOOSE_ANOTHER = (
    "The paid API key is not used while this subscription is chosen. Press 🔁 Retry later, or "
    "choose another option beside the question box."
)
_NOT_REPEATED = (
    "It had already changed the draft or the pinned views, so the question was not repeated "
    "elsewhere. Check them, then press 🔁 Retry or ask for the next step."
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
        "**The AI model rejected the key from this computer.** Correct `{ref}` "
        "where you set it: in your shell, or in `.deploy/.env` if you start analytics from a "
        "checkout. Then restart analytics."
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


def _question(
    system_prompt: str,
    history: Sequence[dict[str, str]],
    user_text: str,
) -> Question:
    earlier = "\n\n".join(
        f"{'Analyst' if m['role'] == 'model' else 'User'}: {m['content']}" for m in history
    )
    return Question(
        instructions=f"{system_prompt}\n\n{_CLI_INSTRUCTIONS}",
        conversation=(
            f"The conversation so far:\n\n{earlier}\n\nThe user's new message:\n\n{user_text}"
            if earlier
            else user_text
        ),
    )


@dataclass
class _Turn:
    messages: list[dict]
    tools: ChatTools

    def ask(self, key: ChatKey) -> str:
        secrets = llmbroker.DictSecrets({key_ref(): key.value})
        with (
            llmbroker.Broker(direct=[CHAT_ALIAS], secrets=secrets) as llms,
            llms.direct(CHAT_ALIAS) as model,
        ):
            result = llmbroker.run_tool_loop(
                model,
                self.messages,
                tools=self.tools.schemas,
                dispatch=self.tools.dispatch,
            )
        return result.text or _NO_TEXT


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
            fresh = _changed_key(key) if may_retry and not turn.tools.has_run else None
            if fresh is not None:
                return _answer(turn, fresh, may_retry=False)
        return ChatReply(_KEY_REJECTED[key.source].format(ref=key_ref()))
    except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
        return ChatReply(_error_text(exc, key))


def _ask_api_key(turn: _Turn) -> ChatReply:
    try:
        key = resolve_chat_key()
    except ServerHasNoKeyError:
        return ChatReply(_SERVER_HAS_NO_KEY.format(ref=key_ref()))
    except ServerUnreachableError:
        return ChatReply(_SERVER_UNREACHABLE)
    return _answer(turn, key)


def _ask_cli(cli: SubscriptionCli, question: Question, tools: ChatTools) -> str:
    try:
        answer = cli.ask(question, tools)
    except CliError:
        raise
    except Exception as exc:
        raise CliError("failed", str(exc)[:300]) from exc
    if not answer and not tools.may_have_changed_views:
        raise CliError("gave no answer")
    return answer or _NO_TEXT


def _ask_subscription(cli: SubscriptionCli, question: Question, tools: ChatTools) -> str:
    # Looked up every time: a CLI that now holds an API key would be billed to that key.
    problem = subscriptions.login_problem(cli)
    if problem is not None:
        raise CliError(problem)
    try:
        answer = _ask_cli(cli, question, tools)
    except CliError as exc:
        subscriptions.failed(cli, exc)
        raise
    subscriptions.answered(cli)
    return answer


def _cli_failure(cli: SubscriptionCli, error: CliError, hint: str) -> ChatReply:
    detail = f"\n\n{error.detail}" if error.detail else ""
    return ChatReply(f"**{skipped_label(cli, error.reason)}.** {hint}{detail}")


def _after_subscriptions(reply: ChatReply, skipped: Sequence[str]) -> ChatReply:
    if reply.answered_by is not None:
        return ChatReply(reply.text, with_reasons(reply.answered_by, skipped))
    if skipped:
        return ChatReply(f"{reply.text}\n\nSubscriptions: {', '.join(skipped)}.")
    return reply


def run_chat_turn(
    system_prompt: str,
    tools: Sequence[Callable[..., object]],
    history: Sequence[dict[str, str]],
    user_text: str,
    route: Route = Route.AUTOMATIC,
) -> ChatReply:
    """Answer user_text over the chosen route and return the reply.

    history items are {"role": "user"|"model", "content": str}. Every failure, a rate
    limit included, is returned as user-facing text, not raised.
    """
    explicit = route in (Route.CODEX, Route.CLAUDE)
    question = _question(system_prompt, history, user_text)
    skipped: list[str] = []
    for cli in ROUTE_CLIS[route]:
        failure = None if explicit else subscriptions.recent_failure(cli)
        if failure is not None:
            skipped.append(skipped_label(cli, failure))
            continue
        attempt = ChatTools(tools)
        try:
            answer = _ask_subscription(cli, question, attempt)
        except CliError as exc:
            if explicit:
                return _cli_failure(cli, exc, _CHOOSE_ANOTHER)
            if attempt.may_have_changed_views:
                return _cli_failure(cli, exc, _NOT_REPEATED)
            skipped.append(skipped_label(cli, exc.reason))
        else:
            return ChatReply(answer, with_reasons(subscription_label(cli), skipped))
    turn = _Turn(_messages(system_prompt, history, user_text), ChatTools(tools))
    return _after_subscriptions(_ask_api_key(turn), skipped)


def _error_text(exc: Exception, key: ChatKey) -> str:
    template = next(
        (text for kind, text in _ERROR_REPLIES if isinstance(exc, kind)),
        "**AI error:** {detail}",
    )
    # An HTTP client quotes a header it cannot send, and the key travels in one.
    return template.format(detail=str(exc).replace(key.value, "***")[:300])
