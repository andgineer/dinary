"""The installed version, or the Git version of the checkout an editable install runs from."""

import hashlib
import json
import re
import subprocess
from importlib.metadata import PackageNotFoundError, distribution, version
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

DISTRIBUTION = "dinary"
PACKAGES = ("dinary", "dinary_analytics")
DESCRIBE = (
    "git",
    "describe",
    "--dirty",
    "--tags",
    "--long",
    "--abbrev=7",
    "--match",
    "v[0-9]*.[0-9]*.[0-9]*",
)
DESCRIPTION = re.compile(
    r"v(?P<tag>[\d.]+)-(?P<distance>\d+)-(?P<commit>g[0-9a-f]+)(?P<dirty>-dirty)?",
)


def install_origin() -> dict | None:
    """The PEP 610 record of an install from a folder, file, URL or repository, not from PyPI."""
    try:
        direct_url = distribution(DISTRIBUTION).read_text("direct_url.json")
    except PackageNotFoundError:
        return None
    return json.loads(direct_url) if direct_url else None


def file_url_path(url: str) -> Path:
    return Path(url2pathname(urlparse(url).path))


def source_checkout() -> Path | None:
    origin = install_origin()
    if not origin or not origin.get("dir_info", {}).get("editable"):
        return None
    return file_url_path(origin.get("url", ""))


def installed_files_digest() -> str:
    """Identify the installed contents, whatever folder they are installed into."""
    digest = hashlib.sha256()
    for file in sorted(distribution(DISTRIBUTION).files or [], key=str):
        packaged = file.parts[0] in PACKAGES or file.name == "METADATA"
        if packaged and file.hash:
            digest.update(f"{file.as_posix()} {file.hash.value}\n".encode())
    return digest.hexdigest()


def checkout_version(checkout: Path) -> str | None:
    """None when Git, the repository or a release tag is missing, as in a shallow clone."""
    try:
        result = subprocess.run(
            DESCRIBE,
            cwd=checkout,
            capture_output=True,
            text=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return None
    found = DESCRIPTION.fullmatch(result.stdout.strip())
    if not found:
        return None
    if found["distance"] == "0" and not found["dirty"]:
        return found["tag"]
    return f"{found['tag']}+{found['commit']}{'.dirty' if found['dirty'] else ''}"


def current_version() -> str:
    # An editable install records its version once, while its code follows the checkout.
    checkout = source_checkout()
    followed = checkout_version(checkout) if checkout else None
    return followed or version(DISTRIBUTION)


__version__ = current_version()
