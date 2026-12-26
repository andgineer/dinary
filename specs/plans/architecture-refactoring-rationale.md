# Architecture review evidence and intended outcomes

The review examined Dinary at `e98a727990`. The numbers correspond to the
[implementation stages](architecture-refactoring.md). Each entry states the
failure or maintenance cost and the result the change should produce. These
are design recommendations. The review does not establish how often any
failure occurs in production.

## What the review established

Two rounds each paired a fresh Astra 6.3 architecture review with an independent
challenge. We traced callers, read tests and compared the behavior with the
[architecture](../reference/architecture.md), [classification](../reference/classification-pipeline.md),
[cache](../reference/frontend-cache.md), [offline](../reference/pwa-offline.md)
and [Sheets](../reference/sheets.md) specifications. Reproductions used synthetic
SQLite rows, controlled request ordering, mocked storage failures or fake API
responses. Other findings below are identified as code paths or design risks.

The main architectural issue is ownership. Several components can independently
decide the result of one action. An API controller can partly delete a ledger
entry, a worker can finish work that a newer request superseded, and the client
can estimate the set of changed rows differently from the database. The goals
are atomic ledger writes, explicit ownership of asynchronous work and client
state that agrees with a fresh server read.

### What should stay together

- A static scan of 108 Python files in `src/` found no cycle among the project
  modules it resolved. `tests/test_server_imports.py` protects the separation
  of the server and heavy analytics dependencies. SQLite, one FastAPI process
  and laptop analytics fit the single-user, 1 GB deployment. The failures below
  occur within that process and across network waits. More services would add
  coordination and deployment work.
- `src/dinary_analytics/notebooks/dashboard.py` has 1,363 lines across 40 Marimo
  cells. The notebook expresses a dependency graph. `recurrence/payments.py`
  has 756 lines of related calculations with no I/O. Neither size alone
  establishes a boundary worth moving.
- `CategorySheet.vue` has 851 lines and `RuleSheet.vue` has 773. Their scripts
  occupy 234 and 250 lines respectively. Template and styling volume account
  for most of the totals. Splitting both files would leave the observed save
  and cache failures intact.
- An overlap scan of seven consecutive nonblank, noncomment lines highlighted
  the two offline stores and the income forms. Overlapping matches count
  the same lines repeatedly. Inspection separated duplicated lifecycle logic,
  repeated presentation and intentional differences in policy.
- The 731-line classification task changed in 34 of the last 250 commits
  touching `src`, `webapp/src` or `tasks`. Scheduling, SQL reads and model
  execution have different failure modes. This is the strongest large-file
  candidate. By contrast, the 675-line expense sheet and 431-line review store
  need a clearer division of responsibility across the API boundary.

### Why this order

Protect persisted data first. Introduce the compatible server operation before
the PWA depends on it. Protect list resets before adding more refreshes. Establish
claim ownership before making stale jobs easier to reclaim. Pin workflow behavior
with tests before moving the code. Isolate monthly job ownership before adding
retry paths. Separate offline delivery changes from the IndexedDB extraction.
One green push per stage makes a regression attributable to a small change.

## Ledger and review

### 01. Atomic deletion

**Reproduced.** `delete_expense_sync` removed the tags and then hit the foreign
key from `sheet_logging_jobs`. Autocommit left the expense and export job in
place with zero tags. The delete tests inserted bare expenses. Receipt deletion
already removes both dependent sets. A shared cleanup inside the caller's
transaction gives both paths the same guarantee that failure leaves the ledger
intact. A local rollback cannot recall an append already sent to Sheets.

### 02. One approval transaction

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

### 03. One PWA save

**Code path.** `ExpenseEditSheet.vue:222–228` awaits approval and then submits
a second edit. `stores/review.js::correct` catches approval errors, so the
second request can still promote the old category to user-corrected. A missing
expense ID falls back to a rule ID in a different table. The existing component
test explicitly expects the fallback. The target is one rule request, a single
success signal and a recoverable draft on failure. Quick approval remains a
separate, category-only interaction.

