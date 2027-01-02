import sys
from pathlib import Path

import allure
import pytest

from dinary.app_data import app_data_dir

pytestmark = [allure.epic("Analytics"), allure.feature("App data folder")]


@pytest.mark.parametrize(
    ("platform", "folder"),
    [
        ("darwin", ("Library", "Application Support", "dinary")),
        ("linux", (".local", "share", "dinary")),
    ],
)
def test_it_is_in_the_home_folder(monkeypatch, platform, folder):
    monkeypatch.setattr(sys, "platform", platform)
    assert app_data_dir() == Path.home().joinpath(*folder)


def test_on_windows_it_is_in_the_local_app_data(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert app_data_dir() == tmp_path / "dinary"


def test_on_windows_without_local_app_data_it_fails(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    with pytest.raises(RuntimeError, match="LOCALAPPDATA not set"):
        app_data_dir()
