# Recurring payments and supplies

## Purpose

The Recurring screen answers three questions from the ledger alone: what regular
payments have been recorded this month, which one would usually have been recorded
by today and is not, and what the user is likely to buy on the next shopping trip.
The user's own rules come first, each with its state for the moment. Everything else is
an automatic suggestion, kept apart from the rules. Any suggestion, and any expense, can
become a rule with one confirmation, and any suggestion can be hidden for good.

Reminders live in the app. Nothing is pushed to the phone, and nothing is ever
booked: a reminder only looks for a matching expense that the user records.

## Evidence

Every positive expense is evidence, whether it was entered by hand or came from a
scanned receipt. A receipt can hold a mobile top-up as easily as milk, so the two
sources are treated alike. Recurrence uses the local purchase date (see
[timestamps.md](timestamps.md)).

Aggregate imports, receipt-total adjustments, refunds and an expense that combines
several receipt items are not evidence of a purchase and are left out. The detectors
read about two years of history.

## Products and the privacy boundary

Purchases are grouped into products before anything is learned. A receipt item is
known by its normalised name; a manual expense by its comment; an expense with
neither is known only by its category. Without other information a product is one
name within one category, and every unnamed expense of a category forms one pool.

The server's free model pool supplies two answers for each product name, whether it
is a receipt item or the comment of a manual expense: a reusable product group, so
that brands, spellings and pack sizes of the same thing share one product, and a
recurrence type. Comments matter as much as receipt items: a subscription noted
under its service name and under its company name is one payment, while two services
in the same category are two. A product group joins items only within one category
group, so one wrong answer cannot merge unrelated products from distant categories.
An item the model calls uncertain never joins other items. Expenses recorded without
a description are asked about as their category as a whole: the model answers only a
type for them, never a group.

Only two things ever leave the server for this purpose: product names and the names
of their categories, with every run of six or more digits masked (also when spaces,
dots, slashes or dashes separate them), because top-up and payment lines carry phone,
account and card numbers. Amounts, dates, purchase histories and stores never leave
the server.

## Recurrence types

Each product has one of four types: **calendar payment** (a bill or service paid on
a schedule), **supply** (something used up and bought again), **other** (an
occasional purchase) and **uncertain**. The type comes only from the model's labels:
the most common answer among the product's items, or, for expenses without a
description, the answer for their category. No category is ever hard-coded in the
recurrence code: categories come from a template or from the user, and only the labels
say what a category's expenses are. A product without a label is uncertain until its
label arrives.

A type routes a product to a detector; it never creates a reminder by itself. A supply is
shopping: it is never suggested as a payment, however regularly it is bought. An
uncertain product, or a calendar payment whose history contradicts its type, is tried by
both detectors, and strong repeated evidence can promote a subscription labelled as
another purchase. A product known only by its category is ranked as a supply only when its
category's label says supply, because a broad category alone names nothing to buy.

Before any label exists, for example on a fresh installation, with labelling turned
off or while the model pool is unavailable, every product is uncertain. The screen
still works: a payment is shown only when its expenses are concentrated on its day
and amount, which is the stricter test that applies to products not labelled as
calendar payments, and named products are ranked as supplies when they have no
payment pattern. Expenses without a description wait for their category's label
before they can become a supply. Labels for the whole ledger normally arrive within
minutes of the first refresh, and the screen is rebuilt when they do.

## Learning payments

A payment pattern is a calendar day and a typical amount within one product and one
original currency. A product can carry several independent patterns, for example two
phone lines, and their dates can be weeks apart. No provider identity or expected
number of payments is needed.

- An expense belongs to a pattern when it falls within **7 days** of the pattern's
  day and its amount is within a **1.50** ratio of the typical amount. Currencies are
  never mixed.
- The typical amount is the median of the matched amounts. The day gives equal weight
  to the historical median day and the most recent matched day, so a moved due date is
  followed within a month or two. A day beyond the end of a short month falls on its
  last day.
