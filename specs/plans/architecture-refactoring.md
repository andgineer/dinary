# Refactor ledger writes, background jobs and PWA state

Make each business decision in one place, remove copy-paste, split files that mix
responsibilities, and fix the failures that lose data, misstate money or stop delivery.

Server paths start at `src/dinary/`, PWA paths at `webapp/src/`, test paths at the
repository root. Line counts and behavior were checked at `4cdd41fd73`. Each bug is marked
**reproduced** (observed on a temporary database) or **by reading** (follows from the code).

## Rules for every step

- One step is one commit, or a few when it combines independent fixes. Finish with less
  code or a clearer owner, and delete the superseded path in the same commit.
- Write the failing test before fixing a bug. For a move, keep the existing tests passing
  and update imports and patch targets directly, without re-exports.
- Prefer functions and small modules. Add no service layer, generic repository or shared
  worker framework.
- Do not add safeguards beyond those listed. The app is one process with one user.
- Update the affected spec when behavior changes. Bump a cache key when a cached answer
  changes shape.
- Gate: `uv run inv pre`, then `uv run pytest`. For PWA changes also run `npm test` in
  `webapp/` on Node 22.

## Order

| Step | Result | Needs |
|---|---|---|
| 1 | Dead code is gone | — |
| 2 | Expense deletion is atomic, replay comparison exists once | — |
| 3 | Offline expenses keep flowing past a failure | — |
| 4 | Sheets exports are correct and recoverable | — |
| 5 | The receipt worker survives restarts and locks | — |
| 6 | Rule changes have one owner on the server | — |
| 7 | The PWA saves a rule with one request | 6 |
| 8 | Paged lists share one lifecycle and reload after category changes | 1, 7 |
| 9 | Amount fields, income fields and swipe rows exist once | 1 |
| 10 | The classification task is split | 5, 6 |
| 11 | Server controllers are split by operation | 2, 6 |
| 12 | The catalog store, expense form and review view are smaller | 3, 8, 9 |

Steps 2 to 8 contain the bug fixes.

## 1. Delete dead code

- Delete `components/CorrectionSheet.vue` (286 lines), `components/CatalogSelectField.vue`
  (260 lines) and their tests. Only tests import them.
- Delete `flush` from `stores/queue.js`. Production sends through `composables/flushQueue.js`.
- Delete `sheets/sheet_mapping.py::resolve_projection`, which only tests call.
  `db/catalog.py::logging_projection` is the production matcher. Move cases it lacks from
  `tests/sheets/test_sheet_mapping_resolve.py` to
  `tests/ledger/test_ledger_repo_logging_projection.py`, and remove both "must go in both" notes.
- Inline the pass-through `sheet_mapping.py::resolve_event_auto_tag_ids`.
- Check whether any screen still reaches the non-doubtful branch of
  `stores/review.js::correct` and the group picker state in `components/ExpenseForm.vue`.
  Delete what is unreachable.

Before deleting a test, move any behavior that an active screen still has. Verify with
`uv run inv build-static`.

## 2. Expense deletion and replay comparison

**Bug, reproduced.** Deleting a manual expense that still has an export job returns 500 and
leaves the expense without its tags. `delete_expense_sync` deletes tags outside a
transaction and then hits the job's foreign key.

- Put one cleanup function in `db/expenses.py` that removes tags, export jobs and expenses.
  Use it from `api/controllers/expenses.py::delete_expense_sync` inside `transaction`, and
  from `db/receipts.py::_delete_receipt_expenses` inside its caller's transaction.
- Build `ExpensePayload` once in `create_expense_sync`.
- In `db/expenses.py`, use one function to load the stored values and one to project the
  incoming payload. `_compare_with_stored`, `describe_expense_conflict` and `insert_expense`
  share them.

**Tests:** a tagged expense with a pending job is deleted completely; a forced failure keeps
all three kinds of row; 404, receipt-backed 409 and receipt deletion still work. Replay with
reordered tags is a duplicate, and a changed field gives a 409 that names it.

