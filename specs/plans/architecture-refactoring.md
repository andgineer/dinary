# Refactor ledger writes, background jobs and PWA state

Make each business decision in one place. Remove competing implementations,
separate modules that change for different reasons, and fix failures that can
lose data, misstate money, block delivery or mislead a user. The
[review evidence](architecture-refactoring-rationale.md) uses the same stage IDs.

## Choosing work

Choose a stage by responsibility. Only its listed prerequisites constrain the
order. All eight areas are required, including shared income fields. Keep
unrelated changes in separate commits.

| Area | Start here | What should become simpler? |
|---|---|---|
| [Expense persistence and controllers](#a-expense-persistence-and-controllers) | A1 protects manual deletion. | One payload drives insertion, replay and conflict reporting. |
| [Classification decisions](#b-classification-decisions) | B1 consolidates rule writes. B5 protects corrections during inference. | Each action has one transaction and an explicit effect on history and future matches. |
| [Receipt processing](#c-receipt-processing) | C1 protects claims. C4 isolates journal arithmetic. | The scheduler can run without knowing how to classify an item. |
| [Review and pagination](#d-review-and-pagination) | D1 extracts the shared page lifecycle. | Each feed owns its rows and the server determines which records changed. |
| [Offline delivery](#e-offline-delivery) | E1 restores delivery after storage failure. | Both queues share storage mechanics and retain separate delivery policies. |
| [Catalog and tags](#f-catalog-and-tags) | F1 moves event tags out of Sheets. F3 protects new entries. | One catalog snapshot supplies current names and visibility. |
| [Sheets exports](#g-sheets-exports) | G1 protects monthly exports. G4 removes duplicate matching logic. | Each month has one current job and each projection follows one matching rule. |
| [Forms and obsolete UI](#h-forms-and-obsolete-ui) | H1 shares income fields. | Parents own submission and shared controls render the fields. |

Prioritize A1, B2–B5, C1–C3, E1–E2 and G1–G3 with their prerequisites when
protecting existing data and keeping workers running. A defect can be fixed
before an unrelated file split. Use the current locations below as starting
points and follow moved symbols when stages run in a different order.

A refactoring stage should remove a duplicate decision or give a responsibility
a clear owner. Verify that callers use it and the old implementation is gone.
Prefer focused functions and modules. Avoid new service layers, generic
repositories or a common worker framework for jobs with different policies.

## Delivery

> Implement only stage ID of `specs/plans/architecture-refactoring.md` on
> `main`. Follow `AGENTS.md` and the delivery procedure. Commit and push the
> stage to `origin/main`, verify its GitHub Actions run, report the result and stop.

Replace ID with the assigned stage, for example `C4`. The handoff above is
for an assignment that requests a push. Server paths start at `src/dinary/`
and PWA paths at `webapp/src/`. Test paths start at the repository root.

1. Read `AGENTS.md`, run `bash scripts/setup-test-env.sh` in a fresh session and
   check `git status --short --branch`. For a push, fetch `origin main`, fast-forward
   if behind and inspect `git log --oneline origin/main..HEAD`. Preserve unrelated
   changes. Never force-push, deploy or tag a release as part of a stage.
2. Check the assigned stage and its explicit prerequisites with
   `git log --oneline --grep='^Architecture [A-H][0-9] '` and the code. For a
   pushed stage verify its latest matching CI run. Resume a pending check instead
   of repeating implementation. Report any missing or failed prerequisite.
3. Reproduce a bug before fixing it. For a move, capture current behavior first.
   Test each new helper and the production caller. Use temporary databases,
   fake IndexedDB and mocked external calls. Update imports and patch targets
   directly. Delete the superseded path and preserve useful tests. Keep
   transactions with their callers and network calls outside write transactions.
4. Update current product specs alongside behavior changes. Version a changed
   cached response and remove its old key. Run `uv run inv pre` after every
   batch until all hooks pass and pyrefly reports zero errors. For PWA changes
   run `npm test` in `webapp/` on Node 22 and check for escaped requests.
   Finish with `uv run inv pre` followed by the full `uv run pytest`.
5. Review the diff. Commit with a subject such as `Architecture A1 Delete manual
   expenses atomically`. Report the responsibility moved, duplicate code removed
   or reproduced failure prevented, tests and commit. Push only when requested.

### Verify a requested push

Run `git push origin main` and verify the [CI workflow](../../.github/workflows/ci.yml)
for the exact commit. For a prerequisite use its full SHA.

```sh
sha=$(git rev-parse HEAD)
gh run list --repo andgineer/dinary --workflow ci.yml --branch main --event push \
  --commit "$sha" --json databaseId,headSha,status,conclusion,url
```

Wait for registration, then use the matching numeric `databaseId` as `RUN_ID`.

```sh
gh run watch RUN_ID --repo andgineer/dinary --exit-status
gh run view RUN_ID --repo andgineer/dinary --json headSha,status,conclusion,url
```

Poll if watching is unavailable. Require the exact SHA, completed status and
success. Inspect failures with `gh run view RUN_ID --repo andgineer/dinary --log-failed`.
Fix the assigned stage, repeat checks and verify the latest corrective commit
with the same prefix. Retry infrastructure failures on the same SHA when
appropriate. Report the full SHA and CI URL or the blocker. Stop after the
assigned stage. Git history and CI track progress.

## A. Expense persistence and controllers

### A1. Delete an expense atomically

In `api/controllers/expenses.py::delete_expense_sync`, validate and delete in
one transaction. Put cleanup of tags, local Sheets jobs and expenses in
`db/expenses.py`. Reuse it from `db/receipts.py::_delete_receipt_expenses` under
the existing caller transaction. Preserve receipt cleanup and reclassification.

**Verify** in `tests/api/test_api_delete_expense.py` that a tagged manual expense
with an export job returns 204 and all three rows disappear. Force the last
delete to fail and assert all three survive. Retain 404, receipt-backed 409,
receipt deletion and requeue coverage.

### A2. Build and compare an expense once

In `api/controllers/expenses.py` construct one `ExpensePayload` and reuse it
for insertion and conflict reporting. In `db/expenses.py` give the duplicate
check and diagnostic diff one definition of the compared values. Share stored
row and tag loading. Preserve the distinction between an absent winner after
a race and an unavailable diagnostic. Keep creation, tags and optional logging
atomic. A duplicate must never enqueue a second export.

**Verify** in `tests/api/test_api_post_expense.py` and
`tests/ledger/test_ledger_repo_expenses_{insert,lookup,race}.py` that a replay
with reordered tags succeeds, a changed field yields a useful 409, and
concurrent inserts retain one winner. Include timestamps, decimal amounts,
comments, event tags and imported sheet provenance.

### A3. Separate expense reads, creation and edits

Split `api/controllers/expenses.py` by operation. Keep list SQL and row
mapping together, creation with reference checks and replay handling, and
editing with amount planning and the transaction for details and corrections.
Keep manual deletion with ledger cleanup. Place request and response
types beside their users. Keep HTTP routing and post-commit signals in
`api/expenses.py`. Import moved symbols directly.

**Verify** with the expense list, creation, deletion and patch suites in `tests/api/`
and `tests/test_webapp_api_contract.py`. Preserve ordering, pagination, historical
names, receipt restrictions, date conversion and rollback on a missing rate.

## B. Classification decisions

### B1. Give rule changes one owner

Consolidate shared rule changes from `api/controllers/rules.py`,
`api/controllers/expenses.py` and `api/controllers/expense_corrections.py`.
Use a focused module for user decisions, with `db/classification_rules.py`
owning stored rule lookup and writes. Share the rating lookup before the
source changes and the update of linked expenses. Keep rule-ID approval,
product matching by chain and name, and bulk confirmation explicit. Preserve
their distinct targets, rating policies, alternatives and history in this move.

The initiating operation owns the transaction. Record the decision there,
then send any rating and recurrence notification after commit. Keep the
classification feed queries separate from mutations. Remove duplicate SQL
and avoid a single function with switches for every caller.

**Verify** in `tests/api/test_api_rules_approve.py`, `tests/api/test_receipt_review.py`,
`tests/api/test_expense_correction_rating.py` and `tests/services/test_classification_rules.py`.
Compare each action's rule, linked expenses, predictions, review target and
ratings. Include repeated corrections, rollback and bulk confirmation.

### B2. Separate receipt details from category decisions

Requires B1.

In the expense edit operation, bypass classification for ordinary receipt
detail edits when `category_selected=false` and `update_rule=false`. Still apply
tags, event and comment. Preserve explicit same-category confirmation, deliberate
rule updates, pending journal corrections and manual edits. Share the pending journal
predicate with the count and list queries in `api/controllers/rules.py`.
An intentional single-item correction keeps the current rule upsert and rating
behavior.

**Verify** the actual sheet payload including the unchanged category ID in
`tests/api/test_api_expenses_recent_patch.py`. Assert unchanged confidence,
rule source, alternatives, rule tags, model call ID, reviews and ratings.
Exercise the explicit cases in `tests/api/test_expense_correction_rating.py`
and `tests/api/test_receipt_review.py`.

**Proposed scope policy.** Preserve the documented learning behavior for deliberate
corrections. With the checkbox off, the selected history scope limits which
expenses change. The correction still teaches future matches. Preserve existing
rule defaults on a category-only correction. With the checkbox on, the linked
rule also receives the supplied tags and its category applies to all linked
expenses. Cover both paths under all four scopes. Restricting learning itself
to checked edits would change product behavior and needs a separate decision.

### B3. Save rule defaults and approve in one transaction

Requires B1.

Extend the shared approval operation in `api/rules.py` and
`api/controllers/rules.py` with optional `tag_ids`. Omission preserves rule
defaults. An empty list clears them. Validate category and tags before writing.
Save rule defaults, propagate category and confidence to linked expenses and
record one decision in one transaction. Preserve historical expense tags.
Keep ratings and recurrence refresh after commit. Leave the PWA unchanged.

**Verify** in `tests/api/test_api_rules_approve.py` that category-only clients
still work. Cover omitted, empty, valid and invalid tags, rollback, a rule
without expenses, linked expenses with event tags, and at most one rating.

Count rule defaults when deciding whether a tag can be deleted. Share the
reference policy across the catalog snapshot, individual tag responses and
`api/controllers/catalog_writer_events.py`. Keep referenced tags available
to historical rows. Exclude missing and inactive defaults from new assignments,
including a tag removed between preparation and persistence.

**Verify** with `tests/api/test_admin_catalog_delete.py`, `tests/api/test_api_catalog.py`
and `tests/services/test_receipt_classification.py`. Save a tag used only by a
rule, request deletion and classify the next matching item. Check the catalog
flag, deletion result, surviving historical tags and successful receipt write.
Include an existing rule with a dangling tag ID.

### B4. Save a rule from the PWA with one request

Requires B3.

Use the approval from B3 in `api/review.js` and `stores/review.js`. In rule mode,
`components/ExpenseEditSheet.vue` submits the category and selected rule tags by
rule ID. Remove the follow-up expense write and ID fallback. Keep quick approval
category-only. Report failure once, keep the sheet open and preserve the draft.
Only update caches and close on success. Keep expense correction mode separate.
Give the rule form its own submit path. Show only category and rule defaults in
rule mode. Keep event, comment, amount, date and deletion with expense editing.

**Verify** in `webapp/tests/ExpenseEditSheet.test.js`, `webapp/tests/api-review.test.js`
and `webapp/tests/store-review.test.js` that a save sends one approval and zero
expense writes.
Replace assertions requiring two writes or a fallback ID. Cover rejection, retry,
missing or mismatched expense IDs, numeric ID collisions and unchanged event tags.

### B5. Preserve user corrections during classification

In `background/classification/persist.py`, recheck the effective rule inside the
write transaction before committing each item. Use `db/classification_rules.py`
for chain precedence. Apply a winning user correction as an exact match with
its category, confidence and tags plus event tags. Preserve the original rule
origin and batch cutoff. Leave model-versus-model behavior unchanged.

**Verify** in `tests/services/test_receipt_classification.py` by pausing after
preparation, approving a rule and resuming with a stale model result, fallback
or earlier rule hit. Check the resulting expense, rule, prediction source,
origin and review. Include chain-specific and generic rules, a confidence-four
model assignment and a user decision with the same confidence. Check the
winning rule's source explicitly.

## C. Receipt processing

Use `db/receipts.py` and `background/classification/`. Extend
`tests/tasks/test_receipt_drain.py` for worker behavior and
`tests/tasks/test_receipt_pipeline.py` for end-to-end outcomes.

### C1. Enforce receipt claim ownership

Clear the token and claim time on requeue. Require active status and matching
token for release, poisoning, parsed receipt and item writes, and store
assignment. Check ownership in the same transaction as each write. End a lost
attempt without changing the new job. Preserve the final persistence guard,
manual resolution and shared store lookup.

**Verify** with `tests/tasks/test_reclassify_receipts.py` and the drain tests.
Resume an old attempt after requeue, both before and after reclaim. Assert no
stale items, store, error, retry delay or poisoning. The current owner succeeds.

### C2. Compare receipt claim times consistently

Requires C1.

In `claim_next_job`, normalize both stored timestamp formats and the cutoff to
UTC for comparison. Retain the ten-minute default, retry count and sleeping job
rules. Leave ledger display timestamps alone.

**Verify** with a controlled clock. Seed the production ISO format with `T`
and offset, plus the SQLite space format. Test fresh, exactly at cutoff and
stale claims on the same UTC day and across midnight. Reclaim only older rows
and increment the retry count once.

### C3. Keep the worker alive through SQLite contention

In the receipt scheduler, handle transient lock contention at startup and later sweeps.
Process or release work already claimed before a later failure. Log and retry
without spinning. Preserve cancellation, unrelated errors, wakeups and current
job concurrency. Retry busy or locked writes during processing.
Keep blocking database operations off the event loop.

**Verify** by injecting a busy or locked database on the first and a subsequent
claim. A later wakeup must process the backlog once. Check partial batches,
independent job failures and cancellation without a real timeout.
A lock after claim must never permanently poison a valid receipt.

### C4. Share the journal reconciliation decision

Extract a pure cent-rounded comparison used by `task.py::_journal_items` and
`persist.py::_journal_reconciliation`. Keep both database reads at their existing
points. Keep claim and prior-expense checks inside the final write transaction.

**Verify** equal totals, cent rounding, empty items, shortfall and excess.
A shortfall adds only the difference. Excess discards the items and records
the full correction. Ordinary receipts bypass journal reconciliation.

### C5. Extract receipt batch preparation

Move `_prepare_batch`, its named result and associated read helpers out of
`task.py` into a sibling module. Preserve the read transaction for the feedback
cutoff, rules, categories, tags and spelling examples. Pass the named batch through
classification and hand persistence only the results and context it needs.
Keep network calls outside the transaction.

**Verify** with batch tests and `tests/services/test_receipt_classification.py`.
Compare ordered inputs, normalized names, rule hits, examples, cutoff and
fallback behavior for rule-only, model-only and mixed receipts.

### C6. Separate the receipt workflow from the scheduler

Requires C3, C5.

Move parsing, store resolution, classification and persistence coordination
to a sibling module. Leave wakeups, claims, scheduling, retry policy and
cancellation in `task.py`. Keep database writes in their current owners.
Update direct importers and test patch targets. Avoid re-exports.

**Verify** unchanged wake behavior, parallel jobs, parser retries, unavailable
broker, exhausted fallback, quality recording, post-commit notifications and
claim loss. Run the existing pipeline and service cases with their mocks
targeting the new call sites. Check that the scheduler test can substitute one
receipt operation and that workflow tests run without wake timers.

## D. Review and pagination

### D1. Share the lifecycle of a paged list

Extract the repeated page lifecycle from `stores/review.js` and
`stores/income.js` into a composable. Share page position, loading guards,
reset, row deduplication and rejection of stale responses. Use separate
instances for review, expenses and income. Key review rows by kind and ID.
Give the unpaged stuck-receipt request its own invalidation check.

Split `stores/review.js` into focused modules for review rows, expenses and
stuck receipts. Keep their cache formats and side effects local. Let the Pinia
store coordinate mutations that affect multiple feeds.
A review-only reset must preserve expenses. Keep a full reset for
actions affecting both. Invalidate old requests immediately and allow a new
fetch. Ignore obsolete rows, errors, cache writes, timestamps, side effects
and loading cleanup. Preserve the dirty-mark semantics of `useStaleCache`.

**Verify** with deferred requests in `webapp/tests/store-review.test.js` and
`webapp/tests/store-income.test.js`. Resolve old and new requests in both
orders, including a stale rejection. Check loading, badge counts, cached rows
after reload and a dirty mark made during the current fetch.
Test independent resets and a full refresh.

### D2. Restart incomplete lists after removals

Requires D1.

When removing a row from a partially loaded list, invalidate outstanding
pages and restart the affected feed at page one. Cover rule approvals, journal
corrections and manual expense deletion in `stores/review.js`. Apply a local
removal when the complete list is present. Keep rule and correction identities
distinct. Retain bulk confirmation only after the review list is exhausted.

**Verify** in `webapp/tests/store-review.test.js` that approving one of the
first 20 of 21 rules leaves all 20 remaining rows reachable exactly once.
Repeat with corrections sorted first and a pending page request at reset.
Repeat with 21 expenses, delete one from page one, then scroll without leaving
the screen. Assert that the other feed and its scroll position survive.

### D3. Reconcile edits with the server

Requires B2, D2.

Let `stores/review.js` own reconciliation. Keep local patches for unambiguous
single-row edits. Invalidate and reload affected review and expense feeds for
broader scopes and linked-rule changes. Remove conflicting patches from
`components/ExpenseEditSheet.vue`. Explain the scope and learning policy from B2.
Even an unchecked single-item category correction can remove a doubtful rule.
Refresh review after such a correction. Use the server's linked-expense effect
when the checkbox is checked, including under “Only this”.
Preserve server matching and scope semantics.
Mark failed refreshes stale without resending a successful mutation.

**Verify** all four scopes with the checkbox on and off against the behavior in
`tests/api/test_api_expenses_recent_patch.py` and `tests/api/test_receipt_review.py`.
Replace the stale sibling expectation in `webapp/tests/store-review.test.js`.
Check cached rows after reload, linked and unrelated siblings, one failed
refetch, and date reordering for manual expenses.
Test a single correction with the checkbox off that changes review membership
and an ordinary detail edit that leaves the review feed intact.

### D4. Separate review screen responsibilities

In `views/ReviewView.vue`, isolate receipt grouping as a pure transformation.
Move stuck receipt presentation and resolution into a focused section and
share the observer setup and teardown for the two pagination sentinels.
Keep opening and closing the editor with the view. Keep remote changes and
cache effects with the relevant feed owners in `stores/review.js`.

**Verify** in `webapp/tests/component-review-view.test.js` and focused tests.
Cover adjacent items split across pages, group totals, standalone expenses,
offline controls, stuck receipt resolution, both sentinels, unmount and
remount. One intersection should request at most one eligible page.

## E. Offline delivery

### E1. Recover expense sync after a failed refresh

In `composables/flushQueue.js`, clear the previous error at sweep start and
protect refresh with the same error handling and `finally` as sending.
Release the busy flag on every exit. Move useful tests of the test-only
`stores/queue.js::flush` to the production composable and remove that extra path.

**Verify** in `webapp/tests/composable-flush-queue.test.js` and
`webapp/tests/store-queue.test.js`. Reject refresh after storage retry, then
succeed without reload. Test overlapping calls, error clearing, retained
records and last-saved state.

### E2. Continue past an invalid queued expense

Requires E1.

In `composables/flushQueue.js`, handle an item-level 422 from the expense POST
by retaining that record and its original ID, showing the error and continuing
through the current snapshot. Keep authentication and transient failures as
stop conditions. Preserve 409 handling and server-side replay detection.

**Verify** a 422 followed by a valid item in `webapp/tests/composable-flush-queue.test.js`.
Only the rejected item remains. Its error stays visible and its retry uses
the original payload and ID. Check 401, network failure, 409 and duplicate success.
Check `components/QueueModal.vue` after later successes. Avoid repeating
an identical toast on every automatic retry.

### E3. Share IndexedDB connection and transaction handling

Extract the duplicated connection promise, disconnect detection, one reopen
retry and transaction handling from `stores/queue.js` and `stores/receiptQueue.js`.
Use an independent instance per database. Preserve names, versions, stores, keys
and existing records. Keep UUIDs, URL deduplication, delivery and cache effects
in their respective callers. Update helper imports directly.

**Verify** with fake IndexedDB in both store suites and
`webapp/tests/store-receipt-queue-durability.test.js`. Seed existing records,
force a close, version change and failed reopen. Verify isolated reconnects,
bounded retries and original IDs on delivery.

## F. Catalog and tags

### F1. Move event tag resolution into the ledger

Move event auto-tag decoding, lookup and merging from `sheets/sheet_mapping.py`
to a ledger module. Use it in manual expense creation, manual receipt
resolution, classification, catalog reads and catalog edits. Share the merge
rule for explicit or predicted tags plus event tags. Preserve each caller's
event selection and inactive-tag policy. Remove redundant pass-throughs.

**Verify** by moving the event cases in `tests/sheets/test_sheet_mapping_resolve.py`
to ledger tests. Exercise absent events, malformed values, repeated IDs and
overlap. Check the API and classification paths with Sheets logging disabled.
Keep Sheets projection tests independent of event selection.

### F2. Separate the catalog snapshot, templates and selectors

Keep one reactive snapshot and version in `stores/catalog.js`. Extract
snapshot persistence and freshness, template selection and onboarding,
and category and event selectors into focused modules. Keep mutations
responsible for applying server responses and invalidating affected stores.
Route local patches through the same snapshot owner. Preserve historical
lookups and expose the same store actions used by the screens.

**Verify** with `webapp/tests/store-catalog.test.js`, template switching and
onboarding tests. Cover cached and unknown template state, offline startup,
304, switching language and template, category and event mutations, date
windows, reload and dirty marks. Confirm a single edit updates all selectors.

### F3. Resolve category choices from current visibility

In `stores/catalog.js`, resolve ranked quick picks and defaults against current
category names and visibility. Keep the cached shape and historical lookup.
In `components/ExpenseForm.vue`, check the selection again before enqueue.
Prompt for reselection when invalid. Leave already queued records intact.

**Verify** in `webapp/tests/store-catalog.test.js` and
`webapp/tests/component-expense-form.test.js`. Cover hide, rename, unhide,
ranking, stale defaults, hiding a selection before save, 304 and offline reload.
A hidden category stays readable in history and cannot enter a new expense.
Preserve activation through the picker and verify that moving a category
cannot leave it as the default of its former group.

## G. Sheets exports

### G1. Make monthly jobs recoverable and ownership-safe

Add a numbered, additive migration in `db/migrations/` for a monthly claim token.
Group queue transitions in the database layer. Invalidate ownership on enqueue.
List and atomically claim pending or stale work, including pre-upgrade rows.
In `background/sheet_logging/income_sheet_logging.py`, make exactly one
owner-checked transition for success, orphan cleanup, retry or poisoning.
Reuse the existing Sheets stale timeout and transaction helpers. Keep the
month key and ownership check together in the database layer. Keep network
I/O outside transactions and expense export independent.

**Verify** in `tests/ledger/test_migrations.py` and `tests/sheets/test_income_drain.py`.
Upgrade with existing jobs. Test restart, fresh and stale claims, and re-enqueue
during a mocked write. Whether the old attempt succeeds or fails, the new job
must survive and export the latest total.

### G2. Retry a missing income exchange rate

Requires G1.

In `background/sheet_logging/income_sheet_logging.py`, distinguish equal
currencies from unavailable conversion. Leave a missing-rate month pending
without writing it or stopping other months. Preserve the existing handling
of Sheets quota and permanent worksheet errors.

**Verify** in `tests/sheets/test_income_drain.py` with different currencies,
a missing rate followed by recovery, another eligible month in the same sweep
and equal currencies. Assert zero writes for the missing rate and the correct
converted amount on retry.

### G3. Refresh monthly totals after deletes and moves

Requires G1.

Pass the logging setting from `api/controllers/income.py` to the delete path
in `db/income.py`. Within the deletion transaction, re-enqueue the revised
month when income remains and logging is enabled. Use one operation to reconcile the
old month after a move or deletion. Remove the local job for an empty month
and retain the existing enqueue for the destination. Leave remote rows alone.

**Verify** in `tests/ledger/test_income_db.py` and `tests/api/test_api_income.py`.
Cover a previously drained month, an active claim, disabled logging, the last
row and a move between months.

### G4. Use one projection rule for Sheets

In `db/catalog.py` and `sheets/sheet_mapping.py`, consolidate projection
matching. Keep the SQL candidate filter and ordering. Apply wildcard, event,
required-tag and independent column fallback rules once on the production
path. Move the pure tests to that implementation. Remove any matching code
that serves only tests. Keep parsing and remote refresh separate.

**Verify** with `tests/sheets/test_sheet_mapping_resolve.py` and
`tests/ledger/test_ledger_repo_catalog.py`. Cover ordered competing matches,
a wildcard category, event mismatch, tag subsets, columns supplied by
different rows, category fallback and an unknown category.

## H. Forms and obsolete UI

### H1. Share income entry fields

Share the fields and styles in
`components/IncomeForm.vue` and `components/IncomeEditSheet.vue`.
Reuse `components/CurrencyAmountRow.vue` where it preserves layout and fallback.
Keep initialization, submission, online checks, delete and reset in the parents.
Preserve green focus styling and input height.

**Verify** in `webapp/tests/IncomeEditSheet.test.js`,
`webapp/tests/component-income-view.test.js`, `webapp/tests/CurrencyAmountRow.test.js`
and tests for shared fields. Cover default income currency, stored edit
currency, the fifth-to-sixth day cutoff, January rollover, reopening and
expense entry's last-used currency.

### H2. Separate expense form state from delivery

In `components/ExpenseForm.vue` separate draft initialization and reset,
category defaults and event auto-attachment from validation and queue delivery.
Use the catalog's current visibility and keep an explicit choice ahead of
a group default. Give entry construction one path. Leave control presentation,
feedback and the save animation with the form. Reuse existing catalog management
and delivery helpers.

**Verify** with `webapp/tests/component-expense-form.test.js` and focused
tests for draft behavior. Cover a quick pick in a different group, date
changes after an event override, reset, preferred currency, offline enqueue,
storage failure retaining the draft and last-saved state during a concurrent
flush.

### H3. Remove unused picker and correction paths

Requires B4, F3.

Recheck production imports, dynamic registrations and templates for
`components/CorrectionSheet.vue` and `components/CatalogSelectField.vue`.
Transfer useful behavior tests from `webapp/tests/component-correction-sheet.test.js`
and `webapp/tests/component-catalog-select-field.test.js` to the active flows.
Retire the components and test-only branches with no remaining callers.
Check the non-doubtful fallback in `stores/review.js` and obsolete group
picker state in `ExpenseForm.vue` individually. Preserve live journal corrections,
catalog management, API endpoints and shared controls.

**Verify** using `webapp/tests/ExpenseEditSheet.test.js`,
`webapp/tests/CategorySheet.test.js`, the review view and expense form tests.
Recheck references and run the full frontend suite and production build
with `uv run inv build-static`.

## Closing the plan

When all areas have been implemented and verified, carry any remaining durable
decisions into the relevant current-state specs. Retire this plan, its companion
and the index entry in the final stage commit. Follow the same delivery checks.
