# Implementation plans

Active plans and the order to implement them in. A plan that is fully implemented and merged is
deleted (anything spec-worthy moves into `specs/` first) and its row here goes with it.

## Order

| # | Plan | Blocked by | Notes |
|---|---|---|---|
| 1 | [Refactor ledger writes, background jobs and PWA state](architecture-refactoring.md) | — | Twelve steps, bug fixes mostly in 2 to 8. Follow the step order table in the plan. |
| 2 | [Improve recurring predictions in Dinary Analytics](recurring-predictions-analytics.md) | — | Optional analytics mode that proposes grouping and reminder refinements, scored by the replay. |
| — | `analytics-llm-secrets.md` | — | Direction chosen (key entered once in the dashboard). Not scheduled until analytics runs on a second machine |
