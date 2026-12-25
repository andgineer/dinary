# Refactor ledger writes, background jobs and PWA state

Review baseline `e98a727990`. Start with the writes that can silently change or lose
data. Then isolate job recovery and client state. Keep FastAPI, SQLite, one server
process, separate laptop analytics and the two offline databases. Those boundaries
fit the [deployment constraints](../reference/architecture.md).

Two rounds of independent review and challenge covered the server, PWA and
analytics boundary. A static check of imports across 108 Python files in
`src/` found no cycle among project modules. The tests in
`tests/test_server_imports.py` enforce the server's dependency boundary.
The main risks are competing writers and duplicated decisions across layers.
The reproductions below used synthetic data and mocked external calls.

## Where responsibilities have accumulated

| Area | Assessment |
|---|---|
| `background/classification/task.py` (731 lines) | This is the strongest candidate for a split. Scheduling, job recovery, SQL reads, classification policy and feedback preparation change for different reasons. It changed in 34 of the last 250 commits touching `src`, `webapp/src` or `tasks`. |
| `ExpenseEditSheet.vue` (675), `stores/review.js` (431) and three API controllers | A single edit spans two HTTP writes in one mode. In another, the browser guesses which rows the server changed. Let the server determine affected rows and the store reconcile the cache. |
| `stores/catalog.js` (673) | The store holds both category facts and copies used for quick picks. Give selection and display one source of truth before considering a larger split. |
| `src/dinary_analytics/notebooks/dashboard.py` (1,363) and `recurrence/payments.py` (756) | Keep the 40 Marimo cells together and keep payment analysis free of I/O. Neither needs a split on length alone. |
| `CategorySheet.vue` (851) and `RuleSheet.vue` (773) | The scripts occupy 234 and 250 lines respectively. Most of each file is template and CSS. Prioritize the duplicated persistence and form behavior below. |

Paths below are relative to `src/dinary/` for the server and `webapp/src/` for the PWA.
Work in the order below. Within a section, ship each correction with its own
regression test before moving code. Sections 2 and 3 share the review store.
Implement reset guards before changing how saves refresh lists. Sections 4
through 7 can proceed independently. The last section is optional.

## 1. Make expense deletion atomic

`api/controllers/expenses.py::delete_expense_sync` deletes tags first on an
autocommit connection. A queued Sheets job then blocks the expense delete. An
in-memory SQLite reproduction left one expense, zero tags and one export job.

Move the dependent-row deletes into `db/expenses.py`. Use the same cleanup for
manual deletion and `db/receipts.py::_delete_receipt_expenses`, including requeue.
The caller owns one transaction covering validation, tags, local export jobs and
expenses. Preserve receipt-specific cleanup and the existing 404 and 409 responses.
A local delete cannot undo an append already sent to Sheets.

Extend `tests/api/test_api_delete_expense.py` with a tagged expense and a pending
job. Verify 204 and removal of all three rows. Force a failure on the final delete
and verify rollback of all three. Exercise receipt deletion and reclassification too.

## 2. Give each review action one owner

**Rule editing.** In `components/ExpenseEditSheet.vue:222–228`, a rejected category
approval can still be followed by a tag write. `stores/review.js::correct` consumes
the error. The second request can confirm the old category across linked expenses.
It can also fail after the first request committed. The fallback from a missing
expense ID to a rule ID can target an unrelated expense.

- Make the store report failure and keep the sheet open. Replace the two requests
  with one rule-ID operation backed by `api/controllers/rules.py::approve_rule_category`.
  Validate category and tags together. Commit the category, rule tags, linked
  category changes and one review decision atomically. Preserve quick approval
  when tags are omitted and distinguish an explicit empty selection.
- **Proposed behavior change.** Edit rule tag defaults only. Leave historical
  expense tags, including event tags, intact. Even a linked expense can have
  extra tags. `query_rules` selects a maximum expense ID by name and chain,
  which does not prove ownership. Never infer an expense ID from a rule ID.
  Keep model ratings and recurrence refresh after commit.
- Deploy backend support first. Keep the existing quick-approval request valid.
  Keep the component responsible for form input and validation. Move request
  construction and cache updates into the store so the component cannot submit
  a second mutation after a failed first request.
  Test missing and mismatched links, identical numeric IDs from different tables,
  a linked expense with event tags, rejected approval, rollback on invalid
  tags and one request on success in
  `tests/api/test_api_rules_approve.py` and `webapp/tests/ExpenseEditSheet.test.js`.

