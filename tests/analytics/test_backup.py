import shutil
import subprocess

import allure
import pytest

import dinary_analytics.backup as backup_module
import dinary_analytics.paths as paths_module
import dinary_analytics.settings as settings_module
from dinary_analytics.backup import backup_to_file, restore_from_file
from dinary_analytics.settings import get_config, set_config

pytestmark = pytest.mark.skipif(
    shutil.which("zstd") is None,
    reason="zstd not installed",
)


@pytest.fixture
def analytics_db(tmp_path, monkeypatch):
    db = tmp_path / "analytics.sqlite"
    monkeypatch.setattr(paths_module, "ANALYTICS_DB_PATH", db)
    monkeypatch.setattr(settings_module, "ANALYTICS_DB_PATH", db)
    monkeypatch.setattr(backup_module, "ANALYTICS_DB_PATH", db)
    set_config("test_key", "hello", db_path=db)
    set_config("another", "world", db_path=db)
    return db


@allure.epic("Analytics")
@allure.feature("Backup")
def test_backup_creates_file(tmp_path, analytics_db):
    archive = tmp_path / "backup.db.zst"
    backup_to_file(archive)
    assert archive.exists()
    assert archive.stat().st_size > 0


@allure.epic("Analytics")
@allure.feature("Backup")
def test_backup_then_restore_recovers_data(tmp_path, analytics_db, monkeypatch):
    archive = tmp_path / "backup.db.zst"
    backup_to_file(archive)

    restored_db = tmp_path / "restored.sqlite"
    monkeypatch.setattr(backup_module, "ANALYTICS_DB_PATH", restored_db)
    monkeypatch.setattr(settings_module, "ANALYTICS_DB_PATH", restored_db)

    restore_from_file(archive)

    assert get_config("test_key", db_path=restored_db) == "hello"
    assert get_config("another", db_path=restored_db) == "world"


@allure.epic("Analytics")
@allure.feature("Backup")
def test_restore_replaces_data_and_keeps_the_previous_copy(tmp_path, analytics_db):
    archive = tmp_path / "backup.db.zst"
    backup_to_file(archive)
    set_config("test_key", "changed", db_path=analytics_db)

    restore_from_file(archive)

    assert get_config("test_key", db_path=analytics_db) == "hello"
    (previous,) = tmp_path.glob("analytics.sqlite.before-restore-*")
    assert get_config("test_key", db_path=previous) == "changed"


@allure.epic("Analytics")
@allure.feature("Backup")
def test_restore_rejects_a_foreign_archive(tmp_path, analytics_db):
    foreign = tmp_path / "data.mdb"
    foreign.write_bytes(b"not a sqlite database" * 100)
    archive = tmp_path / "foreign.db.zst"
    subprocess.run(["zstd", "-q", str(foreign), "-o", str(archive)], check=True)

    with pytest.raises(SystemExit):
        restore_from_file(archive)

    assert get_config("test_key", db_path=analytics_db) == "hello"
    assert not list(tmp_path.glob("analytics.sqlite.before-restore-*"))


@allure.epic("Analytics")
@allure.feature("Backup")
def test_backup_missing_db_exits(tmp_path, monkeypatch):
    monkeypatch.setattr(backup_module, "ANALYTICS_DB_PATH", tmp_path / "nonexistent.sqlite")
    with pytest.raises(SystemExit):
        backup_to_file(tmp_path / "out.db.zst")


@allure.epic("Analytics")
@allure.feature("Backup")
def test_restore_missing_file_exits(tmp_path, analytics_db):
    with pytest.raises(SystemExit):
        restore_from_file(tmp_path / "ghost.db.zst")