### 04. Details and classification have different effects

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

### 05. A delayed prediction must respect a newer decision

**Reproduced.** A confidence-one rule entered the model queue. Approving
category 2 and then persisting a delayed result for category 1 restored
category 1 and the model source. A prepared exact hit can also age during
the wait. The write transaction is the last point where the winning rule and
the expense can agree. Recording the user's winning assignment as an exact
match preserves the originating prediction. The batch still describes the
inputs visible when it started. Model-versus-model ordering is a separate policy.

## PWA feeds

### 06. Reset invalidates outstanding requests

**Reproduced.** After a reset, the newer page returned row 1 and the old page
returned row 2. Both income and review persisted both rows. The review count
also reverted. The dirty generation in `useStaleCache` controls who can clear
a dirty mark. It does not protect list contents. Independent request generations
keep old results, failures and loading cleanup from changing the current list.
The expense feed already demonstrates this approach.

### 07. Removing a row changes the next offset

**Reproduced.** With 21 doubtful rules and a page size of 20, approving rule 1
shifted rule 21 onto page one. Page two was empty. Dropping the approved item
locally left only 19 rows. Corrections also precede rules in the combined feed.
Restarting an incomplete list restores every remaining item once. Bulk approval
already requires the end of the list, so it does not need the same treatment.

### 08. Scope belongs to the server

**Conflicting tests.** `test_api_expenses_recent_patch.py:187–225` expects a
rule update to change every linked category under the default single scope.
`store-review.test.js:615–634` expects the sibling category to stay unchanged.
Wider corrections can also match by name, chain and date independently of
rule ID. The recommendation preserves the backend contract, explains the
checkbox and reloads ambiguous sets. A successful mutation must remain a
success if the subsequent read fails. A retry should repeat only that read.

## Receipt processing

### 09. Old attempts can still write

**Reproduced.** Requeue reset a job to pending but left the token in place.
Releasing the old attempt restored retry count four and its old failure.
The final expense write checks active status and token. Parsing, store
assignment and poisoning have weaker checks. Applying the same ownership
rule to all receipt-specific writes prevents a late attempt from contaminating
a new one. Shared store lookup and manual resolution have separate owners.

### 10. Stale claims can survive until the date changes

**Reproduced comparison.** SQLite's space-separated cutoff sorted before
an older same-day ISO timestamp containing `T`. Normalizing the timestamps
recognized the stale claim. Existing fixtures used spaces. The intended
ten-minute recovery window should work on the same UTC day and across
midnight for both formats. This is a queue clock issue, independent of the
accepted display ordering trade-off in the [timestamp policy](../reference/timestamps.md).

### 11. A lock error can end the only worker

**Code path.** A failed `BEGIN IMMEDIATE` can escape the claim loop before
per-job error handling starts. The application creates one classification
task. If a later claim fails, earlier claims in that batch may already have
committed. A subsequent wakeup should still work and each earlier claim must
be accounted for. Catching all exceptions would hide genuine failures.
The documented parallelism policy fits the expected backlog.

### 12. Journal reconciliation must agree at two points

**Maintenance risk.** Preparation decides which items to classify and whether
to obtain a correction category. Persistence decides which items and amounts
to record. Both comparisons agree today. A diverging rounding or excess rule
could prepare one set and commit another. Share the decision while preserving
both reads. The second read occurs before the write transaction. Claim and
prior-expense checks occur inside it.

### 13. Batch preparation is a consistent read

**Design boundary.** Rules, examples and review cutoff describe one view of
the ledger. Passing nine unpacked values obscures that relationship. Keeping
the named batch intact makes it possible to test what the model saw and what
replay should see. Extending the read transaction across external calls would
couple database lifetime to provider latency.

### 14. Scheduling and receipt work fail differently

