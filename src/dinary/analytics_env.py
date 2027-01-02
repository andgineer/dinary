"""The private environment that `dinary analytics` installs the dashboard into and runs it from."""

import hashlib
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from dinary import __version__
from dinary.app_data import app_data_dir
from dinary.version import file_url_path, install_origin, installed_files_digest

DASHBOARD_PORT = 2718
LAUNCHER = "dinary_analytics.launcher"
UV_INSTALL_URL = "https://docs.astral.sh/uv/getting-started/installation/"


@dataclass(frozen=True)
class Source:
    """What to install, and a stamp that changes when it has to be installed again."""

    arguments: tuple[str, ...]
    stamp: str


def _editable_source(checkout: Path) -> Source:
    requirement = f"{checkout}[analytics]"
    # The code follows the checkout by itself; only changed dependencies need an install.
    project = checkout / "pyproject.toml"
    digest = hashlib.sha256(project.read_bytes()).hexdigest() if project.is_file() else ""
    return Source(("-e", requirement), f"-e {requirement}\n{digest}\n")


def analytics_source() -> Source:
    """The same dinary that runs now, from where it was installed, with the analytics extra."""
    origin = install_origin()
    if origin is None:
        requirement = f"dinary[analytics]=={__version__}"
        return Source((requirement,), f"{requirement}\n{__version__}\n")
    url = origin["url"]
    if origin.get("dir_info", {}).get("editable"):
        source = _editable_source(file_url_path(url))
    elif vcs := origin.get("vcs_info"):
        requirement = f"dinary[analytics] @ {vcs['vcs']}+{url}@{vcs['commit_id']}"
        source = Source((requirement,), f"{requirement}\n{__version__}\n")
    else:
        # A package rebuilt under the same name and version has other contents.
        requirement = f"dinary[analytics] @ {url}"
        source = Source(
            (requirement,),
            f"{requirement}\n{__version__}\n{installed_files_digest()}\n",
        )
    return Source(("--reinstall-package", "dinary", *source.arguments), source.stamp)


def _env_dir() -> Path:
    return app_data_dir() / "analytics-env"


def _env_python() -> Path:
    if sys.platform == "win32":
        return _env_dir() / "Scripts" / "python.exe"
    return _env_dir() / "bin" / "python"


def _stamp_path() -> Path:
    return _env_dir() / "dinary-install.txt"


def _installed_stamp() -> str | None:
    """None when there is no complete installation."""
    if not _env_python().exists() or not _stamp_path().exists():
        return None
    return _stamp_path().read_text(encoding="utf-8")


def _launcher_option(option: str) -> bool:
    command = [sys.executable, "-m", LAUNCHER, option]
    return subprocess.run(command, check=False).returncode == 0


def _install(uv: str, source: Source) -> bool:
    # A file in use cannot be replaced on Windows.
    if _env_dir().exists() and not _launcher_option("--stop"):
        return False
    python = str(_env_python())
    commands = [[uv, "pip", "install", "--python", python, *source.arguments]]
    if not _env_python().exists():
        commands.insert(0, [uv, "venv", "--clear", "--python", sys.executable, str(_env_dir())])
    app_data_dir().mkdir(parents=True, exist_ok=True)
    for command in commands:
        # uv would apply the settings of a project in the current folder.
        if subprocess.run(command, cwd=app_data_dir(), check=False).returncode:
            return False
    _stamp_path().write_text(source.stamp, encoding="utf-8")
    return True


def _prepare() -> None:
    source = analytics_source()
    installed = _installed_stamp()
    if installed == source.stamp:
        return
    uv = shutil.which("uv")
    if not uv:
        sys.exit(f"Analytics is installed with uv, install uv first: {UV_INSTALL_URL}")
    if installed is None:
        print("Installing analytics: the first start downloads about 400 MB.", flush=True)
    else:
        print(f"Updating analytics to {__version__}.", flush=True)
    if _install(uv, source):
        return
    if installed is None:
        sys.exit(
            "Analytics was not installed, see the error above. Run the command again to retry.",
        )
    print(
        "Warning: analytics was not updated, see the error above. "
        "Starting the earlier version; the next start tries again.",
        file=sys.stderr,
    )


def run_until_closed(command: Sequence[str], env: Mapping[str, str] | None = None) -> int:
    """Run a command that handles Ctrl+C itself and return its exit code, 0 after Ctrl+C."""
    process = subprocess.Popen(command, env=env)
    interrupted = False
    try:
        while True:
            try:
                exit_code = process.wait()
            except KeyboardInterrupt:
                # The terminal sent it to the command too, and the dashboard may ask to confirm.
                interrupted = True
            else:
                return 0 if interrupted else exit_code
    finally:
        if process.poll() is None:
            process.terminate()


def run(port: int) -> int:
    try:
        _prepare()
    except KeyboardInterrupt:
        print("\nStopped. Run the command again to finish the installation.", file=sys.stderr)
        return 130
    return run_until_closed([str(_env_python()), "-m", LAUNCHER, "--port", str(port)])


def uninstall() -> int:
    if not _launcher_option("--uninstall"):
        print("The background service was not removed, so analytics stays.", file=sys.stderr)
        return 1
    if _env_dir().exists():
        try:
            # First, so that a half-deleted environment never looks complete.
            _stamp_path().unlink(missing_ok=True)
            shutil.rmtree(_env_dir())
        except OSError as exc:
            print(
                f"Could not delete {_env_dir()}: {exc}\n"
                "Close the analytics dashboard and run the command again.",
                file=sys.stderr,
            )
            return 1
        print("Analytics is uninstalled.")
    else:
        print("There is no installed analytics to delete.")
    if app_data_dir().exists():
        print(
            "Your pinned charts, the settings and the local copy of the ledger stay in\n"
            f"  {app_data_dir()}\n"
            "Delete that folder if you do not need them.",
        )
    return 0
