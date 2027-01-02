# Google Sheets Integration

The sheets layer provides runtime sheet logging — an ongoing drain that adds new
expenses to the spreadsheet as they are classified. Enabled when the
logging spreadsheet is configured.

## Year-aware row matching

The logging spreadsheet accumulates expenses across multiple years but column G
stores only the month number. When reading back display values over the Sheets
API, the year is dropped from formatted date strings. Column A stores the full
date as a serial value, which must be fetched with the raw-value format to
recover the year. All row-matching helpers operate on year+month pairs, with a
month-only fallback for unit tests and single-year diagnostics.

## Map tab as 3D→2D resolver

Each expense has three classifying dimensions: category, event, and tags.
The destination spreadsheet is organised in 2D (category rows, envelope columns).
The `map` worksheet resolves this: each row specifies a (category, event, tags)
match pattern and the target sheet category and envelope. Rows are evaluated
top-to-bottom; the first match wins for each output dimension.

Fallback when no row matches: use the raw category name as the sheet category
and an empty envelope.

## Atomic reload with error protection

When the map tab is reloaded (e.g. after the operator edits it), the derived DB
tables are swapped atomically. A parse error in the new map tab leaves the
previous tables in place — the system continues operating with the last known
good mapping rather than failing open with an empty or corrupt one.

## Logging column layout

Each row in the logging spreadsheet holds the total of all expenses that share a year,
month, sheet category and envelope. Columns:

| Col | Content | Notes |
|-----|---------|-------|
| A | First day of the expense's month (`YYYY-MM-DD`, `USER_ENTERED`) | Google displays as `Apr-1`; underlying date serial retains the year |
| B | RSD amount, a plain number: the row's total | If `currency_original == "RSD"`, `amount_original` is used verbatim; otherwise `amount` (accounting currency) is converted to RSD at the NBS rate for the expense date |
| C | EUR conversion formula `=IF(H{r}="","",B{r}/H{r})` | Sheet-side approximation; not reconciled against `expenses.amount` |
| D | `sheet_category` — resolved by the drain via `sheet_mapping` | Fallback: `categories.name` |
| E | `sheet_group` (envelope) — resolved by the drain via `sheet_mapping` | Fallback: empty string |
| F | Free-text comment | Semicolon-separated when multiple expenses share a row |
| G | Month number 1–12 (literal) | Used for fast month-block scans; year-aware matching uses column A |
| H | Manual EUR↔RSD rate cell | Written only when empty (set-if-missing) |
| J | ID of the last batch added to the row | See "Idempotency" below |

Column B is always RSD regardless of the accounting currency, so switching `accounting_currency` does not invalidate historical sheet values.

## Income export

Income goes to a separate `Income` worksheet of the same spreadsheet, one row per calendar
month holding the month's total in the app currency. The export queue is keyed by month:
adding, editing, deleting or moving an income queues every affected month that still has
income, and the drain rewrites the month's row with the current total. Nothing is queued
while sheet logging is disabled.

A month left without income is removed from the queue, and its existing spreadsheet row
stays as it is.

An edit made while its month is being exported queues the month again. The export that was
already running cannot finish, release or poison that newer request, so the edited total
always reaches the spreadsheet. An export interrupted by a restart is picked up again once
its claim is older than ten minutes or two drain intervals, whichever is longer.

## Missing exchange rate

An amount that needs converting is never written without a rate. The expense or income
month stays queued, the sweep continues, and the next sweep tries again. Other expenses of
the same spreadsheet row are written without waiting for it. A sweep asks for each date's
rate once, even when the answer is that there is none.

## One write per row

The Sheets API caps requests per minute per service account, and a single receipt expands
into one queue row per item, most of which land in the same few spreadsheet rows. Each
sweep therefore groups the waiting expenses by the spreadsheet row they belong to and adds
a whole group, called a batch, with one read and one write. The limit on work per sweep and
the pause between writes count spreadsheet rows, not expenses.

The grid itself is read once per sweep and reused for every row, so read volume does not
grow with the number of expenses. Creating a missing row costs one more grid read. The drain
is the spreadsheet's only writer, so the snapshot can only go stale on a manual edit made
mid-sweep.

The write replaces column B with its current value plus the batch. A formula in B is
replaced by its computed value plus the batch. Text or an error in B blocks the row instead
of being overwritten, because the amount it stood for would be lost.

## Transient vs permanent failures

A rate limit is a client error by HTTP status but self-heals with time, so it takes the
circuit-breaker backoff path, never the poison path. So does a network failure while the Google
access token is being refreshed. This distinction matters because
poisoning is terminal: nothing retries a poisoned job, and its expense stays out of the
spreadsheet until an operator requeues it. A transient failure stops the sweep. A permanent
one poisons the expenses of its batch, and the sweep continues with the next row. The expense and
income exports follow the same rule but back off independently.

A database error is neither: it says nothing about the expense or the spreadsheet, so it
never poisons. The expense export leaves the jobs as they are for the next sweep.

Poisoned jobs are therefore reported by the healthcheck as a whole-queue count. Watching
only the newest expense would let the alert clear itself as soon as any later expense logged
successfully, hiding the stuck jobs permanently.

A Sheets request that gets no answer for 2 minutes is abandoned and counts as a transient failure,
so a silently dead connection cannot stop the exports. The limit is long on purpose: Google may
still apply a write after the client has given up on it, and the next sweep must not read the sheet
before that happens.

## Idempotency — column J

A Sheets API call may succeed on the server even if the response is never received. Every
batch therefore gets a unique ID that is saved on its queue jobs before the first call, and
the write that changes column B puts the same ID into column J. Both cells change together,
so the ID in J proves that the amount landed.

Every sweep starts by comparing all jobs, whatever their status, with the whole of column J,
before it writes anything:

- The job's batch ID is there: the expense is in the spreadsheet, and the job is removed.
- It is not there: the write did not land. The job loses the batch ID and is exported again
  from its current data, except that a poisoned job stays poisoned.

The search covers the whole column because the row may have moved and the expense or the
`map` tab may have been edited since. Rows may also hold the `client_expense_id` of a single
expense in J; it is accepted as proof for that expense in the same way.

J keeps only the last batch ID of a row, so the cell stays bounded. This is safe because a
row takes at most one batch per sweep, and a later sweep settles the earlier batch before it
overwrites the ID. For the same reason a batch ID is dropped only by this comparison or
together with its finished job. Requeueing a poisoned job keeps the ID.

Claims need no timeout. The drain is one sequential loop in one process, so a claim that
exists when a sweep starts belongs to a sweep that was interrupted.

An expense without a `client_expense_id` was imported from a spreadsheet. Exporting it would
count it twice, so its job is poisoned.
