"""The paid model the analytics chat calls, shared by the server and the analytics app."""

import llmbroker

CHAT_ALIAS = "gpt-fast"


def _provider() -> llmbroker.CuratedProvider:
    # The catalog copy already on this machine, never the network.
    return next(row for row in llmbroker.curated_paid() if row.alias == CHAT_ALIAS).provider


def key_ref() -> str:
    """The environment variable name of the chat model's key."""
    return _provider().api_key_ref


def provider_label() -> str:
    """The company that receives the chat's questions and query results."""
    return _provider().label
