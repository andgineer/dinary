# Screen Anatomy

The six top-level views, their layout, and how the header segmented control binds them together.

## Navigation

A single **header segmented control** in `App.vue` switches between the six views. There is no bottom tab bar and no overflow menu.

```
┌────────────────────────────────────────────┐
│ Dinary     [+][≣][↻][▩][↗][▦]              │  sticky header row
├────────────────────────────────────────────┤
│ ⏱ 2 receipts queued        tap to review → │  queue strip (amber), only when queued
├────────────────────────────────────────────┤
│ You often add categories outside your set. │  out-of-set nudge banner, only when triggered
│              Switch category set        ✕  │
├────────────────────────────────────────────┤
│ Offline — expenses will be queued          │  offline strip, only when offline
├────────────────────────────────────────────┤
│              active view body              │
└────────────────────────────────────────────┘
```

### Tab inventory (`HeaderSegmented.vue`)

| Tab | key | Glyph (lucide) | Color token | Size |
|---|---|---|---|---|
| **Add** | `add` | `ShoppingCart` | `--expense` #f97316 | 40×36 |
| **Review** | `review` | `SearchCheck` | `--review` #60a5fa | 40×36 |
| **Recurring** | `recurring` | `CalendarClock` | `--recurring` #a3e635 | 40×36 |
| **Analytics** | `analytics` | `ChartLine` | `--stat` #818cf8 | 40×36 |
| **Income** | `income` | `HandCoins` | `--income` #22c55e | 40×36 |
| **LLM providers** | `llm` | `Sparkles` | `--llm` #22d3ee | 40×36 |

