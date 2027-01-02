# `dinary analytics` without cloning the repo (issue 21)

Goal: `uv tool install dinary`, then `dinary analytics`, opens the analyst. `uvx dinary analytics` works too.

## Which commands move to `dinary`
- **`dinary`** stays as it is: the Docker demo.
- **`dinary analytics [--port N]`** is new and does what `inv analytics` does.
- **`dinary analytics --uninstall`** is new. Analytics leaves a background service that starts at login, so a user without the repo needs a way to remove it. It keeps pinned charts and settings.
- **Nothing else moves now.** Deploy, setup, restore, logs and `--prod` reports need the checkout's `.deploy/.env` and task code; the analyst already answers what the reports and `sql` do. Backup of pinned charts needs `zstd` or `rclone`, so it can be a later issue.
- `inv analytics` stays for development and runs the same code.

## What I found
- The published package contains no analytics code at all.
- Analytics takes the installation from 54 MB to 430 MB, so it must not be a plain dependency: the demo, the server and the Docker image would all carry it.
- A fresh install picks `mcp` 2.x, which breaks the background service. It needs `mcp<2`. It also picks duckdb 2 and polars 2, while our tests run on 1.x.
- With the code packaged, the dashboard page already opens from an installed copy.

## Steps
1. **Packaging** (`pyproject.toml`, `uv.lock`): ship `dinary_analytics` in the wheel; add an `analytics` extra (duckdb, marimo, mcp, altair, polars), each capped to the version line our tests run on. The dependency group reuses it and adds scikit-learn. Drop the unused `google-genai`.
2. **Command** (`src/dinary/cli.py`): subcommands, with bare `dinary --port` unchanged. On first use it creates a private environment in Dinary's app data folder and installs `dinary[analytics]` of the same version there with `uv`. Later starts reuse it offline; a new `dinary` version stops the service and updates it. The service needs this stable path because `uvx` environments are temporary.
3. **Shared launcher** (`src/dinary_analytics/`): move the service code out of `tasks/dinary_ai.py` and the start code out of `tasks/analytics.py`; the `inv` tasks become thin wrappers. `dinary` starts it as a separate process, so the server package still never imports analytics.
4. **Service**: if the installed definition points to another copy or version, replace and restart it. Running `inv analytics` after `dinary analytics` therefore switches it back to your checkout.
5. **Linux**: there is no service support today, so `inv analytics` fails there. Run the service as a child process while the dashboard is open.
6. **Messages**: dashboard and chat errors name `dinary analytics`, and mention `.deploy/.env` only where it applies. An installed copy takes the key from the shell or the server.
7. **Tests**: command parsing, environment create/reuse/update, service replacement, Linux child process, uninstall. A CI step builds the wheel, installs it with the extra outside the checkout, and checks the service imports and the dashboard page.
8. **Docs** (en, ru, agent install) and specs: replace clone + `inv analytics` with the new commands.

## Delivery
- Gate: `inv pre`, full `pytest`, and a real run from the built wheel.
- Commit on `main`, push, and require green Linux and Windows CI jobs.
- The command reaches PyPI only with the next release, which the maintainer decides on.
