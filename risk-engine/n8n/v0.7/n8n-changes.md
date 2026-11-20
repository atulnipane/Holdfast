# n8n changes for v0.7

Built from your 9 exported workflows: every new node is a copy of one of your own nodes of the same type (same version, same Telegram, Google Sheets and Data Table setup), so it should behave like the nodes you already run. Files in this folder:

| File | What it is |
|---|---|
| `new-workflows/Kite – Journal Log.json` | New sub-workflow: sends a message to the engine's log, retries, keeps failures and resends them (B2, option a), at most 3 warnings a day |
| `new-workflows/Kite – Morning Brief.json` | New: 8:50 AM weekdays, the Morning Brief |
| `new-workflows/Kite – Filings Fetch.json` | New: NSE fetch at 8:30 AM and 4:00 PM weekdays and 8:30 AM Saturday; nightly back-fill at 8:30 PM; AI queue every hour 7 AM–10 PM |
| `paste/telegram-commands.json` | Nodes to paste into Kite – Telegram Commands |
| `paste/eod-report.json` | Nodes to paste into Kite – EOD Report |
| `paste/intraday-monitor.json` | Nodes to paste into Kite – Intraday Monitor |
| `paste/stock-research.json` | Nodes to paste into Kite – Stock Research |
| `paste/weekly-digest.json` | Nodes to paste into Kite – Weekly Digest |
| `route_command.js` | The complete new code for the Route Command node |
| `botfather_commands.txt` | The new command menu for BotFather |

**Unchanged:** Kite – Login Callback, Kite – Login Reminders (login messages are not logged, 6A-1), Kite – Get Portfolio, Kite – Stop Check (the engine adds the filings section to the stop-check message itself).

**Do these only during deployment, in the order of the runbook.** Each pasted node is created **disabled-safe**: nothing runs until its connection is drawn and the workflow is saved.

**How to paste:** open the `paste/….json` file in a text editor, select all, copy, click on the workflow's canvas, Cmd+V. The nodes appear together with their connections to each other; you then draw the connections to your existing nodes listed below.

## 0. Before anything: the Data Table for failed messages

In n8n: **Overview → Data tables → Create** a table named **`journal_failed`** with these columns, all of type **string**: `key`, `failed_day`, `failed_at`, `status`, `warned`, `payload`, `error`, `sent_at`.

## 1. Import Kite – Journal Log

Import `new-workflows/Kite – Journal Log.json` (Workflows → Import from file). Then:

| Node | Set |
|---|---|
| Get Waiting, Mark Sent, Get Today Failures, Save Failure | **Data table** = `journal_failed` (pick it from the list) |
| Warn Logging Failed | **Credential** = your Telegram bot (Kite Monitor Bot), if not already shown |

**After picking the table in Mark Sent and Save Failure, check their column values are still filled** (key, status, sent_at in Mark Sent; seven values in Save Failure). Picking the table can empty them (found 20 Nov, DF-2); if so, re-enter them as in section 9.

Save. It does not need to be activated (it is only called by other workflows).

**Check:** open **Post to Engine** → Settings: Retry On Fail on, Max Tries 4, Wait 5000 ms, On Error "Continue (using error output)". It has two outputs: the top one goes to Get Waiting, the bottom (error) one to Prepare Failure.

## 2. Kite – Telegram Commands

1. **Route Command** (Code node) → field **JavaScript** → replace everything with the full contents of `route_command.js`.
2. Paste `paste/telegram-commands.json`. Draw these connections:

| From (existing) | To (new) | Note |
|---|---|---|
| Authorized? (true output) | Log Typed Entry | an extra line from the same output; keep the existing one to Is Portfolio? |
| Send Snapshot | Log Snapshot Entry | |
| Send Reply | Log Reply Entry | |
| Send Sheet Reply | Log Sheet Reply Entry | |
| Engine Command | Has Document? | **replaces** Engine Command → Send Engine Reply (delete that line) |
| Has Document? (false output) | Send Engine Reply | |

3. In **Log Typed Command, Log Snapshot, Log Reply, Log Sheet Reply** (Execute Workflow nodes): **Workflow** = Kite – Journal Log (pick from the list). Option "Wait For Sub-Workflow Completion" stays off, so logging never slows a reply.
4. **Send Document**: check the credential (Kite Monitor Bot).

**Check:** in Telegram, `/help` shows the new sections; `/calendar` answers; `/full_A1` (once an analysis exists) sends a `.md` file.

## 3. Kite – EOD Report

Paste `paste/eod-report.json`. Draw: **Send Report → Log Report Entry**, **Send Skip Notice → Log Skip Entry**, **Send Multi-day Alert → Log Multi-day Entry**. In **Log Report, Log Skip Notice, Log Multi-day Alert**: Workflow = Kite – Journal Log.

## 4. Kite – Intraday Monitor

