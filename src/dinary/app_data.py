"""Where the analytics app keeps its files on this computer."""

import os
import sys
from pathlib import Path


def app_data_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "dinary"
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if not local_app_data:
            raise RuntimeError("LOCALAPPDATA not set; cannot determine the app data folder")
        return Path(local_app_data) / "dinary"
    return Path.home() / ".local" / "share" / "dinary"
