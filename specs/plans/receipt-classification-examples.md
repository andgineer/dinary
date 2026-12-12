# Historical examples for receipt classification

Help the receipt classifier apply earlier category choices to unfamiliar product names. When an
item reaches the LLM, show it a few comparable products from the user's ledger and let it decide
whether the same category fits. [Issue 15](https://github.com/andgineer/dinary/issues/15)

## Why this approach

In a chronological replay of 120 user-reviewed products across 82 receipts, Dinary's current
free pool matched 85 and 80 choices in two runs. Adding up to eight historical examples raised
those scores to 93 and 92. The paid classifier scored 93 in both runs with examples. Asking the
free pool to write a preference after each inferred correction added zero correct classifications
on average over examples alone. The examples added about 170 input tokens per receipt on the
first free-pool run. These figures describe reviewed products on their first receipt.

## Implementation

1. **Read eligible examples after exact matching.** In the classification drain, run the existing
   chain-specific and generic exact-rule lookup first. Fetch example candidates once if any items
   enter the LLM queue. Read existing classification rules across chains with a nonblank product
   name, confidence above 1 and a category in the current visible category list. Use the current
   rule value so an edit is available on the next receipt. Both confirmations and corrections
   stored as `user_correction` mean “user reviewed.” Label `llm` rules “model assigned.”

2. **Rank by spelling and share eight slots across the receipt.** Build a comparison key from
   each normalized name. Fold case and accents, transliterate Serbian Cyrillic to Latin, and
   extract letter sequences. Use this key only for retrieval. Exclude empty keys and candidates
   whose key equals a queued item's key, as in the replay. Rank candidates for each distinct
   queued name by cosine similarity of TF-IDF-weighted character n-grams of lengths 3–5 within
   space-padded words. Compute document frequencies over the eligible candidates once per batch.
   Use a stable rule order for ties. Walk the rankings round-robin in receipt order, taking each
   distinct example once, until eight have been selected or the lists are exhausted. Skip
   zero-similarity candidates so sparse history can produce a shorter list. Implement the small
   in-memory scorer with the Python standard library.

3. **Use the examples in the existing batch call.** In `receipt_classifier.py`, add an optional
   examples block immediately before the items. Each entry contains the stored normalized name,
   category ID and source label. Tell the model that a reviewed assignment is authoritative for
   that product, a model assignment is provisional, and a new item should follow an example only
   when the products are genuinely comparable. With an empty selection, use the current prompt
   verbatim. Pass the same selection through provider retries. Close the SQLite read connection
   before contacting llmbroker. Keep the existing response shape, confidence handling and
   unconditional request for 2–3 alternatives. Store a new inference with its ordinary LLM
   provenance. The exact-rule and user-correction paths continue to handle known products.

4. **Exercise the same selector from the receipt experiment.** Wire `inv classify-receipt` in
   `tasks/receipt.py` to the shared selection and prompt code for the items it sends. Keep its
   existing all-item diagnostic output. After implementation, document the example budget and
   source labels in the prompt-design section of [the provider spec](../reference/llm-providers.md).

## Acceptance tests

- Use synthetic rules to test confidence and category visibility filters, cross-chain retrieval,
  an edited rule and both source labels. A new database or an unrelated history supplies an empty
  example list.
- Test ranking with Serbian Latin and Cyrillic spellings, stable ties, duplicate receipt lines
  and multiple items competing for eight slots. Use a hand-checked fixture where a common brand
  occurs on several products and a rarer product word identifies the closer match.
- Inspect messages sent to a mocked broker. An all-hit receipt bypasses retrieval and the LLM.
  A mixed receipt sends only the queued items for classification and at most eight examples
  for the whole batch. A retry receives the same examples. Verify that the diagnostic command
  uses the same selector and that a fresh model assignment remains eligible for ordinary review.
- Run `uv run inv pre` after each implementation batch and `uv run pytest` for the full suite.
  Use fixtures for these checks so CI can run offline.
