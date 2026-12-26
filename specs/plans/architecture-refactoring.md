# Refactor ledger writes, background jobs and PWA state

Implement **one numbered stage per assignment**. Start at 01 and follow the order
below. Stages 01–21 are required. Stage 22 is optional. The
[review evidence and expected outcomes](architecture-refactoring-rationale.md)
use the same numbers. Each stage below contains its own implementation scope.

## Handoff for the implementing model

> Implement only stage NN of `specs/plans/architecture-refactoring.md` on `main`.
> Follow `AGENTS.md` and the delivery procedure below. Commit and push this stage
> to `origin/main`, wait for its exact GitHub Actions CI run to succeed, report
> the commit and run URL, then stop. Leave the next stage for a new assignment.

Replace NN with the two-digit stage number. Server paths start in `src/dinary/`
and PWA paths in `webapp/src/`. Test paths start at the repository root.

## Delivery procedure for every stage

1. Read `AGENTS.md` and run `bash scripts/setup-test-env.sh` in a fresh session.
   Check `git status --short --branch` and `git fetch origin main`. Work directly
   on `main`. Fast-forward if behind. Preserve unrelated changes and inspect
   `git log --oneline origin/main..HEAD` before pushing. Never force-push.
2. Check the preceding stage's commit and successful CI run on `main`. Use
   `git log --oneline --grep='^Architecture [0-9][0-9] '` and the CI lookup below
   if the handoff is missing. For 01 there is no preceding implementation stage.
   If a predecessor is pending, wait. If it is missing or failed, report that
   blocker and stop. If the requested stage was pushed already, resume its CI
   check. If it is green, report its evidence and stop.
3. Add or extend the listed tests. Reproduce defects before fixing them. For
   moves, capture current behavior first. Cover each new helper. Use temporary
   databases, fake IndexedDB and mocked external calls. Keep the stage small.
   Update current product specs only where behavior changes. If a cached answer
   changes shape, version its cache key and remove the old key in the same commit.
4. Run `uv run inv pre` after each batch and repeat until every hook passes and
   pyrefly reports zero errors. For PWA work run `(cd webapp && npm test)` on
   Node 22 and check for escaped network requests. Finish with `uv run inv pre`
   followed by the full `uv run pytest`. Fix failures and repeat after any edit.
5. Review the staged diff. Commit this stage with a subject starting with
   `Architecture NN ` followed by the change, for example
   `Architecture 01 Delete manual expenses atomically`. Run `git push origin main`.
   Verify the push and wait for the entire [CI workflow](../../.github/workflows/ci.yml).
   Do not deploy or tag a release.

### Verify the pushed commit

Run from the repository root. For a previous stage, set `sha` to that stage's
full commit ID instead of using HEAD.

```sh
sha=$(git rev-parse HEAD)
gh run list --repo andgineer/dinary --workflow ci.yml --branch main --event push \
  --commit "$sha" --json databaseId,headSha,status,conclusion,url
```

If the list is empty, wait for registration and repeat the lookup. Use the
matching run's numeric `databaseId` in place of `RUN_ID` below.

```sh
gh run watch RUN_ID --repo andgineer/dinary --exit-status
gh run view RUN_ID --repo andgineer/dinary --json headSha,status,conclusion,url
```

Only `headSha == sha`, `status == completed` and `conclusion == success` pass.
If watching is unavailable, poll the run details. For failures inspect
`gh run view RUN_ID --repo andgineer/dinary --log-failed`. Fix the current stage,
rerun local checks, push a corrective commit with the same stage prefix and
watch its new SHA. For a cancelled run or infrastructure failure, retry the
same SHA when appropriate. If access or CI is blocked, report the SHA, URL if
available and blocker. Leave the stage pending. Never advance on an older run.

After success report the stage, changes, local test results, full SHA, green CI
URL and next stage number. **Stop.** Use this report and Git history for progress.
Avoid a separate progress commit after CI. If a later push changes the stage,
its latest SHA must also pass before the next assignment.

## Ledger and review

### 01. Delete an expense atomically

In `api/controllers/expenses.py::delete_expense_sync`, validate and delete in
one transaction. Put cleanup of tags, local Sheets jobs and expenses in
`db/expenses.py`. Reuse it from `db/receipts.py::_delete_receipt_expenses` under
the existing caller transaction. Preserve receipt cleanup and reclassification.

