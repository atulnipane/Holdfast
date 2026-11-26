# n8n changes for v0.10.0 (core stocks)

Five Code nodes, each replaced in full, plus one sheet column. Do them in the order of the runbook [`docs/versions/v0.10/release.md`](../../docs/versions/v0.10/release.md) (Step 4): **EOD Report first**, so that no core row can ever be turned into `sold`.

**Files this document refers to**

| File | What it holds |
|---|---|
| [`docs/versions/v0.10/release.md`](../../docs/versions/v0.10/release.md) | The runbook these changes belong to |
| [`n8n/v0.10/paste/find-status-changes.js`](paste/find-status-changes.js) | (a) Kite – EOD Report → Find Status Changes |
| [`n8n/v0.10/paste/build-fetch-request.js`](paste/build-fetch-request.js) | (b) Kite – Filings Fetch → Build Fetch Request |
| [`n8n/v0.10/paste/build-saturday-request.js`](paste/build-saturday-request.js) | (c) Kite – Weekly Synthesis → Build Saturday Request |
| [`n8n/v0.10/paste/build-digest-requests.js`](paste/build-digest-requests.js) | (d) Kite – Weekly Digest → Build Digest Requests |
| [`n8n/v0.10/paste/build-messages.js`](paste/build-messages.js) | (e) Kite – Stock Research → Build Messages |
| [`n8n/tests/core_stocks.test.mjs`](../tests/core_stocks.test.mjs) | The tests of these five files |

**IDs used in this document, and where each is defined**

| ID | Means | Defined in |
|---|---|---|
| CS1–CS8 | The parts of v0.10.0 | Requirements [`docs/versions/v0.10/v0.10-requirements.md`](../../docs/versions/v0.10/v0.10-requirements.md), "Action" |
| CK11–CK14 | The tests of this n8n code | Test plan [`docs/versions/v0.10/tests/test-plan.md`](../../docs/versions/v0.10/tests/test-plan.md) |

| # | Workflow → node | Field | New value | Part | What changes |
|---|---|---|---|---|---|
| a | **Kite – EOD Report → Find Status Changes** | JavaScript | everything in [`paste/find-status-changes.js`](paste/find-status-changes.js) | CS2 | Rows with status `core` or stock_type `core` are never changed (today a row not in Kite becomes `sold`) |
| b | **Kite – Filings Fetch → Build Fetch Request** | JavaScript | everything in [`paste/build-fetch-request.js`](paste/build-fetch-request.js) | CS3 | Sends `core` (rows with status or stock_type `core`); such rows are no longer in the watchlist |
| c | **Kite – Weekly Synthesis → Build Saturday Request** | JavaScript | everything in [`paste/build-saturday-request.js`](paste/build-saturday-request.js) | CS6 | Sends each row's `stock_type` |
| d | **Kite – Weekly Digest → Build Digest Requests** | JavaScript | everything in [`paste/build-digest-requests.js`](paste/build-digest-requests.js) | CS8 | A third digest "🏛 Core" between holdings and watchlist |
| e | **Kite – Stock Research → Build Messages** | JavaScript | everything in [`paste/build-messages.js`](paste/build-messages.js) | CS8 | Renders the core digest ("🏛 CORE DIGEST": day, week, month, news) |

Each: open the node, select all in the JavaScript field, paste the whole file, close, **Save** the workflow. Nothing else in the workflows changes (no new nodes, no new connections, no credentials).

**These replace the versions of:** (a) and (d) the 17 Nov exports (unchanged since: v0.7 only added logging nodes to those workflows); (b) and (e) the v0.8 paste files; (c) the v0.8 workflow file. If you changed any of these five nodes by hand since, tell Claude first.

## The sheet (CS1)

In **Stock Names**, add a column with the header exactly **`stock_type`**. For each core stock (NSE-listed shares only, answer 10): a row with `symbol`, `name`, **status `core`**, **stock_type `core`** and, if you like, its `sector_index` (a name copied from `eng sector-indices`). Your existing rows may leave `stock_type` empty (empty = satellite).

**Do not** give a core row status `held`, `sold` or `watch`. A stock you hold in Zerodha stays a normal row (satellite wins, answer 3).
