import subprocess
import sys
import tomllib
from pathlib import Path

_ANALYTICS_ONLY = ("sklearn", "numpy", "scipy", "dinary_analytics")


def test_no_server_module_imports_analytics_or_numeric_libraries():
    code = (
        "import importlib, pkgutil, sys, dinary\n"
        "for module in pkgutil.walk_packages(dinary.__path__, 'dinary.'):\n"
        "    importlib.import_module(module.name)\n"
        f"print(sorted({{name.split('.')[0] for name in sys.modules}} & set({_ANALYTICS_ONLY!r})))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    assert result.stdout.strip() == "[]"


def test_numeric_libraries_are_not_server_dependencies():
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    names = " ".join(project["project"]["dependencies"]).lower()
    assert not any(name in names for name in ("scikit-learn", "numpy", "scipy"))


def test_the_analytics_launcher_needs_nothing_from_the_analytics_extra():
    # It manages the service from an install without the extra, before the environment exists.
    code = (
        "import sys, dinary_analytics.launcher\n"
        "extra = {'duckdb', 'marimo', 'mcp', 'altair', 'polars'}\n"
        "print(sorted(extra & set(sys.modules)))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "[]"
