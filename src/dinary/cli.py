"""The `dinary` command."""

import argparse
import sys

from dinary import __version__, analytics_env, demo


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dinary",
        description="Without a command: run Dinary in Docker on this computer.",
    )
    parser.add_argument("--port", type=int, help="port of the Docker demo (default 8000)")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", metavar="[analytics]")
    analytics = commands.add_parser(
        "analytics",
        help="open the analytics dashboard",
        description="Open the analytics dashboard. The first start installs it.",
    )
    # A dest of its own: the two --port options would overwrite each other.
    analytics.add_argument(
        "--port",
        dest="dashboard_port",
        metavar="PORT",
        type=int,
        default=analytics_env.DASHBOARD_PORT,
        help="port of the dashboard (default %(default)s)",
    )
    analytics.add_argument(
        "--uninstall",
        action="store_true",
        help="remove the background service and the installed analytics, keep your data",
    )
    return parser


def main() -> None:
    parser = _parser()
    args = parser.parse_args()
    if args.command != "analytics":
        sys.exit(demo.run(8000 if args.port is None else args.port))
    if args.port is not None:
        parser.error(f"put --port after the command: dinary analytics --port {args.port}")
    if args.uninstall:
        sys.exit(analytics_env.uninstall())
    sys.exit(analytics_env.run(args.dashboard_port))