- Each expense covers at most one occurrence and each occurrence at most one expense.
  The closest joint match of date and amount wins. Two identical payments on the same
  day stay two payments, and one combined entry stays one expense.
- History reaches back twelve months.

A pattern is shown on the main screen once its latest run of matches covers
**four** months and at least **60%** of the cycles that run spans, and it has missed at
most one cycle since. A pause earlier in the history does not count against it.
**Four** supporting months that fill less of their cycles, with at most one missed
cycle, put it in **Discover more**.
**Two** months are enough to prefill a reminder the user starts. The matched share
keeps a history full of gaps, such as a quarterly bill or an irregular purchase near
the same day each month, from passing for a monthly payment. A pattern of a product
not labelled a calendar payment must also make up three quarters of the product's
purchases near its dates, with a median distance from its day of at most three days,
before it is shown.

These thresholds favour recognising regular payments over avoiding false "worth
checking" warnings (see [Validation](#validation) for the figures). A weaker pattern
stays one tap away in Discover more. The main list allows one missed cycle because a pattern that left it on the first overdue day
could never be worth checking. The wide amount ratio lets a bill that varies from month
to month stay one payment; two payments of one product whose amounts differ by more
than half stay two.

## This month against last month

Each suggested payment row is one category: independent learned payments are grouped by
category for display only, and expenses that belong to a rule are left out of it. A row shows what is recorded this month through today, the same part of
last month and the whole of last month, each as a count and a total per original
currency. Paid items stay visible. Tapping a row shows this month's entries, the
payments without a matching entry and the previous full month.

A payment made before its window opened, but after the previous cycle, counts for the
cycle it was paid for, and in the month comparison it counts in the month it was due.
When the previous cycle has no matching entry, the first payment between the two windows
belongs to the due date it is closer to: rent due on the 15th and paid on the 26th is
November's rent paid late, and December's is still to be paid. One payment never covers
two cycles.
Early payments are reconciled before anything is reported as missing.

An expectation whose date has not passed is expected. Once its date and a grace
period have passed without an entry, it is missing. The grace period is two days, or
longer when the payment has been recorded that late before. When unclaimed entries in
the window could be the payment, as a combined, late or repriced entry, the row asks
for a review instead of calling the payment missing. When the count this month
differs from the same part of last month, or a total differs by more than the amount
ratio, the row shows last month's figures beside this month's.

A row moves to **Worth checking** only when nothing at all is recorded for it this
month and one of its payments is missing, due or needs a review. Otherwise its
discrepancy stays on its row in **Suggested payments**. The warning clears as soon as the
matching entry is recorded. A missing record is a question about the ledger, never a
claim about an unpaid bill: the payment may have been made and not entered, paid from
another account or simply ended, so for a learned payment the screen says only that no
entry was found. A rule is the user's own statement that the payment is due, so it reads
**Paid** or **Not paid**.

### Marking a missed reminder as paid

The user can answer that question for one missed cycle of their own payment reminder:
it was paid, but not recorded or recorded in a way the reminder does not match. The
mark settles that cycle only. It stops the warning for that cycle, and the next cycle
is checked as usual. An entry that matches the settled cycle still counts as its
payment. The mark can be taken back, which makes the cycle missing again while it is
current.

Only a cycle whose due date has passed can be marked, and only on a payment reminder
the user created. A learned payment and a supply reminder cannot be marked. Marks are
stored on the server with the reminder, so every device
agrees, and marking the same cycle twice changes nothing.

### Missed payment flag

The Recurring tab shows the same "!" as the Review tab while any payment reminder the
user created has a missed cycle. Only these reminders are deterministic enough for a
flag outside the screen: a learned payment, a due supply, a payment that is only due
and one that needs a review do not raise it. The flag clears when the matching entry is recorded, when the
cycle is marked as paid, or when the reminder is paused or deleted.

## History

Every rule and every suggestion carries its own history: the latest **twelve** payments, or
purchase days for a supply, newest first. A payment's history also holds entries that fit
its amounts but were made outside the date window, such as rent paid late, and leaves out
the entries of other payments for the same product. The history is part of the prepared
result, so it is available offline.

