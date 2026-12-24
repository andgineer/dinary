# Implementation plans

Active plans and the order to implement them in. A plan that is fully implemented and merged is
deleted (anything spec-worthy moves into `specs/` first) and its row here goes with it.

## Order

| # | Plan | Blocked by | Notes |
|---|---|---|---|
| 2 | [Improve recurring predictions in Dinary Analytics](recurring-predictions-analytics.md) | — | Optional analytics mode that proposes grouping and reminder refinements, scored by the replay. |
| — | [Upgrade llmbroker](llmbroker-upgrade.md) | The llmbroker release after 1.13.3 | Removes the chat's own `.env` lookup. Upgrading alone breaks nothing. |
| — | `analytics-llm-secrets.md` | — | Direction chosen (key entered once in the dashboard). Not scheduled until analytics runs on a second machine |