**Verify** in `tests/api/test_api_delete_expense.py` that a tagged manual expense
with an export job returns 204 and all three rows disappear. Force the last
delete to fail and assert all three survive. Retain 404, receipt-backed 409,
receipt deletion and requeue coverage.

### 02. Accept rule tags in one approval transaction

Extend the existing category approval in `api/rules.py` and
`api/controllers/rules.py` with optional `tag_ids`. Omission preserves rule
defaults. An empty list clears them. Validate category and tags before writing.
Save rule defaults, propagate category and confidence to linked expenses and
record one decision in one transaction. Preserve historical expense tags.
Keep ratings and recurrence refresh after commit. Leave the PWA unchanged.

**Verify** in `tests/api/test_api_rules_approve.py` that category-only clients
still work. Cover omitted, empty, valid and invalid tags, rollback, a rule
without expenses, linked expenses with event tags, and at most one rating.

### 03. Save a rule from the PWA with one request

Use the approval from 02 in `api/review.js` and `stores/review.js`. In rule mode,
`components/ExpenseEditSheet.vue` submits the category and selected rule tags by
rule ID. Remove the follow-up expense write and ID fallback. Keep quick approval
category-only. Report failure once, keep the sheet open and preserve the draft.
Only update caches and close on success. Keep expense correction mode separate.

**Verify** in `webapp/tests/ExpenseEditSheet.test.js`, `webapp/tests/api-review.test.js`
and `webapp/tests/store-review.test.js` that a save sends one approval and zero
expense writes.
Replace assertions requiring two writes or a fallback ID. Cover rejection, retry,
missing or mismatched expense IDs, numeric ID collisions and unchanged event tags.

### 04. Separate receipt details from category decisions

In `api/controllers/expenses.py`, bypass classification for ordinary receipt
detail edits when `category_selected=false` and `update_rule=false`. Still apply
tags, event and comment. Preserve explicit same-category confirmation, deliberate
rule updates, pending journal corrections and manual edits. Identify pending
journal corrections using the same criteria as `api/controllers/rules.py`.
An intentional single-item correction keeps the current rule upsert and rating
behavior.

**Verify** the actual sheet payload including the unchanged category ID in
`tests/api/test_api_expenses_recent_patch.py`. Assert unchanged confidence,
rule source, alternatives, rule tags, model call ID, reviews and ratings.
Exercise the explicit cases in `tests/api/test_expense_correction_rating.py`
and `tests/api/test_receipt_review.py`.

### 05. Preserve a user correction during classification

In `background/classification/persist.py`, recheck the effective rule inside the
write transaction before committing each item. Use `db/classification_rules.py`
for chain precedence. Apply a winning user correction as an exact match with
its category, confidence and tags plus event tags. Preserve the original rule
origin and batch cutoff. Leave model-versus-model behavior unchanged.

**Verify** in `tests/services/test_receipt_classification.py` by pausing after
preparation, approving a rule and resuming with a stale model result, fallback
or earlier rule hit. Check the resulting expense, rule, prediction source,
origin and review. Include chain-specific and generic rules.

## PWA feeds

### 06. Ignore responses from before a list reset

Extract the generation check in `stores/review.js` into a small composable.
Use independent generations for review, expenses, stuck receipts and
`stores/income.js`. Invalidate on reset and allow the replacement request.
Ignore obsolete results, errors, side effects, timestamps, cache writes and
loading cleanup. Preserve the dirty-flag semantics of `useStaleCache`.

**Verify** with deferred requests in `webapp/tests/store-review.test.js` and
`webapp/tests/store-income.test.js`. Resolve old and new requests in both
orders, including a stale rejection. Check loading, badge counts, cached rows
after reload and a dirty mark made during the current fetch.

### 07. Restart pagination when removing review rows

In `stores/review.js`, restart the affected list at page one when a removal
shifts an outstanding page offset. Cover individual approvals and corrections.
Keep rule and correction identities distinct. Retain the existing bulk
confirmation behavior when the list is exhausted.

**Verify** in `webapp/tests/store-review.test.js` that approving one of the
first 20 of 21 rules leaves all 20 remaining rows reachable exactly once.
Repeat with corrections sorted first and a pending page request at reset.

### 08. Reconcile scoped edits with the server

