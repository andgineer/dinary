# Analytics standalone app

## Scope

A standalone application installed locally by each user. Opens a browser dashboard
(Marimo in `run` mode — no code visible), provides a natural-language AI chat, and
connects to the dinary ledger via a local read-only replica. Non-technical users
see a clean web app; power users additionally connect Claude Code or Claude Desktop
via the MCP server.

Out of scope: OLTP writes, sheet logging, imports, migrations, API surface.

## Repository placement

`src/dinary_analytics/` alongside `src/dinary/` in the monorepo root. One-way
dependency: `dinary_analytics` imports from `dinary`; `dinary` never imports
from `dinary_analytics`. The `dinary` command starts analytics as a separate process,
which keeps that rule.

Both packages ship in the one published `dinary` distribution. The heavy dependencies
(DuckDB, Polars, Marimo, Altair, the MCP SDK) are its `analytics` extra, so the demo, the
server and the Docker image do not carry them. Each is held to the release line the tests
run on, because an installed copy resolves its dependencies without the repository's lock
file. The `analytics` dependency group used in development reuses the extra and adds
scikit-learn, which only the replays need.

## Package structure

```
src/dinary_analytics/
  connection.py       # read-only DuckDB ATTACH to the ledger replica; ledger schema and currency
  ai_service.py       # background app: MCP server + health/refresh-now HTTP routes
  refresh.py          # replica-refresh daemon
  chat_key.py         # the chat's API key: this computer first, then the server
  chat_route.py       # what answers the next question: a subscription or the paid key
  chat_tools.py       # the chat's tools as the models see them
  agents/             # Codex and Claude CLIs: sign-in, one locked-down run, its tool server
  llm.py              # chat turn over the chosen route
  views.py            # basket view data
  charts.py           # chart builders
  settings.py         # analytics.sqlite read/write (SQLite)
  backup.py           # analytics.sqlite backup/restore CLI
  queries/            # named .sql files for reusable analytical queries
  notebooks/
    dashboard.py      # the one dashboard: charts + AI chat + basket views
```

## Runtime directory

These files live side by side in the platform-specific local app-data directory
(e.g. `~/Library/Application Support/dinary/` on macOS):

```
  dinary-ai.db          # read-only SQLite replica of the dinary ledger, refreshed by the daemon
  analytics.sqlite      # app database: pinned views, dashboard selections (SQLite)
  ledger-cache.duckdb   # bookkeeping tables only, rebuilt from the replica; what model-written SQL reads
```

The private environment of an installed copy lives in the same directory.

## Storage

### Ledger replica

Read-only SQLite replica of the dinary server DB, refreshed by a background daemon
that periodically downloads a consistent snapshot over HTTP from the dinary server, with
the provider keys removed from it —
on its own schedule, independently of the dashboard where the service runs from login, and on demand via the
dashboard's refresh control. DuckDB opens it with `ATTACH ... (READ_ONLY)` — never
writable. The downloaded file is readable by its owner only.

### analytics.sqlite — SQLite

Holds the pinned analytics views and the dashboard's remembered selections. The chat
conversation lives in the open dashboard page and ends with it; what the user wants
to keep from a conversation is a pinned view.

DuckDB never stores application state; any materialized caches there are disposable
and regenerated from the replica.

`analytics.sqlite` must be backed up. The ledger replica and its cache are reproducible and excluded
from backup.

## SQL-first design

Analytical business logic lives in SQL executed by DuckDB, not in Python DataFrames.
Python owns orchestration, plotting, and LLM glue. Keeps queries portable to
DuckDB-WASM without rewrite.

## LLM strategy

**Subscriptions first, a paid key as backup.** The dashboard chat answers on a Codex or
Claude subscription signed in on this computer, because a subscription costs nothing extra
per question. Without one it uses a paid API key. The user chooses beside the question
box, and the choice is remembered in `analytics.sqlite`:

- **Automatic**, the default: Codex, then Claude, then the paid key.
- **Codex** or **Claude**: only that subscription. Its failure is shown; the paid key is
  never used in its place.
- **API key**: only the paid key.

A subscription counts only when the vendor's CLI is installed and reports a subscription
sign-in. A CLI signed in with an API key does not count, and a sign-in that cannot be
recognised does not either. The sign-in is looked up again before every question, and no
CLI ever sees an API key from the environment.

