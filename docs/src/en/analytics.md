# Your Personal Financial Analyst

```bash
inv analytics
```

Opens a browser page at `http://localhost:2718` where you can **chat with your own spending data** in plain language — and browse interactive charts while you do it.

Ask things like:

- *"What did I spend most on last month?"*
- *"How does my food spending compare to last year?"*
- *"How much did the Italy trip cost, broken down by category?"*
- *"What's my savings rate for 2025?"*
- *"How much did I spend at Lidl this year, across all its shops?"*
- *"How much did coffee beans cost me this year?"*

The analyst knows your full expense history, categories, events and tags, and the stores and items of your scanned receipts. It queries a copy of your ledger kept on your own machine. To answer, it sends your question, the conversation so far, the description of the ledger's tables and the query results it needs directly from your computer to the AI model's provider, the company **OpenAI**; the charts work without sending anything.

## Charts

Alongside the chat, four visual summaries give you the big picture at a glance:

| | What it shows |
|---|---|
| **12-month rolling** | Top-10 categories stacked by month, with income and monthly savings |
| **Year comparison** | Any previous year overlaid on the rolling view |
| **Event** | Where the money went during a trip or project |
| **Tag** | Spending pattern for a label (e.g. "work", "dog") across a chosen year |

## Baskets

Ask the analyst to rebuild your spending into baskets and it proposes a chart of 5–10 baskets made from your categories, category groups, trips and tags, explaining each with its amount and share. Under the chart every basket has a **Break down** button: press it, and the analyst splits just that basket into finer baskets, for example "Food" by category or the catch-all basket by what is actually in it. **Back to parent view** returns to the chart you came from. Pin any chart, a breakdown included, to keep it; a pinned breakdown is titled after the basket it splits, such as "Food ▸ by category".

## Setup

A new computer needs only the address of your Dinary server; the page asks for it on the first start.

The chat runs on one paid OpenAI model, not the free providers the receipt pipeline uses. It takes the key `OPENAI_API_KEY` from one of two places:

1. **This computer** — the key in the local `.deploy/.env`, or, if that file has none, the one exported in your shell. A key found here is always the one used.
2. **Your server** — otherwise the chat asks the server for the key at your first question and keeps it in memory until you close the analyst. It is never saved on this computer.

To give the server the key, add `OPENAI_API_KEY` to `.deploy/.env` on the computer you deploy from and run `uv run inv deploy`. The server has no login, so anyone who can open it can also read this key: keep the server on your private network.

The badge above the question box shows that the chat is paid and where its key comes from, for example **Paid API key · OpenAI · from the server**. Every answer repeats it. Without a working key the chat says what is wrong — the server has no key, the server is unreachable, or OpenAI rejected the key — and the charts still work.

The **year comparison**, **tag**, and **tag year** selectors remember your last choice across restarts. The **event** selector always opens on the most recent completed event.
