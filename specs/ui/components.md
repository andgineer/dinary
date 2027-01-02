# Component Catalog

Every shipped UI component, with its source file and one-line contract. The `.vue` file is the source of truth for props, slots, and events.

## Primitives

| Component | File | Contract |
|---|---|---|
| `IconBtn` | `components/IconBtn.vue` | Square 26×26 icon button. `tone`: `accent` / `muted` / `danger`. Icons resolved by short name from a closed set (`plus`, `cog`, `x`, `edit`, `eye`, `eye-off`, `save`, `search`, `cal`, `scan`, `check`, `hash`, `refresh`). Props: `icon`, `tone`, `label` (aria, required), `disabled`. |
| `StatusDot` | `components/StatusDot.vue` | 8px halo dot for service status. `kind`: `ok` (green) / `rate_limited` (amber) / `off` (muted, no halo) / `error` (red). |
| `BaseSheet` | `components/BaseSheet.vue` | Shared bottom-sheet shell: scrim, drag handle, header slot + close button, scrollable body, optional footer slot. Props: `open`, `dimmed`, `ariaLabel`, `tall`, `fullHeight`, `zIndex` (default 45). Slots: `header`, `pre-body`, `default`, `footer`. Emits: `close`. |
| `SwipeRow` | `components/SwipeRow.vue` | List-row shell with a left-swipe action panel (see `patterns.md#swipe-to-act`): gesture, one open row at a time, and the card, panel and panel-button look. Props: `panelWidth` (default 84), `commitOver` (default 60), `warning` (amber left border + wash). Slots: `panel` (gets `isCommit`), default (gets `close()`). Emits: `tap`, `commit`. Used by `RuleRow`, `ExpenseRow`, `IncomeRow`. |
| `BaseModal` | `components/BaseModal.vue` | Legacy backdrop + centered modal shell. Used by `EditModal`; do not add new flows here — use `BaseSheet`. |

## Form fields

