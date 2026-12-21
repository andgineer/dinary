import shutil

import pytest
from _recurrence_replay_ledger import LedgerWriter


@pytest.fixture
def writer(tmp_path, blank_db):
    shutil.copy(blank_db, tmp_path / "ledger.db")
    result = LedgerWriter(tmp_path / "ledger.db")
    yield result
    result.con.close()
