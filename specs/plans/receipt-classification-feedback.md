# Learn from receipt category corrections

Keep the [current classifier](../reference/llm-providers.md#prompt-design-principles) in
production. Record what the model proposed and what the user chose. Use those decisions to
test whether examples on both sides of a category boundary help classify unfamiliar products.
The first release collects evidence without changing predictions or the review screen.

## What the historical replay established

The December 2026 replay used 120 distinct reviewed products on 82 receipts from one ledger.
Each receipt used only earlier history. Both passes used the same products and automatic
product types. The counts below are correct first choices out of 120.

| Strategy | First pass | Second pass |
|---|---:|---:|
| Current spelling examples | 91 | 91 |
| Add product type alone | 92 | 91 |
| Add product type and earlier reviewed choices | 92 | 92 |
| Promote a unanimous family choice when confidence is low | 91 | 92 |
| Promote the most common category on the same eligible products | 92 | 93 |

The two prompts with product types agreed on 239 of 240 predictions. Personalization gained
0.83 percentage points over the current prompt, with a paired 95% interval from −0.88 to
+3.17 points. The current classifier made 29 errors per pass. The new context could supply
an earlier example of the correct category for just two of those errors in the first pass
and three in the second. Identifying product types took an extra request on every receipt.
The highest-scoring rule lost one correct choice outside the most common category on each pass.

Only two category changes were directly visible across historical snapshots. The 33 likely
corrections inferred from stored alternatives can include confirmations. Use this sample
for development. Reserve later reviews for an independent test.

## 1. Preserve the prediction and review history

Add a ledger migration for a history of accepted predictions and subsequent review decisions.
Keep the current rule as the source for exact matching and spelling examples.

- When a receipt classification commits, preserve the model's first choice, ordered
  alternatives, confidence, model identity, decision time and link to the originating receipt,
  product, chain and rule. Distinguish a new inference from an exact match and the frequency
  fallback. A retry that never commits contributes no observation.
- Capture the inputs needed to reproduce the batch as it was sent, including the ordered
  new items, store, visible categories, active tags, selected examples and their sources.
  Record the history cutoff at selection time. Reuse stable ledger references where possible.
  Keep the data local and exclude raw provider traffic, credentials and private fixtures from Git.
- Record each explicit category decision in the same transaction as the corresponding
  write. Preserve the previous and chosen categories, review time, action and scope.
  Choosing the predicted category confirms it. Choosing a different category corrects it.
  Record later revisions separately, including reversals. Keep one-off expense decisions
  distinct from decisions that update a rule.
- Cover individual approval, alternative and picker selection, bulk confirmation, and
  receipt-backed expense edits with and without an explicit rule update. Keep bulk approvals
  separate. Count one decision per affected product rule, regardless of linked expense count.
  Exclude tag-only edits, manual expenses and receipt-total adjustments from category evidence.
- Preserve existing [correction ratings](../reference/llmbroker-integration.md#model-quality-learning),
  propagation scope and confidence handling. Follow the [timestamp policy](../reference/timestamps.md).
  An old rule with an unknown original prediction remains eligible as a spelling example.
  Never infer an edit from its source flag or alternatives alone.

## 2. Test contrasting examples

Build a replay that runs outside production on a private ledger snapshot. Keep exact matching,
up to eight shared spelling examples, the free pool and the unconditional request for 2–3
alternatives. Keep product labeling in the experiment. Leave automatic overrides and
generated preference notes out of the classifier.

Assign product types automatically from names alone and cache them for all comparisons.
Match on the whole product's purpose and form. A pear can inform an apple, while
apple-flavoured yogurt belongs with yogurt. A shared ingredient or brand alone is insufficient.
Within the type, pair the most recent explicit correction with the most recent individual
confirmation of the original category for a different product. Use only decisions about
rules. Skip ambiguous types and products without a qualifying pair.

For example, suppose the user moved one protein bar from “продукты” to “ЗОЖ” and confirmed
“продукты” for another. Show both names, predictions and final choices alongside the new
bar. Keep the original prompt when no item qualifies. Use only decisions available at the
recorded cutoff. Exclude exact matches, unavailable categories and superseded choices.

Use an initial batch of newly recorded reviews for development. Before rerunning the
classifier, count how many baseline errors the pairs could reach. If fixing every targeted
error would still miss the improvement target, report the shortfall and reconsider selection
on the development data.

## 3. Validate on new reviews

Reserve a later period for validation. Freeze the selection rule, automatic type assignment,
prompts, evaluation window and decision criteria before inspecting its outcomes. Compare
three prompts on the same receipt batches.

1. Use the current spelling examples alone.
2. Add the product type for the same qualifying items without showing review outcomes.
3. Add the product type and the contrasting decisions.

Run two passes with randomized prompt order. Share a response for identical prompts.
Report results for the whole free pool and separately for receipts where the same model
answered all three prompts. Report missing comparisons. Keep experimental answers separate
from expenses, rules, the review screen and production model ratings.

Score each distinct first-seen product once against its first individual review. Count every
reviewed product on affected receipts, including items without hints, and include unchanged
receipts in the overall denominator. Report bulk confirmations and later revisions separately.
Exclude unreviewed products from accuracy. Record the review rate and sample size.

Report correct first choices, errors fixed and introduced, performance on genuine edits,
accuracy outside the most common category, and changes to other items on the receipt.
Measure alternative coverage separately from automatic accuracy. Report extra calls, tokens
and latency. Average repeated results per product and resample whole receipts 20,000 times
for paired 95% intervals.

## Proposed decision criteria

Propose a production change only if it gains at least five percentage points overall
(six extra correct products per 120), the paired interval excludes zero in its favour, and
the gain holds outside the most common category. Require a repeatable advantage over type
alone before attributing a gain to user preferences. If evidence is sparse or mixed, keep
the current classifier.

The current suggestions included the reviewed category for 111 and 112 products out of
120 in the two passes. Test any review aid separately by measuring user effort and mistakes
caught. Keep the current review order during the classifier experiment.

## Running the experiment

Run the replay from the project root with
`uv run --group analytics python -m dinary_analytics.receipt_replay_run`.
Use `freeze --help` and `run --help` for arguments. Keep the protocol, type cache,
reports and SQLite snapshots in a private directory outside version control.
Supply the configured llmbroker direct alias for the fixed type model. The
replay copies the snapshot for broker routing and writes its report separately.

Use `run --stage development` after the development window closes. It reports
the maximum gain available from the targeted baseline errors. Add `--compare`
to make classifier calls when the bound reaches the target. If the development
results justify a change to the experiment, freeze the revised protocol before
the reserved validation window begins. Keep the type cache for both stages.
After the validation window closes, use `run --stage validation` on a fresh
snapshot and report the paired comparisons. Keep this plan until both stages
have run and the results are recorded.

## Acceptance tests and documentation

- Test migration of existing ledgers, rollback, retries, duplicate lines, bulk confirmation,
  later edits, rule replacement and receipt deletion. Verify that a review links to the
  correct prediction even after reclassification. Preserve broker ratings and expense updates.
- Use synthetic receipts to test cross-name matches, misleading ingredients, conflicting
  choices, missing evidence, category visibility and a review made after the cutoff.
- Check the replay against hand-counted fixtures with shared receipts, different models,
  repeated passes and unchanged prompts. Keep automated tests offline.
- Run `uv run inv pre` after each batch and `uv run pytest` for the full suite. Document
  implemented review semantics in the [classification pipeline](../reference/classification-pipeline.md).
  Update the prompt spec only if a new strategy ships. Remove this plan and its index row
  after the work is implemented and merged.
