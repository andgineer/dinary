from unittest.mock import MagicMock, patch

import allure
import httpx
import pytest
from tenacity import RetryError

from _llmbroker_support import build_app_client
from dinary.adapters.rates import nbp, nbs
from dinary.adapters.rates.helpers import _get_json_or_none, _get_json_with_retry

_URL = "https://kurs.resenje.org/api/v1/currencies/eur/rates/2025-02-24"


@pytest.fixture(autouse=True)
def _instant_retries():
    original = _get_json_with_retry.retry.sleep
    _get_json_with_retry.retry.sleep = lambda _: None
    yield
    _get_json_with_retry.retry.sleep = original


def _resp(status: int, body: dict | None = None) -> MagicMock:
    r = MagicMock(spec=httpx.Response)
    r.status_code = status
    if body is not None:
        r.json.return_value = body
    r.raise_for_status = MagicMock(
        side_effect=None
        if status < 400
        else httpx.HTTPStatusError("err", request=MagicMock(), response=r)
    )
    return r


@allure.epic("Currencies")
@allure.feature("Rate resolution")
@allure.story("_get_json_with_retry — HTTP fetch with retry")
class TestGetJsonWithRetry:
    @patch("dinary.adapters.rates.helpers.httpx.get")
    def test_returns_json_on_200(self, mock_get):
        mock_get.return_value = _resp(200, {"rate": 117.32})
        assert _get_json_with_retry(_URL) == {"rate": 117.32}

    @patch("dinary.adapters.rates.helpers.httpx.get")
    def test_returns_none_on_404(self, mock_get):
        mock_get.return_value = _resp(404)
        assert _get_json_with_retry(_URL) is None

    @patch("dinary.adapters.rates.helpers.httpx.get")
    def test_raises_on_500_after_retries(self, mock_get):
        mock_get.return_value = _resp(500)
        with pytest.raises(RetryError):
            _get_json_with_retry(_URL)
        assert mock_get.call_count == 3

    @patch("dinary.adapters.rates.helpers.httpx.get")
    def test_retries_on_network_error_then_succeeds(self, mock_get):
        mock_get.side_effect = [
            httpx.ConnectError("timeout"),
            httpx.ConnectError("timeout"),
            _resp(200, {"rate": 1.0}),
        ]
        assert _get_json_with_retry(_URL) == {"rate": 1.0}
        assert mock_get.call_count == 3

    @patch("dinary.adapters.rates.helpers.httpx.get")
    def test_passes_kwargs_to_httpx(self, mock_get):
        mock_get.return_value = _resp(200, {})
        _get_json_with_retry(_URL, params={"base": "EUR"})
        mock_get.assert_called_once_with(_URL, timeout=10, params={"base": "EUR"})


@allure.epic("Currencies")
@allure.feature("Rate resolution")
@allure.story("_get_json_or_none — HTTP errors as None")
class TestGetJsonOrNone:
    @patch("dinary.adapters.rates.helpers.httpx.get")
    def test_returns_json_on_success(self, mock_get):
        mock_get.return_value = _resp(200, {"exchange_middle": 117.32})
        assert _get_json_or_none(_URL) == {"exchange_middle": 117.32}

    @patch("dinary.adapters.rates.helpers.httpx.get")
    def test_returns_none_on_persistent_500(self, mock_get):
        mock_get.return_value = _resp(500)
        assert _get_json_or_none(_URL) is None

    @patch("dinary.adapters.rates.helpers.httpx.get")
    def test_returns_none_on_network_error(self, mock_get):
        mock_get.side_effect = httpx.ConnectError("timeout")
        assert _get_json_or_none(_URL) is None

    @patch("dinary.adapters.rates.helpers.httpx.get")
    def test_returns_none_on_invalid_json(self, mock_get):
        r = MagicMock(spec=httpx.Response)
        r.status_code = 200
        r.raise_for_status = MagicMock()
        r.json.side_effect = ValueError("not json")
        mock_get.return_value = r
        assert _get_json_or_none(_URL) is None


@allure.epic("Currencies")
@allure.feature("Rate resolution")
@allure.story("The test app downloads no rates")
class TestAppClientStub:
    @staticmethod
    def _assert_no_request():
        with patch("dinary.adapters.rates.helpers.httpx.get") as mock_get:
            assert nbs._get_json_or_none(_URL) is None
            assert nbp._get_json_or_none(_URL) is None
        mock_get.assert_not_called()

    def test_client_fixture(self, client):  # noqa: ARG002
        self._assert_no_request()

    def test_build_app_client(self, db):  # noqa: ARG002
        with build_app_client():
            self._assert_no_request()
