# Upgrade llmbroker and stop re-reading `.env` for the chat key

**Blocked by** the llmbroker release that adds `Secrets.refs()`, which is absent from 1.13.3.
Upgrading alone breaks nothing: step 2 removes code llmbroker makes unnecessary.

## 1. Upgrade

Raise the `llmbroker[sqlite]` pin in `pyproject.toml` to that release and refresh `uv.lock`.

## 2. Ask llmbroker which keys are set

In `src/dinary_analytics/llm.py`, `chat_key_available()` re-implements llmbroker's environment and
`.env` lookup, including its rule that a blank value is no key. It becomes the function below.
`refs()` is a coroutine and marimo already runs an event loop, so it runs on a thread of its own.

```python
def chat_key_available() -> bool:
    """Return True if the chat model's key is in the environment or the ``.env`` beside it."""
    with ThreadPoolExecutor(1) as pool:
        held = pool.submit(asyncio.run, llmbroker.Secrets(".env").refs()).result()
    return key_ref() in held
```

Remove `_filled()` and the `contextlib`, `os`, `Path` and `parse_env_file` imports; add `asyncio`
and `from concurrent.futures import ThreadPoolExecutor`.

## Checks

The key tests in `tests/analytics/test_llm.py` pass unchanged: environment, `.env`, and a blank
value in either. Then the repository's usual checks. No spec changes. Delete this plan and its
row in `README.md` once merged.
