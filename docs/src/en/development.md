# Development

## Prerequisites

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 22+, then:

```bash
uv sync
cp -r .deploy.example .deploy   # .deploy/ is gitignored — edit as needed
```

To run the **full** test suite (`inv test` / `uv run pytest`), install every
dependency group plus two CLI tools the backup/restore tests shell out to.
The idempotent helper does both:

```bash
bash scripts/setup-test-env.sh
```

Equivalent to `uv sync --all-groups` (adds the `analytics` group — duckdb,
marimo, polars, …) plus `apt-get install -y zstd sqlite3`. Without the
`analytics` group the `tests/analytics/` suite fails to collect; without
`zstd`/`sqlite3` the backup-restore tests fail.

Credentials are read from `~/.config/gspread/service_account.json`.
Don't have a service account key yet? See [Google Sheets Setup](google-sheets-setup.md).

## Running the server

```bash
inv dev   # starts at http://127.0.0.1:8000 with uvicorn --reload
```

Migrations run automatically on first start. The DB is created at `data/dinary.db`.

### Useful flags

| Flag | Effect |
|---|---|
| `--reset` | Wipe `data/dinary.db`, re-create schema, re-seed catalog. Use for a clean slate or after changing `seed_config.py` — not for testing migration correctness against existing data. |
| `--rebuild` | Rebuild the PWA from `webapp/` before starting. |
| `--sheet-logging` | Enable Google Sheets logging (off by default so test expenses don't leak into the prod spreadsheet). |
| `--port N` | Listen on a different port (default 8000). |

## PWA development

The PWA is a Vue 3 + Pinia app under `webapp/`, built with Vite into `_static/` (gitignored).
FastAPI serves the built assets from the same origin as the API.

After editing anything under `webapp/`:

```bash
inv dev --rebuild              # rebuild + restart in one step
# or separately:
inv build-static               # full rebuild (npm ci + vite build)
inv build-static --skip-install  # faster: skip npm ci after first run
```

For hot-module replacement while iterating on Vue, run the Vite dev server in a second terminal.
It proxies `/api` calls to FastAPI on port 8000:

```bash
npm --prefix webapp run dev   # http://127.0.0.1:5173
```

!!! note
    `vite dev` does not register a service worker. Test offline and PWA behavior against a real
    `_static/` build (run `inv build-static`, then open FastAPI on port 8000).

## Working with production data

To run locally against a copy of prod data:

```bash
inv restore-primary   # download a live snapshot from VM1 into data/dinary.db
inv dev               # do NOT use --reset; that would wipe the snapshot
```

## Analytics {#analytics}

To run [the analyst](analytics.md) from your checkout, with your code changes:

```bash
uv sync --all-groups
inv analytics   # http://localhost:2718
```

The chat's `OPENAI_API_KEY` is taken from `.deploy/.env`, then from your shell, then from the server.

An installed `dinary analytics` uses the same background service and port. Whichever you started
last has the service run its own copy of the code, so start `inv analytics` again to switch the
service back to your checkout.

The analytics dependencies are the `analytics` extra of the published package. The dependency group
of the same name reuses the extra and adds scikit-learn for the replays.

## Receipt classification replay

Use `uv run --group analytics python -m dinary_analytics.receipt_replay_run` to
compare classifier prompts on a private ledger snapshot. The `freeze --help`
and `run --help` commands list the arguments. Keep the snapshot, protocol, type
cache, and reports outside version control. Supply a configured llmbroker
direct alias for product typing. The classifier uses the snapshot's free pool
and writes its results separately.

Run the development stage to count historical errors that could receive a
contrasting example. The `--compare` flag runs the classifier only when those
examples could reach the improvement threshold. A separate validation window
can test the frozen protocol when a development result warrants a production
change.

## Tests and code quality

```bash
inv test   # Python + JavaScript tests
inv pre    # pre-commit checks (ruff, pyrefly, yaml, …)
```

## Project specs

Internal design documents live in `specs/` (not published to the docs site):

| Directory | Contents |
|---|---|
| `specs/architecture/` | System architecture, data model, design decisions, trade-off comparisons |
| `specs/reference/` | Domain reference: catalog API contract, currencies, exchange rates, LLM providers, receipt fetching, Google Sheets integration, SQL tool |
| `specs/ui/` | PWA visual language, component catalogue, screen specs, interaction patterns |
| `specs/plans/` | Implementation plans (active) and completed-plan records (`*-done.md`) |

When `specs/` and code disagree, **the code wins** — specs describe intent, not ground truth.
