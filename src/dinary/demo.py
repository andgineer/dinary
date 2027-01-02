"""The `dinary` command: runs the published Docker image on this computer."""

import argparse
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser

from dinary import __version__

IMAGE = "andgineer/dinary:latest"


def _port_is_free(port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) != 0


def _answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=2):  # noqa: S310
            return True
    except OSError:
        return False


def run(port: int) -> int:
    docker = shutil.which("docker")
    if not docker:
        sys.exit("Install Docker first: https://docs.docker.com/get-started/get-docker/")
    if not _port_is_free(port):
        sys.exit(f"Port {port} is in use, try: dinary --port {port + 1}")
    # A failed update, for example offline, leaves the image downloaded earlier.
    subprocess.run([docker, "pull", IMAGE], check=False)  # noqa: S603
    # The app has no login, so it is opened to this computer only.
    publish = f"127.0.0.1:{port}:8000"
    options = ["-p", publish, "-v", "dinary-data:/app/data", "-e", "DINARY_LLM_KEY_ENTRY=true"]
    command = [docker, "run", "--rm", *options, IMAGE]
    with tempfile.TemporaryFile() as log:
        container = subprocess.Popen(command, stdout=log, stderr=log)  # noqa: S603
        exit_code = _serve(container, f"http://localhost:{port}")
        if exit_code:
            log.seek(0)
            print(log.read().decode(errors="replace"), file=sys.stderr)
    return exit_code


def _serve(container: subprocess.Popen, url: str) -> int:
    try:
        while container.poll() is None and not _answers(url):
            time.sleep(0.5)
        if container.poll() is None:
            print(f"\nDinary is running: {url}\nPress Ctrl+C to stop it, your data is kept.")
            webbrowser.open(url)
        return container.wait()
    except KeyboardInterrupt:
        # The terminal sends Ctrl+C to Docker too, which stops the container.
        container.wait()
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="dinary", description="Run Dinary in Docker")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--version", action="version", version=__version__)
    sys.exit(run(parser.parse_args().port))
