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

The analyst knows your full expense history, categories, events and tags, and the stores and items of your scanned receipts. It queries a copy of your ledger kept on your own machine. To answer, it sends your question, the conversation so far, the description of the ledger's tables and the query results it needs directly from your computer to one company: **OpenAI** when a Codex subscription or the paid API key answers, **Anthropic** when a Claude subscription answers. Codex also sends your personal Codex instructions, the `AGENTS.md` file in its home folder (`~/.codex`), if you have one. If one of them fails and the chat moves on to the next, both get the question. The charts work without sending anything.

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

The chat prefers a subscription you already pay for. Install the [Codex](https://developers.openai.com/codex/cli) or [Claude Code](https://code.claude.com/docs) command-line program on this computer and sign in once with your subscription: `codex login` or `claude auth login`. Dinary finds it by itself. After signing in, reload the page.

A sign-in can expire or be revoked. The chat then says **Codex not signed in** or **Claude not signed in**: sign in again the same way and reload the page, and **Automatic** tries that subscription with your next question.

Choose what answers with **Answer with** above the question box. The choice is remembered:

| Choice | What answers |
|---|---|
| **Automatic** | Codex, then Claude, then the paid API key. If one fails, the next one is tried, unless the analyst has already changed your chart; then you see the error and decide. |
| **Codex** or **Claude** | Only that subscription. The paid API key is never used. |
| **API key** | Only the paid API key. |

The badge above the question box names what the next question will use. With **Automatic** it also names the backup, for example **Codex subscription · paid API key if it fails**. The paid key is highlighted, with the reason when a subscription was passed over, for example **Paid API key · OpenAI · from the server · Codex limit reached, Claude not signed in**. Every answer names what gave it.

A subscription that reached its limit is passed over for an hour; choose it yourself to try it sooner. After any other failure it is passed over for ten minutes. After that time **Automatic** tries it again, and the badge says so until the subscription has answered: **Trying Codex again; if that fails: Paid API key · OpenAI · from the server · Codex limit reached earlier, Claude not signed in**.

### The paid API key

The paid key runs one OpenAI model, not the free providers the receipt pipeline uses. The chat takes the key `OPENAI_API_KEY` from one of two places:

1. **This computer** — the key in the local `.deploy/.env`, or, if that file has none, the one exported in your shell. A key found here is always the one used.
2. **Your server** — otherwise the chat asks the server for the key at the first question that needs it and keeps it in memory until you close the analyst. It is never saved on this computer.

To give the server the key, add `OPENAI_API_KEY` to `.deploy/.env` on the computer you deploy from and run `uv run inv deploy`. The server has no login, so anyone who can open it can also read this key: keep the server on your private network.

Without a working key the chat says what is wrong — the server has no key, the server is unreachable, or OpenAI rejected the key. The charts still work.

The **year comparison**, **tag**, and **tag year** selectors remember your last choice across restarts. The **event** selector always opens on the most recent completed event.
