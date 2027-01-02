"""Tests for the shared Google Sheets client."""

import socket

import allure
import pytest
import requests
from google.auth.credentials import AnonymousCredentials

from dinary.adapters import sheets_client
from dinary.background.sheet_logging.backoff import is_transient


@pytest.fixture(autouse=True)
def _fresh_client(monkeypatch):
    monkeypatch.setattr(sheets_client, "_gc", None)
    monkeypatch.setattr(
        sheets_client.Credentials,
        "from_service_account_file",
        lambda *_args, **_kwargs: AnonymousCredentials(),
    )


@pytest.fixture
def silent_server_url():
    """Accepts connections and never answers."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield f"http://127.0.0.1:{server.getsockname()[1]}/"


@allure.epic("Sheets Sync")
@allure.feature("Google client")
class TestRequestTimeout:
    def test_limit_is_two_minutes(self):
        assert sheets_client._get_client().http_client.timeout == 120

    def test_unanswered_request_ends_as_a_transient_error(self, monkeypatch, silent_server_url):
        monkeypatch.setattr(sheets_client, "_REQUEST_TIMEOUT_SEC", 0.2)
        client = sheets_client._get_client()
        with pytest.raises(requests.exceptions.ReadTimeout) as caught:
            client.http_client.request("get", silent_server_url)
        assert is_transient(caught.value)