## 3. Offline expense delivery

**Bugs, by reading.** `flushQueue` sets its busy flag before `queue.refresh()`, which is
outside the `try`, so one storage error blocks sending until the app reloads. A 422 stops the
sweep, so one rejected entry blocks every later one. A quick pick can offer a category hidden
since it was ranked, which produces exactly such an entry.

- In `composables/flushQueue.js`, clear the previous error at the start and move the refresh
  inside the protected block.
- On 422, keep the entry with its ID, record its error and continue. Show the toast once per
  entry, not on every retry. Authentication, network and server errors still stop the sweep,
  and 409 handling stays.
- In `stores/catalog.js`, resolve quick picks and group defaults against the current
  snapshot, so hidden categories drop out and renamed ones show the new name. In
  `components/ExpenseForm.vue`, ask for another category when the selected one was hidden
  before saving.
- Extract the duplicated IndexedDB code of `stores/queue.js` and `stores/receiptQueue.js`
  (connection cache, disconnect detection, one retry, transactions) into one factory that
  keeps separate state per database. Keep database names, versions, keys and records.

**Tests:** a rejected refresh followed by success; a 422 followed by a valid entry; 401,
network failure and 409; a hidden and a renamed quick pick. Both store suites and
`store-receipt-queue-durability.test.js` pass against the shared factory.

## 4. Sheets exports

**Bugs, reproduced.** Without an exchange rate, 100 EUR is written as 100 in the RSD column
and the job is cleared. Deleting one of several incomes in an exported month queues nothing,
so Sheets keeps the old total. A job left `in_progress` by a restart is never listed again.
**By reading:** an edit made while its month is being exported can be cleared with the old job.

- In `background/sheet_logging/income_sheet_logging.py`, leave the month pending when a
  needed rate is missing, write nothing and continue with other months. The expense export
  already treats a missing rate this way.
- List and claim stale `in_progress` months using `default_claim_stale_timeout`.
- Use the existing `claimed_at` value as the ownership check. Clear, release and poison only
  when the row is still `in_progress` with the claimed timestamp. Enqueueing already resets
  it, so no migration or token column is needed.
- Poison directly from the claimed state instead of releasing first.
- In `db/income.py`, use one function for "this month lost a row". It enqueues the month when
  income remains and removes the job when none does. Call it from deletion and from a move to
  another month, respecting the logging setting. Emptying a month leaves its Sheets row alone.
- Move the backoff state and the transient-error check, duplicated or privately imported
  between the two exporters, to one small module. Each exporter keeps its own instance.

**Tests** in `tests/sheets/test_income_drain.py`, `tests/ledger/test_income_db.py` and
`tests/api/test_api_income.py`: missing rate then recovery, with another month exported in
the same sweep; stale and fresh claims; an edit during a mocked write, for both a successful
and a failed write; deletion and move after a completed export; logging disabled.

## 5. Receipt worker reliability

**Bugs, reproduced.** Claim times are stored with `T` but compared with a space-separated
cutoff, so a receipt interrupted by a restart waits for the UTC date to change instead of ten
minutes. A locked database during a claim ends the worker task until the next restart. A
release from before a requeue overwrites the new job's state. **By reading:** a lock while
processing poisons a valid receipt.

- In `db/receipts.py::claim_next_job`, compare both stored formats and the cutoff as UTC.
- In `background/classification/task.py`, catch busy and locked errors around the claim sweep,
  log them and retry on the next timer. Process the jobs already claimed before the error.
- Treat busy and locked errors during processing as transient. Match only these two
  conditions, because other `OperationalError`s are real defects.
- Clear the token and claim time in `requeue_receipts`, and require the token in `poison_job`.
  Skip `save_parsed_receipt` when the receipt is already parsed, so items cannot double.

Only the maintainer's reclassify command requeues receipts, so other writes need no ownership
check. The final write already has one.

