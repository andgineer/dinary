# Recurring payments and supplies

Let the user check what they have paid, spot a payment they would usually have
recorded by today and see what they might need on their next shopping trip.
Start with automatic suggestions. A user can turn any suggestion into a rule
with one confirmation or start a rule from an expense with little history.

Use the server's free [llmbroker pool](../reference/llmbroker-integration.md)
to identify the product or service and suggest which pattern to look for.
Use local history to decide whether it recurs, when to expect it and whether
an expense already covers it. The first release works with the PWA and server
alone. Reminders appear in the app.

## What the December 2026 replay established

The exploratory replay covered 2,361 positive expenses from May 1 through
December 19 in one private ledger, including items from 372 receipts.
Keep the snapshot, individual spending history and broker responses out of Git.

- **Type classification.** The reference sample contained six likely calendar
  payments, 53 supplies and four other purchases. The labels were assigned for
  the experiment. Timing alone classified 55/63 correctly with logistic regression
  and 57/63 with Extra Trees. Category defaults scored 61/63. They missed two
  subscriptions in general-purpose categories. A free model given names alone
  scored 63, 63 and 62 in three shuffled runs. Adding history gave 54, 62 and 57.
  These runs reused the same examples. Some service names came from category
  context, which makes them easier to classify than ambiguous individual entries.
- **Payments.** Across August through November, requiring two, three or four
  distinct prior months produced 21 matches from 32 forecasts, 14 from 20 and
  7 from 7 respectively. Four months missed every mobile payment in November.
  In December the same threshold found three patterns without a supplied count.
  A fourth, weaker pattern was consistent with earlier combined entries.
  In November, both category defaults with strong historical evidence and
  the majority vote on names matched seven of eight forecasts. Test the
  value of the extra classification against this inexpensive baseline.
  December was incomplete and excluded from monthly scoring.
- **Supplies.** In 16 non-overlapping three-day windows from November 1 through
  December 18, the next purchases matched 35/48 suggestions using exact labels,
  37/48 using recent frequency, 39/48 with grouped products and logistic regression,
  and 40/48 after favouring stable purchases. Two staples occupied 32 slots.
  The other products matched 12/16. A purchase within the window measures timing.
  Only the user can confirm that a reminder was useful.

Treat the results as development evidence. The payment sweep explored 324
configurations. A match means a compatible ledger entry appeared near a forecast.
It cannot establish that an unmatched bill went unpaid. Validate the following
starting parameters on later history before treating them as defaults.

## 1. Build the private replay first

Replay a read-only snapshot outside production. At each simulated local date,
use only expenses, labels, corrections and rules available at that cutoff.
Use the [local purchase date](../reference/timestamps.md) for recurrence and
the time an entry became available for visibility. Flag uncertain historical
cutoffs, including backfilled entries. Exclude aggregate imports, receipt
adjustments and refunds from positive purchase evidence.

Advance one month at a time for bills and one non-overlapping three-day window
at a time for shopping. Refit only on outcomes whose entire window has elapsed.
Keep product assignments for evaluation independent of the grouping under test.
Compare the same dates and products across approaches. Include a mid-month
replay of December 15 and a second look after later entries arrive.

Freeze prompts, grouping, parameters and scoring before evaluating a later
period. Report counts alongside rates, including quiet days, missed payments,
incorrect warnings and suggestions that never earned a place on screen.

## 2. Identify products and likely recurrence types

Treat manual and receipt expenses equally. A scanned receipt can contain a
mobile payment. Use a recognisable service or product name when available.
Fall back to category context for an unnamed expense. Keep separate products
within a broad category distinct and group interchangeable brands, spellings
and pack sizes by purpose. Keep quantity and unit information when comparable.

Ask for a reusable product group and one of **calendar payment**, **supply**,
**other** or **uncertain**. Cache answers for equivalent descriptions in context.
Use the name and minimal category context for this decision. Keep amounts,
purchase histories, private notes and account identifiers local.

- For new receipt labels, test adding both answers to the existing free-pool
  request. Preserve [classification behaviour](../reference/classification-pipeline.md),
  spelling examples, confidence handling and the request for 2–3 alternatives.
  A missing or invalid recurrence answer leaves the item uncertain and must
  never invalidate a usable category answer.
