"""Tests for helpers in :mod:`tasks.dev`."""

import json
import os
import sys
import time
from pathlib import Path

import allure
import pytest

import tasks  # noqa: F401 — loads tasks/__init__.py which imports tasks.dev

_dev = sys.modules["tasks.devtools.dev"]


class _FakeContext:
    """Minimal stand-in for an Invoke ``Context`` in build_static tests."""

    def __init__(self, *, build_writer=None) -> None:
        self.commands: list[str] = []
        self.env: dict[str, str] = {}
        self._build_writer = build_writer

    def run(self, cmd, env=None, **_kwargs):
        self.commands.append(cmd)
        self.env.update(env or {})
        if self._build_writer is not None and ("vite" in cmd or "run build" in cmd):
            self._build_writer()


_build_static_fn = _dev.build_static.body  # unwrap @task to call directly


@allure.epic("Infrastructure")
@allure.feature("Deploy")
@allure.story("Build static")
class TestBuildStatic:
    @pytest.fixture
    def fake_repo(self, tmp_path, monkeypatch):
        """Run build_static against a writable scratch repo."""
        (tmp_path / "webapp").mkdir()
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(_dev, "__version__", "1.2.3+gabc1234")
        return tmp_path

    def test_runs_npm_ci_then_build_and_writes_version(self, fake_repo):
        static_dir = fake_repo / "_static"

        def write_index():
            static_dir.mkdir(exist_ok=True)
            (static_dir / "index.html").write_text("<html></html>")

        ctx = _FakeContext(build_writer=write_index)
        _build_static_fn(ctx)

        assert ctx.commands == [
            "npm --prefix webapp ci --no-audit --no-fund",
            "npm --prefix webapp run build",
        ]
        assert (fake_repo / "data" / ".deployed_version").read_text() == "1.2.3+gabc1234"
        assert ctx.env == {"APP_VERSION": "1.2.3+gabc1234"}
        version_json = json.loads((static_dir / "version.json").read_text())
        assert version_json == {"version": "1.2.3+gabc1234"}

    def test_omits_npm_ci_when_node_modules_up_to_date(self, fake_repo):
        (fake_repo / "webapp" / "node_modules").mkdir()
        lock = fake_repo / "webapp" / "package-lock.json"
        lock.write_text("{}")
        node_lock = fake_repo / "webapp" / "node_modules" / ".package-lock.json"
        node_lock.write_text("{}")
        past = time.time() - 60
        os.utime(lock, (past, past))
        static_dir = fake_repo / "_static"

        def write_index():
            static_dir.mkdir(exist_ok=True)
            (static_dir / "index.html").write_text("<html></html>")

        ctx = _FakeContext(build_writer=write_index)
        _build_static_fn(ctx)

        assert ctx.commands == ["npm --prefix webapp run build"]

    def test_runs_npm_ci_when_lockfile_newer_than_installed(self, fake_repo):
        (fake_repo / "webapp" / "node_modules").mkdir()
        node_lock = fake_repo / "webapp" / "node_modules" / ".package-lock.json"
        node_lock.write_text("{}")
        past = time.time() - 60
        os.utime(node_lock, (past, past))
        lock = fake_repo / "webapp" / "package-lock.json"
        lock.write_text("{}")
        static_dir = fake_repo / "_static"

        def write_index():
            static_dir.mkdir(exist_ok=True)
            (static_dir / "index.html").write_text("<html></html>")

        ctx = _FakeContext(build_writer=write_index)
        _build_static_fn(ctx)

        assert ctx.commands == [
            "npm --prefix webapp ci --no-audit --no-fund",
            "npm --prefix webapp run build",
        ]

    def test_raises_when_webapp_missing(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        ctx = _FakeContext()
        with pytest.raises(RuntimeError, match="webapp/ is missing"):
            _build_static_fn(ctx)
        assert ctx.commands == []

    def test_raises_when_vite_produces_no_index(self, fake_repo):
        (fake_repo / "webapp" / "node_modules").mkdir()
        ctx = _FakeContext()
        with pytest.raises(RuntimeError, match="Vite build did not produce"):
            _build_static_fn(ctx)


@allure.epic("Infrastructure")
@allure.feature("Deploy")
class TestEnsureStaticBuilt:
    def test_short_circuits_when_index_exists(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "_static").mkdir()
        (tmp_path / "_static" / "index.html").write_text("<html></html>")
        called: list[Path] = []
        monkeypatch.setattr(_dev, "build_static", lambda c: called.append(Path.cwd()))

        _dev._ensure_static_built(_FakeContext())

        assert called == []

    def test_invokes_build_when_missing(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        called: list[bool] = []
        monkeypatch.setattr(_dev, "build_static", lambda c: called.append(True))

        _dev._ensure_static_built(_FakeContext())

        assert called == [True]

    def test_invokes_build_when_dir_present_but_index_missing(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "_static").mkdir()
        called: list[bool] = []
        monkeypatch.setattr(_dev, "build_static", lambda c: called.append(True))

        _dev._ensure_static_built(_FakeContext())

        assert called == [True]
