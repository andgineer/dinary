"""Circuit breaker shared by the expense and income exporters."""

import logging
from datetime import datetime, timedelta

import gspread
from google.auth.exceptions import GoogleAuthError, TransportError

logger = logging.getLogger(__name__)

_INITIAL_SEC = 60.0
_MAX_SEC = 1800.0

_HTTP_CLIENT_ERROR_MIN = 400
_HTTP_CLIENT_ERROR_MAX = 499
_HTTP_TOO_MANY_REQUESTS = 429
_QUOTA_STATUS = "RESOURCE_EXHAUSTED"
_QUOTA_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"})


class Backoff:
    def __init__(self, name: str) -> None:
        self._name = name
        self._until: datetime | None = None
        self._delay_sec = 0.0

    def is_active(self) -> bool:
        return self._until is not None and datetime.now() < self._until

    def activate(self) -> None:
        self._delay_sec = min(self._delay_sec * 2, _MAX_SEC) if self._delay_sec else _INITIAL_SEC
        self._until = datetime.now() + timedelta(seconds=self._delay_sec)
        logger.warning("%s circuit breaker: backoff for %.0fs", self._name, self._delay_sec)

    def reset(self) -> None:
        self._until = None
        self._delay_sec = 0.0


def _api_error_code(exc: gspread.exceptions.APIError) -> int:
    code = getattr(exc, "code", None) or getattr(
        getattr(exc, "response", None),
        "status_code",
        500,
    )
    try:
        return int(code)
    except (TypeError, ValueError):
        return 500


def _is_quota_error(exc: gspread.exceptions.APIError) -> bool:
    """Sheets answers a rate limit with 429/``RESOURCE_EXHAUSTED``, but per-user limits
    still arrive as a plain 403 carrying only ``reason: userRateLimitExceeded``."""
    error = getattr(exc, "error", None)
    if not isinstance(error, dict):
        return False
    if error.get("status") == _QUOTA_STATUS:
        return True
    details = error.get("errors")
    if not isinstance(details, list):
        return False
    return any(isinstance(d, dict) and d.get("reason") in _QUOTA_REASONS for d in details)


def is_transient(exc: Exception) -> bool:
    """Return True for errors that should trigger the circuit breaker backoff."""
    if isinstance(exc, gspread.exceptions.APIError):
        code = _api_error_code(exc)
        if code == _HTTP_TOO_MANY_REQUESTS or _is_quota_error(exc):
            return True
        return not (_HTTP_CLIENT_ERROR_MIN <= code <= _HTTP_CLIENT_ERROR_MAX)
    if isinstance(exc, GoogleAuthError):
        return isinstance(exc, TransportError) or exc.retryable
    return isinstance(exc, ConnectionError | TimeoutError | OSError)
