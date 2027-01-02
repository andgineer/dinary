# Google Sheets Setup

Dinary server stores runtime data in a local SQLite database, not in Google Sheets. In the
public/admin deployment story, Google Sheets are used only for optional
sheet logging. You need a Google service account and a spreadsheet
shared with that account.

## 1. Create a Google Cloud project

1. Go to [console.cloud.google.com](https://console.cloud.google.com/).
2. Click **Select a project** → **New Project** → name it (e.g. `dinary`) → **Create**.
3. Select the newly created project.

## 2. Enable the required APIs

1. Go to **APIs & Services** → **Library**.
2. Search for **Google Sheets API** → click it → **Enable**.
3. Go back to **Library**, search for **Google Drive API** → click it → **Enable**.

## 3. Create a service account

1. Go to **APIs & Services** → **Credentials** → **Create Credentials** → **Service account**.
2. Fill in:
      - **Name**: `dinary` (or any name)
      - **ID**: auto-generated
3. Click **Create and Continue** → skip optional steps → **Done**.

## 4. Download the JSON key

1. In **Credentials**, click the newly created service account.
2. Go to **Keys** → **Add Key** → **Create new key** → **JSON** → **Create**.
3. Save the downloaded file as `~/.config/gspread/service_account.json`:

```bash
mkdir -p ~/.config/gspread
mv ~/Downloads/your-project-*.json ~/.config/gspread/service_account.json
```

!!! warning
    Keep this file secret. Never commit it to Git — it is already in `.gitignore`.

## 5. Create and share the spreadsheet

1. Go to [sheets.google.com](https://sheets.google.com/) → create a new spreadsheet.
2. Name it (e.g. `Dinary Expenses`).
3. Copy the spreadsheet ID from the URL: `https://docs.google.com/spreadsheets/d/<SPREADSHEET_ID>/edit`.
4. Click **Share** → paste the service account email (found in the JSON key as `client_email`, looks like `dinary@project-id.iam.gserviceaccount.com`) → set role to **Editor** → **Send**.

## 6. Configure dinary

Runtime Google Sheets settings live in `.deploy/.env` (environment variables):

| Variable | Value |
|----------|-------|
| `DINARY_GOOGLE_SHEETS_CREDENTIALS_PATH` | path to `service_account.json` (default: `~/.config/gspread/service_account.json`) |
| `DINARY_SHEET_LOGGING_SPREADSHEET` | optional spreadsheet ID or URL for runtime logging (see below) |

## 7. Sheet logging (optional)

Sheet logging automatically adds every new expense to a Google Sheets spreadsheet. This is useful if you want to build pivot tables or charts in Google Sheets alongside the built-in Dinary analytics.

### How it works

- New expenses go to the **first worksheet** of the configured spreadsheet. Expenses with the same year, month, sheet category and sheet group share one row, and the row holds their total as a plain number.
- The 3D category/event/tags are projected to 2D `(sheet_category, sheet_group)` via the `sheet_mapping` table, filled from the `map` tab. If no mapping exists for a category, the category name is used as a fallback.
- The same worksheet may hold **multiple years** at once. Rows are sorted by `(year, month, sheet_category, sheet_group)`, with newer year/month blocks on top. The worker reads the year from column A's underlying date value (Google displays it as e.g. `Apr-1`, but the cell stores `2026-04-01`), so January 2026 and January 2027 do **not** collide.
- Waiting expenses of the same row are added together, with one read and one write. The same write puts the ID of this batch in column J. If the write reached Google but the response was lost (timeout), the next sweep finds the ID in column J and does not add the expenses again. Do not edit or clear column J.
- If the write fails temporarily (network error, quota), the expenses stay in a queue and are retried automatically by the in-process periodic drain (every `DINARY_SHEET_LOGGING_DRAIN_INTERVAL_SEC` seconds, default 300; `0` turns the export off and expenses stay in the queue).
- If the amount cell (column B) holds text or an error such as `#REF!`, the expenses of that row are not written and the cell stays as it is. Fix the cell and run `inv requeue-sheet-jobs --prod`.

### Enabling

Set `DINARY_SHEET_LOGGING_SPREADSHEET` to the spreadsheet ID or the full browser URL:

```bash
# Either a bare spreadsheet ID:
DINARY_SHEET_LOGGING_SPREADSHEET=YOUR_SPREADSHEET_ID_HERE

# Or a full URL (the ID is extracted automatically):
DINARY_SHEET_LOGGING_SPREADSHEET=https://docs.google.com/spreadsheets/d/YOUR_SPREADSHEET_ID_HERE/edit
```

The spreadsheet must be shared with the service account from step 4 (Editor role).

### Disabling

Leave `DINARY_SHEET_LOGGING_SPREADSHEET` empty or unset. Expenses are still saved to SQLite; only the Google Sheets write is skipped.

### Retries are automatic

Waiting expenses are written by a periodic drain task that runs inside the FastAPI process: at startup, after each new expense, and every `DINARY_SHEET_LOGGING_DRAIN_INTERVAL_SEC` seconds (default 300). After a temporary Google error the drain makes no attempts for 1 minute, and for up to 30 minutes if the errors go on; the first run after that tries again. Errors that a retry cannot fix, such as an unreadable amount cell, are reported by `inv healthcheck` and wait for `inv requeue-sheet-jobs`.

**Rate limiting.** Each sweep writes at most `DINARY_SHEET_LOGGING_DRAIN_MAX_ATTEMPTS_PER_ITERATION` spreadsheet rows (default 15) with a pause of `DINARY_SHEET_LOGGING_DRAIN_INTER_ROW_DELAY_SEC` seconds between them (default 1.0). The limit counts rows, not expenses: a receipt with 28 items that belong to 5 rows is written in one sweep. A sweep reads the whole sheet once; each row then takes one read and one write, and a row that does not exist yet takes a few more calls. Raise the limit only if you are sure your Sheets quota headroom allows it.

!!! warning
    There is no external CLI to drain the queue while the server is running. SQLite allows only one writer per file at a time, so an external drainer would have to be coordinated with a server stop. The lifespan task is the supported recovery path.
