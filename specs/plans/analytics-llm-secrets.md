# Plan: analytics chat without key setup, on a subscription when there is one

**Goal:** a new analytics computer needs only the server address. The chat uses a signed-in subscription when it finds one and a paid API key otherwise, and the page always shows when the paid key is in use.

## Stage 1: the key comes from the server

Ships on its own. Production already has `OPENAI_API_KEY` in its settings file and its running process.

1. **Shared model choice.** Move the chat alias and its key name from `dinary_analytics/llm.py` into `src/dinary/`, because the server must never import analytics.
2. **Endpoint.** `GET /api/analytics/chat-key` in `src/dinary/api/analytics.py` returns only the chat model's key, read from the server's environment, with `Cache-Control: no-store`. It answers 404 when there is no key, and always in demo mode. The key is never logged.
3. **Key lookup in `llm.py`.** The local key wins; otherwise ask the server at the first question and keep the key in process memory until analytics closes. Never write it to disk, and never remember a failed request.
4. **Passing it on.** Fetch before opening the broker and pass the key through llmbroker's existing `secrets=` argument. No llmbroker change.
5. **Rejected key.** If a server key is rejected, fetch again and retry once, only if the key changed and no tool has run. A rejected local key points to `.deploy/.env`.
6. **Clear messages.** Separate texts for "the server has no key", "the server is unreachable" and "the key was rejected". Charts work in all three cases.
7. **API key indicator.** A permanent badge beside the chat input, visible before the first question: "Paid API key · OpenAI · from this computer" or "· from the server". Every reply also names what answered it.
8. **No keys in the database copy.** In the `db-snapshot` endpoint, empty `llmbroker_secrets` in the temporary copy and `VACUUM` it before sending. Analytics saves the download with owner-only permissions.
9. **Launcher.** `tasks/analytics.py` no longer warns that the chat is disabled when only the local key is missing.

**Tests:** endpoint with a key, without one and in demo mode; local key wins; one request for several questions; failure not remembered; one retry on a changed key; key never written to disk; fake key's bytes absent from the snapshot and the live database unchanged; file permissions; badge text for each source.

## Stage 2: subscriptions first, key as backup

1. **Prove the main risk first.** With fake data, have a CLI tool call change the draft on a live Marimo page. Tools must run on the chat's own thread, so calls are queued to it. If this fails, stop and revisit the design. Codex and Claude have already called toy tools successfully outside the dashboard.
2. **Copy from phrase-gym's Coach** into `src/dinary_analytics/agents/`: login checks, process runner, command templates, prompt delivery, error messages and the environment filter that removes API keys. Leave out cards, schemas, route trails and Gemini.
3. **Tool server.** The dashboard serves its existing chat tools over MCP on `127.0.0.1`, on a free port with a random secret per run. Port 8765 is not touched.
4. **Locked-down CLIs.** Run in an empty folder with built-in file and shell tools off and only the dashboard's tools allowed. Ignore the user's other MCP servers, and verify this for Codex.
5. **Automatic order:** Codex, Claude, local key, server key. A CLI signed in with an API key does not count as a subscription.
6. **Selector:** Automatic, Codex, Claude or API key, remembered in `analytics.sqlite`. An explicit Codex or Claude choice never falls back to the paid key.
7. **Backup rule.** Automatic moves on only if no tool that changes the draft or views has run. Otherwise it shows the error.
8. **Indicator.** The badge shows "Codex subscription", "Claude subscription" or the highlighted paid-key text. After a fallback it gives the reason, such as "Paid API key · Codex limit reached".

**Tests:** fake CLIs for success, not logged in, limit reached, timeout and failure after a draft change; API keys absent from the CLI environment; selector and fallback order; tool server refuses a wrong secret; badge for every route. Then one manual question each through Codex and Claude.

## Each stage ends with

- `specs/reference/analytics-ai.md` and `llmbroker-integration.md` updated. New rule: analytics gets the chat key from the server on demand and never stores it.
- `docs/src/en/analytics.md` and `docs/src/ru/analytics.md` updated, including which company receives the question and query results.
- `uv run inv pre`, then the full `uv run pytest`, both green. Deploying is a separate step that needs your approval; stage 1 needs the server deployed before a new computer can use it.
- After stage 2, delete this plan.
