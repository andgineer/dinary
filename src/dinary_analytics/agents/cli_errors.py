"""Turns what a CLI printed about its failure into words for the user."""

import re
from collections.abc import Iterable


class CliError(Exception):
    """A subscription CLI gave no answer.

    ``reason`` is short enough for the badge, such as "limit reached"; ``detail`` adds
    what the CLI said, such as when the limit resets.
    """

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


LIMIT_REACHED = "limit reached"
NOT_SIGNED_IN = "not signed in"

_KNOWN_REASONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\busage limit\b|\bhit your (?:[\w'’-]+ ){0,4}limit\b|\bout of usage credits\b"
            r"|\bquota\b|upgrade your subscription",
            re.IGNORECASE,
        ),
        LIMIT_REACHED,
    ),
    (
        re.compile(
            r"\bnot logged in\b|please run /login|\bcodex login\b|\binvalid api key\b"
            r"|\bunauthorized\b|\boauth token\b.{0,40}\b(?:expired|revoked)\b"
            r"|\blogin (?:has )?expired\b|\bcould not be refreshed\b"
            r"|\bfailed to authenticate\. api error: 401\b"
            # "… or sign in again" is Claude's last resort for a passing problem.
            r"|(?<!\bor )\b(?:sign|log) in again\b",
            re.IGNORECASE,
        ),
        NOT_SIGNED_IN,
    ),
    (
        re.compile(
            r"credit balance.{0,20}(?:too low|insufficient)|insufficient.{0,20}(?:funds|credits)",
            re.IGNORECASE,
        ),
        "out of credit",
    ),
    (
        re.compile(r"overloaded_?error|no capacity available", re.IGNORECASE),
        "overloaded",
    ),
    (
        # A bare 429 also matches process and trace ids.
        re.compile(
            r"rate.?limit|too many requests|\b(?:status|code|http)\b\W{0,10}429",
            re.IGNORECASE,
        ),
        "rate-limited",
    ),
)

_MAX_DETAIL = 300


def cli_error(messages: Iterable[str]) -> CliError:
    """Classify the CLI's own error messages; the transcript around them must not be passed."""
    lines = [line.strip() for line in messages if line.strip()]
    text = "\n".join(lines)
    reason = next((reason for pattern, reason in _KNOWN_REASONS if pattern.search(text)), "failed")
    return CliError(reason, lines[0][:_MAX_DETAIL] if lines else "")
