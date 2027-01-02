# Improve recurring predictions in Dinary Analytics

## Goal

An optional, periodic **Improve recurring predictions** mode in
[Dinary Analytics](../reference/analytics-ai.md). It reviews the server's recurring
payments and shopping suggestions against the user's own history and proposes
refinements the server cannot find on its own:

- products the server keeps apart that are the same thing (two spellings of one
  subscription, brands of one staple), and products it joins that are different;
- payment timing the learned pattern misses, such as a bill that moved to another day;
- reminders worth creating for payments the user keeps marking as paid by hand.

The mode only proposes. The user accepts or rejects each proposal; nothing changes on
the server without that.

## Constraints

- The replica stays read-only. Accepted proposals reach the server through its API,
  as rules or label corrections, never through direct writes to the ledger.
- An explicit user rule is never overridden or proposed for deletion.
- Every proposal type is scored with the recurrence replay
  (`dinary_analytics.recurrence_replay_validation`) before it is offered: it must
  improve matched payments or shopping hits on held-out periods without adding false
  warnings. Proposal types that do not pass are not shown.
- A model may be used, since this runs on the user's machine at the user's request. It is
  reached by the analytics chat's route: a Codex or Claude subscription first, the paid key
  as backup, with the same choice and the same visible notice of paid use. Payloads follow the same privacy rule as the server's
  labelling: names and categories, never amounts, dates or histories.

## Steps

1. Define the proposal types and the API calls that apply each one (create rule,
   correct a product group). Add server endpoints only where none exists.
2. Build the detector for each type in `src/dinary_analytics/`, reading the replica.
3. Score each type with the replay on rolling held-out periods; keep only those that
   pass.
4. Add the mode to the dashboard: a list of proposals with accept and reject, and the
   replay evidence behind each type.
5. Tests with synthetic ledgers; specs in `analytics-ai.md` and `recurrence.md`.