**Tests** in `tests/tasks/test_receipt_drain.py` and `test_reclassify_receipts.py`: fresh and
stale claims in both formats, on one day and across midnight; a lock on the first claim, on a
later claim and during processing; an old release and an old poison after a requeue.

## 6. Rule changes on the server

**Bug, reproduced.** Editing only the comment or tags of a receipt item turns its rule into a
confidence-4 user correction and clears the rule's tags, alternatives and model call ID.
The sheet sends the unchanged category with `category_selected=false`, and the server still
upserts the rule.

- In `edit_expense_sync`, skip classification when `category_selected=false` and
  `update_rule=false`, except for a pending journal correction, which a save confirms. Share
  that predicate with the two review queries in `api/controllers/rules.py`.
- An explicit choice of the same category still confirms it. A deliberate single-item
  correction still teaches future matches, as the user guide says, and keeps the rule's tags.
- Put the shared user decision in one module: read the model verdict, promote the rule and
  update its linked expenses. Use it from `approve_rule_category` and `_apply_rule_update`.
  Bulk confirmation and name-based correction keep their own targets and call the same rule
  writes in `db/classification_rules.py`. Avoid one function with a switch per caller.
- Accept optional `tag_ids` in rule approval. Omitted keeps the rule's tags, empty clears
  them. Save category, tags and decision in one transaction. Never change the tags of
  existing expenses, because they can hold event or personal tags.

**Bug, reproduced.** A tag used only by a rule can be deleted, and the next matching receipt
then fails on a foreign key.

- Count rule tags as references. Share one definition of tag references across the catalog
  snapshot, single-tag answers and `delete_tag`.
- When writing an expense, ignore rule tags that are missing or inactive.

**Bug, by reading.** A correction made while the same product is being classified is
overwritten by the model's answer.

- In `background/classification/persist.py`, look the rule up again inside the write
  transaction. When a user correction exists, use it as an exact match.

**Tests** in `tests/api/test_api_expenses_recent_patch.py`, `test_api_rules_approve.py`,
`test_receipt_review.py`, `test_expense_correction_rating.py`, `test_admin_catalog_delete.py`
and `tests/services/test_receipt_classification.py`: the sheet's real payload leaves the rule
untouched; same-category confirmation; omitted, empty and invalid tags; rollback; at most one
rating per decision; deletion of a rule-only tag; an existing dangling tag; a correction made
between preparation and the write.

## 7. Save a rule with one request

**Bugs, by reading.** In rule mode, `components/ExpenseEditSheet.vue` approves the rule and
then edits an expense. The store swallows an approval error, so the second request can confirm
the old category. When the expense ID is missing, the rule ID is used as an expense ID.

- Send one approval with the category and rule tags from step 6. Remove the second request and
  the ID fallback.
- On failure, show one error and keep the sheet open with its draft.
- Show only the category and tags in rule mode. Event and comment are never saved there.

**Tests** in `ExpenseEditSheet.test.js`, `api-review.test.js` and `store-review.test.js`: one
approval and no expense write; failure then retry; a rule without an expense ID. Replace the
assertions that expect two writes or the fallback.

## 8. Paged lists and the review store

**Bugs, by reading.** After a reset, a late answer from the old list is added to the new one in
the review and income stores. Removing a row from a partly loaded list shifts the server's
pages, so the next page skips a row. Local patches after an edit disagree with the server when
a rule update reaches other expenses.

- Extract one paged-list composable from `stores/review.js` and `stores/income.js`: page
  position, loading guard, reset, deduplication and rejection of old answers. The expense feed
  already rejects old answers and is the model. Use three instances.
- Split `stores/review.js` (431 lines) into review rows, expenses and stuck receipts. The
  Pinia store keeps the actions that touch several lists.
- After removing a row, reload the list from page one unless it is fully loaded.
- After any change of category or rule, reload both lists and delete the local category
  patches in `correct` and `updateExpense`. Keep the local patch for comment, tag, event,
  amount and date edits that leave the category alone.