## Hidden products

The user can hide any suggestion. Its product is then never suggested again, as a payment
or as a supply, in any list. Hiding applies to the product rather than to one entry: it
follows the product when grouping changes, as a rule does. An expense without a
description is known only by its category, so hiding it hides every learned payment of
such expenses in that category. Rules are not affected. Hidden products are stored on the
server, listed on the screen, and can be shown again.

## Ranking supplies

Purchases of one supply on the same local day are combined into one purchase:
comparable quantities are summed and the actual total paid is kept. A supply is
ranked once it has **five** distinct purchase days and a last purchase within
**45 days**. A purchase recorded today removes the supply from today's suggestions.

Each supply is scored by its own **usual gap**. The score looks at the gaps between the
supply's past purchases that had already lasted as long as the current one, and takes
the share of them that ended within the next three days. Bread bought every three or
four days and last bought three days ago scores high, because nearly every earlier gap
that reached three days ended within the following three. Rice bought every ten days
and last bought two days ago scores low, because none of its gaps ended that early. A
supply already overdue beyond every gap it ever had scores one half: its history no
longer says anything, and the supply stays a candidate until it goes idle. The share counts half a hit over one extra gap, so a short
history never gives a certain score.

There is no learned model. A logistic regression across all supplies, using the
elapsed time, typical and recent gaps, gap variability, recent frequency, weekday and
the size of the last purchase, was graded on held-out history against the usual-gap
rule, and the rule filled every slot and hit more often (see
[Validation](#validation)). The model is kept in the private replay and graded beside
the rule at every re-check; it would return to the server only by winning there.

A supply is suggested at a score of **0.45** or more. Its stability decides where it
goes. A staple was bought in each of the last four 28-day periods. A supply is
demoted when the median of the three earlier periods is at least three purchase days
and the latest period falls below two thirds of that median. Everything else is
seasonal. **Next shopping** holds up to **three** suggestions, staples before seasonal
items and never a demoted one; **Also consider** holds up to **two** more. A slot
stays empty when the evidence is weak. Each suggestion appears once on the screen.

Stability exists because the score alone keeps proposing a product the user has
stopped buying for weeks after the habit ended, and because a few staples bought
every few days would otherwise take every slot.

An **unusual gap** is separate from the score. A recently active supply with at least
six previous gaps is overdue when the time since its last purchase exceeds five of its
last six gaps. For a week it competes for one place in Also consider; for the
following week it moves to Discover more; then it disappears, so a season ending does
not leave a reminder behind. A new purchase resets the comparison. Slower supplies,
with a typical gap of three weeks or more, appear in Discover more around their
expected date.

## Rules

A rule is the user's explicit reminder. It is either a **calendar payment** (a day of
the month, every one or more months) or a **supply to restock** (a number of days
after the last matching purchase). It matches by product, and optionally by currency
and an amount range; a supply defaults to any amount. A reminder can be set from seven
days before to fourteen days after the due date.

- Explicit rules claim their expenses before any learned pattern does.
- Every rule is shown with its state: a payment is paid, marked as paid, or not paid with
  its due date; a supply is due to buy or not needed yet. Rules take no place among the
  suggestions.
- A rule replaces the learned suggestion it overlaps, including the old price of a
  payment that has since changed. A matching expense satisfies that period's payment
  or restarts the supply timer.
- A paused rule stays saved and also silences the automatic suggestion for its
  product. Deleting a rule never deletes an expense.
- An expense starts at most one reminder; offering a second one opens the existing
  reminder instead.
- An expense that only fits a payment reminder started from another expense can start a
  separate one, because one product may have several payments, such as two phone plans.
  The user chooses between editing the existing reminder and creating a separate one.
  The amount ranges of payment reminders for the same product are then split so that
  they do not overlap: at the limit the user chose, or midway between the usual amounts
  when that limit would take in the other payment. Reminders with the same usual
  amount keep a shared range, and each needs its own entry. A reminder that accepts any
  amount cannot be split.
- A rule follows its product when grouping changes: it remembers its recent expenses
  and finds the product they now belong to.
- A rule started from an expense known only by its category, without an amount
  range, stands for that expense's purchases alone and never hides the learned
  payments of the category. In such a category the monthly bills do not restart a
  supply reminder.
- User rules are kept apart from the ledger and from receipt classification rules,
  and they survive regrouping, restarts and upgrades. Everything else the
  feature stores can be rebuilt.

Refunds, imports and receipt adjustments cannot start a reminder. An expense still
waiting to sync can open the rule sheet, but the reminder is saved only after the
expense reaches the server.

A rule is prefilled from the expense's own pattern when one exists: its day, its
current price and a match range of the price divided and multiplied by the amount
ratio. A payment whose price stayed the same twice in a row takes that price; a
varying bill keeps its median. A supply is prefilled with its usual interval. When the
history is too thin, the sheet asks only for what is missing: the type, or the number
of days.

## Background refresh

Opening the screen reads a prepared result; it never computes anything. A refresh is
requested when a receipt commits, an expense is created, edited or deleted, a category
is corrected, a stuck receipt is resolved or deleted, a rule changes, a cycle is
marked as paid or unmarked, or a product is hidden or shown again. Requests
arriving within a second share one refresh, and only one refresh runs at a time. The
result is also rebuilt at startup and when the local day changes, which catches up
after downtime.

A refresh runs in a short-lived child process at lower priority. It reads one
consistent snapshot of the database and returns its result; the server publishes the
result, the rule links and the queue of names to label in one transaction. Running
the pure-Python detectors in a child keeps them from holding the web process for
seconds on a single CPU. A failed refresh keeps the last good result, marks the screen
stale and retries after one, five, fifteen and sixty minutes.

The screen reports whether a change is not yet reflected, whether the lists are from
an earlier day or the last refresh failed, and how many receipts are still being
processed, so the app can flag entries not counted yet before suggesting that anything
is missing.

Labels are requested by a separate background loop in batches of fifteen names, most
frequent first. A category with expenses recorded without a description is queued like
a name. The loop waits while any receipt is queued for classification, so live
receipts always come first. Each batch offers the model the existing product groups
that look relevant, so new spellings join known groups. An answer counts only when the
item received exactly one valid answer with a known type and, for a named item, a
specific group name.
An item without a usable answer is asked again after half an hour, six hours, two
days and then a month; a provider outage backs off from one minute to two hours. New
labels trigger one refresh per run of batches. The refresh and labelling are both on
by default and can be turned off in configuration.

A service, subscription or bill is grouped by the service it pays for: a company and
its product name for the same service share one group, and two services never do,
even within one category. Two subscriptions with similar prices in one category
would otherwise merge into one product and hide each other's missed payment.

## Server budget

The feature must fit the [one-CPU, 1 GB server](architecture.md#hard-constraints)
without another resident daemon, and it needs no numeric library: everything runs in
plain Python. Its process exists only while a refresh runs. In an emulated linux/amd64
container on the development laptop, whose CPU and memory limits were not recorded, a
refresh took 0.9–1.3 s and about 60 MiB. In the same container, running the refresh in
a thread of the web process instead of a child roughly tripled the latency of every
other API request, which is why it runs in a child.

## Private replay

The settings are validated with a replay of a private ledger snapshot outside
production. At each simulated local date the replay uses only the expenses, labels,
corrections and rules that existed at that moment, with the same detection code the
server runs. Payments advance one month at a time and supplies one non-overlapping
three-day window at a time. The learned model graded beside the usual-gap rule is
refitted for each window only on windows that have fully elapsed. Because the ledger records no creation time for an expense, its visibility is
estimated from the receipts recorded around it, and uncertain cutoffs are counted. The
snapshot, individual histories and any model responses stay out of Git.

Products for scoring are assigned by hand from names alone, independently of the
grouping under test. A match means a compatible entry appeared near a forecast; it
cannot show that an unmatched bill went unpaid. A forecast whose date range has not
closed by the end of the scored period and has no entry yet is left unscored.

### Validation

Settings are validated by rolling origins over all the history that exists. Each fold
tunes only on what had been recorded before its origin, with the categories entries
had then, and is graded on the period that follows. The objective, the grid and the
decision rule are written down before any fold is computed:

- **Payments:** matched forecasts minus twice the false "worth checking" warnings, per
  scored forecast, eligible only with at least one scored forecast per forecast month.
- **Supplies:** hits per filled Next shopping slot, eligible only when at least a third
  of the slots are filled.
- **Decision rule:** an alternative replaces a default only when it wins at least two
  thirds of the folds where the two differ, a one-sided sign test over those folds gives
  p ≤ 0.05, and the result pooled over all folds also favours it. Folds overlap in their
  training data, so the test is treated as a screen, not a proof.

Two kinds of history are used, because each can test only part of the detectors.

**Day-level ledger.** Receipts and manual entries with real dates exist from late April
to December 19, 2026: 2,402 purchases. Payments use six monthly origins
(July to December) and supplies 24 weekly origins (July 6 to December 14), each week
graded on two three-day windows. This history tests everything, but only over a few
months. From October to December the main threshold matched 11 of 11 forecasts and
raised no warning; five months with a 90% share would have made 4. The settings tuned
before each origin chose two or three months and lost to the defaults in every eligible
fold. For
supplies, the usual-gap rule with LLM product groups hit 101 of 144 slots, all filled;
the logistic model retuned before each origin hit 66 of 89 filled slots and won 7
folds, lost 6 and tied 8; recent purchase frequency hit 94 of 143 and lost 11 of 16
differing folds. No alternative met the rule, so the server ranks by the usual-gap rule
and needs no numeric library. Name grouping without product groups hit 96 of 144.

**Imported monthly history.** Imports from September 2012 to April 2026, about 3,800
rows, hold one total per category and comment per month. They have no
day and no receipt items, so they cannot test the day tolerance, due dates, grace
periods, the timing of warnings within a month, recording delays or supplies. They do
test the month-level part of payment detection: which series recur, the amount ratio,
the matched share, the support months and the missed-cycle limits. Each row becomes
one entry on the 15th of its month, the production code learns patterns at the end of
each month and checks them at the end of the next, and twelve yearly folds (2014 to
2025) are graded. A forecast counts as matched when the production matching finds an
entry of the product in that month. Without ground truth, a warning counts as false
when the product has an entry within the following twelve months and as a true end
when it has none, so tuning for a fold never reads past its origin.

On this history four supporting months, a 60% matched share and a 1.50 amount ratio
made 563 scored forecasts over 2015–2025, matched 355 and raised 108 false warnings,
covering 299 of 806 regular months, a month being regular when the comment has
entries in at least four of the six neighbouring months. Five months with a 90% share
made 263 forecasts, matched 188 and raised 33 false warnings, covering 168, and wins
the validation objective, which weighs a false warning twice as heavily as a match.
The server uses the four-month setting anyway, as a product decision: it covers about
1.8 times as many regular months, on the day-level ledger it matched 11 of 11
forecasts against 4 of 4, and a false warning only lists a learned payment under
**Worth checking**. It never raises the Recurring tab's flag, which only the user's
own reminders raise. Within the 1.50 ratio, every day-level match between 1.2 and 1.5
times the typical amount on the main screen was the right product. Allowing two missed
cycles on the main list lost 10 of 11 folds. Discover more and prefill are not
forecasts: over 2015–2025, 35% of the patterns in Discover more and 16% of the prefill
patterns were matched the following month, so neither is shown as a payment due.

### Product groups from the free pool

The December 2026 snapshot queued 615 distinct names, 33 of them comments. Labelling
all of them took 41 requests and three to five minutes through the free pool, every
item was answered within two passes, and almost no answer was rejected as generic.
Two independent runs agreed on the type of 98% of the items, and 84–92% of the pairs
one run joined were joined by the other.

The items were split at random into a tuning set (60%) and a held-out set (40%). The
split was drawn after the prompt's one refinement, which kept different subscriptions
apart, so the held-out figures are not fully independent of tuning. On the held-out
items, the
pairs that labels joined were the same reference product in 76–80% of cases, and
labels joined 43–46% of the pairs that the reference treats as one product; name
grouping joins none of them. Most wrong joins put a close variant into a broader
group, such as dried fruit with the fresh fruit.

In the replay, labels improved payments: the main threshold matched 6 of 6 forecasts
against 4 of 4 for name grouping, and over 141 checked days the three-month threshold
raised 6–8 warnings instead of 11. Shopping suggestions filled more slots at a lower
hit rate: 33–34 hits in 44–45 filled slots against 32 in 37, close to the reference
grouping's 38 in 48. Coarser products reach the supply thresholds more often, which is
why the supply settings are tuned with product groups.

The 1,843 distinct comments of the imported monthly history were labelled the same
way, with a 60/40 split frozen before the first request. Each run took 124 requests of
fifteen names, about 120,000 prompt and 50,000–60,000 completion tokens and eleven
minutes through the free pool; every item was answered, 3–4 requests hit a provider
outage and were retried, and 2–4 answers were rejected as generic. These comments are
long free-text notes, often lists of several purchases, and the labels are less stable
on them than on receipt items: two runs agreed on the type of 84% of the items, and
48–65% of the pairs one run joined were joined by the other. In a sample of 150 joined
pairs from the held-out items, judged by hand, 66 joined products that do not replace
each other, mostly occasional purchases of one category, such as gadgets or gifts; 5
joined two different services or bills. In the monthly replay from 2014 to 2025,
product groups matched 407 of 645 forecasts with 130 false warnings, and name grouping,
typed by the same labels, 385 of 604 with 119; name grouping won 5 of 12 folds, lost 4
and tied 3, which does not separate them. Labelling stays on because it gives more
correct shopping suggestions on the day-level ledger, 101 against 96 hits in 144 slots.

### Value of correcting the groups

Dinary Analytics offers no proposals for correcting product groups, payment timing or
missing reminders, because the replay leaves them almost nothing to improve. This was
measured as a best case: the hand-assigned reference products replaced the learned
groups from the first day, on the same day-level folds and with the same decision rule.
A real detector would know less.

- **Shopping:** the learned groups hit 101 of 144 slots, the full reference grouping 102,
  and only splitting wrongly joined products 104, winning 3 folds and losing none
  (p = 0.125). None of 36 single joins or 40 single splits met the rule.
- **Payments:** the learned groups matched 11 of 11 forecasts, the reference grouping 12
  of 13. Neither raised a false warning.
- **Timing:** in the three months with forecasts, October to December, no forecast was
  missed, so there was no timing to correct.
- **Reminders for payments marked as paid:** a mark exists only on a reminder the user has
  already created, so marks cannot reveal a missing one.

The evidence is one ledger up to December 19, 2026, with three gradable months of payments.

### Types from labels

The types come from labels alone. On the same folds, with the same product groups, they
were compared with a fixed list of category types:

- On the day-level ledger, supply suggestions were identical (101 of 144 hits) once an
  expense known only by its category was kept out of supply ranking; when its category
  label could make it a supply, category pools took 30 slots and hit 13, and the total
  fell to 95. With four months, a 60% share and a 1.20 ratio, payments matched 8 of 8 forecasts
  against 9 of 9, the difference being one category pool whose label says other.
- On the imported monthly history, with the same settings, labels gave 240
  matched forecasts and 62 false warnings in 383 against 233, 58 and 365, tying in 6 of
  10 eligible folds and splitting the rest 2 to 2.

Labels for the 32 categories of expenses without a description agreed between two runs
for 29 of them.
