# Implementation plans

Active plans and the order to implement them in. A plan that is fully implemented and merged is
deleted (anything spec-worthy moves into `specs/` first) and its row here goes with it.

## Order

| # | Plan | Blocked by | Notes |
|---|---|---|---|
| 1 | [Improve recurring predictions in Dinary Analytics](recurring-predictions-analytics.md) | — | Optional analytics mode that proposes grouping and reminder refinements, scored by the replay. |
| 2 | [Analytics chat without key setup](analytics-llm-secrets.md) | — | Two stages: the chat key comes from the server; then Codex and Claude subscriptions first, with the key as backup. |
