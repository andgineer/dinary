"""The environment a subscription CLI runs in."""

import os

# No CLI sees a vendor's API key or billing switch, nor the session variables of a Claude
# Code that started analytics: with them it would bill a key instead of the subscription.
_STRIPPED_VARIABLES = frozenset(
    {
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
        "CLAUDECODE",
        "CLAUDE_PID",
        "CLAUDE_EFFORT",
    },
)
# Includes the CLAUDE_CODE_USE_BEDROCK, _VERTEX and _FOUNDRY billing switches.
_STRIPPED_PREFIXES = ("CLAUDE_CODE_",)
# A subscription login from `claude setup-token`, not an API key, so it stays.
_KEPT_VARIABLES = frozenset({"CLAUDE_CODE_OAUTH_TOKEN"})


def agent_env() -> dict[str, str]:
    """Return the user's environment without keys, billing switches and session variables."""
    return {
        name: value
        for name, value in os.environ.items()
        if name in _KEPT_VARIABLES
        or (name not in _STRIPPED_VARIABLES and not name.startswith(_STRIPPED_PREFIXES))
    }