**Design boundary.** The scheduler manages wakeups, retries and cancellation.
One receipt goes through parsing, store resolution, classification and
persistence. Separating them lets a worker test simulate contention without
mocking model internals and lets a pipeline test run without timers. Existing
tests patch names in the task module, so the move must update patch targets.
Keep the current broker integration, retry intervals and fallback policy.

## Monthly income exports

### 15. A claim owns one version of a monthly total

**Reproduced.** A new edit reset a claimed month to pending. The old worker
then cleared it by year and month, deleting the newer work. An abandoned
claim dated in 2000 was also absent from the pending list. Inspection found
that a permanent failure releases the job before poisoning by month, which
can poison a newer edit. A single owner-checked transition for each outcome
protects replacement work. The next sweep can correct a remote total written
by a stale attempt. Expense exports append individual entries and have
different idempotency requirements. A generic drain would obscure this distinction.

### 16. An unavailable rate cannot stand for equal currencies

**Reproduced conversion.** A mocked rate lookup failure let the conversion
helper return 100 for a 100 EUR total destined for the RSD column. Existing
drain fixtures set both currencies to EUR. The worker can acknowledge the
incorrect write. Simply propagating a `ValueError` reaches the permanent
failure path. A retry for that month preserves the amount's units and allows
unrelated months to proceed.

### 17. Deletion changes the monthly aggregate

**Code path.** Deleting one of several incomes keeps an existing job but
does not enqueue the revised total once the previous export has drained.
The existing test starts with a job already present. The goal is to export
the new sum even after a successful prior sweep. The established last-row
behavior clears the local job. Erasing or zeroing remote history needs a
separate product decision.

## Offline delivery and category selection

### 18. A storage failure must release the sender

**Reproduced.** With the first refresh forced to reject, two expense flushes
reached refresh only once. The busy flag was acquired before the protected
block. A previous error can also remain visible after success. The receipt
sender already protects refresh. The expense store's second sweep is called
only by tests and has different error behavior. Testing the shipping path
gives a meaningful guarantee that retry works without reloading the PWA.

### 19. One invalid item can block valid expenses

**Code path and proposed behavior.** A queued category can become hidden
after enqueue. A new expense receives a 422 and the current sweep stops.
The next retry starts with the same entry. Retain the rejected payload,
its ID and a visible error while letting later valid entries progress.
The server must still receive retries because it recognizes an already
committed expense by its client ID. Authentication and network failures can
affect the whole queue. Their stop behavior should remain. This change
does not add an editor or silently discard offline records.

### 20. Share storage mechanics while keeping queue policies separate

**Observed duplication.** `stores/queue.js` and `stores/receiptQueue.js`
both implement connection caching, disconnect detection, version-change
handling, retry and transaction completion. A browser eviction fix should
need one implementation. Each database still needs independent state so
closing one connection cannot invalidate the other. Expense UUIDs and receipt
URL identity serve different purposes. Migrating either database adds risk
without helping reconnect behavior.

### 21. Category visibility has one source of truth

**Reproduced.** Hiding a frequent category, receiving a simulated 304 and
recreating the store left the quick pick present while the visible list was
empty. The cached version had advanced with the category edit, preserving
the old copy. Cached defaults can also reference hidden choices. The server
owns ranking. The current category snapshot supplies names and visibility.
Historical records still need unrestricted lookup. Rechecking the current
selection prevents a known-invalid save. Stage 19 covers changes after enqueue.

## Optional presentation cleanup

### 22. Shared income fields have a lower payoff

**Observed duplication.** The two income forms repeat the amount picker,
month, received date, comment and styling. The [UI component guide](../ui/components.md)
expects matching presentation. The existing currency row differs in height,
focus color and default display. Sharing is useful only while both screens
keep their visual behavior. Creation has a previous-month cutoff and starts
with the default currency. Editing restores the saved currency. Expense entry
uses the last-used currency. Those responsibilities stay separate. The review
found no comparable data-loss case here, so this cleanup is optional.