The Review tab shows a `!` badge while review needs attention, and the Recurring tab
shows the same badge while a payment reminder the user made has a missed cycle (see
[recurrence.md](../reference/recurrence.md#missed-payment-flag)). The badge is part
of the tab's accessible name.

On a narrow screen each tab shrinks to no less than 32 px wide, and below 440 px the
version string sits under the brand so that all six tabs fit.


Each tab button: inactive = `color-mix(in srgb, <tabColor> 14%, transparent)` bg + tab color text. Active = solid tab color fill + `#fff` icon + `0 4px 12px <tabColor>66` glow.

**Rule for the future:** all tabs are peers — no overflow menu. Every new top-level view gets an inline tab.

### Header chrome

- **Brand** (`Dinary`) on the left, with a muted version string that is always visible: beside the brand on screens 440 px and wider, under it on narrower ones. Where an unreleased version is still too wide, it wraps before the commit hash so that the tabs keep their size.
- **Queue strip** — full-width amber strip below the header row, renders only when `queue.items.length + receiptQueue.items.length > 0`. Shows count + "tap to review →". Tap → `QueueModal`, where an expense the server rejected can be corrected or removed. Stacks above the other strips when present.
- **Out-of-set nudge banner** — full-width strip below the queue strip, shown when the out-of-set nudge has triggered (see [patterns.md#category-set-search-manage-and-switch](patterns.md#category-set-search-manage-and-switch)). "Switch category set" opens the template switcher; `✕` dismisses. Stays until the user acts.
- **Offline notice strip** — warning-color strip below the other strips when `!isOnline`. Copy adapts by view: `Offline — expenses will be queued` on Add, `Offline — incomes can't be added or edited` on Income, generic `Offline — changes not available` elsewhere.

## Onboarding

Before the header/tabs/main shell can render, the app gates on whether a
category template is active (see
[category-templates.md](../reference/category-templates.md)):

- **Unknown yet** (initial check in flight) — render nothing. The check is
  local and sub-100ms, so no spinner.
- **No template active** — render `OnboardingTemplate` full-screen instead of
  the header/tabs/main shell: a language selector above `TemplatePreviewPicker`
  (master-detail template preview), applying the selected one continues into the
  app.
- **A template is active** — render the normal app (header + tabs + main) as
  described below.

This is the only gate in the app — there are no routes or deep links to guard
separately.

## Add view

The entry form. The most-used view — `tab` defaults to `'add'`.

```
┌──────────────────────────────────────┐
│  [RSD]   0          📅 17.05         │ hero row
│  ────────             ───            │
│                                      │
│ ┌──────────────────────────────────┐ │ category-card shell (12-px radius)
│ │ [Food][Meat][Snack][Sweets] …    │ │ CategoryQuickPicks pills
│ │ ──────────────────────────────── │ │ internal divider
│ │ Meat                          ›  │ │ category-pick-btn → CategorySheet
│ └──────────────────────────────────┘ │
│                                      │
│  EVENT             [+] [⚙]           │
│  ┌──────────────────────────────┐    │
│  │ [trip-may] [poker-night] …   │    │ event-chips flow (selected = orange)
│  └──────────────────────────────┘    │
│                                      │
│  TAGS              [+] [⚙]           │
│  ┌──────────────────────────────┐    │
│  │ [dog][Anya][Larisa] …        │    │ TagPicker (selected = --accent)
│  └──────────────────────────────┘    │
│                                      │
│  [ Comment                       ]   │ single-line input
├──────────────────────────────────────┤
│  [📷]  [💾 Save                 ]    │ sticky action bar, both orange
└──────────────────────────────────────┘
```

Owned by `views/AddView.vue` + `components/ExpenseForm.vue`.

### Hero row

- **Currency pill** — left, rectangular, filled with the selected currency's color (see `design-language.md#currency-colors--the-rule`), white text, mono. Tap opens `CurrencyPicker` in a popover.
- **Amount input** — center, right-aligned, 2-rem mono weight 500, transparent with a bottom-line underline that turns `--accent` on focus.
- **Date** — right, compact `<input type="date">` (12.5 px, muted), bottom-line treatment with a leading `Calendar` glyph.

Saving with a cleared date shows a toast and keeps the form, also when a queued expense is being corrected.

Three fields compressed into one line because each is self-explanatory by content and position.

### Category card (replaces the v0.7 group→category dropdowns)

`category-card` is a single 12-px-radius shell with `--field` background and `1.5px solid --border`. Two horizontal rows separated by a 1-px divider:

1. **`CategoryQuickPicks`** — wrap-flow of frequently-used pills, limited to currently visible categories under their current names. Tap selects without opening any sheet. Selected pill fills `--expense`.
2. **`category-pick-btn`** — 46-px-min-height row, the current category name (or `"Select category…"` placeholder, muted) + a muted cog button (opens `CategorySheet` directly in Manage mode) + right-aligned `ChevronRight` muted. Click / Enter / Space on the row opens `CategorySheet` in pick mode.

Saving with a category that was hidden after it was selected shows a toast naming it, clears the selection and keeps the rest of the form.

The form starts on the default category of the default group. A category the user picked beats that default, also when the catalog finishes loading after the pick, and stays until the expense is saved.

`CategorySheet`'s search-activate, Manage mode, and "Switch category set" are
shared cross-cutting behavior — see
[patterns.md#category-set-search-manage-and-switch](patterns.md#category-set-search-manage-and-switch).

### Event chips

- Header row: `Event` label (muted uppercase) + `IconBtn` plus (accent) + `IconBtn` cog/x (muted).
- Body: `event-chips` container (8-px-radius `--field` panel) with pill-shaped chips on `--surface` background. Selected chip fills `--expense`. Empty state: italic "no active events" text.
- Chips show active events from the last 365 days, newest to oldest. The same scope applies to the active section of the manage panel and to the event selector in `ExpenseEditSheet`.
- Plus opens an `InlineCreateEvent`. Cog opens a `ManageList` of active + inactive events. Both can be open simultaneously.

### Tags

- Same header pattern: `Tags` label + plus + cog.
- Body: `TagPicker` chips. Selected chip fills `--accent`.

### Comment

A single-line `<input type="text">` (not a textarea) on `--field` background. Focus outlines with 2-px `--accent`.

Focusing the field opens a short list of past comments under it, ranked for the
selected category, so a repeated comment is one tap instead of typing. Typing
narrows the list. See [patterns.md#comment-suggestions](patterns.md#comment-suggestions).

### Save flow

Two ways to save:

1. **Bottom action bar Save** — always visible at the bottom, orange.
2. **`KeyboardSaveBar`** — appears just above the soft keyboard while it's open, also orange (`accentColor="var(--expense)"`).

After save: the form resets but keeps the default group/category and currency. A toast confirms the saved amount. Further taps on Save until the form has reset are ignored; after a failed save the same values can be saved again at once.

### Last saved card

After a successful local save a compact card appears below the form, above the QR
and Save buttons:

```
LAST SAVED
Mobile                       900 RSD
Today              ↻ Make recurring
```

It shows the saved category, the purchase date (`Today` for today) and the original
amount with its currency. The card stays after the toast disappears and while the
next expense is being entered, and it survives a reload. Only the next successful
save replaces it, even when that expense is backdated. A failed save, or an earlier
expense finishing its sync, leaves it in place.

**Make recurring** (`Repeat`) opens the rule sheet for the expense on the card. When
the expense already has a reminder the action reads **Edit reminder** (`Pencil`) and
opens that reminder, or asks first when the expense could also start a separate one
(see [Rule sheet](patterns.md#rule-sheet)). While the expense is queued the date line adds **· Pending
sync**; the sheet opens at once and can be saved once the expense syncs. Opening or
closing the sheet keeps any new entry in progress. A refund, an import or a receipt
adjustment shows the card without the action, and a card whose expense was deleted
on the server disappears.

## Recurring view

The user's rules with their state, suggested regular payments, and what to buy next.
Reached via the inline `recurring` tab. The server prepares the lists in the
background; behaviour, thresholds and privacy are in
[recurrence.md](../reference/recurrence.md).

```
┌──────────────────────────────────────┐
│  RECURRING  Dec 15   2m ago       ⟳  │ lime eyebrow + day + cache age + refresh
│  Not counted yet: 1 receipt still    │ notes, only when something applies
│  processing.                         │
│                                      │
│  My rules                            │
│  Rent                Not paid  ⌃ │ ✎ │ ReminderRow, unfolded; ✎ opens the rule
│  Last paid Nov 15    Was due Dec 15  │
│  HISTORY                             │
│  Nov 15                     550 EUR  │ up to twelve, newest first
│  Oct 15                     550 EUR  │
│  Edit rule   Mark as paid            │ Mark as paid only for a missed payment
│  Internet                Paid  ⌄ │ ✎ │ folded
│  Dec 8 · 3,600 RSD       Next Jan 8  │
│  All rules (7)                    ⌄  │ expands inline, only when some are folded
│                                      │
│  Suggested payments                  │
│  Mobile  1 payment · 900 RSD  ⌄ │ ✎  │ PaymentRow; ✎ creates a rule
│  Last paid Dec 6                     │
│  By Nov 15 · 2 payments · 1,600 RSD  │ comparison line, only on a difference
│                                      │
│  Worth checking                      │
│  Utilities      No entry this month  │
│  Last paid Nov 10 · 5,200 RSD        │
│                                      │
│  Next shopping                       │
│  Milk       Dec 14 · 180 RSD  ⌄ │ ✎  │ SupplyRow; ✎ creates a rule
│                                      │
│  Also consider                       │
│  Mushrooms  Dec 13 · 180 RSD  ⌄ │ ✎  │
│                                      │
│  Discover more                    ⌄  │ expands inline
│  Hidden (1)                       ⌄  │ expands inline, only when not empty
└──────────────────────────────────────┘
```

Owned by `views/RecurringView.vue`, with rows from `ReminderRow`, `PaymentRow` and
`SupplyRow` and the shared `RuleSheet`.

### Header and notes

- `RECURRING` eyebrow in `--recurring`, the day the lists were made for, the cache
  age (`updating…` while the server has a change not yet reflected), and a refresh
  `IconBtn`.
- Notes below the header, each only when it applies: what is not counted yet
  (expenses and receipts waiting to sync, receipts still processing, failed
  receipts), lists from an earlier day or a failed server refresh, and a failed
  fetch when a cached copy is shown.

### Sections

- **One pattern for every row.** Tapping a rule or a suggestion unfolds it in place and
  tapping again folds it; one row is unfolded at a time across the whole screen. The
  unfolded row shows its **History** and labelled buttons: **Edit rule** for a rule,
  **Create rule** and **Never show** for a suggestion. The pencil at the right edge is a
  separate 44 px target that opens the rule sheet directly, for the rule or for a new one
  prefilled from the suggestion. A category with several suggested payments has no pencil:
  each payment has its own history and buttons inside.
- **My rules** is the first section and the only place for rules. It holds one
  `ReminderRow` per rule: the overdue ones first, then the others by day from the nearest
  to the latest, paused ones last. It opens with everything overdue, paid within the last
  7 days or due within the next 7, and with at least three rules, so the nearest later ones
  fill a short list. A recently paid rule stands at the day of its payment, and moves to its
  next due date after that. Entries are matched to rules automatically and a match can be
  wrong, so the user gets a week to notice a payment that was not really made and check the
  rule's history.
  **All rules (N)** below them expands the section inline to every rule and folds it back;
  it is absent when nothing is folded. A payment reads `Paid`,
  `Marked as paid` or `Not paid`, with its last payment and its due or next date; a supply
  reads `Time to buy` or `Not needed yet`. A payment that is due or missed, and a supply
  to buy, is marked. `updating…` stands in until the server has taken a change into
  account.
- **Suggested payments** and **Worth checking** hold one `PaymentRow` per category, for
  learned payments only. A row shows its title, this month's state (`Paid`, a count with totals, `Due <day>`,
  `No entry this month` or `No entry yet`), the last entry, and the same
  part of last month when the two differ. A row that needs a look is marked.
- **Each fact once.** The collapsed line and the expanded panel are read together,
  so the panel never repeats what the collapsed line already says. The history is the
  exception: it is always complete, so it may hold an entry shown elsewhere in the row. The panel holds, in this order:
  - For a plain recorded payment, whose date and amount are already on the collapsed
    line, only what is new: the suggestion's name when it differs from the row title,
    its history and its actions, **Create rule** and **Never show**.
  - **Expected**: the payments without a matching entry, each with its expected day
    (with `No entry` or `Due` only when the collapsed line does not already say so), its name when it differs from the row title, its expected
    amount, any entries that might be it, its history and its actions.
  - **Paid**, when the collapsed line does not show the entry: each matched
    entry under the payment it matches, with its history and actions.
  - **Other entries this month**: only the entries that match no payment and are no
    possible match of one, such as an extra charge in the category. The block is
    absent when there are none.
  - The previous month: one line when it ended as it stood by the same day, both
    figures only when they differ. When the collapsed line already compares with
    the same part of last month, only the whole month is added, or that nothing
    more came after that day.
- A missed cycle of a payment rule offers **Mark as paid** on its row in My rules, for
  a payment made but not recorded or recorded in a way the reminder does not match.
  One tap, no typing; its accessible name says what it does and names the payment and
  its due day. The row's state then reads `Marked as paid` at once, with **Undo**. Both
  actions need the server and are disabled offline.
- **Next shopping** (up to three) and **Also consider** (up to two) hold `SupplyRow`s:
  the name and the last purchase date with its total.
- **Discover more** expands inline into weaker payment patterns and further
  supplies, in the same row style.
- **Never show** takes the product off every list at once and names it in a toast.
  **Hidden (N)**, the last section, expands inline into the hidden products, each with
  **Show again**. Hiding and showing need the server and are disabled offline.

Amounts are in their original currency, and a mixed-currency total is split per
currency. Scores, typical intervals and model explanations are never shown.

### Empty states

A dashed card with the `Repeat` icon: `Looking through your expenses` before the
first result, `Nothing recurring yet` when there is no rule and every list is empty, `Offline` or
`Couldn't load` when no copy is cached. Skeleton rows show while the first copy
loads.

### Offline

The cached lists render with their age. Opening a rule sheet works; saving,
pausing and deleting need the server.

## Analytics view

Read-only financial summary. Reached via the inline `analytics` tab.
See `specs/reference/pwa-analytics.md` for content, API contract, and cache policy.

## Income view

The income-tracking view. Accessed via the inline `income` tab.

```
┌──────────────────────────────────────┐
│ ┌──────────────────────────────────┐ │ IncomeForm card
│ │ [EUR]   0           ───────────  │ │ hero row (currency pill)
│ │                                  │ │
│ │ For month             Received   │ │
│ │ ┌─────────┐         ┌─────────┐  │ │
│ │ │ 2026-05 │         │ 17.05.26│  │ │
│ │ └─────────┘         └─────────┘  │ │
│ │ ┌────────────────────────────┐   │ │
│ │ │ Comment (optional)         │   │ │
│ │ └────────────────────────────┘   │ │
│ └──────────────────────────────────┘ │
│                                      │
│  INCOMES   [3]  4m ago           ⟳  │ green eyebrow + count + cache age + refresh
│                                      │
│  2026                  +4 100.00 EUR │ year header (year mono, total mono green)
│  ┃ May 2026         +1 200.00 EUR    │ IncomeRow (green left border)
│  ┃ 17 May · paycheck                 │
│  ┃ April 2026       +1 200.00 EUR    │
│  ┃ 03 Apr · RSD 145 000              │
│  …                                   │
│                                      │
│  2025                 +14 000.00 EUR │
│  …                                   │
├──────────────────────────────────────┤
│  [ Save                          ]   │ sticky bottom bar, green 14-px radius
└──────────────────────────────────────┘
```

Owned by `views/IncomeView.vue`.

Saving, in the form or the edit sheet, with a cleared month or received date shows a toast and keeps the form.

Saving a changed income whose first attempt had been stored without an answer opens the stored one in `IncomeEditSheet` with the new values and a notice of what is saved (see [pwa-offline.md](../reference/pwa-offline.md#recurring-screen-and-reminders-offline)).

### Section header

- `INCOMES` label in `--success` (the only screen where green is used for an eyebrow).
- Count badge next to the label (count of all incomes).
- "Just now / Nm ago / Nh ago / Nd ago" muted-italic cache age.
- Right-aligned refresh button (muted RefreshCw, disabled while loading or offline).

### Year grouping

Incomes are grouped by `year` and rendered with a small header row showing the year (mono uppercase muted) and the year's total (mono green, prefixed with `+`). Currency is taken from the first item in the group — multi-currency years currently show the first currency only (acceptable for v0.10).

### `IncomeRow`

4-px green left border. Top row: month label ("May 2026") + trailing `+amount currency` (green num, muted code). Bottom row: received-date + comment or original-amount fallback. Whole row tappable → opens `IncomeEditSheet`. Left-swipe reveals an `Edit` panel (green; muted `--surface-2` when offline).

### Empty state

When `items.length === 0` and not loading: dashed card with a 44-px green-tinted circle (`TrendingUp` icon), "No incomes yet" title + "Add your first income above" subtitle. No illustration.

### Save flow

Two ways to save:

1. **Bottom action bar Save** — always visible, full-width, `--success` fill, 14-px radius, 0 4 14 green glow. Disables to `--surface-2` when offline.
2. **`KeyboardSaveBar`** — appears above the soft keyboard, also green (`accentColor="var(--success)"`).

## Review view

Two ordered sections in a single scroll container: **NEEDS REVIEW** (one row per doubtful classification rule, by impact) and **EXPENSES** (individual receipt-line expenses, newest first).

```
┌──────────────────────────────────────┐
│  RECEIPT QUEUE                       │ optional, only if classification job present
│ [12 queued][3 processing][1 sleeping]│
│  [2 failed]                          │
│                                      │
│  NEEDS REVIEW  [5]   by impact    ⟳  │ only shown when doubtfulCount > 0
│                                      │
│  ⚠ ┃ Karamel čoko prot.čok.          │ doubtful — c2 (warning) left-border
│    ┃                Lidl Beograd     │
│    ┃ [✨✓ Sweets][Food][Snack]   ✎  │ approve + alts + edit
│                                      │
│  ⚠ ┃ Energy drink unknown            │ c1 — error left-border (lowest)
│    ┃                7-Eleven         │
│    ┃ [✨✓ Drinks][Food][Snacks]   ✎  │
│                                      │
│         [ Confirm all (5) ]          │ shown at end of doubtful list
│                                      │
│  EXPENSES                            │ second section header
│  ┌────────────────────────────────┐  │
│  │ Karamel čoko prot.čok.   220   │  │ ExpenseRow (item-name primary)
│  │ Lidl Beograd · 17 May    RSD   │  │
│  │ Food › Sweets  for the par…    │  │ comment beside the category, when there is one
│  └────────────────────────────────┘  │
│  …more expenses…                     │
│  [skeleton]                          │ infinite-scroll loading state
└──────────────────────────────────────┘
```

Owned by `views/ReviewView.vue`. Rows by `components/RuleRow.vue` and `components/ExpenseRow.vue`; the receipt queue strip and stuck receipts by `components/ReceiptQueuePanel.vue`.

### Receipt queue strip

At the top of the view, when any of `pending`, `in_progress`, `sleeping`, `poisoned` is > 0, a `RECEIPT QUEUE` label sits above a row of chips:

| Chip | Color |
|---|---|
| `N queued` | `--accent` text on transparent, accent border |
| `N processing` | `--text` |
| `N sleeping` | `--muted` |
| `N failed` | `--error` |

Each chip is a thin outlined pill. The strip is informational — no actions.

### Section headers

- **NEEDS REVIEW** — only mounts when `doubtfulCount > 0`. `--warning` label + amber count badge + "by impact" muted hint on the right + refresh `IconBtn`.
- **EXPENSES** — always mounted below. Plain muted eyebrow, no badge, no refresh of its own.

### `RuleRow` at a glance

- **Confidence tier drives the left-border color** (4-px solid):
  - `c1` → `--error` (red) — lowest confidence
  - `c2` → `--warning` (amber)
  - `c3` → muted amber `rgba(245, 158, 11, 0.75)`
  - Any out-of-range value is treated as `c2`.
  The row also paints a low-alpha amber wash over the slider.
- **Top row** — name (700), store right-aligned muted. If `name` is empty, name slot falls back to `store` and the trailing slot is dropped.
- **Bottom row** — wrap-flow:
  1. Tag chips (if any)
  2. **Approve chip** for the suggested category (green-tinted; `Sparkles` glyph when LLM suggestion differs from current; `Check` + name). Tap = fast-path approve.
  3. Up to **2 alternative chips** from `alternative_categories`.
  4. **Frequent-category quick picks** filtered to exclude any IDs already in suggestion/alts.
  5. Trailing **Edit pencil** — opens `ExpenseEditSheet` in rule-correction mode.

### Approve flow (fast path)

Tapping any approve / alt / freq chip emits `approve({ item, categoryId })`. The store calls `PATCH /api/rules/{rule_id}/category` which sets the rule to `confidence_level=4, source='user_correction'` and propagates the category to every linked expense in one transaction. On success the row leaves NEEDS REVIEW and both lists reload.

### Confirm all

When the doubtful list has fully paginated (`!hasMore`) and at least one doubtful row remains, a green outlined pill **Confirm all (N)** appears below the list. Tap → one batch call, then both lists reload to reflect the new classifications.

### `ExpenseEditSheet` flow

Tapping any row, the Edit pencil or the Edit panel button (or releasing a long swipe on an expense row) opens the sheet:

- **Manual expense** (`receipt_id == null`): AMOUNT block visible at top, followed by a DATE field prefilled with the expense's date as the user sees it. Footer Delete is ghost-danger (outline only).
- **Receipt-backed expense**: no AMOUNT block and no DATE field, because the fiscal receipt fixes both; instead a small `FROM RECEIPT` pill next to the EDIT EXPENSE eyebrow. SCOPE radios appear at the bottom of the body (`Only this` / `Last month` / `This year` / `All history`, default `single`). "Also update rule" checkbox below SCOPE if the source has `has_rule`. Footer Delete reads "Delete receipt" with a danger-tint background fill.
- **Doubtful rule**: only CATEGORY and TAGS, prefilled from the rule. Save approves the rule with both in one request, and the category reaches every linked expense. The tags belong to the rule: they apply to expenses created from it later, and the tags of existing expenses stay as they are.

If saving fails, the sheet shows one error and stays open with everything the user entered.

After a category or rule decision the sheet closes as soon as it is saved, and both lists reload behind it (see [frontend-cache.md](../reference/frontend-cache.md#paged-lists)).

Save is sky-blue `#60a5fa`, disabled until a category is selected.

The comment field offers the same past-comment suggestions as Add, ranked for the category chosen in the sheet.

Correcting the date of a manual expense moves it to the new day and keeps its time of day. The list re-sorts so the expense appears at its new position.

### Delete flows

- Manual: tapping Delete pops a `ConfirmDeleteSheet` (`kind="expense"`), one-line context (`<amount currency>` mono on `<category>, <date>`), Cancel + Delete.
- Receipt: tapping Delete receipt pops `ConfirmDeleteSheet` (`kind="receipt"`) with a `ReceiptCascadeCard` in the `detail` slot — lists every item from the receipt with mono amounts and a TOTAL footer. Destructive button reads `"Delete N items"` with the live count. After delete, its expenses leave the list at once and both lists reload, so the rule rows tied to the receipt disappear too.

### Job status banner (stuck receipts)

When the receipt behind an expense still has an active classification job, the
`ReceiptCascadeCard` detail view shows a banner above the item list:

- **poisoned** (error tone): the full error message, retry count, and time of
  the last attempt. No further automatic retries will happen.
- **pending** (warning tone): retry count and the next scheduled retry time.
- **in_progress** (neutral, spinner): retry count. Once the job has been
  running for more than 5 minutes, an "appears stuck" warning replaces the
  spinner-only state.

Every state except a healthy `in_progress` (under 5 minutes) shows a "Create
expense manually" button that opens the category picker and resolves the
receipt manually (see
[classification-pipeline.md](../reference/classification-pipeline.md#manual-resolution)).
If the automatic pipeline finishes first, the resolve call returns 409 and the
UI shows a toast instead of an error.

### Stuck receipts

A receipt counts as stuck once its classification job is `poisoned`, or has
been `pending`/`in_progress` for more than 5 minutes since the receipt was
received. A STUCK RECEIPTS section lists every such receipt, oldest first —
shown in full, with no further threshold. Each row shows the merchant (or
"Unknown store"), the amount/currency decoded from the receipt's QR payload
(or "amount unknown" if the URL can't be decoded, with the action disabled),
status, retry count, and age. A "Save as expense" button opens the category
picker and resolves the receipt manually, same as the job status banner above.

### Pagination

Two independent `IntersectionObserver` sentinels — one for the rule feed, one for the expense feed — each `rootMargin: "120 px"`. Skeleton rows show during fetch.

### Offline

Reads still render from cache. Writes are blocked with an info toast. Refresh is disabled.

## LLM view

Provider dashboard with a per-provider disable toggle and, in the demo, a key field. The provider list is
owned by llmbroker's curated free-tier list and cannot be added to, edited, or
deleted from the UI. Backend API: `/api/llm/status` for the dashboard;
`/api/llm/providers/{name}/disable` and `.../enable` for the toggle, `.../key` for the key.

```
┌──────────────────────────────────────┐
│  ●  1 / 2 healthy                    │ HealthSummaryCard (no add button)
│                                      │
│  PROVIDER POOL                    ⟳  │
│  ┌────────────────────────────────┐  │
│  │ ● groq-llama        available  │  │ ProviderCard: status badge
│  │   llama-3.3-70b-versatile      │  │
│  │   2 failures / 41 · 30 d       │  │ failed share over a recent window
│  │   quality 83%                  │  │ demoted pill / numeric bound
│  │ ──────────────────  [⏻ Disable]│  │ disable/enable toggle
│  └────────────────────────────────┘  │
│  ┌────────────────────────────────┐  │
│  │ ● openrouter          no key   │  │
│  │   gpt-oss-120b                 │  │
│  │   Create a free key at …       │  │ onboarding hint for no-key providers
│  │   no calls · 30 d              │  │ no calls is its own state
│  │   no ratings yet               │  │
│  │ ──────────────────  [⏻ Disable]│  │
│  └────────────────────────────────┘  │
└──────────────────────────────────────┘
```

Owned by `views/LLMView.vue`. On open the status is refetched when the cached copy is more
than a day old or was invalidated by a receipt submission, and again once a cooling
provider's deadline has passed.

### `ProviderCard` rules

- **Status badge** — one of available / cooling down / no key / disabled, derived from the
  provider's resolved key, cooldown, and user-disable state. A cooling provider also shows how
  long its cooldown still has to run. Status dot kinds: see `patterns.md`.
- **Reliability line** — how many of the provider's recent calls failed, over a fixed window
  whose length the screen reports alongside the count. A provider with no calls in the window
  says exactly that: "no calls" is its own state, never folded into "no failures".
- **Quality line** — a demoted pill when the model is demoted for receipt classification,
  and a numeric quality indicator when ratings exist (otherwise "no ratings yet").
- **Key hint** — no-key providers show the onboarding hint for that key from the
  curated model list, its address as a link; an installation that follows no list renders
  the no-key state without a hint.
- **Key field** — shown on no-key providers only where the installation accepts keys from the
  screen. The demo does. A server does not by default: the app has no login, so anyone who can
  open it could replace its keys. A saved key takes effect at once, also for receipts already
  waiting for a provider, and is never shown again.
- **Toggle** — a single disable/enable button in the action row. There is no add, edit,
  delete, reorder, or test control.

## When to add a new view

All six tabs are inline peers — icon-only, 40 px wide, shrinking to 32 px on a narrow screen. A new tab needs design review; the Recurring tab is still waiting for one. If the new view is:

- **A new primary workflow** — add an inline tab with its own `--<context>` color token.
- **An admin / settings panel** — push it into the LLM view's pattern (a dedicated screen reachable from elsewhere) or into a sheet, not a top-level slot.