Automatic moves on to the next route after a failure only if no tool that changes the
draft or the pinned views has run, because a repeated question would change them twice.
Otherwise it shows the error. A subscription that failed is passed over for ten minutes,
and for an hour when its usage limit was reached, so that not every question first waits for
a subscription that is unlikely to answer. A limit can last for days, so the end of that time
does not mean that the subscription works again: Automatic only tries it once more. Choosing
that subscription explicitly tries it at once. A CLI can report a sign-in that the vendor no
longer accepts; the refused question then counts as "not signed in". Loading the page ends the
ten minutes of that failure only, so that a new sign-in is used by the next question.

**How a subscription answers.** Each question is one run of the vendor's CLI, which ends
with the answer. The model works with the same tools as on the paid key. They are served to
the CLI for that one run on a local port that only this computer can reach, behind a secret
made for the run. The tools run on the chat's own thread, the only place where the page's
state can change.

The CLI starts in an empty folder, with the user's own settings and MCP servers ignored,
with no access to shell and web, and unable to write files. Codex still reads the user's
personal instructions, the `AGENTS.md` in its home folder, and sends them to OpenAI with the
question. The conversation and the secret never appear on the command line, which other
users of the computer can read.

A run leaves no process, port or temporary file behind when it succeeds, fails, takes longer
than three minutes or is ended by a normal close of analytics, and a tool call that arrives
after it is refused. When the analytics process itself is killed, for example with its
terminal, the CLI may go on until its current request ends, and the run's temporary folder
stays. That CLI can no longer reach the tools.

**The paid model.** The paid route does not use the free provider pool the receipt pipeline
runs on. It calls one model from llmbroker's curated paid catalog by the `"gpt-fast"` alias,
so a new model version reaches the chat without a dinary change. There is no failover behind
it: a rate limit or an outage of that model is reported in the chat and the user retries. The
request/response transport and tool-calling loop are shared with the server's LLM broker. The
model executes DuckDB queries via tool calls.

**The chat's key.** A new analytics computer needs only the server address. A key set on
this computer wins. An installed copy takes it from the shell that starts analytics; a
checkout looks in the deploy env file first, then in the shell. Otherwise analytics asks the server for the key at the first
question that needs it, keeps it in memory until analytics closes, and never stores it. A failed request
is not remembered: the next question asks again. When the provider rejects the server's key, analytics asks the server once more and
repeats the question with a changed key, but only if the model has not run a tool yet,
because a repeated tool call would change the draft twice.

The server gives out only the chat model's key, never the keys of the free pool, and gives
out none in the demo. It has no login, so whoever can open the server can read that key,
as they can read the ledger; the private network is the protection of both.

The chat tells three failures apart: the server has no key, the server is unreachable, and
the provider rejected the key. The charts work in all three.

**What answers is always visible.** A badge at the chat input names what the next question
will use. For the paid key it is highlighted and names the provider and whether the key
comes from this computer or from the server. When a better route is passed over, the badge
says why, such as "Codex limit reached". It is shown before the first question. Every answer
names what gave it, with the same reasons.

The paid key never comes as a surprise. In Automatic, the badge of a subscription also names
what is asked if that subscription fails: the other subscription or the paid key. A
subscription that failed is not promised again until it has answered a question: once it is
due for another try, the badge says that it is tried again, why it failed earlier, and what
answers otherwise. If that is the paid key, the badge stays highlighted. The page waits
neither for the server nor for the sign-in check: until the sign-ins are known, the badge
says that a subscription is being looked for and what answers without one. An explicit choice
of Codex or Claude shows no paid-key warning.

**What the model is told about the ledger.** The schema of the bookkeeping tables —
expenses, categories, category groups, events, tags, income, exchange rates, stores,
shop chains, receipts and receipt items — and the ledger's accounting currency. Both are
read from the replica itself, so the description always matches the data the queries run
against.

Money by store or by receipt item is always taken from expense amounts, which are in the
accounting currency; receipt totals and item prices are in the receipt's own currency and
are never added to them. Money by store sums the expenses booked at that store. Money by
item takes the expense the item was booked into and scales it by the item's price over the
amount the user entered for that expense. The lines of one expense sum exactly to that
entered amount, so the shares add back up to the expense, and an item's share stays the
same whatever other items a question filters out.

