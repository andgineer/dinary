import argparse
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from dinary_analytics.paths import ANALYTICS_DB_PATH

FILENAME_PREFIX = "dinary-analytics-"
FILENAME_SUFFIX = ".db.zst"


def _default_filename() -> str:
    ts = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H%MZ")
    return f"{FILENAME_PREFIX}{ts}{FILENAME_SUFFIX}"


def _copy_database(src: Path, dest: Path) -> None:
    with (
        closing(sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(dest)) as target,
    ):
        source.backup(target)


def _is_analytics_database(path: Path) -> bool:
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as con:
            con.execute("SELECT key, value FROM config LIMIT 1")
            return con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    except sqlite3.DatabaseError:
        return False


def backup_to_file(output: Path) -> None:
    if not ANALYTICS_DB_PATH.exists():
        sys.stderr.write(f"{ANALYTICS_DB_PATH} not found — nothing to backup.\n")
        sys.exit(1)
    with tempfile.TemporaryDirectory() as workdir:
        snapshot = Path(workdir) / ANALYTICS_DB_PATH.name
        _copy_database(ANALYTICS_DB_PATH, snapshot)
        result = subprocess.run(
            ["zstd", "-q", "-19", str(snapshot), "-o", str(output)],
            check=False,
        )
    if result.returncode != 0:
        sys.stderr.write("zstd compression failed.\n")
        sys.exit(1)
    print(f"{ANALYTICS_DB_PATH.name} → {output}  ({output.stat().st_size / 1024:.1f} KB)")


def restore_from_file(src: Path) -> None:
    if not src.exists():
        sys.stderr.write(f"Backup file not found: {src}\n")
        sys.exit(1)
    with tempfile.TemporaryDirectory() as workdir:
        snapshot = Path(workdir) / ANALYTICS_DB_PATH.name
        result = subprocess.run(
            ["zstd", "-q", "-d", str(src), "-o", str(snapshot)],
            check=False,
        )
        if result.returncode != 0:
            sys.stderr.write("zstd decompression failed.\n")
            sys.exit(1)
        if not _is_analytics_database(snapshot):
            sys.stderr.write(f"{src} is not an analytics backup; nothing was changed.\n")
            sys.exit(1)
        ANALYTICS_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        if ANALYTICS_DB_PATH.exists():
            ts = datetime.now(tz=UTC).strftime("%Y%m%dT%H%MZ")
            previous = f"{ANALYTICS_DB_PATH.name}.before-restore-{ts}"
            _copy_database(ANALYTICS_DB_PATH, ANALYTICS_DB_PATH.with_name(previous))
        _copy_database(snapshot, ANALYTICS_DB_PATH)
    print(f"Restored {ANALYTICS_DB_PATH.name} from {src}")


def main() -> None:
    parser = argparse.ArgumentParser(description="analytics.sqlite backup/restore")
    sub = parser.add_subparsers(dest="command")

    bp = sub.add_parser("backup", help="Backup analytics.sqlite to a zstd-compressed file")
    bp.add_argument("--output", default=None, help="Output path (default: auto-named in CWD)")

    rp = sub.add_parser("restore", help="Restore analytics.sqlite from a zstd-compressed file")
    rp.add_argument("--file", required=True, help="Path to backup file (.db.zst)")

    args = parser.parse_args()

    if args.command == "backup":
        dest = Path(args.output) if args.output else Path(_default_filename())
        backup_to_file(dest)
    elif args.command == "restore":
        restore_from_file(Path(args.file))
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
