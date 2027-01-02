from unittest.mock import patch
from datetime import datetime, timedelta

import allure
from google.auth.exceptions import RefreshError, TransportError

from dinary.background.sheet_logging import backoff
from dinary.background.sheet_logging.backoff import Backoff, is_transient

from _sheet_logging_helpers import api_error


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
class TestBackoff:
    def test_delay_doubles_up_to_the_cap_and_reset_restarts_it(self):
        start = datetime(2026, 5, 1, 12)
        breaker = Backoff("test")

        def active_after(seconds: float) -> bool:
            clock.now.return_value = start + timedelta(seconds=seconds)
            active = breaker.is_active()
            clock.now.return_value = start
            return active

        with patch.object(backoff, "datetime") as clock:
            clock.now.return_value = start
            assert not breaker.is_active()
            for delay in (60, 120, 240, 480, 960, 1800, 1800):
                breaker.activate()
                assert active_after(delay - 1)
                assert not active_after(delay)
            breaker.reset()
            assert not breaker.is_active()
            breaker.activate()
            assert not active_after(60)

    def test_instances_are_independent(self):
        tripped, other = Backoff("a"), Backoff("b")
        tripped.activate()
        assert tripped.is_active()
        assert not other.is_active()


@allure.epic("Sheets Sync")
@allure.feature("Sheet logging")
class TestTransientClassification:
    """A rate limit is a 4xx that self-heals, so it must reach the circuit breaker
    instead of poisoning the row — poisoned is terminal and needs a manual requeue."""

    def test_rate_limit_429_is_transient(self):
        exc = api_error(
            429,
            {
                "error": {
                    "code": 429,
                    "message": "Quota exceeded for quota metric 'Read requests'",
                    "status": "RESOURCE_EXHAUSTED",
                },
            },
        )
        assert is_transient(exc) is True

    def test_per_user_rate_limit_403_is_transient(self):
        exc = api_error(
            403,
            {
                "error": {
                    "code": 403,
                    "message": "User Rate Limit Exceeded",
                    "status": "PERMISSION_DENIED",
                    "errors": [{"reason": "userRateLimitExceeded"}],
                },
            },
        )
        assert is_transient(exc) is True

    def test_permission_denied_403_stays_permanent(self):
        exc = api_error(
            403,
            {
                "error": {
                    "code": 403,
                    "message": "The caller does not have permission",
                    "status": "PERMISSION_DENIED",
                },
            },
        )
        assert is_transient(exc) is False

    def test_not_found_404_stays_permanent(self):
        exc = api_error(404, {"error": {"code": 404, "message": "Requested entity was not found"}})
        assert is_transient(exc) is False

    def test_server_error_500_is_transient(self):
        exc = api_error(500, {"error": {"code": 500, "message": "Internal error"}})
        assert is_transient(exc) is True

    def test_connection_error_is_transient(self):
        assert is_transient(ConnectionError("reset by peer")) is True

    def test_network_failure_during_token_refresh_is_transient(self):
        assert is_transient(TransportError("connection reset")) is True

    def test_retryable_token_refresh_error_is_transient(self):
        assert is_transient(RefreshError("server error", retryable=True)) is True

    def test_rejected_credentials_stay_permanent(self):
        assert is_transient(RefreshError("invalid_grant")) is False

    def test_plain_exception_is_permanent(self):
        assert is_transient(ValueError("bad category")) is False