Paste `paste/intraday-monitor.json`. Draw: **Send Alerts → Log Alerts Entry**. In **Log Alerts**: Workflow = Kite – Journal Log.

## 5. Kite – Stock Research

Paste `paste/stock-research.json`. Draw: **Send Messages → Log Messages Entry** and **LLM Router → Build Archive** (an extra line from LLM Router; keep the existing one to Build Messages). In **Log Messages**: Workflow = Kite – Journal Log.

**Archive Articles** posts every article the run used to the engine, which downloads each one in full. It is set to carry on if the engine does not answer, so research messages are never held up.

## 6. Kite – Weekly Digest

Paste `paste/weekly-digest.json`. Draw: **Parse Config → Get Filings Opening** (an extra line; keep Parse Config → Get Stock List). Keep the new nodes **above** the existing ones on the canvas: n8n runs the upper branch first, so the filings opening arrives before the research digests. Check **Send Filings Opening**'s credential.

## 7. Import Kite – Morning Brief and Kite – Filings Fetch

Import both files. Check the Google Sheets credential on **Get Config** / **Get Stock List** and the Telegram credential on **Send Brief**. They arrive **inactive**: activate them at the runbook step that switches filings on.

## 8. BotFather

`/setcommands` → your bot → paste the contents of `botfather_commands.txt`.

## 9. Fixes made during deployment (20 Nov: DF-2, DF-4)

Workflow **Kite – Journal Log**.

**a) Mark Sent** (DF-2: its values were empty after the table was picked). Columns, Map Each Column Manually:

| Column | Value |
|---|---|
| key | `{{ $('Get Waiting').item.json.key }}` |
| status | `{{ $json.ok === false ? ($json.reason === 'disabled' ? 'capture_off' : 'engine_kept') : 'sent' }}` |
| sent_at | `{{ $now.setZone('Asia/Kolkata').toFormat('yyyy-MM-dd HH:mm:ss') }}` |

Conditions: column `key`, value `{{ $('Get Waiting').item.json.key }}`. The status expression marks a resend `sent` only when the engine stored it.

**b) Warning when the engine answers but cannot store a message** (DF-4, option c, n8n part):

1. Paste `paste/journal-log-df4.json` (node **Engine Kept It?**).
2. Delete the line **Post to Engine (top output) → Get Waiting**.
3. Draw **Post to Engine (top output) → Engine Kept It?**, **Engine Kept It? (true) → Prepare Failure**, **Engine Kept It? (false) → Get Waiting**.
4. **Prepare Failure** → JavaScript → replace everything with `paste/prepare-failure-df4.js`.
5. **Warn Logging Failed** → Text → replace with:

```
{{ $('Decide Warning').first().json.engine_kept ? '⚠️ <b>Message logging failed</b> at ' + $('Decide Warning').first().json.failed_at + ': the risk engine answered but could not store the message. The engine kept it; recover it on the Mac with: eng journal-replay\nError: ' + $('Decide Warning').first().json.error : '⚠️ <b>Message logging failed</b> at ' + $('Decide Warning').first().json.failed_at + ': the risk engine did not answer after 4 tries. The message is kept in n8n (Data Table journal_failed) and will be resent automatically when the engine answers.\nError: ' + $('Decide Warning').first().json.error }}
```

Capture switched off (`reason: disabled`) gives no warning. A message the engine kept is recorded in `journal_failed` with status `engine_kept` and is not resent by n8n (the engine's copy is replayed instead). The limit of 3 warnings a day covers both kinds.

**c) Stock Research: warning when the article archive fails** (answer 7 b, 20 Nov; do it after v0.7.1 is deployed, because the warning says the next stop check brings the articles back). Workflow **Kite – Stock Research**:

1. Paste `paste/stock-research-df4.json` (nodes **Archive Failed?** and **Warn Archive Failed**, already joined).
2. Draw **Archive Articles → Archive Failed?**.
3. **Warn Archive Failed**: Credential = your Telegram bot (Kite Monitor Bot).
4. Save.

It warns when the engine did not answer (the articles of that run are not archived) or answered but could not store them (kept by the engine, brought back at the next stop check). Capture switched off gives no warning. One warning per research run at most; it has no daily limit (approved 20 Nov: archive failures are rare after v0.7.1).

## What I could not copy from your instance (check these two nodes)

Your workflows contain no example of these, so they follow n8n's documented format but have not been seen by your n8n yet:

| Node | Check after pasting |
|---|---|
| **Make File** (Convert to File, "Move Base64 String to File") | Operation shows "Move Base64 String to File", Base64 Input Field `document.base64`, Put Output File in Field `data` |
| **Send Document** (Telegram "Send Document") | Binary File on, Input Binary Field `data`, Caption filled |

If either looks wrong after pasting, set those fields by hand as listed; nothing else depends on them.
