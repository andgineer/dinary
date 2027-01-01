# Frontend Cache and Stale-Data Policy

## useStaleCache composable

All Pinia stores that talk to the server share the `useStaleCache` composable.
It maintains two pieces of localStorage-persisted state per store:

- **`dirtyFlag`** (`dinary:<store>:dirty = "1"`) — set explicitly when something
  happened that makes the cached data suspect; cleared by `stampFresh()`.
- **`lastFetchedAt`** (timestamp) — set by `stampFresh()` after every successful
  fetch; drives the 24-hour TTL check.

`isStale()` returns `true` when any of: `dirtyFlag` is set, `lastFetchedAt` is
absent, or the age exceeds the TTL (default 24 h).  Any of these conditions
causes `loadIfNeeded()` to reset the cache and fetch page 1.

`stampFresh()` clears `dirtyFlag` **and** writes `lastFetchedAt`.  It must be
called after every successful full-refresh so the 24-hour clock starts.
A dirty mark made while a fetch is in flight survives that fetch: the server
may have built its response before the change behind the mark, so the fetch
still records its time, but the store stays dirty until a fetch that started
after the mark completes.
`bumpFetchTime()` only writes `lastFetchedAt` without clearing `dirtyFlag`; it
is not used by any store — prefer `stampFresh()` always.

## Paged lists

The review rows, the expense feed and the incomes are loaded page by page and share one
set of rules:

- After a reset or a reload, an answer or a failure of an earlier request is ignored.
- A reload keeps the current rows on screen until page one arrives and then replaces
  them. Until then the list counts as not loaded, also after an app restart, and the next
  load asks for page one.
- Removing a row shifts the server's pages, so the list reloads from page one unless it
  was fully loaded. Moving an expense by date past the loaded rows does the same.
- A page that was loading while an edit or a deletion was being saved may have been read
  before or after that change, so the list reloads.
- If a reload after a save fails, the store is marked dirty and the user is told that the
  changes are saved but the list is not refreshed.

Any decision on a category or a rule reloads both the review rows and the expense feed.
Which other expenses it reaches is the server's rule, and the app does not repeat it. On
the edited expense itself the app shows the saved values at once. An edit that leaves the
category alone changes only that row and loads nothing. The save counts as finished before
the lists reload, so a slow connection does not hold the form open.

## Review store dirty-flag sources

`reviewStore.markDirty()` is called in these places:

1. `flushReceiptQueue` — immediately after a receipt URL is successfully POSTed
   (the server now has a new receipt to classify).
2. `review.loadNextPage()` — while the server-side receipt queue is non-empty
   (see re-mark-dirty rule below).
3. Deleting an expense.
4. A failed reload of either list after a save.

## Review store re-mark-dirty rule

After every successful `loadNextPage()` the review store inspects the server's
`receipts_queue` counters.  If any bucket (`pending`, `in_progress`, `sleeping`,
`poisoned`) is non-zero the store immediately calls its own `markDirty()` **and**
`useLlmStore().markDirty()`.

Effect: as long as receipts are being processed on the server, every call to
`loadIfNeeded()` (tab switch to review, app foreground, online event) will
re-fetch.  Once all buckets reach zero the dirty flag is not re-set, `stampFresh()`
from the last fetch starts the 24-hour clock, and subsequent opens skip the request.

## LLM store

`markDirty()` is called on the LLM store in two places:

1. `flushReceiptQueue` — immediately after a receipt URL is successfully POSTed to
   the server (LLM provider status may change).
2. `review.loadNextPage()` — while the server-side receipt queue is non-empty (see
   above).

After each `refresh()` the LLM store always calls `stampFresh()`, regardless of
provider rate-limit state.  Rate-limit display is informational; it does not
justify re-fetching on every page open.

## Analytics store dirty-flag sources

The stats page is marked dirty by every action that can change a figure it shows:

1. An expense reaching the server from the offline queue.
2. A receipt URL successfully POSTed (not a duplicate).
3. An expense correction, edit or delete, a stuck-receipt resolution, or a receipt
   delete on the review page.
4. An income added, edited or deleted.
5. Any catalog change that can alter a name or an entry the page shows: adding,
   editing, deactivating or deleting an event, a category group or a tag;
   switching the category template; renaming a category or moving it to another
   group; and activating a category, which can place it in a group. Hiding or
   unhiding a category changes nothing the page shows, so it does not mark it.
6. The review feed reporting receipts still being processed.

Bulk rule confirmation does not mark it: it changes only confidence, never an
amount, category, event or date.

The page has no badge and no background probe; it refetches only when opened
while stale.

Per-event breakdowns are held in memory only and are dropped whenever the summary
is refetched, so they follow the same dirty flag. A breakdown requested before
that refetch landed is requested again rather than kept.

## Analytics store re-mark-dirty rule

The summary response carries the same receipt-queue counters as the review feed,
read before the aggregates so a job finishing mid-request can cost at most one
extra refetch, never a fresh stamp on stale totals. After every successful fetch
the store stamps itself fresh and immediately re-marks itself dirty while any
receipt is still processing — pending, in progress or sleeping until its next
retry. This applies on a cold start too, when nothing marked the store dirty
beforehand.

A poisoned job is terminal, not "still processing", and does not re-mark the
store: only a re-submission of the receipt can revive it, and that already marks
the store dirty. Counting it would force a refetch on every open for as long as
one failed receipt exists. A sleeping job does count, even one that keeps
failing, because it may still complete on its own; the cost is one request per
page open while it stays asleep.