- Batch uncached historical and manual labels in the background. Reuse exact
  hits. Resolve new aliases against existing groups. Give live receipts priority.
  Honour broker availability and user-disabled providers. Validate that each
  requested item receives exactly one answer.
- Use cached groups, category defaults and local evidence during outages.
  Try both detectors when the type is uncertain or contradicted by history.
  Strong repeated evidence can promote a subscription hidden in a broad category.
  A semantic type alone never creates a reminder. Explicit user rules take priority.

## 3. Learn and reconcile independent payments

Look for repeated amounts and days of the month within a service and original
currency. For unnamed entries, use the category as a candidate pool. Fit as
many independent patterns as the evidence supports. Let dates be weeks apart.
The model needs neither provider identities nor a predetermined payment count.

1. Start with a seven-day tolerance around each pattern's calendar day and a
   maximum larger-to-smaller amount ratio of 1.20. Compare like currencies.
   Use the median amount and give equal weight to the historical median day
   and the most recent matched day. Clamp month-end dates to shorter months.
2. Match each expense to at most one occurrence and each occurrence to at most
   one expense. Prefer the closest joint date and amount matches. Preserve
   two distinct identical payments made on the same day. A single combined
   entry stays one expense. Leave ambiguous coverage visible for review.
3. Start with four distinct supporting months for the main screen and three
   for **Discover more**. Keep two-month patterns available when prefilling
   rules. Test how missed cycles and recent evidence should affect ranking.
4. Reconcile early payments before displaying reminders. Compare the count
   and total through today with the same portion of last month. Check the
   learned date range before escalating a difference to **Worth checking**.
   Clear a warning as soon as the matching entry arrives. A missing record
   warrants a question about the ledger, never a claim about an unpaid bill.

## 4. Predict replenishment and unusual gaps

Combine purchases of a supply on the same local day for interval learning.
Sum comparable quantities and preserve the actual last purchase total.
Start with five distinct purchase dates and a last purchase within 45 days
for the short-term model. Evaluate slower supplies separately and keep manual
interval rules active regardless of these thresholds.

Train a regularised scikit-learn logistic regression across the user's products
to estimate purchase within the next three days. Use elapsed time, typical and
recent gaps, gap variability, weekday, recent frequency and relative quantity.
Compare it with recent frequency and a simple interval estimate.

Rank up to three stable suggestions. Start with a score of 0.45 or higher
and activity in each of four recent 28-day periods. Demote a product when
the median of the preceding three periods is at least three purchase days
and the latest count falls below two thirds of that median. Keep seasonal
items eligible below staples. Leave slots empty when evidence is weak.

Evaluate unusually long gaps separately. Start by testing whether the elapsed
time exceeds at least five of the last six gaps for a recently active product.
Surface the gap briefly, then lower its rank if buying stops. Check that a
season ending does not generate a persistent reminder. A new purchase resets
the comparison.

## 5. Refresh in the background

Keep learned groups, forecasts and user rules separate from the committed
ledger and receipt classification rules. Derived results can be rebuilt.
Preserve user choices across regrouping, retraining and upgrades.

Reconcile affected items after a receipt commits, an expense changes or a rule
is saved. Refresh rankings at local day rollover and catch up after downtime.
Start with a daily fit when new training outcomes are available. Reuse the
last fit for same-day updates. Run one refresh at a time.
Coalesce repeated changes. Publish a consistent result and retain the last
successful one if a refresh fails. Opening the screen reads prepared results.

Respect the [one-CPU, 1 GB server budget](../reference/architecture.md).
Benchmark a short-lived, single-threaded scikit-learn fit on representative
history while receipts are processing. Measure peak memory, elapsed time and
API latency. Keep model fitting outside the web process and avoid another
resident daemon. If fitting exceeds the budget, retain the measured frequency
baseline while evaluating a smaller training window. Keep model quality and
resource measurements in the replay report.

## 6. Present the mobile screen and rule sheet

Use the agreed Version C layout and the [PWA screen patterns](../ui/future-screens-guide.md).
Group independent payments by category only for display. Keep paid items visible.
Show last dates, counts and amounts in the original currency. Split mixed-currency
totals. Keep scores, typical intervals and model explanations off the list.

