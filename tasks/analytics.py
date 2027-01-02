import sys

from dotenv import dotenv_values
from invoke import task

from dinary.analytics_chat import key_ref
from dinary.analytics_env import DASHBOARD_PORT
from dinary_analytics import launcher
from dinary_analytics.chat_key import local_key
from tasks.devtools.constants import LOCAL_ENV_PATH


def _llm_api_keys() -> dict[str, str]:
    """Resolve the chat model's key from ``.deploy/.env``, keyed by its ref.

    The dashboard looks the key up in its own environment by that exact ref name, so
    the value must be exported under it unchanged. A key in the file replaces one
    exported in the shell; without it the shell's key reaches the dashboard by itself.
    """
    ref = key_ref()
    value = dotenv_values(LOCAL_ENV_PATH).get(ref)
    if not value or not value.strip():
        if local_key() is None:
            print(f"No {ref} on this computer — the AI chat will ask the server if it needs one.")
        return {}
    return {ref: value}


@task(help={"port": f"Marimo dashboard port (default {DASHBOARD_PORT})."})
def analytics(_c, port=DASHBOARD_PORT):
    """Ensure dinary-ai is running, then open Marimo dashboard."""
    if exit_code := launcher.run(port, _llm_api_keys()):
        sys.exit(exit_code)