Let `stores/review.js` own reconciliation. Keep local patches for unambiguous
single-row edits. Invalidate and reload affected review and expense feeds for
broader scopes and linked-rule changes. Remove conflicting patches from
`components/ExpenseEditSheet.vue`. Explain that “Also update rule” affects all
linked expenses even under “Only this”. Preserve server matching and scope
semantics. Mark failed refreshes stale without resending a successful mutation.

**Verify** all four scopes with the checkbox on and off against the behavior in
`tests/api/test_api_expenses_recent_patch.py` and `tests/api/test_receipt_review.py`.
Replace the stale sibling expectation in `webapp/tests/store-review.test.js`.
Check cached rows after reload, linked and unrelated siblings, one failed
refetch, and date reordering for manual expenses.

## Receipt processing

Stages 09–14 use `db/receipts.py` and `background/classification/`.
Extend `tests/tasks/test_receipt_drain.py` for worker behavior and
`tests/tasks/test_receipt_pipeline.py` for end-to-end outcomes.

### 09. Enforce receipt claim ownership

Clear the token and claim time on requeue. Require active status and matching
token for release, poisoning, parsed receipt and item writes, and store
assignment. Check ownership in the same transaction as each write. End a lost
attempt without changing the new job. Preserve the final persistence guard,
manual resolution and shared store lookup.

**Verify** with `tests/tasks/test_reclassify_receipts.py` and the drain tests.
Resume an old attempt after requeue, both before and after reclaim. Assert no
stale items, store, error, retry delay or poisoning. The current owner succeeds.

### 10. Compare receipt claim times consistently

In `claim_next_job`, normalize both stored timestamp formats and the cutoff to
UTC for comparison. Retain the ten-minute default, retry count and sleeping job
rules. Leave ledger display timestamps alone.

**Verify** with a controlled clock. Seed the production ISO format with `T`
and offset, plus the SQLite space format. Test fresh, exactly at cutoff and
stale claims on the same UTC day and across midnight. Reclaim only older rows
and increment the retry count once.

### 11. Keep the worker alive through SQLite contention

In `task.py`, handle transient lock contention at startup and later sweeps.
Process or release work already claimed before a later failure. Log and retry
without spinning. Preserve cancellation, unrelated errors, wakeups and current
job concurrency. Keep blocking database operations off the event loop.

**Verify** by injecting a busy or locked database on the first and a subsequent
claim. A later wakeup must process the backlog once. Check partial batches,
independent job failures and cancellation without a real timeout.

### 12. Share the journal reconciliation decision

Extract a pure cent-rounded comparison used by `task.py::_journal_items` and
`persist.py::_journal_reconciliation`. Keep both database reads at their existing
points. Keep claim and prior-expense checks inside the final write transaction.

**Verify** equal totals, cent rounding, empty items, shortfall and excess.
A shortfall adds only the difference. Excess discards the items and records
the full correction. Ordinary receipts bypass journal reconciliation.

### 13. Extract receipt batch preparation

Move `_prepare_batch`, its named result and associated read helpers out of
`task.py` into a sibling module. Preserve the read transaction for the feedback
cutoff, rules, categories, tags and spelling examples. Pass the named batch
through classification. Keep network calls outside this transaction.

**Verify** with batch tests and `tests/services/test_receipt_classification.py`.
Compare ordered inputs, normalized names, rule hits, examples, cutoff and
fallback behavior for rule-only, model-only and mixed receipts.

### 14. Separate one receipt's workflow from the scheduler

Move parsing, store resolution, classification and persistence coordination
to a sibling module. Leave wakeups, claims, scheduling, retry policy and
cancellation in `task.py`. Keep database writes in their current owners.
Update direct importers and test patch targets. Avoid re-exports.

**Verify** unchanged wake behavior, parallel jobs, parser retries, unavailable
broker, exhausted fallback, quality recording, post-commit notifications and
claim loss. Run the existing pipeline and service cases with their mocks
targeting the new call sites.

## Monthly income exports

### 15. Make monthly jobs recoverable and ownership-safe

Add a numbered, additive migration in `db/migrations/` for a monthly claim token.
Group queue transitions in the database layer. Invalidate ownership on enqueue.
List and atomically claim pending or stale work, including pre-upgrade rows.
In `background/sheet_logging/income_sheet_logging.py`, make exactly one
owner-checked transition for success, orphan cleanup, retry or poisoning.
Keep network I/O outside transactions and expense export independent.