The receipt's fiscal-portal link identifies the receipt on the tax authority's site and is
not needed for analysis, so model-written SQL cannot read it and the schema given to the
model does not show it.

**What leaves the machine.** The charts are computed locally and send nothing. The
chat sends the conversation, the ledger description above and the results of the queries the
model runs to one company: OpenAI for a Codex subscription and for the paid key, Anthropic
for a Claude subscription. Codex adds the user's personal Codex instructions. When Automatic moves on from one route to another, both receive
the question. An external MCP client does the same with whatever provider it uses.

**Power users — Claude Code / Claude Desktop via MCP.** User connects their Claude
subscription to the `dinary-analytics` MCP server. Claude can answer arbitrary
questions and reconfigure dashboards (view configs, widget order) by writing to
`analytics.sqlite`.

## Starting analytics

`dinary analytics` opens the dashboard for a user who has only `uv`: it needs neither a
clone of the repository nor Docker. `inv analytics` does the same from a checkout, for
development. Both make sure the background service runs, then open the dashboard. Refreshing
the ledger replica is the service's responsibility, not a step of the start; the dashboard
shows whether the replica is ready and lets the user refresh it on demand.

**Private environment.** The first start of an installed copy downloads the analytics
dependencies, about 400 MB, into a private environment in the runtime directory. Later
starts reuse it and work offline. The environment always holds the same version as the
`dinary` command, so the first start after an upgrade updates it. The background service
needs this stable location, because the environment `uvx` runs a command from is temporary.

**Background service.** On macOS and Windows it is registered with the system and starts at
login. On Linux it runs only while the dashboard is open, and so do the replica refresh and
the MCP server.

**One service per computer.** An installed copy and a checkout share the service, its port
and the runtime directory. Whichever starts last has the service run its own copy of the
code, so the dashboard and the service always come from the same one.

**Uninstall.** The service outlives the dashboard, so the user can remove it without the
repository: `dinary analytics --uninstall` removes the service and the private environment.
Pinned views, settings and the ledger replica stay, and the command names their folder.

## MCP server

Runs inside the background service, so on macOS and Windows it is available whether or not
the dashboard is open. It gives an external client four things: a read-only DuckDB query against the
ledger replica, the same ledger description the dashboard chat gets, the pinned views
(list, read, save, delete), and the dashboard's remembered selections (read, write).

Saving or deleting a view and writing a selection are the only write paths to
`analytics.sqlite`.

## Currency

Every amount on the dashboard and in the chat is in the ledger's accounting currency
and is labelled with it. The currency is read from the replica.

## Runtime tiers

**Tier 1 — laptop/desktop (primary).** Marimo in the browser, started with one command.
Full AI integration.

**Tier 2 — DuckDB-WASM in browser (deferred).** SQL-first design keeps this
achievable without rewrite.

## Invariants

- Analytics is strictly read-only against `ledger.*`. `ATTACH (READ_ONLY)` enforced at connection level.
- `dinary` server package never depends on `dinary_analytics`.
- DuckDB is a query engine only — no application state stored there.
- `analytics.sqlite` is the sole write target for pinned views and dashboard selections, the chat route included.
- SQL written by a model, in the dashboard chat or through an MCP client, runs against the
  bookkeeping tables only: it cannot see any other table, read or write any file, or load
  an extension.
- The ledger snapshot holds no provider keys, neither stored ones nor remains of deleted ones.
- Analytics gets the chat key from the server on demand and never stores it.
- A question for which the user chose Codex or Claude is never answered on a paid key.

---

## Analytics Views

### Concept

An analytics view is a named, reusable grouping configuration that organises expenses
into user-defined baskets for charting. Each view is live: when opened it re-executes
against current ledger data. The user selects the time period at open time.

Multiple views can be saved, renamed, copied, and deleted.

### Basket design goal

The goal of a basket set is to surface non-obvious, actionable spending patterns —
not to confirm obvious ones (e.g. rent dominates). A good top-level set has 5–10
baskets where each basket is both meaningful in share and something the user can
actually track or influence.

A basket collects expenses by category, by category group, by event or by tag. The
analyst starts from the category groups as a baseline and reorganises them: splits a
large group into its categories, merges negligible ones, and pulls out cross-cutting
baskets such as "Travel" by tag or "Relocation" by event. Categories and groups matter
because a large share of spend carries neither an event nor a tag, and no event or tag
basket can ever split it; the analyst is told how large that share is. Items that are
each individually negligible and not worth tracking separately are left to the default
basket, which also receives every expense no basket matches.