- If the reload fails, mark the list stale and keep reporting the edit as saved.

The user may see a list reload briefly after a category change. In return, the PWA no longer
repeats the server's matching rules.

**Tests** in `store-review.test.js` and `store-income.test.js`: old and new answers in both
orders, including an old failure; 21 rows with one removed from the first page, for rules and
expenses; a linked expense after a rule update; a failed reload.

## 9. Shared fields and rows

- Use `components/CurrencyAmountRow.vue` in `IncomeForm.vue`, `IncomeEditSheet.vue` and
  `ExpenseForm.vue`, which each repeat about 40 lines of it. Add a slot for the expense date,
  and props for the fallback currency and focus color.
- Extract the remaining income fields (month, date, comment and their styles) into one
  component. The two income forms share about 125 lines.
- Extract a `SwipeRow` component from `ExpenseRow.vue`, `IncomeRow.vue` and `RuleRow.vue`. It
  owns `useSwipeRow`, closing when another row opens, and the shared styles. Each row supplies
  its buttons and content through slots.

Parents keep initialization and submission. The income form starts on the default currency,
the edit sheet on the saved one, and the expense form on the last used one.

**Tests:** existing component suites, plus tests for the two new components. Compare each
screen in the browser before and after.

## 10. Split the classification task

`background/classification/task.py` has 731 lines and mixes scheduling with the receipt
workflow.

- Leave wakeups, claims, retries and cancellation in `task.py`.
- Move parsing, store resolution, classification and persistence coordination to one module.
- Move `_prepare_batch`, its named result and read helpers to another. Pass the named batch
  instead of unpacking nine values. Keep network calls outside its read transaction.
- Replace the comparisons in `_journal_items` and `_journal_reconciliation` with one pure
  function. Keep both reads, because the second runs after the model call.
- Give the two identical release blocks in `_drain_all_pending` one helper.

**Tests:** existing pipeline, drain and service suites with updated patch targets, plus cases
for equal, short, excess and rounded journal totals.

## 11. Split the server controllers

- Split `api/controllers/expenses.py` (516 lines) into listing, creation and editing. Request
  and response types live beside their users.
- Split `api/controllers/recurring.py` (575 lines) into screen assembly, prefill and rule
  commands. Keep source lookup and rule serialization in one shared place. Leave the
  prediction code alone.
- Move event auto-tag decoding, lookup and merging from `sheets/sheet_mapping.py` to a ledger
  module, because they apply with Sheets disabled. Use the same merge in
  `background/classification/persist.py`.

**Tests:** existing API suites and `tests/test_server_imports.py`. Move the event tag cases
from `tests/sheets/` to the ledger tests.

## 12. Catalog store, expense form and review view

These moves remove little duplication, so they come last. Stop when a split needs more
plumbing than it removes.

- `stores/catalog.js` (673 lines): move template selection and onboarding to their own store.
  Move category and event selectors to pure functions of the snapshot. Keep the snapshot, its
  persistence and its mutations together.
- `components/ExpenseForm.vue` (687 lines): move draft defaults, event auto-attachment and
  entry construction to a composable. Replace the suppressed group watcher with an explicit
  rule that a picked category beats the group default.
- `views/ReviewView.vue` (687 lines): make receipt grouping a pure function, move stuck
  receipts to a component and share the setup of the two scroll observers.

**Tests:** template, catalog, expense form and review suites, plus unit tests for the pure
functions.

## Files left whole

- `CategorySheet.vue` (851 lines) and `RuleSheet.vue` (773): about 70% is markup and styling
  for one screen.
- `recurrence/payments.py` (756): one calculation without I/O.
- `dinary_analytics/notebooks/dashboard.py` (1363): a notebook of connected cells.

## Closing the plan

Move any remaining durable decision into the specs, then delete this plan and its row in the
index.