**Verify** in `tests/ledger/test_migrations.py` and `tests/sheets/test_income_drain.py`.
Upgrade with existing jobs. Test restart, fresh and stale claims, and re-enqueue
during a mocked write. Whether the old attempt succeeds or fails, the new job
must survive and export the latest total.

### 16. Retry a missing income exchange rate

In `background/sheet_logging/income_sheet_logging.py`, distinguish equal
currencies from unavailable conversion. Leave a missing-rate month pending
without writing it or stopping other months. Preserve the existing handling
of Sheets quota and permanent worksheet errors.

**Verify** in `tests/sheets/test_income_drain.py` with different currencies,
a missing rate followed by recovery, another eligible month in the same sweep
and equal currencies. Assert zero writes for the missing rate and the correct
converted amount on retry.

### 17. Refresh the exported total after deleting income

Pass the logging setting from `api/controllers/income.py` to the delete path
in `db/income.py`. Within the deletion transaction, re-enqueue the revised
month when income remains and logging is enabled. Keep local job cleanup
for the last row and existing month moves. Leave remote rows alone.

**Verify** in `tests/ledger/test_income_db.py` and `tests/api/test_api_income.py`.
Cover a previously drained month, an active claim, disabled logging, the last
row and a move between months.

## Offline delivery and category selection

### 18. Recover expense sync after a failed refresh

In `composables/flushQueue.js`, clear the previous error at sweep start and
protect refresh with the same error handling and `finally` as sending.
Release the busy flag on every exit. Move useful tests of the test-only
`stores/queue.js::flush` to the production composable and remove that extra path.

**Verify** in `webapp/tests/composable-flush-queue.test.js` and
`webapp/tests/store-queue.test.js`. Reject refresh after storage retry, then
succeed without reload. Test overlapping calls, error clearing, retained
records and last-saved state.

### 19. Continue past an invalid queued expense

In `composables/flushQueue.js`, handle an item-level 422 from the expense POST
by retaining that record and its original ID, showing the error and continuing
through the current snapshot. Keep authentication and transient failures as
stop conditions. Preserve 409 handling and server-side replay detection.

**Verify** a 422 followed by a valid item in `webapp/tests/composable-flush-queue.test.js`.
Only the rejected item remains. Its error stays visible and its retry uses
the original payload and ID. Check 401, network failure, 409 and duplicate success.

### 20. Share IndexedDB connection and transaction handling

Extract the duplicated connection promise, disconnect detection, one reopen
retry and transaction handling from `stores/queue.js` and `stores/receiptQueue.js`.
Use an independent instance per database. Preserve names, versions, stores, keys
and existing records. Keep UUIDs, URL deduplication, delivery and cache effects
in their respective callers. Update helper imports directly.

**Verify** with fake IndexedDB in both store suites and
`webapp/tests/store-receipt-queue-durability.test.js`. Seed existing records,
force a close, version change and failed reopen. Verify isolated reconnects,
bounded retries and original IDs on delivery.

### 21. Resolve category choices from current visibility

In `stores/catalog.js`, resolve ranked quick picks and defaults against current
category names and visibility. Keep the cached shape and historical lookup.
In `components/ExpenseForm.vue`, check the selection again before enqueue.
Prompt for reselection when invalid. Leave already queued records intact.

**Verify** in `webapp/tests/store-catalog.test.js` and
`webapp/tests/component-expense-form.test.js`. Cover hide, rename, unhide,
ranking, stale defaults, hiding a selection before save, 304 and offline reload.
A hidden category stays readable in history and cannot enter a new expense.

## Optional presentation cleanup

### 22. Share income entry fields

Only implement when assigned. Share the fields and styles in
`components/IncomeForm.vue` and `components/IncomeEditSheet.vue`.
Reuse `components/CurrencyAmountRow.vue` where it preserves layout and fallback.
Keep initialization, submission, online checks, delete and reset in the parents.
Preserve green focus styling and input height.

**Verify** in `webapp/tests/IncomeEditSheet.test.js`,
`webapp/tests/component-income-view.test.js`, `webapp/tests/CurrencyAmountRow.test.js`
and tests for shared fields. Cover default income currency, stored edit
currency, the fifth-to-sixth day cutoff, January rollover, reopening and
expense entry's last-used currency.

## Closing the plan

When the last assigned stage of the whole plan is implemented and 22 is either
included or explicitly declined, carry durable decisions into the relevant
current-state specs. Retire the plan, its companion and index entry as part
of that final stage's commit. Include the same local checks, push and CI wait.