**Expense details.** A tag-only save sends the current category with
`category_selected=false`. In a synthetic receipt, `_apply_edit_category` skipped
the review record but still changed an LLM rule to user-corrected, raised confidence
to four and cleared its tags and model call ID.

Treat a details-only edit on an ordinary receipt as independent of classification.
This is a proposed behavior change. Test that it preserves the rule, confidence,
alternatives, model linkage and review history. Keep explicit same-category
confirmation, deliberate rule edits and journal correction approval distinct.
Preserve the existing rule upsert on an intentional single-item correction.

**Concurrent classification.** With a confidence-one rule waiting for inference,
approving category 2 and then writing a delayed prediction for category 1
restored category 1 and the model as the rule source. In
`background/classification/persist.py::_write_single_item`, recheck the effective
rule inside the write transaction before applying a delayed result. Respect
chain precedence. A newer user correction wins over a stale match, inference
or fallback. Apply its category and tags as an exact match, retaining event
tags, the original prediction link and the batch's review cutoff. Pause and
resume classification around approval in `tests/services/test_receipt_classification.py`.
Verify the expense, rule, review and prediction history together.

## 3. Give the server authority over affected rows

**Reset races.** In both `stores/income.js` and `stores/review.js`, a response
from before reset appended obsolete rows after a new page had loaded and persisted
them. The review count also reverted. Extract the expense feed's generation
check into a small helper with an independent counter per list. Guard data,
cache writes, counters, side effects, errors and loading cleanup. Keep this
separate from `useStaleCache`'s dirty flag, which
protects a mark made during a request. Resolve two requests in both orders and
check the result after reload.

**Pagination.** With 21 doubtful rules, approving one of the first 20 left
19 locally. Page two was empty because the server now had only 20. Restart
the affected list from page one when a removal shifts an outstanding offset.
Test that all 20 remaining rows are reachable once, including when correction
rows precede rules. Guard the separate stuck-receipt request and its loading
flag across reset. Implement these guards before adding more refetches.

**Edit scope.** `tests/api/test_api_expenses_recent_patch.py:187–225` expects
a rule update to propagate to all linked expenses even with the default single
scope. `webapp/tests/store-review.test.js:615–634` expects an unchanged sibling.
Wider scopes also match by item name, chain and date in
`api/controllers/expense_corrections.py`.

Keep the tested server propagation and explain the effect of “Also update rule”
beside the control. Let the store own reconciliation after save. For changes
affecting multiple rows, invalidate and reload the affected feeds instead of
replicating SQL in JavaScript. A failed refetch must leave the feed stale without
repeating a successful write. Keep the local patch for unambiguous edits.
Compare each scope with the checkbox on and off against a fresh server read,
including after reload. Keep review and expense identities distinct.

## 4. Isolate worker recovery from receipt classification

A failed claim can end the only classification worker at startup or on a later
sweep. In `db/receipts.py::claim_next_job`, comparing an ISO timestamp containing
`T` with SQLite's space-separated cutoff also misses stale claims on the same UTC
day. Existing stale fixtures use spaces.

1. Normalize both formats at comparison. Guard both claim paths against transient
   SQLite contention, log the error and retry without spinning. Process or release
   jobs already claimed before a later claim fails. Preserve cancellation.
2. Invalidate the claim token and time on requeue. A stale release reproduced
   an old retry count and error on a newly pending receipt. Require active
   status and the matching token in the same transaction as each receipt-specific
   write, including parsed items, store assignment, release and poisoning.
   Stop processing on lost ownership. The final expense write already checks
   both. Test an old worker resuming before and after the next claim.
3. Leave wakeups, scheduling and retry handling in `background/classification/task.py`.
   Move single-receipt orchestration into a sibling module. Isolate batch
   preparation with its consistent read of rules, examples and feedback cutoff.
   Pass the named batch through classification instead of unpacking nine values.
   Keep broker calls outside database transactions and persistence with its
   claim check in `persist.py`. Update importers and test patch targets directly.
4. Share the cent-rounded journal decision between `_journal_items` and
   `_journal_reconciliation`. Keep both reads, including the second read before
   the write transaction. The two implementations agree today.
5. Extend `tests/tasks/test_receipt_drain.py` with a lock on the first and a later
   claim, a successful next wakeup, cancellation, fresh and stale timestamps on
   both sides of midnight, and equal, short and excess journal totals. Keep the
   existing retry schedule, parallelism, fallback and feedback behavior.