### Basket structure

A view contains an ordered list of baskets plus a default basket name for unmatched
expenses. A basket matches an expense if any of its trigger conditions are met (OR
logic within triggers). Priority is first-match: an expense is assigned to the first
basket whose triggers match it.

Every basket of a view, the default basket included, has a distinct name: the chart
shows one bar per name, and a breakdown must split exactly what that bar shows.

A basket's triggers are four lists, any of which may be empty or absent:
- events: matches any expense belonging to one of those events;
- tags: matches any expense carrying one of those tags;
- categories: matches any expense in one of those categories;
- category groups: matches any expense whose category is currently in one of those
  groups.

Categories and groups are referenced by identity, never by name, so a rename or a
switch of category template leaves a view intact. A group basket follows the category's
current group: moving a category to another group moves its whole history between group
baskets. A view that must not shift that way lists categories instead of groups.

Because priority is first-match, the order of baskets is the analyst's tool for
cross-cutting baskets: "Travel" by tag placed before "Food" by category takes the meals
eaten while travelling, and placed after it gets only the travel spend that is not food.

Under each basket chart the fixed breakdown by category group stays available. It costs
no model call and answers the common question; the analyst's drill-down is for when it
is not enough.

Each view is stored in `analytics.sqlite` with its baskets, default basket, chart type and,
for a breakdown, its scope.

### Drill-down

From any basket of the draft the user can ask to break it down, either by typing or
through the basket's "Break down" control, which sends that request into the
conversation. The analyst examines that basket's own expenses with the same data-first
method and proposes a second-level set of 5–10 baskets, by category, tag or event, that
covers only that basket.

A breakdown is a view with a scope. The scope keeps exactly the expenses the parent view
put in the drilled basket: those that match it and none of the baskets ahead of it, so a
breakdown of "Food" never re-includes the travel meals "Travel" took. Breaking down the
default basket keeps the expenses none of the parent's baskets matched — usually the most
valuable case. Expenses outside the scope are left out of the breakdown entirely, not
sent to its default basket, so a breakdown's totals add up to the parent basket's total.
Scopes compose, so a breakdown can itself be broken down, but the analyst goes one level
at a time.

The page remembers the chain of parent drafts, and a "back" control (or the analyst, on
request) returns to the parent. Refining a breakdown keeps its scope; starting a new
top-level view drops it. Pinning a breakdown saves it with its scope, and its chart title
leads with the scope's name, e.g. "Food ▸ by category".

### LLM interaction model

The LLM is the analyst; the user is the client who reacts to proposals. There is a
single conversational surface: the dashboard chat. Everything — proposing, refining,
and saving views — happens in that one conversation.

**Starting a dialogue.** Above the conversation sits a row of clickable suggestion
buttons (the obvious entry point is rebuilding spending into baskets). Clicking a
suggestion sends it straight into the same conversation — the user never copies or
retypes a prompt. A free-text box below the log handles everything else. There is no
separate one-shot area.

**Feedback.** Clicking a suggestion or pressing Send immediately echoes the user's
message and shows an "analyzing" indicator while the reply is generated.

**Creating a view.** The LLM calls `query_summary()` to examine actual
spending patterns before saying anything. It then presents an initial basket proposal;
the draft chart renders inline directly under that reply, captioned as a draft to pin,
and the reply justifies each basket with concrete data: "Relocation — 45k over 3 months
(40% of quarter), moved to a separate block." Each reply offers 3–5 follow-up questions
as clickable buttons (the LLM emits them via a tool, not as prose); clicking one sends
it straight into the conversation. The user never has to name categories, events, or tags.

**Refining a view.** The user reacts to what they see in the draft chart ("travel looks off"). The LLM consults the data, proposes specific alternatives, and on
approval modifies the draft via in-session tools; the chart re-renders immediately.

**Pinning a view.** The live draft becomes permanent either when the user presses the
Pin control beneath the draft or when the LLM calls its save tool on request. Pinned
views appear as a gallery of live cards on the dashboard; each card re-executes against
current ledger data for the selected period and can be reopened as a draft or deleted.

Users never compose basket definitions by naming categories or writing rules. The
LLM does this from data.
