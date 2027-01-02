"""Filesystem paths and small constants for analytics — no heavy deps, safe to import anywhere."""

from pathlib import Path

from dinary.app_data import app_data_dir

QUERIES_DIR = Path(__file__).parent / "queries"
LEDGER_CACHE_FILENAME = "ledger-cache.duckdb"
REPLICA_PATH = app_data_dir() / "dinary-ai.db"
ANALYTICS_DB_PATH = app_data_dir() / "analytics.sqlite"
LOCAL_CONFIG_PATH = app_data_dir() / "dinary-ai-config.json"

MCP_PORT = 8765
