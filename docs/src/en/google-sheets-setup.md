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

1. Go to [sheets.google.com](https://sheets.google.com/) → create a new spreadsheet and leave it empty.
2. Name it (e.g. `Dinary Expenses`).
3. Copy the spreadsheet ID from the URL: `https://docs.google.com/spreadsheets/d/<SPREADSHEET_ID>/edit`.
4. Click **Share** → paste the service account email (found in the JSON key as `client_email`, looks like `dinary@project-id.iam.gserviceaccount.com`) → set role to **Editor** → **Send**.

There is nothing to copy or fill in: Dinary creates the headings, formats and tabs itself, see [What Dinary creates](#what-dinary-creates).

## 6. Configure dinary

Runtime Google Sheets settings live in `.deploy/.env` (environment variables):

| Variable | Value |
|----------|-------|
| `DINARY_GOOGLE_SHEETS_CREDENTIALS_PATH` | path to `service_account.json` (default: `~/.config/gspread/service_account.json`) |
| `DINARY_SHEET_LOGGING_SPREADSHEET` | optional spreadsheet ID or URL for runtime logging (see below) |

## 7. Sheet logging (optional)

Sheet logging automatically adds every new expense to a Google Sheets spreadsheet. This is useful if you want to build pivot tables or charts in Google Sheets alongside the built-in Dinary analytics.

### What Dinary creates

Dinary sets up only a completely empty spreadsheet: one tab with nothing in it. It does this at server start. If Google is unavailable at that moment, it tries again later by itself.

| Tab | Content |
|-----|---------|
| `Expenses` | The first worksheet, renamed. One row per month, category and envelope, with the total, the comments and the exchange rate. The columns G (month number) and J (batch ID) are for Dinary and are hidden. |
| `map` | Optional rules that decide which category and envelope an expense gets in the spreadsheet, see [The map tab](#the-map-tab). |
| `Income` | One row per month with the total income. |
| `Summary` | A chart of monthly totals, and tables of expenses by month and by category. |

Keep `Expenses` as the first tab: expenses always go to whichever tab is first. The other tabs can be in any order after it.

### Using a spreadsheet that is not empty

A spreadsheet with any content, or with more than one tab, is not set up: Dinary adds no headings, formats, `map` or `Summary` tab to it. The export still works:

- Expense rows go to the first tab.
- Income goes to the `Income` tab, which Dinary adds when it is missing.
- To use rules, add a tab named `map` yourself and put the headings `category`, `event`, `tags`, `sheet_category` and `envelope` in row 1, columns A–E. The rules start in row 2, see [The map tab](#the-map-tab).

### The map tab

Without rules, an expense goes to the spreadsheet under its own category name and without an envelope. To change that, add rules to the columns A–E, one per row:

| Column | Meaning |
|--------|---------|
| `category` | Category of the expense in Dinary |
| `event` | Event of the expense |
| `tags` | One or more tags, separated by commas or spaces; the expense must have all of them |
| `sheet_category` | Category to write to the spreadsheet |
| `envelope` | Envelope to write to the spreadsheet |

- An empty cell or `*` in the first three columns matches every expense. In the last two it leaves the choice to the rules below.
- Rules are checked from top to bottom. The first matching rule that has a `sheet_category` sets it, and the same goes for `envelope`.
- Names must be written exactly as in Dinary, including upper and lower case. One unknown name rejects the whole tab, and the previous rules stay in use.
- Columns from G on are not read. In a spreadsheet that Dinary has set up, they hold examples.

Do not rename the `map` tab: without it Dinary keeps the last rules it has read, and it does not create the tab again.

### How it works

- New expenses go to the **first worksheet** of the configured spreadsheet. Expenses with the same year, month, sheet category and sheet group share one row, and the row holds their total as a plain number.
- The 3D category/event/tags are projected to 2D `(sheet_category, sheet_group)` via the `sheet_mapping` table, filled from the `map` tab. If no mapping exists for a category, the category name is used as a fallback.
- The same worksheet may hold **multiple years** at once. Rows are sorted by `(year, month, sheet_category, sheet_group)`, with newer year/month blocks on top. The worker reads the year from column A's underlying date value (the cell shows e.g. `Apr 2026` and stores `2026-04-01`), so January 2026 and January 2027 do **not** collide.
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

The spreadsheet must be shared with the service account from step 4 (Editor role). If you share it only after the server has been running for a while, Dinary may need 30 minutes or a little more to notice, because the pause between its attempts grows from 1 to 30 minutes. Restart the server to have the spreadsheet picked up at once.

### Disabling

Leave `DINARY_SHEET_LOGGING_SPREADSHEET` empty or unset. Expenses are still saved to SQLite; only the Google Sheets write is skipped.

### Retries are automatic

Waiting expenses are written by a periodic drain task that runs inside the FastAPI process: at startup, after each new expense, and every `DINARY_SHEET_LOGGING_DRAIN_INTERVAL_SEC` seconds (default 300). After a temporary Google error the drain makes no attempts for 1 minute, and for up to 30 minutes if the errors go on; the first run after that tries again. Errors that a retry cannot fix, such as an unreadable amount cell, are reported by `inv healthcheck` and wait for `inv requeue-sheet-jobs`.

**Rate limiting.** Each sweep writes at most `DINARY_SHEET_LOGGING_DRAIN_MAX_ATTEMPTS_PER_ITERATION` spreadsheet rows (default 15) with a pause of `DINARY_SHEET_LOGGING_DRAIN_INTER_ROW_DELAY_SEC` seconds between them (default 1.0). The limit counts rows, not expenses: a receipt with 28 items that belong to 5 rows is written in one sweep. A sweep reads the whole sheet once; each row then takes one read and one write, and a row that does not exist yet takes a few more calls. Raise the limit only if you are sure your Sheets quota headroom allows it.

!!! warning
    There is no external CLI to drain the queue while the server is running. SQLite allows only one writer per file at a time, so an external drainer would have to be coordinated with a server stop. The lifespan task is the supported recovery path.
