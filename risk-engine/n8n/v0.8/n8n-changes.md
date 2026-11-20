# n8n changes for v0.8

Do these after the engine is rebuilt to v0.8.0 (runbook `docs/v0.8-release.md`, Step 6). Files are in this folder (`risk-engine/n8n/v0.8/`) unless stated.

| # | Workflow | Change | File |
|---|---|---|---|
| a | **Stock Names sheet** | New column **`sector_index`** (header exactly that). Fill it for each holding and watchlist stock with a name from `eng sector-indices`, copied exactly; leave blank if none fits (MOBIKWIK is in no NSE index) | — |
| b | Kite – Filings Fetch | **Build Fetch Request** → JavaScript → replace everything | `paste/build-fetch-request.js` |
| c | Kite – Stock Research | **Build Messages** → JavaScript → replace everything (adds an archive-only mode: articles are archived, no message is sent) | `paste/build-messages.js` |
| d | **New: Kite – Weekly Synthesis** | Import, set credentials, save, **activate** | `new-workflows/Kite – Weekly Synthesis.json` |
| e | Kite – Telegram Commands | **Route Command** → replace everything; paste 4 nodes; rewire one line | `../route_command.js`, `paste/telegram-commands-v08.json` |
| f | BotFather | `/setcommands` → your bot → paste the whole list | `../botfather_commands.txt` |

## b) Filings Fetch: Build Fetch Request

Replace the code with `paste/build-fetch-request.js`. It sends your `sector_index` column with each fetch. Save.

## c) Stock Research: Build Messages

Replace the code with `paste/build-messages.js`. Only two lines are new at the top: a run with style `archive` (the weekly synthesis news search) returns no messages. Everything else is unchanged. Save.

## d) Import Kite – Weekly Synthesis

Workflows → Import from file. Then:

| Node | Set |
|---|---|
| Get Config, Get Stock List | Google Sheets credential (as in your other workflows) |
| Send Synthesis, Send Card | Telegram credential (Kite Monitor Bot) |
| Search News | Workflow = **Kite – Stock Research** (pick from the list if it shows a red warning). "Wait For Sub-Workflow Completion" stays **on** |

Save, then switch it **Active**.

**What it does:**

- **Saturday 9:30 AM** (your holdings + `watch` rows): engine prepare → news search only for stocks with fewer than 2 archived articles this week → engine runs the synthesis (up to 20 minutes) → the messages.
- **On the first Saturday of a month** it also sends `/card` (last month's report card).
- **`/synth`** from Telegram calls the same workflow.
- **When a run fails**, you get a "Weekly synthesis failed" message.

## e) Telegram Commands

1. **Route Command** → JavaScript → replace everything with `risk-engine/n8n/route_command.js`. New: `/card` and `/thesis` go to the engine; `/synth STOCK [weeks]` gets its own route; `/help` lists them.
2. Paste `paste/telegram-commands-v08.json`: nodes **Is Synth?**, **Synth Ack**, **Synth Input**, **Run Weekly Synthesis** (already joined).
3. Delete the line **Needs Sheet? (false) → Send Reply**.
4. Draw **Needs Sheet? (false) → Is Synth?** and **Is Synth? (false) → Send Reply**.
5. **Run Weekly Synthesis**: Workflow = Kite – Weekly Synthesis (pick from the list). "Wait For Sub-Workflow Completion" stays **off**.
6. **Synth Ack**: Telegram credential.
7. Save.

## Not changed

**Kite – Weekly Digest** stays as it is: its 9:00 AM news digest still runs, and its articles are archived, so at 9:30 the synthesis usually needs no extra search. Once you are happy with the synthesis, you can remove the line **Build Digest Requests → Run Weekly Research** to drop the old digest; the synthesis then searches news itself where the archive is thin.
