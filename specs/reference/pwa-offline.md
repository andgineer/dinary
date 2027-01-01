# PWA Offline Architecture

## IndexedDB reconnect pattern

Expenses and receipts wait in two separate databases that share one access layer.
Each keeps its own connection, so a failure of one never affects the other.

A queue never caches the database connection object across calls.
Instead it caches a Promise that resolves to the connection, and nulls that
Promise on `onclose` and `onversionchange` events. The next operation
re-opens cleanly by re-entering the open path.

Caching the connection object directly causes a "Database is disconnecting"
error when the browser closes the connection (e.g. on tab re-focus after a
long idle). That error froze the queue silently — no more expenses could be
submitted until the user reloaded. Caching the Promise instead of the
connection avoids this: a stale Promise is detected and replaced, not a stale
connection handle that throws.

## A stored entry counts as saved

Saving, correcting, removing or sending an entry succeeds once the device has stored
the change. When the queue cannot be read back right after that, the list on screen is
brought up to date from the change itself, and the next read replaces it. Reporting a
failure there would make the user save the same expense a second time.

A scanned receipt that the device cannot store is reported to the user as not saved,
and it can be scanned again at once. Looking for the receipt in the queue and adding it
is one step, so however often it is scanned, it waits in the queue once. A queue that
cannot be read when it is to be sent is reported as waiting, not as lost.

## One bad entry does not hold up the others

Expenses are sent one at a time, oldest first. What happens after a failure depends
on whether the failure concerns the entry or the whole connection:

- An entry the server rejects as invalid, for example because its category was
  hidden in the meantime, stays in the queue with its identifier and the reason, and
  sending continues with the next entry. It is tried again on every later sweep. The
  user is told once per entry, also across reloads; the queue window shows the reason
  next to the entry for as long as it waits.
- An entry the server already holds with different data is removed from the queue,
  and the user is told.
- An expired session, an unreachable server, a server error or a failure to read the
  queue on the device ends the sweep. Everything left waits for the next one, which
  starts clean.

Expense and receipt sweeps run at app start and every 30 seconds while the device is
online. Each reads its queue from the device again, so a queue that could not be read
at start is still sent without a reload.

The queue window shows each expense with its own amount, currency and date. An entry
queued without a currency is shown, corrected and sent as RSD.

A rejected entry, and only a rejected one, can be corrected or removed in the queue
window. Entries still waiting to be sent offer no actions.

- Correcting opens the entry form with the entry's values and the rejection reason.
  Saving replaces the entry in the queue under its same identifier, clears the reason
  and sends the queue again; the server never sees two expenses. An entry keeps its
  time of day while its day stays. Events and tags that are no longer active are
  dropped, because the form does not show them. Cancelling leaves the entry as it was.
- Removing asks for one confirmation, because the expense exists nowhere else.

A change never overlaps a send of the same entry: it waits until the send is settled,
and a sweep reads each entry from the device just before sending it. An entry that was
sent in the meantime is therefore neither replaced nor put back, and the user is told
it has already been sent.

To keep such entries rare, the form offers and accepts only categories that are
visible in the device's current catalog. A category hidden after it was selected must
be replaced before the expense can be saved.

## Queued expenses do not freeze exchange rates

When an expense is queued offline, only the amount and currency code are
stored. No exchange rate is frozen into the payload at queue time. The server
resolves the rate when the queue is flushed.

If the server cannot resolve a rate for a queued item at flush time, it rejects the
item, which stays in the queue with that reason. This is preferable to
freezing a client-side rate that may be stale (the client's rate cache is at
most 30 minutes old) or unavailable (no rate was loaded yet offline).

## Service worker update strategy

`registerType: 'autoUpdate'` with `skipWaiting` and `clientsClaim` means a
newly deployed build takes effect on the next page reload without requiring the
user to manually dismiss an update prompt. Silent auto-update is the right
trade-off — there is no multi-tab coordination concern and no risk of
disrupting concurrent sessions.

## Online flag and request gating

`isOnline` (derived from `navigator.onLine` and browser `online`/`offline` events) gates background and automatic requests only — infinite scroll, auto-loads on mount, and the retry timer. These are suppressed when `isOnline = false` to avoid flooding the user with connection errors when the device is genuinely offline.

User-initiated actions (pressing Save, Refresh, Confirm, Delete, etc.) always proceed regardless of `isOnline`. On success they dispatch a synthetic `online` event, which clears the flag if it was stuck and triggers queue flush. This ensures that a stuck offline state — e.g. caused by a stale service worker or a browser event that fired without a corresponding reconnect event — can always be escaped by a single user action without requiring a page reload.

## A server that does not answer

An unreachable server is never reported as a bare network error. Sending a
queued expense or receipt gives up after a bounded wait instead of the
browser's own minute, and the failure is told apart by how it looked from the
page: the device offline, the server's name not reachable (Tailscale off on the
device fails at once, because public DNS does not know tailnet names), the
server silent (a stopped VM behind a connected Tailscale never answers), or the
VM up with the app not running (Tailscale serve answers 502, which the app never
sends itself). The queue window, opened from the queued-items strip, shows what
the failure looked like, when the server last answered on this device, and an
ordered list of what to check — the stopped VM's **Start** button among them.
The kind of failure decides which check comes first; the app never claims to
know the cause.

The service worker's self-repair — unregistering the worker and reloading after
repeated connection failures while the device is online — first fetches the
worker's own script, which bypasses the worker. It resets only when that fetch
succeeds: when the server itself cannot be reached, a reset would leave the
installed app nothing to load from, and it would open on the browser's error
page until the server came back.

## Recurring screen and reminders offline

The Recurring screen shows its cached lists offline, with the day they were made
for and when they were last updated. Before it suggests that anything is missing,
it lists what the server has not counted yet: expenses and receipts waiting to sync
on this device, receipts the server is still processing, and receipts that failed.

Reminders are not queued. Creating, editing, pausing, resuming and deleting a
reminder need the server, like the other user-initiated actions above. Each new
reminder carries an identifier generated once per opened sheet and reused for every
retry, so a retry after a lost answer never creates a second reminder.

Incomes are not queued either. Each entered income carries an identifier that stays the
same for every retry and is renewed once the income is saved, so a retry after a lost
answer stores one income and succeeds like the first attempt would have. The dates of
the form stay as they were sent until then, also past midnight.

When the user changed the income before retrying and the first attempt had been stored,
the server refuses the changed one and returns what it holds. The app then opens the
stored income for editing, says what is saved, and has the new values filled in: saving
applies them to that income, closing keeps it as it is. The app does not apply them by
itself, because it cannot tell a correction from a different income typed into the same
form. An income sent without an identifier, by an app version still cached on a phone,
is always stored as a new one.

The Add screen's Last saved card survives a reload, as the queue does. For an
expense still in the queue it shows **Pending sync**. The rule sheet can be opened
at once and filled from the expense; it can be saved only after that expense
reaches the server. Only the next successful save replaces the card: an earlier
expense finishing its sync never does, and a failed save leaves the card as it was.
When the expense on the card is corrected in the queue, the card shows the corrected
values; when it is removed there, the card disappears.

## Comment suggestions offline

Past-comment suggestions work offline from the cached vocabulary, and comments of
expenses saved offline are suggested at once.

## QR scanner is fully offline

The `zbar-wasm` library is bundled into the PWA build (not loaded from a CDN). Workbox precaches it on first load. The scanner requires no network access after initial install.

## Rollback is image-level

There is no in-tree rollback path for the PWA. Rollback means redeploying a
prior container image. Keeping a dead fallback path in-tree would accumulate
drift and create false confidence in a code path that is never tested.