| Component | File | Contract |
|---|---|---|
| `CurrencyAmountRow` | `components/CurrencyAmountRow.vue` | Composite: hero currency pill (filled with the currency's color) + decimal amount input with a 2rem mono right-aligned bottom-line. Owns its `CurrencyPicker` popover. Used in `ExpenseForm`, `ExpenseEditSheet`, `IncomeForm` and `IncomeEditSheet`. `v-model:amount` + `v-model:currency`. Props: `fallbackCurrency` (shown while no currency is set), `focusColor` (focused underline). Slot `date` sits after the amount. |
| `CurrencyPicker` | `components/CurrencyPicker.vue` | Wrap-flow of saved currency chips + manage mode (search world list, add/remove). Lives inside a popover anchored under any currency pill. Each chip is tinted with its currency's color; the selected chip is filled solid with a white border (see `design-language.md#currency-colors--the-rule`). |
| `TagPicker` | `components/TagPicker.vue` | Wrap-flow of selectable tag chips with hidden `<input type=checkbox>`. Selected chips fill `--accent`. Used in `ExpenseForm` and inside `InlineCreateEvent` for auto-tags. `v-model` of an array of ids. |
| `ManageList` | `components/ManageList.vue` | Active + inactive list with inline edit/hide/delete buttons. State dividers (Eye + accent gradient, EyeOff + dashed muted line) replace the words "Active" / "Inactive". Inactive names get strike-through. Props: `kind`, `active`, `inactive`, `label`, `pendingId`. |
| `ScopeSelector` | `components/ScopeSelector.vue` | Radio-row helper. Renders one `<input type=radio>` per option with `accent-color: var(--accent)`. Inline-wrapped. `v-model` is the option value. Used inside `ExpenseEditSheet`. |
| `CommentField` | `components/CommentField.vue` | Expense comment input with past-comment suggestions (see `patterns.md#comment-suggestions`): an ARIA combobox whose listbox renders in flow under the input. Used by `ExpenseForm` and `ExpenseEditSheet`. `v-model` of the comment; `categoryId` ranks that category's comments first. |
| `CategoryQuickPicks` | `components/CategoryQuickPicks.vue` | Horizontal wrap of pill buttons over the frequent-category list. Selected pill fills `--expense` (orange) — `ExpenseForm` is the only consumer today and owns Add's context. Props: `categories`, `selectedCategoryId`. Emits: `select(categoryId)`. |

## Inline create (replaces add-modals on the entry form)

| Component | File | Contract |
|---|---|---|
| `InlineCreateRow` | `components/InlineCreateRow.vue` | One-line accent-shell row: leading `+` glyph + autofocus input + ✕/✓. Enter → save, Esc → cancel. Empty input → silent cancel. Optional `validate(value)` prop. |
| `InlineCreateEvent` | `components/InlineCreateEvent.vue` | Same accent shell, but full event schema: name + from/to dates + auto-attach checkbox + auto-tags via embedded `TagPicker`. Footer has Cancel + "Add event" buttons. |

## Navigation

| Component | File | Contract |
|---|---|---|
| `HeaderSegmented` | `components/HeaderSegmented.vue` | Six inline tabs, no overflow menu. Each tab is 40×36px, shrinking to 32 px wide on a narrow screen, icon-only (20px lucide icon). Inactive: `color-mix(in srgb, <tabColor> 14%, transparent)` bg + tab color icon. Active: solid tab color fill + white icon (dark `--recurring-ink` on the lime Recurring tab) + `0 4px 12px <tabColor>40` glow. Tabs in order: **Add** (ShoppingCart, `--expense`), **Review** (SearchCheck, `--review`, `!` badge top-right when `showBadge`), **Recurring** (CalendarClock, `--recurring`, the same `!` badge when `showRecurringBadge`, for a missed payment of a reminder the user made), **Analytics** (ChartLine, `--stat`), **Income** (HandCoins, `--income`), **LLM** (Sparkles, `--llm`). `v-model:tab` with values `'add'`/`'review'`/`'recurring'`/`'analytics'`/`'income'`/`'llm'`. All six tabs are peers — no overflow menu. |

## App shell

| Component | File | Contract |
|---|---|---|
| `App` | `App.vue` | Top-level shell — dev banner, sticky header (`Dinary` brand + `HeaderSegmented`), queue strip (amber full-width strip below header row, only when queue non-empty, tap → `QueueModal`), out-of-set nudge banner (below queue strip when triggered, "Switch category set" + dismiss), offline notice strip (below the other strips when offline), main view router by `tab`, `QueueModal`, `TemplateSwitchSheet`, global toast. A muted version string is always visible: beside the brand on screens 440 px and wider, under it on narrower ones. Renders `OnboardingTemplate` instead of header+main while no category template is active yet, and renders nothing during the initial active-template check (see `screens.md#onboarding`). |
| `OnboardingTemplate` | `views/OnboardingTemplate.vue` | Full-screen chooser shown when no category template is active yet: a language selector above `TemplatePreviewPicker`. Applying a template applies the chosen language too and continues into the app. |
| `AddView` | `views/AddView.vue` | Mounts `ExpenseForm`, `LastSavedCard` below it, `QrScanner`, the sticky bottom action bar (Scan 48×48 orange + Save flex-1 48px orange), and `KeyboardSaveBar` (orange variant). |
| `IncomeView` | `views/IncomeView.vue` | Mounts `IncomeForm` inline at top, `INCOMES` section grouped by year with year totals, `IncomeRow` list, scroll-sentinel pagination, edit sheet, sticky bottom Save bar (green), `KeyboardSaveBar` (green variant). |
| `ReviewView` | `views/ReviewView.vue` | Two-section list (`NEEDS REVIEW` warning header + `EXPENSES` neutral header). Mounts `ReceiptQueuePanel` on top. Owns the scroll container, two infinite-scroll sentinels, refresh control, Confirm-all bulk action, and `ExpenseEditSheet` open/close. |
| `AnalyticsView` | `views/AnalyticsView.vue` | Read-only summary dashboard (see `specs/reference/pwa-analytics.md`). Hero savings card + 3 stat cards + `TRENDS` list (one row per basket: name, "mostly …" reason line, percentage in `--up` / `--down`, chevron) + event list. Trends and events expand in place into a `BreakdownPanel`; one expanded row at a time across both lists. Fetches from `GET /api/analytics/summary`, and each breakdown on first expand; caches 24 h in localStorage. Skeleton on first load, graceful offline degradation. |
| `BreakdownPanel` | `components/BreakdownPanel.vue` | Shell of an expanded trend or event breakdown: a three-line skeleton while loading, a single line when offline, failed or empty, and its slot when ready. |
| `BreakdownRow` | `components/BreakdownRow.vue` | One breakdown line: label with an optional muted group label, a right-aligned amount, an optional muted line under it, and, when given a width, a bar sized relative to the block's largest row. Also used for the event's day rows and the trend breakdown's header line, without a bar. With a direction, amount and bar take `--up` / `--down`; without one the bar is `--stat`. |
| `LLMView` | `views/LLMView.vue` | Provider pool management. Renders `HealthSummaryCard`, an optional `RECEIPT QUEUE` chip strip, then `PROVIDER POOL` and a list of `ProviderCard`s. Owns the 30s polling refresh timer. |

## Add view

| Component | File | Contract |
|---|---|---|
| `ExpenseForm` | `components/ExpenseForm.vue` | The entry form. Hero row (currency pill in the currency's color + amount input + cal+date), grouped `category-card` (`CategoryQuickPicks` row at top, `category-pick-btn` row below — name/placeholder + a muted cog that opens `CategorySheet` directly in Manage mode + chevron that opens it in pick mode — both inside one 12-px-radius shell with `--field` fill and an internal divider), Event section (`event-chips` flow with `--expense` selected fill + `+` / cog actions), Tags section (`TagPicker` + `+` / cog), `CommentField`. Exposes `save()`, `reset()` via `defineExpose`. With `queued` it corrects that queued entry and emits `corrected`. |
| `KeyboardSaveBar` | `components/KeyboardSaveBar.vue` | Branded Save button floating above the soft keyboard. Mounted only when `useKeyboardVisible` reports the keyboard up. `accentColor` prop picks the button fill: `var(--expense)` in `AddView`, `var(--success)` in `IncomeView`. |
| `QrScanner` | `components/QrScanner.vue` | Camera viewfinder for fiscal QR codes. Exposes `start()`, `stop()`. Emits `scan(text)`, `error(err)`. |

## Income view (new)

| Component | File | Contract |
|---|---|---|
| `IncomeForm` | `components/IncomeForm.vue` | Card-shell entry form. `CurrencyAmountRow` with a green focus underline, then `IncomeFields`. Starts on the default currency. Exposes `save()`. Emits `already-saved` with the stored income and the entered values when a changed retry meets an income that was stored before. |
| `IncomeFields` | `components/IncomeFields.vue` | Shared body of the income form and edit sheet. Date row: two columns — `For month` (`<input type="month">`) and `Received date` (`<input type="date">`), both transparent with bottom-border underlines. Single-line comment input below. Green focus underlines. `v-model:month` + `v-model:date` + `v-model:comment`. |
| `IncomeRow` | `components/IncomeRow.vue` | Receipt-line-style row with green 4-px left border (`--success`). Top row: month label + `+amount currency` (mono, green num + muted code). Bottom row: received-date · comment OR received-date · original-amount fallback. Left-swipe reveals an `Edit` panel (`--success` fill); panel uses `--surface-2` muted variant when offline. Props: `income`. Emits: `tap`. |
| `IncomeEditSheet` | `components/IncomeEditSheet.vue` | Bottom-sheet edit. Same body as `IncomeForm`, starting from the saved income; green Save in the footer + ghost-danger Delete. Delete opens `ConfirmDeleteSheet` (`kind="income"`). Props: `open`, `income`, `changes` (entered values to start from, with a notice that the income is already saved). Emits: `close`. |

## Review view

| Component | File | Contract |
|---|---|---|
| `RuleRow` | `components/RuleRow.vue` | Row for a classification rule that needs review. Graded left-border by `confidence_level` (1 → `--error`, 2 → `--warning`, 3 → muted amber `rgba(245,158,11,0.75)`; out-of-range treated as 2). Tinted amber wash (`rgba(245,158,11,0.07)`) over slider. Bottom row wrap-flow: tag chips → green approve chip (`Sparkles` prefix if LLM differs) → up to 2 alt-category chips → frequent-category quick picks → trailing pencil. Swipe reveals **Edit + Approve** (168 px panel, commit at 140 px — Approve grows + brightens on commit, Edit shrinks). Props: `item`. Emits: `tap`, `approve({ item, categoryId })`. |
| `ReceiptQueuePanel` | `components/ReceiptQueuePanel.vue` | `RECEIPT QUEUE` chips and the `STUCK RECEIPTS` list, each shown only when it has something to show (see `screens.md#stuck-receipts`). Opens a `CategorySheet` to save a stuck receipt as an expense. |
| `ExpenseRow` | `components/ExpenseRow.vue` | Individual receipt-line row in EXPENSES. Top: `item_name` (or `store_name`/`store`/`merchant` fallback) + trailing `store_name` when item-name is primary. Bottom wrap: date (mono) · category-name · tag chips · `· event_name` · the expense's comment, when it has one (muted, in the room left on the line, cut with an ellipsis because a hint is enough) · trailing amount (mono, muted). Warning left-border + amber wash when `confidence_level < 4`. Swipe reveals Edit (84 px). Props: `expense`. Emits: `tap`. |
| `ExpenseEditSheet` | `components/ExpenseEditSheet.vue` | Bottom sheet for editing one expense (or correcting a doubtful rule). Rule mode shows only CATEGORY and TAGS, the tags of the rule itself. Body fields for an expense: **AMOUNT** block with `CurrencyAmountRow` and a **DATE** input (both manual-only), CATEGORY chip → `CategorySheet`, TAGS toggle row, EVENT `<select>`, a **Make this a rule** link (`Repeat`, `--recurring`; not on receipt corrections) that stacks `RuleSheet` over the dimmed edit sheet, **SCOPE** radios (receipt-backed only), "Also update rule" checkbox (when `has_rule`). Footer: ghost-danger Delete (left, label `"Delete"` for manual / `"Delete receipt"` with `--danger` tint background for receipt) + Cancel + Save (sky-blue `#60a5fa`, disabled until a category is selected). Pops the matching `ConfirmDeleteSheet`. **Event → tag lifecycle**: selecting an event adds its auto-tags to the tag selection; removing an event removes those auto-tags; switching events removes the old event's auto-tags then adds the new ones. **Inactive items**: inactive events and tags already attached to the expense are shown in the editor (so the user can remove them) even though they are hidden from the regular selection lists; they appear visually dimmed. Hidden tags are not offered in rule mode. Props: `open`, `expense`, `suggestions`, `ruleItem`. Emits: `close`. |
| `ConfirmDeleteSheet` | `components/ConfirmDeleteSheet.vue` | Reusable stacked confirm-bottom-sheet. 44×44 danger-tint circular icon (`AlertTriangle` when `kind="receipt"`, `Trash2` otherwise), title (1.05 rem / 700), `body` slot for one-line context, optional `detail` slot (used by receipt cascade), Cancel + filled `--danger` destructive button (label provided by `destructiveLabel`). Mounts at `z-index: 50`, sits above the edit sheet which `BaseSheet` dims via `:dimmed`. Used today by `kind="expense"` / `"receipt"` / `"income"`, and by `RuleSheet` to delete a reminder. |
| `ReceiptCascadeCard` | `components/ReceiptCascadeCard.vue` | Inline detail used in `ConfirmDeleteSheet`'s `detail` slot for receipt deletes. Header row (merchant + captured-at date), one `cascade-row` per expense (item-name + amount mono), TOTAL footer. Loading state shows "Loading…" placeholder. Props: `loading`, `cascade`. |
| `CategorySheet` | `components/CategorySheet.vue` | Full-height searchable sheet listing the active template's visible categories, grouped by group and ordered by group display order. LLM `suggestions` pinned to the top with a `Sparkles` glyph and a blue-tinted border. Search input is `position: sticky; top: 0`, autofocuses on open, and filters the cached catalog instantly (no debounce, no network call); results split into in-set rows and a "Not in your set" section for inactive/hidden matches — tapping an addable result activates (or unhides) it, then selects it. A persistent footer bar (every mode) holds a "Category template: {active template}" button opening `TemplateSwitchSheet`, and a Manage toggle that switches the body to per-category hide/rename/move and per-group "add category". Props: `open`, `suggestions`, `title`, `initialManage` (opens straight into Manage mode). Emits: `select(categoryId)`, `close`. |
| `TemplatePreviewPicker` | `components/TemplatePreviewPicker.vue` | Master-detail template preview. A chip row selects a template (localized name, active one checked); a detail panel below shows the selected template's full contents — every group with all its visible categories, localized. An apply button emits the choice, disabled while applying or when the selection is already active. Props: `templates`, `lang`, `activeCode`, `applying`. Emits: `apply(code)`. Shared by `OnboardingTemplate` and `TemplateSwitchSheet`. |
| `TemplateSwitchSheet` | `components/TemplateSwitchSheet.vue` | Single app-wide sheet (mounted once in `App`) wrapping `TemplatePreviewPicker`, opened through the category template store from `CategorySheet`'s footer or the out-of-set nudge banner. Loads the template catalog on first open; applying re-themes the active template, persists the chosen language, and shows a success toast. |

## Recurring view

| Component | File | Contract |
|---|---|---|
| `RecurringView` | `views/RecurringView.vue` | Prepared Recurring screen (see `screens.md#recurring-view`): header with day, cache age and refresh; notes for uncounted entries and outdated lists; **My rules** first, one `ReminderRow` per rule, the nearest ones with **All rules (N)** to expand the rest; **Suggested payments** and **Worth checking** as `PaymentRow`s, one row of the screen expanded at a time; **Next shopping** and **Also consider** as `SupplyRow`s; inline **Discover more** and **Hidden (N)**. Opens `RuleSheet` from any suggestion or rule. Empty state with the `Repeat` icon, skeleton rows on first load. |
| `PaymentRow` | `components/PaymentRow.vue` | One category of learned payments: title, this month's state, last entry and a comparison with the same part of last month when they differ. Expands into a `BreakdownPanel` that states each fact once across the collapsed line and the panel (see `screens.md#recurring-view`): payments without a matching entry, matched entries under their payment, other entries of the month only when some match nothing, and the previous month. Every payment has its `SuggestionDetails`; a row with exactly one payment also has a `RuleButton`. Props: `row`, `asOf`, `expanded`, `canHide`. Emits: `toggle`, `open-rule(expectation)`, `hide(expectation)`. |
| `ReminderRow` | `components/ReminderRow.vue` | One rule of the user with its state for the moment (`Paid`, `Marked as paid`, `Not paid`, `Time to buy`, `Not needed yet`, `Paused`, `updating…`), its last payment or purchase, its due or next date and any possible matches. Tapping it unfolds its `PaymentHistory` and **Edit rule**; a `RuleButton` opens the rule directly. A missed payment has **Mark as paid** and a marked one **Undo**, also when folded. Props: `rule`, `expanded`, `canSettle`. Emits: `toggle`, `open-rule`, `settle`, `unsettle`. |
| `SupplyRow` | `components/SupplyRow.vue` | A suggestion: name and last purchase date with its total. Tapping it unfolds its `SuggestionDetails`; a `RuleButton` starts a rule directly. Props: `item`, `expanded`, `canHide`. Emits: `toggle`, `open-rule`, `hide`. |
| `SuggestionDetails` | `components/SuggestionDetails.vue` | Inside an unfolded suggestion: `PaymentHistory`, **Create rule** and **Never show**. Props: `label`, `history`, `canHide`. Emits: `create`, `hide`. |
| `PaymentHistory` | `components/PaymentHistory.vue` | **History** heading with one line per payment or purchase day, `No entries`, or `updating…` while the server works it out. Props: `items`. |
| `RuleButton` | `components/RuleButton.vue` | 44px `Pencil` button at the right edge of a Recurring row that opens `RuleSheet`. Props: `label` (accessible name). Emits: `open`. |
| `RuleSheet` | `components/RuleSheet.vue` | Bottom sheet that creates or edits one reminder. Eyebrow `NEW REMINDER` / `EDIT REMINDER` with the source expense under it; fields NAME, TYPE (`Payment on a date` / `Supply to restock`), SCHEDULE (day + every N months, or N days after my last purchase), MATCH (`Any amount` / `Only amounts in a range` with currency, usual amount for payments, from and to), REMIND ME. Prefilled from the server; only missing essentials are flagged. An expense that fits another payment reminder first shows a choice between editing it and creating a separate one. An existing reminder adds a state divider with **Pause reminder** / **Resume reminder** (`Power`) and a footer Delete that pops `ConfirmDeleteSheet`. Save fills `--recurring` and stays disabled while the source expense is pending sync. Props: `open`, `source` (a server query, an existing rule, or an expense), `pendingSync`. Emits: `close`. |
| `LastSavedCard` | `components/LastSavedCard.vue` | Compact card on Add for the last expense saved on this device: category, original amount, date (`Today`), **· Pending sync** while queued, and **Make recurring** / **Edit reminder** opening `RuleSheet`. Renders nothing until something was saved. |

## LLM view

| Component | File | Contract |
|---|---|---|
| `HealthSummaryCard` | `components/HealthSummaryCard.vue` | Read-only card at top of LLM screen: status dot (`ok` when `healthy > 0`, otherwise `error`) + "N / M healthy". No add button. |
| `ProviderCard` | `components/ProviderCard.vue` | Per-provider tile: status dot + name + status badge (available / cooling down / no key / disabled), model code (mono), key-onboarding hint for no-key providers with a key field where the server accepts keys (emits `save-key`), usage line (call count + last call status), quality line (demoted pill and numeric quality bound, or "no ratings yet"). **Action row** (bottom, divider above): a single disable/enable toggle that emits `toggle`. |

## Composables (non-component reusable logic)

| Composable | File | Contract |
|---|---|---|
| `useSwipeRow` | `composables/useSwipeRow.js` | Pointer-event horizontal swipe state behind `SwipeRow`. Returns `sliderEl`, `phase`, `isCommit`, `isOpen`, pointer handlers, `wasDragged()` (the click that follows ends a horizontal drag), `shouldFireTap()` (false after a horizontal drag and for a tap on an open row), and imperative `open()` / `close()`. Args: `panelWidth`, `commitOver` (default 80), `onPrimary` callback fired when a continued swipe past commit threshold releases. 8 px axis-lock; the pointer is captured only once the drag is horizontal; vertical scroll is preserved via `touch-action: pan-y` on the slider. |
| `useExpenseDeleteFlow` | `composables/useExpenseDeleteFlow.js` | Encapsulates the manual-vs-receipt expense delete state machine: `confirmingDelete`, `deleting`, `cascade`, `cascadeLoading`, plus `openDeleteConfirm()` / `confirmDelete()` / `cancelDelete()` / `resetDeleteState()`. Auto-fetches `cascade` from `GET /api/receipts/:id?include=expenses` for the receipt path. Gated on `isOnline`. |
| `useKeyboardVisible` | `composables/useKeyboardVisible.js` | `visualViewport`-based detection of soft-keyboard presence. Returns `keyboardVisible`, `keyboardBottom`. Used by `KeyboardSaveBar`. |
| `useOnline` | `composables/useOnline.js` | Reactive `isOnline`. Used by every view to gate write actions and refresh. |
| `usePagedList` | `composables/usePagedList.js` | Page-by-page list state shared by the review rows, the expense feed and incomes: loading guard, deduplication, reset, reload from page one, rejection of outdated answers. See [frontend-cache.md](../reference/frontend-cache.md#paged-lists). |
| `useInfiniteScroll` | `composables/useInfiniteScroll.js` | Loads the next page when a sentinel after the list comes near the viewport (see `patterns.md#infinite-scroll`). One call per list; used by `ReviewView` and `IncomeView`. |
| `receiptGroups` | `composables/receiptGroups.js` | Turns the expense list of `ReviewView` into rows, joining neighbouring expenses of one receipt under a header. |
| `useExpenseDraft` | `composables/useExpenseDraft.js` | State of the expense entered in `ExpenseForm`: defaults, the picks that beat them (see `screens.md#category-card-replaces-the-v07-groupcategory-dropdowns`), and the validated entry to queue. |
| `queuedExpense` | `composables/queuedExpense.js` | Currency and day of a queued expense, also of one queued by an early version, as `QueueModal`, the correction form and the queue sweep read them. |
| `followingDefault` | `composables/followingDefault.js` | A form value that follows its default until the user picks one, and the hook that tells a form the user has returned to the app. Used for the dates of `ExpenseForm` and `IncomeForm` (see [timestamps.md](../reference/timestamps.md#client-supplied-timestamps)). |
| `clientId` | `composables/clientId.js` | Identifier of an expense or income created on the device, sent with every retry of it. |
| `dateInput` | `composables/dateInput.js` | Whether a date or month input holds a usable value. The expense and income forms and their edit sheets refuse to save without one. |
| `useStaleCache` | `composables/useStaleCache.js` | localStorage-backed cache with dirty + last-fetched timestamps. Used by review, income, recurring and comment-suggestion stores. |
| `commentSuggestions` | `composables/commentSuggestions.js` | Comment normalisation, decayed use weights and the ranking behind `CommentField`. |
| `useRecurringRefresh` | `composables/useRecurringRefresh.js` | Keeps the Recurring lists current, used by the app shell for the tab badge and by the open screen: loads on mount, reconnect, return to the app and every local change, and refetches a few times with growing delays while the server reports a change not yet reflected (see `frontend-cache.md`). Returns `isOnline`, `failed`, `refresh()`. |
| `ruleForm` | `composables/ruleForm.js` | Form state of `RuleSheet`: built from a server proposal, an existing rule, or an expense still waiting to sync, and validated into a request body with per-field errors. |
| `recurringFormat` | `composables/recurringFormat.js` | Local-day, money, totals, period and cache-age formatting shared by the Recurring screen, `RuleSheet` and `LastSavedCard`. |
| `ruleList` | `composables/ruleList.js` | Order of the rules in **My rules** and which of them are shown before the section is expanded. |
| `parseServerTime` | `composables/serverTime.js` | Every time the server sends, with or without a UTC offset, as epoch milliseconds. A time without an offset is UTC. |
| `createPendingDb` | `composables/pendingDb.js` | IndexedDB access shared by the expense and receipt queue stores, one connection per database (see [pwa-offline.md](../reference/pwa-offline.md#indexeddb-reconnect-pattern)). |
| `useCatalogManage` | `composables/catalogManage.js` | Local manage-mode state + action runner shared by every catalog-editing surface inside `ExpenseForm`. |
| `resolveUiLang` | `composables/uiLang.js` | Resolves the category-template UI language: first two letters of `navigator.language`, lowercased, falling back to `ru` if absent from the available language set. Used by the category template store when the user has not chosen a language yet. |
| `recordOutOfSetActivation` | `composables/oosNudge.js` | Tracks "Not in your set" category activations as timestamps in localStorage; once 3 fall within the last 30 days, shows a one-time info toast pointing at "Manage → Switch category set" and resets the counter. |

## Legacy / supporting

| Component | File | Notes |
|---|---|---|
| `QueueModal` | `components/QueueModal.vue` | Lists offline-queued entries waiting to flush, with the reason and **Edit** / **Remove** next to an expense the server rejected. Edit opens `QueuedExpenseSheet` in the window's place; Remove asks through `ConfirmDeleteSheet`. Reached via the warning queue-badge in the app header. |
| `QueuedExpenseSheet` | `components/QueuedExpenseSheet.vue` | `BaseSheet` with the rejection reason above `ExpenseForm`, which corrects the queued entry instead of adding an expense (see [pwa-offline.md](../reference/pwa-offline.md#one-bad-entry-does-not-hold-up-the-others)). Cancel + Save footer. |
| `EditModal` | `modals/EditModal.vue` | Single remaining classic modal — used by `ExpenseForm`'s manage-list to edit an event or a tag. Net-new creation goes through `InlineCreateRow` / `InlineCreateEvent` instead. |

## Where to add a new component

- **Reusable across screens** → `components/`
- **Owns a top-level view** → `views/` (and add it to the router in `App.vue`)
- **Wraps a foreign API or shared reactive logic** → `composables/`
- **A new sheet/dialog** → `components/`. Default to `BaseSheet`; only roll a custom shell if multi-step body state genuinely doesn't fit the `BaseSheet` slot model.

## Where it's worth duplicating

If a one-off design only ever appears in one screen, don't extract it. Components earn their abstraction by being used in 2+ places. Look at `SwipeRow` (RuleRow + ExpenseRow + IncomeRow), `useExpenseDeleteFlow` (the receipt vs manual split), and `InlineCreateRow` (group/category/tag) for examples of well-justified extraction.