The following December 15 example uses synthetic amounts and dates.

```text
Recurring                     Dec 15

My payments
Internet                    Recorded
Dec 8 · 3,600 RSD
Mobile           1 payment · 900 RSD
Last recorded Dec 6
By Nov 15 · 3 payments · 2,500 RSD

Worth checking
Electricity      No entry this month
Last recorded Nov 10 · 5,200 RSD

Next shopping
Milk                Dec 14 · 180 RSD
Water               Dec 13 · 240 RSD
Mushrooms            Dec 9 · 160 RSD

Also consider
Persimmons          Dec 11 · 260 RSD

Discover more
```

Expand **Discover more** inline to reveal lower-ranked patterns. Show up to
two secondary suggestions in **Also consider**. Show each suggestion once.
Keep a payment discrepancy on its group row when the group is already visible.
Tapping a payment group reveals the individual entries, unmatched expectations
and previous full-period count and total. Distinguish the full period from
the comparison through today.

### Start from the last saved expense (Option B)

After a successful local save on **Add**, reset the form as usual and show
one compact card below it, above the QR and Save buttons.

```text
LAST SAVED
Mobile                       900 RSD
Today              ↻ Make recurring
```

Show the saved category, purchase date and original amount with currency.
Keep the card visible after the toast disappears and while the user enters
another expense. Replace it only on the next successful save, even if that
expense is backdated. A failed save leaves the previous card in place.

**Make recurring** opens the same prefilled rule sheet for the expense on
the card. With sufficient history, the second tap confirms the reminder.
Opening or closing the sheet preserves any new entry in progress. Show
**Edit reminder** when the expense already matches an explicit rule.

While the expense is queued, show **Pending sync**. Allow the user to open
the sheet immediately and enable confirmation once that expense syncs.
An earlier expense finishing sync must never replace the current card.

### Confirm a reminder

Offer **Make this a rule** on a suggestion or an existing expense. For a grouped
row, let the user select the relevant pattern. Open a prefilled bottom sheet.
For example, an internet payment could show “Internet”, “Monthly”, “Day 8”,
“3,600 RSD”, “Match 3,000–4,320 RSD” and “Remind me on the day”. A supply
could show “Mushrooms”, “7 days after my last purchase” and “Any amount”.
Let the user change the match, type, schedule, amount tolerance and reminder
timing. Save with one confirmation.
Ask only for missing essentials when starting from sparse history.

An explicit rule replaces the overlapping suggestion. A matching expense
satisfies that period's payment or restarts the supply timer. Support editing,
pausing and deleting rules. A paused rule also silences its automatic suggestion.
A rule never books an expense. Follow the [cache](../reference/frontend-cache.md)
and [offline](../reference/pwa-offline.md) patterns. Show when cached results
were last updated and flag pending entries before suggesting anything is missing.

## Acceptance and follow-up

- Test identical same-day payments, widely separated payment dates, price
  drift, combined entries, early payments, short months, late receipts, edits
  and deletions. Verify that each expense contributes once after a retry.
- Test interchangeable brands, similarly named unrelated goods, sparse history,
  seasonal pauses, a longer-than-usual gap and a restock that clears it.
  Cover missing broker results, rule precedence and a rebuild after restart.
- Compare payment precision, missed occurrences and date error at each support
  threshold. For shopping, report hits, filled slots and distinct products
  with and without the two most frequent staples. Compare category defaults
  plus history with broker hints. Check receipt classification quality, request
  volume and latency before sharing the live receipt prompt.
- Test the PWA on a narrow screen, including empty and stale states, inline
  expansion, individual payment details, one-confirmation rule creation and
  editing every prefilled choice. Run the Python and frontend suites.
- Test **Last saved** across consecutive saves, backdated entries, failed
  saves and delayed sync. Verify the sheet targets the displayed expense,
  preserves the next draft and switches to **Edit reminder** after confirmation.
- Later, evaluate an optional periodic **Improve recurring predictions** mode
  in [Dinary Analytics](../reference/analytics-ai.md). Compare its proposed
  grouping and timing refinements against the same replay. Keep the replica
  read-only and preserve explicit user choices.
- When shipped, move enduring behaviour into the relevant reference and UI
  specs and remove this plan and its index entry.