## 5. Protect monthly income exports

`db/income.py::_enqueue_logging` resets a month to pending. In
`background/sheet_logging/income_sheet_logging.py`, an older worker can then
clear or poison that month after network I/O. A crashed claim also stays
in progress indefinitely. The queue helpers reproduced a lost re-enqueue
on success and a stale claim omitted from the next sweep.

- Put monthly job transitions together in the database layer. Give each claim
  an identity, invalidate it on re-enqueue and require it for completion, orphan
  cleanup, retry and poisoning. Make one conditional transition per outcome.
  Follow the expense queue's token pattern with an additive migration. Reclaim
  stale work in both listing and claiming, including rows from before the upgrade.
  Keep network calls outside transactions and monthly replacement separate from
  expense appends.
- Handle currency conversion before writing. A missing rate currently lets
  100 EUR become 100 in the RSD column. Equal currencies can bypass conversion.
  For a missing required rate, make zero worksheet writes and leave the job
  retryable while other months continue. A generic `ValueError` reaches the
  permanent failure path.
- When logging is enabled, deleting one of several incomes must queue the
  revised total even if the previous job has drained. Keep the existing
  cleanup when deleting or moving the last row. Leave remote row removal
  outside this change. Cover both cases in `tests/ledger/test_income_db.py`.
- In `tests/sheets/test_income_drain.py`, re-enqueue during a mocked write, then
  let the old attempt succeed or fail. The new job must survive and export the
  latest total. Test stale and fresh claims, restart, missing rate followed by
  recovery, and same-currency export.

## 6. Separate offline storage from delivery

`composables/flushQueue.js:20–31` acquires the busy flag before an unguarded
refresh. With the first refresh forced to reject, two flush attempts reached
refresh only once. The receipt path already guards this operation.

1. Put refresh inside the protected sweep, clear the previous error on entry,
   report failures and always release the flag. Keep one production expense
   sweep. The separate `stores/queue.js::flush` is used only by tests and
   continues after errors. Move its useful assertions to the production path.
2. Extract the repeated connection promise, disconnect detection, reopen,
   single retry and transaction handling from `stores/queue.js` and
   `stores/receiptQueue.js`. Give each database its own instance. Keep database
   names, versions, keys and queued records intact. Leave UUIDs, URL deduplication,
   authentication, conflicts and cache effects with their respective callers.
3. **Proposed behavior change.** A category can become hidden after enqueue.
   On an item-specific 422 from the expense POST, retain the rejected body
   and ID, surface the error and continue to the next item. Keep authentication
   and transient errors as stop conditions. Preserve 409 handling. Let the
   server recognize replays. Test a rejected item followed by a valid item,
   then a retry with the original ID.
4. Test failed refresh then retry without reload, stale error clearing, overlapping
   flushes, forced close, version change and isolated reconnects. Verify that
   records persisted before the change still flush with their original IDs.

## 7. Resolve category choices from the current snapshot

After hiding a category, a simulated 304 and reload left the item in quick picks
but outside the visible list. `stores/catalog.js` updates the category and version
while retaining a copied name and ID. `components/ExpenseForm.vue` can enqueue it.
A new expense then receives 422, stopping the sweep before later entries.

Use ranked IDs to look up current names and visibility for picks and defaults.
Keep historical lookup unrestricted. Check the selected ID again before enqueue
and prompt for reselection if it became invalid. Preserve queued items and
server replay behavior. Test hide, rename, selection before hide, 304, offline
reload and unhide in the catalog store and expense form. Keep the stored shape.

## 8. Consolidate repeated income fields last

`IncomeForm.vue` and `IncomeEditSheet.vue` duplicate the amount picker, month,
date, comment and styles. Reuse `CurrencyAmountRow.vue` and share the income
fields if both layouts can keep their current behavior, including the green
focus style, input height and currency fallback. Keep initialization,
create, edit and delete in their parents. Test the default income currency,
the stored edit currency, the previous-month cutoff and reopening the sheet.
Leave expense entry's last-used currency behavior intact.

## Verification and scope

Run `uv run inv pre` then the full `uv run pytest` for each change. Run
`npm test` in `webapp/` on Node 22 as in CI for PWA changes with mocked network
calls. Test each new helper and keep the server dependency check. Use isolated
databases, fake IndexedDB and mocked Sheets. If a cached response changes shape,
version its key and remove the old one in the same change.
