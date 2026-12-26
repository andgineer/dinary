# Architecture review evidence and intended outcomes

The [implementation plan](architecture-refactoring.md) groups the findings by
the code that should own each decision. Its stage IDs match the headings here.
The aim is to make a change to one rule possible in one place. A fix should also
leave a regression test that exercises the path users take.

## Evidence and limits

The initial review examined `e98a727990`. The follow-up checked `e9e93ba395`,
which has the same application code. Both reviews traced callers, tests and
the [architecture](../reference/architecture.md),
[classification](../reference/classification-pipeline.md),
[cache](../reference/frontend-cache.md), [offline](../reference/pwa-offline.md)
and [Sheets](../reference/sheets.md) specs.

**Reproduced** means the failure was observed with controlled inputs. The
reviews used temporary SQLite databases, a real SQLite write lock, mocked
rates and HTTP responses, deferred promises and simulated storage failures.
These checks establish reachability. They do not measure production frequency.
**Code path** identifies a consequence of the current control flow. **Design**
and **duplication** identify maintenance costs. Proposed behavior is a
recommendation where the existing contract leaves a choice.

## How to choose a boundary

The initial scan found no cycle among the imports it resolved in 108 Python
files. One FastAPI process, SQLite and separate laptop analytics fit the
single-user deployment. Preserve the server dependency check in
`tests/test_server_imports.py`. The failures here arise inside one process
or across network waits. Adding services would increase coordination costs.

In the last 250 commits touching application code or tasks, the classification
task changed 34 times, the review store 27, the expense form 24, the review view
23, the expense controller 21 and the catalog store 16. Each combines work
with distinct reasons to change. The duplicated SQL decisions and competing
cache writes matter more than the line counts. A seven-line overlap scan also
identified the two offline stores and income forms. It missed equivalent policies
written in different ways, including tag reference checks and rule updates.

Keep a module together when its parts express a single calculation or UI.
The Marimo dashboard is a dependency graph of 40 cells. The payment calculations
in `recurrence/payments.py` share a domain and have no I/O. Most of the length
of `CategorySheet.vue` and `RuleSheet.vue` is markup and styling. Splitting
these files by size would introduce additional interfaces without removing
a competing implementation.

The recurring controller merits a separate review when working on reminders.
Screen assembly, proposal prefill and rule commands are plausible boundaries.
The shared source lookup and rule serialization must remain consistent across
them. Keep changes to prediction algorithms outside this work.

## Why the dependencies are local

The PWA needs a compatible approval endpoint before it can drop the second
write. Reclaiming more jobs requires protection against stale writers.
Moving the scheduler is safer after testing its failure paths. A feed needs
safe resets before it can reload after edits. Monthly retries need an owner
check. Expense deletion, IndexedDB reconnection and income presentation can
each be verified independently. Small commits keep those changes reviewable.

## A. Expense persistence and controllers

### A1. Delete an expense atomically

**Reproduced.** `delete_expense_sync` removed the tags and then hit the foreign
key from `sheet_logging_jobs`. Autocommit left the expense and export job in
place with zero tags. The delete tests inserted bare expenses. Receipt deletion
already removes both dependent sets. A shared cleanup inside the caller's
transaction gives both paths the same guarantee that failure leaves the ledger
intact. A local rollback cannot recall an append already sent to Sheets.

### A2. Build and compare an expense once

**Duplication.** The creation controller builds the same payload for insert
and conflict reporting. The repository builds ordered tuples of stored values
in both `_compare_with_stored` and `describe_expense_conflict`. It also projects
the incoming values twice. An added field can change duplicate detection while
the user still gets a diff that omits it. One comparison shared by both paths
keeps the offline replay contract and diagnostics aligned.

### A3. Separate expense reads, creation and edits

**Design.** The 516-line controller combines HTTP models, list joins, JSON
decoding, currency conversion, replay validation and correction orchestration.
Changing a list column should involve the read path alone. Creating a new
expense can activate a category and recognize a replay. Editing an existing
one has different date, amount and classification rules. Separate those
operations while retaining the existing router and SQLite transaction helpers.

## B. Classification decisions

### B1. Give rule changes one owner

**Duplication.** `approve_rule_category` and `_apply_rule_update` each read
the model verdict, promote a rule and update all linked expenses. The name-based
correction path also rates and writes a rule, using a different match and a
different history scope. These paths differ in what happens to alternatives,
tags and model provenance. Separate the decision about which rows to change
from the mechanics of recording a user choice. Keep bulk confirmation's
confidence-only behavior and preserve the original prediction for replay.

### B2. Separate receipt details from category decisions

