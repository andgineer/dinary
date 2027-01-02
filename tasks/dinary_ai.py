"""Invoke tasks that manage the dinary-ai background service."""

import sys

from invoke import task

from dinary_analytics import service


@task(name="setup-dinary-ai")
def setup_dinary_ai(_c) -> None:
    """Install or update the dinary-ai background service and make sure it's running."""
    try:
        service.ensure_running()
    except service.ServiceError as exc:
        sys.exit(str(exc))


@task(name="uninstall-dinary-ai")
def uninstall_dinary_ai(_c) -> None:
    """Stop the dinary-ai service and remove its service definition."""
    try:
        removed = service.uninstall()
    except service.ServiceError as exc:
        sys.exit(str(exc))
    print("dinary-ai is removed" if removed else "No dinary-ai service is installed")