## Recurring store dirty-flag sources

The Recurring screen is marked dirty by every action that can change the ledger
or a reminder:

1. An expense reaching the server from the offline queue.
2. A receipt URL successfully POSTed (not a duplicate).
3. An expense correction, edit or delete, a stuck-receipt resolution, or a receipt
   delete on the review page.
4. Creating, editing, pausing, resuming or deleting a reminder, or marking a missed
   cycle as paid or taking the mark back, also when the request fails, because a
   request that failed on the way back may still have been applied.
5. Switching the category template and renaming or moving a category.
6. The review feed reporting receipts still being processed.

Income is never evidence of a recurring payment or a supply, so adding, editing or
deleting income does not mark it.

The screen's lists are prepared for one local day, so a copy fetched on an earlier
day is stale even within the 24-hour TTL. A copy written by another version of the
app is not shown.

## Recurring store re-mark-dirty rule and bounded refetch

The server prepares the screen in the background, so a fetch right after a change
can still return the earlier result. Its answer says so: a change not yet
reflected, lists from an earlier day or a failed refresh, and the receipt-queue
counters. After every successful fetch the store stamps itself fresh and re-marks
itself dirty while a change is not reflected, the lists are stale, or any receipt
is pending, in progress or sleeping. As with analytics, a poisoned receipt does not
count.

The Recurring tab's badge must be right without opening the screen, so the app
keeps the copy current in the background as well as while the screen is open. It
loads a stale copy on a cold start, on return to the app and on reconnect, and after
every change made on this device. A fresh copy costs no request, so the data is
fetched at least once a day and after each change, like the stats page, without a
request on every return to the app.

After a change it refetches on its own: when the server reports one not yet
reflected, or a change was made on this device during the fetch. It retries after 3,
6, 12, 24 and 48 seconds and then stops until the next change, reconnect or return
to the app. Stale lists alone never start this loop: a failed server refresh retries
on its own schedule, and polling would only repeat the same answer. The loop runs
only while the device is online and the page is visible.

Reminder changes made on this device patch the cached list of reminders at once.
The lists that depend on them follow on the next fetch. A rule that the server no
longer knows is dropped from the cache.

Marking a missed cycle as paid, or taking the mark back, patches the cached lists at
once: the cycle changes state and its row moves between Worth checking and My
payments, so the badge follows immediately. Until the server reports no change still
unreflected, its answers still carry the lists from before the mark, so the device
lays its own marks over them; the first answer that started after the mark and
reports nothing pending replaces them.

The Last saved card on Add keeps its expense in localStorage and re-reads it from
the server after a reminder change or a ledger change made on the review page,
because the expense may have been edited, deleted or given a reminder.

## Comment suggestions store

The past-comment vocabulary behind the comment suggestions is cached in
localStorage and served from there, also offline. It is fetched when the Add form
opens or a comment field gains focus, but only while stale: older than 24 hours or
marked dirty.

It is marked dirty when an expense reaches the server from the offline queue and
when an edit changes an expense's comment. A comment saved on this device is added
to the cached vocabulary at once, and a refetch adds the comments of expenses still
waiting in the offline queue, so a pending comment never disappears from the list.

The server sends each comment's decayed use weight as of its own day. Because the
decay is exponential, weights taken on an earlier day keep their order on any
later day, so an old cached copy still ranks correctly; a local use is weighted
against the cached copy's day.

## Catalog store

The catalog store keeps its own freshness timestamp rather than a boolean dirty
flag, because catalog mutations made on this device patch the cached snapshot in
place and bump its version locally. Cross-device changes are picked up on the
same TTL-based refresh.

Foreground and visibility events refresh the catalog only when that TTL has
expired — they never force an unconditional refetch. Combined with the
ETag-based conditional GET, returning to the app within the freshness window
costs no catalog traffic.

## Badge visibility

`showReviewBadge` (App.vue computed) is true when **any** of:

- `reviewStore.dirtyFlag` — stale or unconfirmed data
- `reviewStore.doubtfulCount > 0` — rules awaiting user approval
- any `receiptsQueue` bucket > 0 — server still processing receipts

The badge disappears automatically once all three conditions are false, which
happens when the server confirms an empty queue and the user has approved all
doubtful rules.

The Recurring tab shows the same badge while the cached lists hold a missed cycle of
a payment reminder the user created (see
[recurrence.md](recurrence.md#missed-payment-flag)). It is read from the cached copy,
so it also shows offline, and the background refresh described under the Recurring
store keeps that copy current.

## Background probe on visibility / online events

App.vue triggers `reviewStore.loadIfNeeded()` in three situations beyond the
user navigating to the review tab:

| Trigger | Condition | Effect |
|---|---|---|
| Cold start (`init()`) | online AND `dirtyFlag` | Fetches before user opens review |
| `visibilitychange: visible` | `navigator.onLine` AND `dirtyFlag` | Handles iOS app-switcher return |
| `watch(isOnline)` goes true | `dirtyFlag` | Handles reconnect after offline gap |

The visibility handler uses `navigator.onLine` (always current) rather than the
reactive `isOnline` ref, because iOS may delay firing the `online` event after a
wake-from-background.  If `isOnline.value` lags behind `navigator.onLine`, the
handler dispatches a synthetic `online` event to sync the ref and unblock other
components.