**Reproduced.** The sheet sends the existing category during a tag edit.
With both intent flags false, the server skipped recording the decision but
still upserted the rule. A synthetic model rule became user-corrected with
confidence four, empty tags and a cleared call ID. The same-category case
produced no rating. The changed source still affects future examples.

**Proposed behavior.** Editing details alone contributes no classification
evidence. An explicit choice of the same category can confirm it. Tests in
`test_receipt_review.py` and `test_expense_correction_rating.py` support a rule
upsert for a deliberate single-item correction even when the checkbox is off.
Treating every unchecked edit as details-only would break that behavior.

**Policy choice.** [The user guide](../../docs/src/en/index.md#under-the-hood)
says corrections become reusable rules. In a controlled single-item edit with
the checkbox off, the rule changed category, disappeared from the doubtful
feed and lost its tag defaults. Preserve learning and isolate the unintended
tag loss. The checkbox currently combines scope expansion and rule defaults.
Explain both effects in the editor. A future decision to make unchecked edits
strictly local would need changes to the guide, feedback policy and tests.

### B3. Save rule defaults and approve in one transaction

**Code path.** The rule approval already owns the category, linked expenses,
review decision and delayed model rating. A separate expense edit to save tags
can fail after approval commits. The server can validate both inputs before
committing and retain category-only compatibility. Omitted tags mean keep,
while an empty selection means clear.

**Proposed behavior.** Rule tags are defaults for future assignments. A rule
row shows its own tags. Its representative expense comes from the maximum
matching item expense ID by name and chain. That match does not prove a rule
link. Even a correctly linked expense can contain independent event or personal
tags. Replacing those with rule defaults destroys information. An approval
should leave every historical expense's tags intact.

**Reproduced with a rule-only tag.** The catalog counted zero references.
`delete_tag` hard-deleted the tag. The rule retained its JSON ID, and the next
matching item failed a foreign-key check in `_write_single_item`. The snapshot,
single-tag response and delete operation compute references separately. A
single policy must cover rule defaults and event auto-tags alongside ordinary
references. Filtering stale defaults at assignment also protects existing
databases and a deletion during a model request.

### B4. Save a rule from the PWA with one request

**Code path.** `ExpenseEditSheet.vue:222–228` awaits approval and then submits
a second edit. `stores/review.js::correct` catches approval errors, so the
second request can still promote the old category to user-corrected. A missing
expense ID falls back to a rule ID in a different table. The existing component
test explicitly expects the fallback. The target is one rule request, a single
success signal and a recoverable draft on failure. Quick approval remains a
separate, category-only interaction. The shared sheet also shows event and
comment controls in rule mode, although the save path never submits those
fields. Show only fields the rule operation saves.

### B5. Preserve user corrections during classification

**Reproduced.** A confidence-one rule entered the model queue. Approving
category 2 and then persisting a delayed result for category 1 restored
category 1 and the model source. A prepared exact hit can also age during
the wait. The write transaction is the last point where the winning rule and
the expense can agree. Recording the user's winning assignment as an exact
match preserves the originating prediction. The batch still describes the
inputs visible when it started. Model-versus-model ordering is a separate policy.

## C. Receipt processing

### C1. Enforce receipt claim ownership

**Reproduced.** Requeue reset a job to pending but left the token in place.
Releasing the old attempt restored retry count four and its old failure.
The final expense write checks active status and token. Parsing, store
assignment and poisoning have weaker checks. Applying the same ownership
rule to all receipt-specific writes prevents a late attempt from contaminating
a new one. Shared store lookup and manual resolution have separate owners.

### C2. Compare receipt claim times consistently

**Reproduced.** A 70-minute-old claim was still ineligible for recovery.
SQLite's space-separated cutoff sorted before
an older same-day ISO timestamp containing `T`. Normalizing the timestamps
recognized the stale claim. Existing fixtures used spaces. The intended
ten-minute recovery window should work on the same UTC day and across
midnight for both formats. This is a queue clock issue, independent of the
accepted display ordering trade-off in the [timestamp policy](../reference/timestamps.md).

### C3. Keep the worker alive through SQLite contention

**Reproduced.** A second connection held a SQLite write lock during startup.
The classification task exited with `SQLITE_BUSY` after about five seconds.
The application creates one worker, so future wakeups have no listener.
A later failed claim can strand earlier claims in the same sweep. During
processing, the general exception handler can treat a lock as permanent.
Handle busy and locked errors narrowly and preserve cancellation, other
failures and the [parallelism policy](../reference/classification-pipeline.md).

### C4. Share the journal reconciliation decision

**Maintenance risk.** Preparation decides which items to classify and whether
to obtain a correction category. Persistence decides which items and amounts
to record. Both comparisons agree today. A diverging rounding or excess rule
could prepare one set and commit another. Share the decision while preserving
both reads. The second read occurs before the write transaction. Claim and
prior-expense checks occur inside it.

### C5. Extract receipt batch preparation

**Design boundary.** Rules, examples and review cutoff describe one view of
the ledger. Passing nine unpacked values obscures that relationship. Keeping
the named batch intact makes it possible to test what the model saw and what
replay should see. Extending the read transaction across external calls would
couple database lifetime to provider latency.

### C6. Separate the receipt workflow from the scheduler

**Design boundary.** The scheduler manages wakeups, retries and cancellation.
One receipt goes through parsing, store resolution, classification and
persistence. Separating them lets a worker test simulate contention without
mocking model internals and lets a pipeline test run without timers. Existing
tests patch names in the task module, so the move must update patch targets.
Keep the current broker integration, retry intervals and fallback policy.

## D. Review and pagination

### D1. Share the lifecycle of a paged list

**Reproduced.** After a reset, the newer page returned row 1 and the old page
returned row 2. Both income and review persisted both rows. The review count
also reverted. The dirty generation in `useStaleCache` controls who can clear
a dirty mark. It does not protect list contents. Independent request generations
keep old results, failures and loading cleanup from changing the current list.
The expense feed already demonstrates this approach.

**Duplication.** The three paged loaders each guard against concurrent loads,
calculate the next page, deduplicate and append rows, advance the cursor and
clear loading state. Sharing only a generation counter leaves three copies of
the sequencing that produced the bug. The 431-line review store also owns
three lists. A review reset currently clears expenses, so using it after every
approval could remove an unrelated list. Keep the unpaged queue separate.

### D2. Restart incomplete lists after removals

**Reproduced.** With 21 doubtful rules and a page size of 20, approving rule 1
shifted rule 21 onto page one. Page two was empty. Dropping the approved item
locally left only 19 rows. Corrections also precede rules in the combined feed.
Restarting an incomplete list restores every remaining item once. Bulk approval
already requires the end of the list, so it does not need the same treatment.

**Reproduced in the expense store.** With 21 server expenses and 20 loaded,
deleting the first and requesting the next page left 19 rows and
`expensesHasMore=false`. The server still had 20 rows. Marking the review
cache dirty does not change the offset used by the current expense list.
The two lists need the same removal behavior.

### D3. Reconcile edits with the server

**Conflicting tests.** `test_api_expenses_recent_patch.py:187–225` expects a
rule update to change every linked category under the default single scope.
`store-review.test.js:615–634` expects the sibling category to stay unchanged.
Wider corrections can also match by name, chain and date independently of
rule ID. The recommendation preserves the backend contract, explains the
checkbox and reloads ambiguous sets. A successful mutation must remain a
success if the subsequent read fails. A retry should repeat only that read.

**Reproduced.** A mocked successful unchecked single correction left the original doubtful row in
the store. The same operation on the server can resolve that rule. The
checkbox alone is insufficient to decide which feeds need reconciliation.

### D4. Separate review screen responsibilities

**Design.** The 687-line review view groups adjacent receipt rows and totals
their amounts, renders the recovery queue, coordinates editing and installs
two nearly identical observers. Grouping can be tested on arrays alone.
Recovery controls have their own display and error states. The observers
share a lifecycle while the feeds retain independent loading conditions.

## E. Offline delivery

### E1. Recover expense sync after a failed refresh

**Reproduced.** With the first refresh forced to reject, two expense flushes
reached refresh only once. The busy flag was acquired before the protected
block. A previous error can also remain visible after success. The receipt
sender already protects refresh. The expense store's second sweep is called
only by tests and has different error behavior. Testing the shipping path
gives a meaningful guarantee that retry works without reloading the PWA.

### E2. Continue past an invalid queued expense

**Reproduced with mocked POST responses.** A queued category can become hidden
after enqueue. A new expense receives a 422 and the current sweep stops.
Two sweeps sent only the rejected entry.
The app retries every 30 seconds while online. Retain the rejected payload,
its ID and a visible error while letting later valid entries progress.
The server must still receive retries because it recognizes an already
committed expense by its client ID. Authentication and network failures can
affect the whole queue. Their stop behavior should remain. This change
does not add an editor or silently discard offline records.

### E3. Share IndexedDB connection and transaction handling

**Observed duplication.** `stores/queue.js` and `stores/receiptQueue.js`
both implement connection caching, disconnect detection, version-change
handling, retry and transaction completion. A browser eviction fix should
need one implementation. Each database still needs independent state so
closing one connection cannot invalidate the other. Expense UUIDs and receipt
URL identity serve different purposes. Migrating either database adds risk
without helping reconnect behavior.

## F. Catalog and tags

### F1. Move event tag resolution into the ledger

**Design.** Catalog reads and writes, manual expense creation, receipt
resolution and classification all import event helpers from the Sheets
mapping module. Event tags determine ledger records even when Sheets is
disabled. The module also contains a lookup wrapper and classification has
its own tag merge loop. Put the shared rules beside ledger data and leave
spreadsheet parsing and synchronization with the adapter.

### F2. Separate the catalog snapshot, templates and selectors

**Design.** The 673-line catalog store mixes local storage, startup and
template selection, event date windows, category ranking, editing and cache
invalidation. Separating pure selectors from persistence makes it possible
to test visibility from a snapshot without simulating startup. Keeping the
snapshot in one place prevents the extracted code from creating a second
version of the catalog.

### F3. Resolve category choices from current visibility

**Reproduced.** Hiding a frequent category, receiving a simulated 304 and
recreating the store left the quick pick present while the visible list was
empty. The cached version had advanced with the category edit, preserving
the old copy. Cached defaults can also reference hidden choices. The server
owns ranking. The current category snapshot supplies names and visibility.
Historical records still need unrestricted lookup. Rechecking the current
selection prevents a known-invalid save. Stage E2 covers changes after enqueue.

## G. Sheets exports

### G1. Make monthly jobs recoverable and ownership-safe

**Reproduced.** A new edit reset a claimed month to pending. The old worker
then cleared it by year and month, deleting the newer work. An abandoned
claim dated in 2000 was also absent from the pending list. Inspection found
that a permanent failure releases the job before poisoning by month, which
can poison a newer edit. A single owner-checked transition for each outcome
protects replacement work. The next sweep can correct a remote total written
by a stale attempt. Expense exports append individual entries and have
different idempotency requirements. A generic drain would obscure this distinction.

### G2. Retry a missing income exchange rate

**Reproduced conversion.** A mocked rate lookup failure let the conversion
helper return 100 for a 100 EUR total destined for the RSD column. Existing
drain fixtures set both currencies to EUR. The worker can acknowledge the
incorrect write. Simply propagating a `ValueError` reaches the permanent
failure path. A retry for that month preserves the amount's units and allows
unrelated months to proceed.

### G3. Refresh monthly totals after deletes and moves

**Reproduced after a drain.** Deleting one of several incomes keeps an existing job but
does not enqueue the revised total once the previous export has drained.
The existing test starts with a job already present. The goal is to export
the new sum even after a successful prior sweep. The established last-row
behavior clears the local job. Erasing or zeroing remote history needs a
separate product decision.

The move and delete paths both count the remaining rows and decide what to
do with the old month. Only the move currently enqueues an updated total. Share this decision.

### G4. Use one projection rule for Sheets

**Duplication.** Both `sheet_mapping.resolve_projection` and
`db.catalog.logging_projection` explicitly warn that any matching change must
be made twice. The export worker uses the database version. The in-memory
version is called directly by tests. One production resolver can retain
the database prefilter and use the existing cases to verify the same decision
the worker makes.

## H. Forms and obsolete UI

### H1. Share income entry fields

**Observed duplication.** The two income forms repeat the amount picker,
month, received date, comment and styling. The [UI component guide](../ui/components.md)
expects matching presentation. The existing currency row differs in height,
focus color and default display. Sharing is useful only while both screens
keep their visual behavior. Creation has a previous-month cutoff and starts
with the default currency. Editing restores the saved currency. Expense entry
uses the last-used currency. The parents retain those decisions so a change
to the shared fields can reach both forms without altering their defaults.

### H2. Separate expense form state from delivery

**Design.** The 687-line entry form coordinates catalog management, group
watchers, event overrides, defaults, currency preferences, queue writes and
save feedback. A quick pick currently suppresses the group watcher until the
next tick. Draft tests should be able to exercise that precedence without
IndexedDB, timers or a mounted catalog editor. Sending a validated entry
belongs to the existing queue path.

### H3. Remove unused picker and correction paths

**Observed unused code.** A scan of production imports found tests for
`CorrectionSheet.vue` and `CatalogSelectField.vue` but no production callers.
Together they account for 534 lines. The review view opens `ExpenseEditSheet`
and expense entry uses quick picks and `CategorySheet`. Maintaining tests
against retired screens can preserve behavior that users cannot reach.
Verify reachability again before removal and retain coverage on active screens.
