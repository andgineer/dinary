import json
import shutil
import sys
import tempfile
from pathlib import Path

import _fake_cli
import pytest
from _recurrence_replay_ledger import LedgerWriter

from dinary_analytics.agents.cli_errors import CliError
from dinary_analytics.agents.clis import SubscriptionCli


@pytest.fixture
def writer(tmp_path, blank_db):
    shutil.copy(blank_db, tmp_path / "ledger.db")
    result = LedgerWriter(tmp_path / "ledger.db")
    yield result
    result.con.close()


@pytest.fixture(autouse=True)
def _no_real_cli(monkeypatch):
    """A developer's Codex or Claude would answer a test on their own subscription."""

    def launcher(_self):
        raise CliError("not installed")

    monkeypatch.setattr(SubscriptionCli, "launcher", launcher)


class FakeClis:
    """Makes `codex` and `claude` run tests/_fake_cli.py by the given scenarios."""

    def __init__(self, monkeypatch, folder: Path) -> None:
        self._monkeypatch = monkeypatch
        self.record = folder / "record.jsonl"
        self.installed: dict[str, dict] = {}
        monkeypatch.setattr(SubscriptionCli, "launcher", lambda cli: self._launcher(cli))

    def _launcher(self, cli) -> list[str]:
        if cli.name not in self.installed:
            raise CliError("not installed")
        scenario = {"record": str(self.record), **self.installed[cli.name]}
        self._monkeypatch.setenv("FAKE_CLI", json.dumps(scenario))
        return [sys.executable, _fake_cli.__file__]

    def records(self) -> list[dict]:
        if not self.record.exists():
            return []
        return [json.loads(line) for line in self.record.read_text("utf-8").splitlines()]


@pytest.fixture
def fake_clis(monkeypatch, tmp_path) -> FakeClis:
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    fakes = FakeClis(monkeypatch, tmp_path)
    fakes.installed = {"Codex": {}, "Claude": {}}
    return fakes
