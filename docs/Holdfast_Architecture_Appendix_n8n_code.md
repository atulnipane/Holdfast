---
title: "Holdfast: Architecture and Rebuild Guide, Appendix (n8n code)"
subtitle: "Verbatim n8n code and the Google Sheet · 22 November 2026, updated 26 November 2026 · engine v0.10.0 live"
---

# Appendix: verbatim n8n code and the Google Sheet

The readable record of every n8n workflow of the project as it runs after the v0.10.1 deployment (27 Nov 2026). The main guide ([Architecture and Rebuild Guide](Holdfast_Architecture_and_Rebuild_Guide.md)) explains the design. v0.8.1 and v0.9.0 changed no n8n code; v0.8.1.1 changed the Weekly Synthesis schedule (note in section 13); **v0.10.0 (core stocks) replaced five Code nodes**, each marked "(v0.10.0)" below: EOD Report → Find Status Changes, Filings Fetch → Build Fetch Request, Weekly Synthesis → Build Saturday Request, Weekly Digest → Build Digest Requests, Stock Research → Build Messages ([`n8n/v0.10/n8n-changes.md`](../n8n/v0.10/n8n-changes.md)). **v0.10.1 changed one field by hand:** EOD Report → Append EOD Log, `quantity` = `{{ $json.quantity }}` (P18). This appendix holds the code and the node settings needed to rebuild each workflow by hand.

**Sources**

This appendix was written from the n8n export of 17 Nov 2026 plus the hand changes of each release (the files in [`n8n/`](../n8n): `v0.7/`, `v0.8/`, `v0.8.1.1/`, [`v0.10/paste/`](../n8n/v0.10/paste), and `route_command.js`). The importable files in [`n8n/workflows/`](../n8n/workflows), exported on 26 Nov 2026, are the current record; where the two differ, the files win. Google Sheet IDs, credential IDs and webhook IDs are left out; credentials are named only by their role (Telegram bot, Google Sheets, Tavily header auth).

**Notes on the exports** (checked against the 26 Nov export):

- **EOD Report runs at 3:45 PM** (`45 15 * * 1-5`).
- **Append EOD Log** writes the `section` value into the `quantity` column (`{{ $json.section }}`): a slip in the node, still present on 26 Nov (an open issue, see [open-issues.md](open-issues.md)).
- Small differences in comments and blank lines in Decide (Login Reminders), Prepare, Research Input and the Row Data nodes (Telegram Commands). The export's text is used.

| Contents |
| --- |
| Google Sheet: every tab, header and formula; the two n8n Data Tables |
| The nine original workflows, each with its v0.7, v0.8 and v0.10.0 changes |
| The four workflows added in v0.7 and v0.8 |
| Route Command (current, v0.8) and the BotFather menu |
| Change map: every node added or replaced since the 17 Nov export |

## A. Google Sheet

One spreadsheet named `Kite Monitor`; the tabs below. Changes since v0.6: the `sector_index` column in Stock Names (v0.8), the watchlist rule, and the `stock_type` column with the status `core` (v0.10.0). Parts unchanged since v1 are reproduced as they were.

### Config

Headers: `key | value | description`. Parse Config turns these rows into one object.

| key | value |
| --- | --- |
| chat_id | `<CHAT_ID>` |
| stock_drop_steps | 5,10,15 |
| portfolio_drop_steps | 3,6 |
| buy_price_drop_steps | 20 |
| intraday_interval_min | 30 |
| multiday_drop_pct | 15 |
| multiday_window_days | 5 |
| research_threshold_pct | 5 |
| research_max_stocks | 5 |

### Stock Names

Headers A to J: `symbol | name | status | last_seen | price | day_pct | week_pct | month_pct | high_52w | from_high_pct`, plus, from v0.8, a column headed exactly **`sector_index`** (after J; n8n reads columns by header name). `sector_index` holds the NSE index chosen for the stock, copied exactly from `eng sector-indices` (for example `Nifty Pharma`); leave it blank when no index fits (the engine then compares the stock with the Nifty 50 only). Kite – Filings Fetch and Kite – Weekly Synthesis send it to the engine. From v0.10.0 a column headed exactly **`stock_type`** (`core` for a core stock; empty or `satellite` for every other row; empty means satellite). Column A must be `symbol`: every formula reads column A of its own row through `INDIRECT("A"&ROW)`, which is what lets workflow-appended rows work without row numbers. Format column D as plain text.

`status` values: `held` (in Kite today), `sold` (was held, now gone), `watch` (tracked by choice), `removed` (unwatched), and from v0.10.0 `core` (your portfolio held outside Zerodha, typed by you). The EOD sync manages held and sold and never touches a row with status `core` or stock_type `core`; /watch and /unwatch manage watch and removed. **Core stocks** (v0.10.0, decisions V10-2, V10-3, V10-10): one row per stock with status `core` **and** stock_type `core`, NSE-listed shares only; never status `held` (an old EOD Report would turn it into `sold`). A stock you hold in Zerodha stays a normal row: the engine treats it as satellite even if the sheet says core. Filings Fetch sends the core rows as `core`, and they are left out of the watchlist. **The watchlist is the rows marked `watch`** (v0.7 decision 6B-2): the filings fetch, the Morning Brief and the weekly synthesis use them. Holdings are covered automatically and must not be marked `watch` (they would appear twice in digests); a sold stock you still follow changes `sold` → `watch`.

Formulas (row-independent, identical in every row):

```text
B name:          =IFERROR(LET(t,"NSE:"&REGEXREPLACE(INDIRECT("A"&ROW()),"-[A-Z0-9]+$",""),GOOGLEFINANCE(t,"name")),"")
E price:         =IFERROR(LET(t,"NSE:"&REGEXREPLACE(INDIRECT("A"&ROW()),"-[A-Z0-9]+$",""),GOOGLEFINANCE(t,"price")),"")
F day_pct:       =IFERROR(LET(t,"NSE:"&REGEXREPLACE(INDIRECT("A"&ROW()),"-[A-Z0-9]+$",""),ROUND(GOOGLEFINANCE(t,"changepct"),2)),"")
G week_pct:      =IFERROR(LET(t,"NSE:"&REGEXREPLACE(INDIRECT("A"&ROW()),"-[A-Z0-9]+$",""),ROUND((GOOGLEFINANCE(t,"price")/INDEX(GOOGLEFINANCE(t,"close",TODAY()-7,TODAY()-2),2,2)-1)*100,2)),"")
H month_pct:     =IFERROR(LET(t,"NSE:"&REGEXREPLACE(INDIRECT("A"&ROW()),"-[A-Z0-9]+$",""),ROUND((GOOGLEFINANCE(t,"price")/INDEX(GOOGLEFINANCE(t,"close",TODAY()-30,TODAY()-25),2,2)-1)*100,2)),"")
I high_52w:      =IFERROR(LET(t,"NSE:"&REGEXREPLACE(INDIRECT("A"&ROW()),"-[A-Z0-9]+$",""),GOOGLEFINANCE(t,"high52")),"")
J from_high_pct: =IFERROR(LET(t,"NSE:"&REGEXREPLACE(INDIRECT("A"&ROW()),"-[A-Z0-9]+$",""),ROUND((GOOGLEFINANCE(t,"price")/GOOGLEFINANCE(t,"high52")-1)*100,2)),"")
```

The `REGEXREPLACE` strips series suffixes such as `-BE`, because Google Finance knows `NSE:ETERNAL`, not `NSE:ETERNAL-BE`. Typed names override the B formula and are never touched by any workflow; ITC uses the name `Gold price India` so news research looks at gold, not the fund.

### LLM Chain

Headers A to G: `order | provider | model | enabled | options | max_tokens | notes`. Format column E as plain text. `provider` is one of `groq`, `gemini`, `openrouter`, `mistral`, `cerebras`; model IDs must match each provider's model list exactly (Infrastructure, command cheat sheet).

| order | provider | model | enabled | options | max_tokens |
| --- | --- | --- | --- | --- | --- |
| 1 | gemini | gemini-3.5-flash-lite | yes | – | – |
| 2 | groq | openai/gpt-oss-120b | yes | `{"reasoning_effort":"low"}` | 1500 |
| 3 | gemini | gemini-3.1-flash-lite | yes | – | – |
| 4 | groq | qwen/qwen3.8-27b | yes | – | 2000 |
| 5 | gemini | gemini-3.8-flash | yes | `{"reasoning_effort":"low"}` | 1500 |
| 6 | groq | openai/gpt-oss-20b | yes | `{"reasoning_effort":"low"}` | 1500 |
| 7 | gemini | gemini-3.6-flash | yes | `{"reasoning_effort":"low"}` | 1500 |
| 8 | gemini | gemini-3-flash | yes | `{"reasoning_effort":"low"}` | 1500 |
| 9 | gemini | gemini-2.5-flash | yes | `{"reasoning_effort":"low"}` | 1500 |
| 10 | gemini | gemini-2.5-flash-lite | yes | – | – |

Ordering rationale: the high-quota Flash Lite models (500 requests a day, 15 a minute) carry the load; Groq models (8K tokens a minute, about 2 stocks a minute) alternate in as backups from a second provider; 20-a-day Flash models follow. Verify the exact model IDs on your accounts.

### Holidays

Headers: `date | description`. Column A formatted as plain text before typing; dates as `YYYY-MM-DD`; paste NSE's list each January.

### EOD Log

Headers A to J: `date | symbol | exchange | section | quantity | avg_price | close_price | day_change_pct | day_pnl | overall_pnl_pct`. Column A plain text. Written only by the EOD Report. `section` is `holding`, `position` or `index`; every reader filters on section, so index rows never affect stock features.

### n8n Data Tables

| Table | Columns (all string) | Written by | Read by |
| --- | --- | --- | --- |
| `kite_session` | `date`, `access_token`, `user_id`, `login_time` | Login Callback (Save Session, upsert on `date`) | Login Reminders, Get Portfolio |
| `journal_failed` (v0.7, created 19 Nov) | `key`, `failed_day`, `failed_at`, `status`, `warned`, `payload`, `error`, `sent_at` | Kite – Journal Log | Kite – Journal Log |

`journal_failed.status`: `waiting` (resent automatically at the next successful log call), `sent`, `engine_kept` (the engine answered but could not store it; the engine kept its own copy, replayed at the stop check, so n8n does not resend it), `capture_off` (capture switched off when resent).

## B. The nine original workflows

In build order (sub-workflows before their callers). For each: purpose, trigger, wiring, every node with its settings, every Code node in full, and the reasons for the design. The **Since** column says where each node comes from: `export 17 Nov` (unchanged since the export), `v0.7` or `v0.8` (added or replaced by hand at that deployment).

### 1. Kite – Login Callback

Receives Zerodha's redirect after you log in, exchanges the one-time `request_token` for the day's `access_token`, stores it, and confirms in Telegram and in the browser.

**Trigger:** Webhook, GET, path `kite-callback`, Response Mode "Using Respond to Webhook node". Production URL `https://<YOUR_FUNNEL_HOST>/webhook/kite-callback` must equal the Redirect URL in the Kite developer console. The workflow must be published for the production URL to answer.

**Wiring** (`→` = connection; If nodes: true / false output):

```text
Kite Callback → Get Config
Get Config → Parse Config
Parse Config → Login Succeeded?
Login Succeeded? (true) → Compute Checksum
Login Succeeded? (false) → Notify Failure
Compute Checksum → Get Access Token
Get Access Token (success) → Save Session
Get Access Token (error output) → Notify Failure
Save Session → Send Token to Engine
Notify Success → Respond Success
Notify Failure → Respond Failure
Send Token to Engine → Notify Success
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| Kite Callback | Webhook | GET, path `kite-callback`, respond using Respond to Webhook node | export 17 Nov |
| Get Config | Google Sheets | Get Row(s), sheet `Config` | export 17 Nov |
| Parse Config | Code | Code (below) | export 17 Nov |
| Login Succeeded? | If | `{{ $('Kite Callback').first.json.query.status }}` string equals `success` AND `{{ $('Kite Callback').first.json.query.request_token }}` string notEmpty | export 17 Nov |
| Compute Checksum | Crypto | Hash SHA256, hex, property `checksum`, value `{{ $env.KITE_API_KEY + $('Kite Callback').first.json.query.request_token + $env.KITE_API_SECRET }}` | export 17 Nov |
| Get Access Token | HTTP Request | POST `https://api.kite.trade/session/token`; header `X-Kite-Version` = `3`; body (form-urlencoded): `api_key` = `{{ $env.KITE_API_KEY }}`, `request_token` = `{{ $('Kite Callback').first.json.query.request_token }}`, `checksum` = `{{ $json.checksum }}`; On Error: Continue (using error output) | export 17 Nov |
| Save Session | Data Table | Upsert, table `kite_session`; where `date` = `{{ $now.toFormat('yyyy-MM-dd') }}`; columns: `date` = `{{ $now.toFormat('yyyy-MM-dd') }}`, `access_token` = `{{ $json.data.access_token }}`, `user_id` = `{{ $json.data.user_id }}`, `login_time` = `{{ $now.toFormat('yyyy-MM-dd HH:mm:ss') }}` | export 17 Nov |
| Notify Success | Telegram | Send Message; chat ID `{{ $('Parse Config').first.json.config.chat_id }}`; text `✅ Logged in to Kite as {{ $('Get Access Token').first.json.data.user_id }}.\nMonitoring is active for {{ $now.toFormat('dd LLL yyyy') }}.`; parse mode HTML; attribution off; link preview off; On Error: Continue | export 17 Nov |
| Respond Success | Respond to Webhook | Respond With Text, header `Content-Type: text/html; charset=utf-8`; body `<html><body style='font-family:sans-serif;text-align:center;padding:40px'><h2>✅ Kite login successful</h2><p>Monitoring is active for today. You can close this tab.</p></body></html>` | export 17 Nov |
| Notify Failure | Telegram | Send Message; chat ID `{{ $('Parse Config').first.json.config.chat_id }}`; text `{{ '❌ Kite login did not complete. Please open the login link again.' + ($json.error ? '\n\nDetails: ' + String($json.error.message \|\| JSON.stringify($json.error)).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;') : '') }}`; parse mode HTML; attribution off; link preview off; On Error: Continue | export 17 Nov |
| Respond Failure | Respond to Webhook | Respond With Text, header `Content-Type: text/html; charset=utf-8`; body `<html><body style='font-family:sans-serif;text-align:center;padding:40px'><h2>❌ Kite login failed</h2><p>Please open the login link from Telegram and try again.</p></body></html>` | export 17 Nov |
| Send Token to Engine | HTTP Request | POST `http://risk-engine:8000/session`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ JSON.stringify({ access_token: $('Get Access Token').first.json.data.access_token, user_id: $('Get Access Token').first.json.data.user_id }) }}`; On Error: Continue | v0.2 (13 Nov) |

**Parse Config** · shared by every workflow that reads Config · export 17 Nov:

```js
// Turns the Config sheet (key | value | description) into one object
const config = {};
for (const item of $input.all()) {
  const key = String(item.json.key ?? '').trim();
  if (key) config[key] = String(item.json.value ?? '').trim();
}
return [{ json: { config } }];
```

#### Why it is built this way

- **Checksum in a Crypto node, not a Code node:** `require('crypto')` is blocked in Code nodes by default; the Crypto node needs no extra configuration.
- **Upsert on date:** plain Insert left two rows on a day with two logins, and readers depended on row order to pick the right one.
- **Every path ends in a Respond node:** a webhook in "respond using node" mode hangs the browser if any path ends without one; both Telegram nodes continue on error so a send failure can't skip the response.
- **The request token is single-use and expires in minutes:** a failed exchange can't be retried; the failure message tells you to log in again.
- **Anyone can hit the URL:** a forged request has no valid token and fails the checksum exchange at Kite; the worst case is a "login did not complete" message to you.
- **Send Token to Engine continues on error:** a failed handoff to the engine never breaks the login; the stop check then says "no Kite login today" and the token can be sent by hand (`eng token`).

### 2. Kite – Login Reminders

Sends the Kite login link at 8:45 AM, then hourly from 9:10 AM to 3:10 PM, but only while Kite rejects today's token. It asks Kite directly whether the token works, so a token that dies mid-day is caught within the hour.

**Trigger:** Schedule Trigger with two cron rules: `45 8 * * 1-5` and `10 9-15 * * 1-5`. Workflow timezone Asia/Kolkata.

**Changes after the 17 Nov export:**

- None. Login messages are not logged in the journal.

**Wiring** (`→` = connection; If nodes: true / false output):

```text
Login Schedule → Get Config
Get Config → Parse Config
Parse Config → Get Holidays
Get Holidays → Get Today Session
Get Today Session → Verify Token
Decide → Should Send?
Should Send? (true) → Send Login Link
Verify Token (success) → Decide
Verify Token (error output) → Decide
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| Login Schedule | Schedule Trigger | Cron `45 8 * * 1-5`, `10 9-15 * * 1-5` | export 17 Nov |
| Get Config | Google Sheets | Get Row(s), sheet `Config` | export 17 Nov |
| Parse Config | Code | Code (below) | export 17 Nov |
| Get Holidays | Google Sheets | Get Row(s), sheet `Holidays`; Execute Once; Always Output Data | export 17 Nov |
| Get Today Session | Data Table | Get, table `kite_session`; where `date` = `{{ $now.toFormat('yyyy-MM-dd') }}`; Execute Once; Always Output Data | export 17 Nov |
| Decide | Code | Code (below) | export 17 Nov |
| Should Send? | If | `{{ $json.shouldSend }}` boolean true | export 17 Nov |
| Send Login Link | Telegram | Send Message; chat ID `{{ $json.chatId }}`; text `{{ $json.text }}`; parse mode HTML; attribution off; link preview off; On Error: Continue | export 17 Nov |
| Verify Token | HTTP Request | GET `https://api.kite.trade/user/profile`; header `X-Kite-Version` = `3`; header `Authorization` = `token {{ $env.KITE_API_KEY }}:{{ ($('Get Today Session').all.map(i => i.json).filter(r => r.access_token).sort((a, b) => String(a.login_time).localeCompare(String(b.login_time))).pop \|\| {}).access_token }}`; On Error: Continue (using error output); Execute Once | export 17 Nov |

**Parse Config:** the shared code (Login Callback, above).

**Decide** · export 17 Nov:

```js
// Decides whether to send a login link right now
const cfg = $('Parse Config').first().json.config;
const today = $now.toFormat('yyyy-MM-dd');

const isWeekend = $now.weekday > 5; // 6 = Sat, 7 = Sun
const holidays = $('Get Holidays').all().map(i => String(i.json.date ?? '').trim());
const isHoliday = holidays.includes(today);
// const loggedIn = $('Get Today Session').all().some(i => i.json.access_token);
const loggedIn = $('Verify Token').all().some(i => i.json?.data?.user_id);

const loginUrl = `https://kite.zerodha.com/connect/login?v=3&api_key=${$env.KITE_API_KEY}`;
const isFirstCall = $now.hour < 9; // the 8:45 run

const link = `<a href="${loginUrl.replace(/&/g, '&amp;')}">👉 Tap here to log in to Kite</a>`;
const text = isFirstCall
  ? `🌅 Good morning! Log in to Kite to start today's monitoring:\n${link}`
  : `⏰ Reminder: you haven't logged in to Kite yet. Monitoring is paused until you do.\n${link}`;

// const text = isFirstCall
//  ? `🌅 Good morning! Log in to Kite to start today's monitoring:\n${loginUrl}`
//  : `⏰ Reminder: you haven't logged in to Kite yet. Monitoring is paused until you do.\n${loginUrl}`;

return [{ json: {
  shouldSend: !isWeekend && !isHoliday && !loggedIn && !!cfg.chat_id,
  chatId: cfg.chat_id, text, today, isWeekend, isHoliday, loggedIn
} }];
```

#### Why it is built this way

- **Verify with Kite instead of trusting the table:** the first version treated "a row exists today" as logged in. A 5 AM login created a row whose token died at 6 AM, so the 8:45 AM link was never sent. Calling `/user/profile` catches early tokens, logouts and replaced tokens alike.
- **Both outputs of Verify Token feed Decide:** with no token or a dead token the call fails; the error path must still reach Decide so it can choose to send.
- **HTML parse mode with `&amp;`:** in the default Markdown mode, the underscore in `api_key` opened an italic entity and Telegram rejected the message ("can't parse entities"). In HTML, the URL's `&` must be escaped.
- **The reminder can't log in for you:** Zerodha requires password and TOTP on its own page; the workflow's job is only to notice and send the link.

### 3. Kite – Get Portfolio

The single gateway to Kite. Callers get one item back: either `ok: true` with every holding and position normalised plus totals, or `ok: false` with a `reason` (`weekend`, `holiday`, `not_logged_in`, `api_error`). Publish it before configuring any caller.

**Trigger:** Execute Workflow Trigger ("When Executed by Another Workflow"), Input data mode **Accept all data** (passthrough). Callers send `{ "force": true|false }`.

**Changes after the 17 Nov export:**

- None.

**Wiring** (`→` = connection; If nodes: true / false output):

```text
Start → Get Config
Get Config → Parse Config
Parse Config → Get Holidays
Get Holidays → Get Today Session
Get Today Session → Check Session
Check Session → Ready?
Ready? (true) → Get Holdings
Ready? (false) → Not Ready
Get Holdings (success) → Get Positions
Get Holdings (error output) → API Error
Get Positions (success) → Compute Portfolio
Get Positions (error output) → API Error
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| Start | Execute Workflow Trigger | When executed by another workflow; Accept all data (passthrough) | export 17 Nov |
| Get Config | Google Sheets | Get Row(s), sheet `Config`; Execute Once | export 17 Nov |
| Parse Config | Code | Code (below) | export 17 Nov |
| Get Holidays | Google Sheets | Get Row(s), sheet `Holidays`; Execute Once; Always Output Data | export 17 Nov |
| Get Today Session | Data Table | Get, table `kite_session`; where `date` = `{{ $now.toFormat('yyyy-MM-dd') }}`; Execute Once; Always Output Data | export 17 Nov |
| Check Session | Code | Code (below) | export 17 Nov |
| Ready? | If | `{{ $json.ok }}` boolean true | export 17 Nov |
| Get Holdings | HTTP Request | GET `https://api.kite.trade/portfolio/holdings`; header `X-Kite-Version` = `3`; header `Authorization` = `token {{ $env.KITE_API_KEY }}:{{ $('Check Session').first.json.accessToken }}`; On Error: Continue (using error output) | export 17 Nov |
| Get Positions | HTTP Request | GET `https://api.kite.trade/portfolio/positions`; header `X-Kite-Version` = `3`; header `Authorization` = `token {{ $env.KITE_API_KEY }}:{{ $('Check Session').first.json.accessToken }}`; On Error: Continue (using error output); Execute Once | export 17 Nov |
| Compute Portfolio | Code | Code (below) | export 17 Nov |
| API Error | Code | Code (below) | export 17 Nov |
| Not Ready | Code | Code (below) | export 17 Nov |

**Parse Config:** the shared code (Login Callback, above).

**Check Session** · export 17 Nov:

```js
// Decides whether we can call Kite right now
const input = $('Start').first().json || {};
const force = input.force === true;
const config = $('Parse Config').first().json.config;
const today = $now.toFormat('yyyy-MM-dd');

const isWeekend = $now.weekday > 5;
const holidays = $('Get Holidays').all().map(i => String(i.json.date ?? '').trim());
const isHoliday = holidays.includes(today);

// Latest login of today made after 6 AM (earlier tokens expire at ~6 AM)
const sessions = $('Get Today Session').all().map(i => i.json)
  .filter(r => r.access_token && String(r.login_time) >= `${today} 06:00:00`)
  .sort((a, b) => String(a.login_time).localeCompare(String(b.login_time)));
const session = sessions[sessions.length - 1];

let reason = null;
if (!force && isWeekend) reason = 'weekend';
else if (!force && isHoliday) reason = 'holiday';
else if (!session) reason = 'not_logged_in';

return [{ json: {
  ok: !reason, reason, force, today, config,
  accessToken: session ? session.access_token : ''
} }];
```

**Compute Portfolio** · export 17 Nov:

```js
// Normalises holdings + today's positions into one list with totals
const c = $('Check Session').first().json;
const holdings = $('Get Holdings').first().json.data || [];
const net = (($('Get Positions').first().json.data) || {}).net || [];
const r2 = n => Math.round((Number(n) || 0) * 100) / 100;

const items = [];
let totalBase = 0, totalDayPnl = 0, totalInvested = 0, totalCurrent = 0;

// Holdings: day change measured from yesterday's close
for (const h of holdings) {
  const qty = (h.quantity || 0) + (h.t1_quantity || 0);
  if (!qty) continue;
  const ltp = h.last_price || 0, prev = h.close_price || 0, avg = h.average_price || 0;
  const dayPnl = (ltp - prev) * qty;
  const invested = avg * qty, current = ltp * qty;
  totalBase += prev * qty; totalDayPnl += dayPnl;
  totalInvested += invested; totalCurrent += current;
  items.push({
    section: 'holding', symbol: h.tradingsymbol, exchange: h.exchange, product: 'CNC',
    quantity: qty, avg_price: r2(avg), last_price: r2(ltp), prev_close: r2(prev),
    day_change_pct: prev ? r2((ltp - prev) / prev * 100) : 0,
    day_pnl: r2(dayPnl),
    overall_pnl: r2(current - invested),
    overall_pnl_pct: invested ? r2((current - invested) / invested * 100) : 0
  });
}

// Today's open positions: measured from entry price
for (const p of net) {
  const qty = p.quantity || 0;
  if (!qty) continue;
  const ltp = p.last_price || 0, avg = p.average_price || 0;
  const pnl = (ltp - avg) * qty;
  const base = Math.abs(avg * qty);
  totalBase += base; totalDayPnl += pnl;
  totalInvested += base; totalCurrent += base + pnl;
  const pct = base ? r2(pnl / base * 100) : 0;
  items.push({
    section: 'position', symbol: p.tradingsymbol, exchange: p.exchange, product: p.product,
    quantity: qty, avg_price: r2(avg), last_price: r2(ltp), prev_close: r2(p.close_price),
    day_change_pct: pct, day_pnl: r2(pnl), overall_pnl: r2(pnl), overall_pnl_pct: pct
  });
}

return [{ json: {
  ok: true, reason: null, force: c.force, today: c.today, config: c.config,
  fetchedAt: $now.toFormat('HH:mm'),
  items,
  totals: {
    day_pnl: r2(totalDayPnl),
    day_change_pct: totalBase ? r2(totalDayPnl / totalBase * 100) : 0,
    invested: r2(totalInvested),
    current_value: r2(totalCurrent),
    overall_pnl: r2(totalCurrent - totalInvested),
    overall_pnl_pct: totalInvested ? r2((totalCurrent - totalInvested) / totalInvested * 100) : 0
  }
} }];
```

**API Error** · export 17 Nov:

```js
// Kite returned an error (e.g. expired token)
const c = $('Check Session').first().json;
const raw = $input.first().json;
const e = raw.error || raw;
const msg = (e && (e.message || e.description)) || 'Unknown Kite API error';
return [{ json: { ok: false, reason: 'api_error', message: String(msg).slice(0, 300),
  force: c.force, today: c.today, config: c.config } }];
```

**Not Ready** · export 17 Nov:

```js
// Return the reason without the token
const c = $input.first().json;
return [{ json: { ok: false, reason: c.reason, force: c.force, today: c.today, config: c.config } }];
```

#### Why it is built this way

- **Holdings exclude today's buys:** Zerodha moves delivery buys into holdings only the next day (T+1), so today's buys come from `positions.net` and are measured from entry price, not yesterday's close.
- **`quantity + t1_quantity`:** stocks bought yesterday are still settling and sit in `t1_quantity`; ignoring it understated holdings.
- **The free Personal plan returns live `last_price` and `close_price` in holdings,** which is what makes intraday alerts possible without the paid data plan (verified in market hours).
- **The token never leaves this workflow:** Not Ready and API Error strip it; Compute Portfolio doesn't include it.
- **Execute Once on whole-tab reads:** without it, Get Holidays would run once per Config row.

### 4. Kite – Intraday Monitor

Checks the portfolio every 30 minutes in market hours and sends escalation-only alerts: each threshold fires once, and a deeper fall fires the next level.

**Trigger:** Schedule Trigger, cron `*/15 9-15 * * 1-5`. It wakes every 15 minutes and the code decides whether this slot is due, so the interval can change from the Config sheet (a cron can't read a sheet).

**Changes after the 17 Nov export:**

- v0.7: **Log Alerts Entry** and **Log Alerts** log each alert message in the engine's journal through Kite – Journal Log.

**Wiring** (`→` = connection; If nodes: true / false output):

```text
Every 15 Minutes → Prepare
Prepare → Get Portfolio
Get Portfolio → Evaluate Alerts
Evaluate Alerts → Has Alerts?
Has Alerts? (true) → Send Alerts
Send Alerts → Log Alerts Entry  (v0.7)
Log Alerts Entry → Log Alerts  (v0.7)
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| Every 15 Minutes | Schedule Trigger | Cron `*/15 9-15 * * 1-5` | export 17 Nov |
| Prepare | Code | Code (below) | export 17 Nov |
| Get Portfolio | Execute Workflow | Workflow **Kite – Get Portfolio** | export 17 Nov |
| Evaluate Alerts | Code | Code (below) | export 17 Nov |
| Has Alerts? | If | `{{ $json.send }}` boolean true | export 17 Nov |
| Send Alerts | Telegram | Send Message; chat ID `{{ $json.chatId }}`; text `{{ $json.text }}`; parse mode HTML; attribution off; link preview off; On Error: Continue | export 17 Nov |
| Log Alerts Entry | Code | Code (below) | v0.7 |
| Log Alerts | Execute Workflow | Workflow **Kite – Journal Log**; Wait For Sub-Workflow Completion off | v0.7 |

**Prepare** · export 17 Nov:

```js
// Manual test runs bypass the weekend/holiday/market-hours checks
return [{ json: { force: ['test', 'manual'].includes($execution.mode) } }];
```

**Evaluate Alerts** · export 17 Nov:

```js
// Checks thresholds (HTML parse mode) and decides which alerts to send (escalation-only)
const p = $('Get Portfolio').first().json;
const cfg = p.config || {};
const isTest = ['test', 'manual'].includes($execution.mode);
const state = $getWorkflowStaticData('global');   // persists between scheduled runs
state.alerts = state.alerts || {};
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const out = (send, text, info = {}) => [{ json: { send, text, chatId: cfg.chat_id, ...info } }];

// Not logged in / weekend / holiday -> stay quiet (login reminders handle it)
if (!p.ok) {
  if (p.reason === 'api_error' && state.apiErrorDate !== p.today) {
    state.apiErrorDate = p.today; // warn once per day
    return out(true, `⚠️ <b>Intraday monitor</b> could not reach Kite: ${esc(p.message)}\nTry logging in again.`, { reason: p.reason });
  }
  return out(false, '', { reason: p.reason });
}

// Time gate: 9:15–15:30, every N minutes from the Config sheet
const mins = $now.hour * 60 + $now.minute;
const slot = Math.round(mins / 15) * 15;
const start = 9 * 60 + 15, end = 15 * 60 + 30;
const interval = Math.max(15, parseInt(cfg.intraday_interval_min, 10) || 30);
if (!isTest) {
  if (slot < start || slot > end) return out(false, '', { reason: 'outside_market_hours' });
  if ((slot - start) % interval !== 0) return out(false, '', { reason: 'not_due', slot });
}

// Thresholds from the Config sheet (with defaults)
const steps = (s, d) => String(s || d).split(',').map(x => parseFloat(x)).filter(x => x > 0).sort((a, b) => a - b);
const stockSteps = steps(cfg.stock_drop_steps, '5,10,15');
const portSteps = steps(cfg.portfolio_drop_steps, '3,6');
const buySteps = steps(cfg.buy_price_drop_steps, '20');
const crossed = (drop, st) => st.filter(s => drop >= s).pop() || 0;

// Daily alert levels reset each new day
if (state.date !== p.today) {
  for (const k of Object.keys(state.alerts)) if (k.startsWith('day|')) delete state.alerts[k];
  state.date = p.today;
}

const money = n => (n < 0 ? '-' : '+') + '₹' + Math.abs(Math.round(n)).toLocaleString('en-IN');
const price = n => Number(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const abs2 = n => Math.abs(n).toFixed(2);

const lines = [];
const check = (key, drop, st, message) => {
  const lvl = crossed(drop, st);
  if (lvl > (state.alerts[key] || 0)) { state.alerts[key] = lvl; lines.push(message(lvl)); }
};

const t = p.totals;
check('day|PORTFOLIO', -t.day_change_pct, portSteps,
  lvl => `🚨 <b>Portfolio</b> down ${abs2(t.day_change_pct)}% today (${money(t.day_pnl)}) — crossed -${lvl}%`);

for (const i of p.items) {
  if (i.section === 'holding') {
    check(`day|H|${i.symbol}`, -i.day_change_pct, stockSteps,
      lvl => `🔻 <b>${esc(i.symbol)}</b> down ${abs2(i.day_change_pct)}% today at ₹${price(i.last_price)} (${money(i.day_pnl)}) — crossed -${lvl}%`);

    const buyKey = `buy|${i.symbol}`;
    const buyDrop = -i.overall_pnl_pct;
    if (buySteps.length && buyDrop < buySteps[0]) delete state.alerts[buyKey]; // recovered: re-arm
    else check(buyKey, buyDrop, buySteps,
      lvl => `📉 <b>${esc(i.symbol)}</b> is ${abs2(i.overall_pnl_pct)}% below your buy price (avg ₹${price(i.avg_price)} → ₹${price(i.last_price)}) — crossed -${lvl}%`);
  } else {
    check(`day|P|${i.symbol}|${i.product}`, -i.day_change_pct, stockSteps,
      lvl => `🔻 <b>${esc(i.symbol)}</b> (today's position, ${esc(i.product)}) down ${abs2(i.day_change_pct)}% since entry at ₹${price(i.last_price)} (${money(i.day_pnl)}) — crossed -${lvl}%`);
  }
}

if (!lines.length) return out(false, '', { reason: 'no_new_alerts', checkedAt: p.fetchedAt, alertState: state.alerts });
const text = [`⚠️ <b>Kite alerts</b> · ${$now.toFormat('h:mm a | d LLL yyyy')}`, ...lines].join('\n\n');
return out(true, text, { checkedAt: p.fetchedAt, alertState: state.alerts });
```

**Log Alerts Entry** · v0.7:

```js
// What was sent (the HTML we built, so links keep their addresses: decision 6A-3)
const sent = $('Evaluate Alerts').all();
return $input.all().map((it, i) => ({ json: { text: sent[i]?.json.text ?? '', workflow: 'intraday_monitor', chatId: sent[i]?.json.chatId } }));
```

#### Why it is built this way

- **Escalation memory in workflow static data:** simpler than extra Data Table nodes, survives restarts, and is only needed here. It persists only for scheduled runs, so manual tests always alert, which is convenient for testing.
- **Today's positions skip the buy-price alert:** their day move is already measured from entry, so a second alert would repeat the same number.
- **The portfolio drop includes positions at entry value,** so a bad intraday buy counts toward the portfolio alert.
- **Slots, not exact minutes:** `Math.round(mins / 15) * 15` absorbs schedule jitter (a run at 10:15:02 still counts as the 10:15 slot).
- **API errors warn once a day:** a dead token would otherwise produce a warning every 30 minutes.
- **Rejected: instance-wide concurrency 1 plus a Wait node.** It would have spaced bursts but blocked every other workflow; bursts are instead absorbed by escalation-only alerts and the LLM chain.

### 5. Kite – Stock Research

The shared research engine: searches news per stock, has an AI model chain summarise it, builds the Telegram messages and sends them. One workflow serves three callers in two modes.

**Trigger:** Execute Workflow Trigger, Accept all data. **Input contract** (one item, or one item per stock for fall mode):

```json
{
  "mode": "fall | digest",
  "style": "holdings | watchlist | single",
  "chatId": "<CHAT_ID>",
  "footer": "optional last line",
  "stocks": [{ "symbol": "ASIANPAINT", "name": "Asian Paints Ltd", "price": "85.4", "day_pct": "-1.2", "week_pct": "-4.2",
               "month_pct": "-6.1", "from_high_pct": "-18.3", "overall_pnl_pct": "12.1" }]
}
```

Fall-mode items from Pick Research Stocks are flat (`symbol`, `name`, `section`, `day_change_pct`, `chatId`) with no `mode`, which defaults to fall. Several requests in one call produce one digest per style, in order.

```mermaid
flowchart LR
  A[Start] --> B[Expand Stocks] --> C[Tavily Search] --> D[Prepare Articles] --> E[Get LLM Chain] --> F[LLM Router] --> G[Build Messages] --> H[Send Messages]
```

v0.8 adds the style `archive`: the Weekly Synthesis news search sends stocks with `style: 'archive'`; their articles are archived and **no message is sent**. An earlier example also had a `market` field; it is left out here because the 17 Nov export's Expand Stocks does not pass one.

**Changes after the 17 Nov export:**

- v0.7: **Log Messages Entry** / **Log Messages** log each research message; **Build Archive** / **Archive Articles** send every article the run used to `POST /journal/articles` (the engine downloads each in full).
- v0.7 (after v0.7.1, answer 7 b): **Archive Failed?** / **Warn Archive Failed** warn in Telegram when the archive call fails.
- v0.8: **Build Messages** replaced (two new lines at the top: an archive-only run returns no messages).
- v0.10.0: **Build Messages** replaced again: it also renders the `core` style as "🏛 CORE DIGEST" (last 14 days, the full performance line, collapsible news, no P&L table).

**Wiring** (`→` = connection; If nodes: true / false output):

```text
Start → Expand Stocks
Expand Stocks → Tavily Search
Tavily Search → Prepare Articles
Prepare Articles → Get LLM Chain
Build Messages → Send Messages
Get LLM Chain → LLM Router
LLM Router → Build Messages
Send Messages → Log Messages Entry  (v0.7)
Log Messages Entry → Log Messages  (v0.7)
LLM Router → Build Archive  (v0.7; an extra line, LLM Router → Build Messages stays)
Build Archive → Archive Articles  (v0.7)
Archive Articles → Archive Failed?  (v0.7, DF-4)
Archive Failed? (true) → Warn Archive Failed  (v0.7, DF-4)
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| Start | Execute Workflow Trigger | When executed by another workflow; Accept all data (passthrough) | export 17 Nov |
| Expand Stocks | Code | Code (below) | export 17 Nov |
| Tavily Search | HTTP Request | POST `https://api.tavily.com/search`; credential: httpHeaderAuth (Tavily header auth); body (JSON) `{{ JSON.stringify($json.tavilyBody) }}`; On Error: Continue | export 17 Nov |
| Prepare Articles | Code | Code (below) | export 17 Nov |
| Build Messages | Code | Code (below) | (v0.10.0) (`n8n/v0.10/paste/build-messages.js`) |
| Send Messages | Telegram | Send Message; chat ID `{{ $json.chatId }}`; text `{{ $json.text }}`; parse mode HTML; attribution off; link preview off; On Error: Continue | export 17 Nov |
| Get LLM Chain | Google Sheets | Get Row(s), sheet `LLM Chain`; Execute Once; Always Output Data | export 17 Nov |
| LLM Router | Code | Code (below) | export 17 Nov |
| Log Messages Entry | Code | Code (below) | v0.7 |
| Log Messages | Execute Workflow | Workflow **Kite – Journal Log**; Wait For Sub-Workflow Completion off | v0.7 |
| Build Archive | Code | Code (below) | v0.7 |
| Archive Articles | HTTP Request | POST `http://risk-engine:8000/journal/articles`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ JSON.stringify($json) }}`; timeout 60 s; On Error: Continue; Retry On Fail, Max Tries 2, Wait 5000 ms | v0.7 |
| Archive Failed? | If | `{{ $json.ok !== true && $json.reason !== 'disabled' }}` boolean true | v0.7 (after v0.7.1) |
| Warn Archive Failed | Telegram | Send Message; chat ID `{{ $('Build Messages').first.json.chatId }}`; text `{{ '⚠️ <b>Article archive failed</b> (' + $now.setZone('Asia/Kolkata').toFormat('d LLL HH:mm') + '): ' + ($json.saved_for_replay ? 'the engine kept the articles and brings them back at the next stop check.' : 'the articles from this research run were not archived (the research message itself was sent).') + '\nError: ' + String(($json.error && ($json.error.message \|\| $json.error)) \|\| $json.message \|\| 'unknown').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').slice(0, 300) }}`; parse mode HTML; attribution off; link preview off | v0.7 (after v0.7.1) |

**Expand Stocks** · export 17 Nov:

```js
// Turns the caller's input into one item per stock, with a mode-specific Tavily search
// Accepts either one item per stock, or one item like { mode, style, chatId, stocks: [...] }
const flat = [];
for (const it of $input.all().map(i => i.json)) {
  if (Array.isArray(it.stocks)) {
    for (const s of it.stocks) flat.push({ ...s, mode: it.mode, style: it.style, chatId: it.chatId, footer: it.footer });
  } else {
    flat.push(it);
  }
}

return flat.filter(s => String(s.symbol ?? '').trim()).map(s => {
  const mode = s.mode === 'digest' ? 'digest' : 'fall';
  const rawName = String(s.name ?? '').trim();
  const name = /^(loading|#n\/a)/i.test(rawName) ? '' : rawName;   // ignore unfinished GOOGLEFINANCE values
  const subject = name || `${String(s.symbol).trim()} NSE`;
  const query = mode === 'fall' ? `${subject} share price fall today` : `${subject} stock news`;
  return { json: {
    ...s,
    symbol: String(s.symbol).trim(),
    name,
    mode,
    style: s.style || (mode === 'digest' ? 'holdings' : 'fall'),
    tavilyBody: {
      query,
      topic: 'news',
      time_range: mode === 'fall' ? 'week' : 'month',   // digest keeps only the last 14 days later
      search_depth: 'advanced',
      max_results: mode === 'fall' ? 5 : 8,
      include_raw_content: 'text'
    }
  } };
});
```

**Prepare Articles** · export 17 Nov:

```js
// Matches Tavily results to stocks, filters/trims articles and builds the AI prompt
const stocks = $('Expand Stocks').all();
const now = Date.now();
const DAY = 24 * 60 * 60 * 1000;
const trimWords = (s, n) => {
  const w = String(s ?? '').replace(/\s+/g, ' ').trim().split(' ').filter(Boolean);
  return w.length > n ? w.slice(0, n).join(' ') + ' …' : w.join(' ');
};
const dateLabel = d => d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata' });
const fmtPct = v => {
  const n = parseFloat(String(v ?? '').replace(/[%,\s]/g, ''));
  return isNaN(n) ? null : (n > 0 ? '+' : '') + n.toFixed(1) + '%';
};

return $input.all().map((it, idx) => {
  const s = stocks[idx].json;
  const digest = s.mode === 'digest';
  const results = Array.isArray(it.json.results) ? it.json.results : [];

  const sources = [];
  for (const r of results) {
    if (!r.url) continue;
    const d = r.published_date ? new Date(r.published_date) : null;
    const dated = d && !isNaN(d.getTime());
    if (digest && dated && now - d.getTime() > 14 * DAY) continue;  // digest: last 14 days only
    const text = trimWords(r.raw_content || r.content, digest ? 350 : 500);
    if (!text) continue;
    sources.push({ title: String(r.title || r.url).trim(), url: r.url, date: dated ? dateLabel(d) : '', text });
    if (sources.length >= (digest ? 6 : 5)) break;
  }

  const articles = sources.length
    ? sources.map((a, n) => `[${n + 1}] ${a.title} (${a.date || 'no date'})\n${a.text}`).join('\n\n')
    : 'NO ARTICLES FOUND';
  const label = `${s.symbol}${s.name ? ' (' + s.name + ')' : ''}`;
  const sourcesRule = 'On the very last line, write SOURCES: followed by the numbers of the articles you actually used, for example SOURCES: 1,3. If you used none, write SOURCES: none.';

  let prompt;
  if (!digest) {
    prompt = [
      `Stock: ${label}`,
      `Move: ${s.day_change_pct}% ${s.section === 'position' ? 'since entry today' : 'today'}`,
      '', 'Recent news articles (numbered):', articles, '',
      'Using ONLY these articles, write a combined 3-5 line explanation of what most likely caused this fall. Prefer the most recent articles and ignore any that are not about this company or this move. Say if it looks like a broader market or sector decline rather than company-specific news. If none of the articles explain the move, write exactly: "No clear news found for this move." Do not give buy or sell advice. Plain text only, no markdown, no article numbers in the text.',
      '', sourcesRule
    ].join('\n');
  } else {
    const perf = [['1W', s.week_pct], ['1M', s.month_pct]].map(([k, v]) => fmtPct(v) ? `${k} ${fmtPct(v)}` : '').filter(Boolean).join(', ');
    prompt = [
      `Stock: ${label}`,
      perf ? `Recent price performance: ${perf}` : '',
      '', 'News articles from the last 2 weeks (numbered):', articles, '',
      'Using ONLY these articles, write a 3-5 line summary of the most important recent developments for this stock. Cover company news first (results, orders, deals, management, regulatory), then any sector or market context that affects it. Mention dates where they matter. Ignore articles that are not about this company, its sector, or its market. If nothing relevant was found, write exactly: "No significant news in the last 2 weeks." Do not give buy or sell advice. Plain text only, no markdown, no article numbers in the text.',
      '', sourcesRule
    ].filter(l => l !== '').join('\n').replace('(numbered):\n', '(numbered):\n');
  }

  return { json: { ...s, sources: sources.map(({ text, ...rest }) => rest), prompt } };
});
```

**Build Messages** · (v0.10.0) (`n8n/v0.10/paste/build-messages.js`; replaces the v0.8 code):

```js
// Builds the Telegram messages: one per stock (fall) or a combined digest (holdings / watchlist / single)
const prepared = $('Prepare Articles').all();
// v0.8: archive-only runs (the weekly synthesis news search) archive their articles but send no message
if (prepared.length && prepared.every(p => p.json.style === 'archive')) return [];
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const attr = s => esc(s).replace(/"/g, '&quot;');
const num = v => { const n = parseFloat(String(v ?? '').replace(/[₹%,\s]/g, '')); return isNaN(n) ? null : n; };
const pct1 = v => { const n = num(v); return n === null ? '–' : (n > 0 ? '+' : '') + n.toFixed(1); };
const pct = v => { const n = num(v); return n === null ? '–' : (n > 0 ? '+' : '') + n.toFixed(1) + '%'; };
const pad = (s, w, right) => { s = String(s); if (s.length > w) s = s.slice(0, w); return right ? s.padStart(w) : s.padEnd(w); };
const stamp = $now.toFormat('d LLL yyyy');

// Read each AI reply: summary text + which sources it used
const stocks = $input.all().map((it, idx) => {
  const s = prepared[idx].json;
  const aiFailed = typeof it.json.text !== 'string';
  let summary = aiFailed ? '' : it.json.text.trim();
  let used = null;
  const m = summary.match(/SOURCES:\s*([^\n]*)\s*$/i);
  if (m) { summary = summary.slice(0, m.index).trim(); used = (m[1].match(/\d+/g) || []).map(Number); }

  const all = (s.sources || []).map((src, n) => ({ ...src, n: n + 1 }));
  let list = all, heading = '<i>Sources used:</i>';
  if (aiFailed) {
    summary = all.length ? '⚠️ AI summary unavailable right now. Articles found:' : '⚠️ AI summary unavailable right now.';
    heading = '';
  } else if (used && used.length) {
    const picked = all.filter(x => used.includes(x.n));
    if (picked.length) list = picked;
  } else if (used) {
    heading = s.mode === 'digest' ? '<i>Articles checked:</i>' : '<i>Articles checked (none clearly explained the move):</i>';
  }
  if (!summary) summary = s.mode === 'digest' ? 'No significant news in the last 2 weeks.' : 'No clear news found for this move.';
  const links = list.map((x, k) => `${k + 1}. <a href="${attr(x.url)}">${esc(x.title)}</a> · ${x.date ? esc(x.date) : '<i>no date</i>'}`);
  return { ...s, summary, heading, links, model: typeof it.json.model === 'string' ? it.json.model : '' };
});
if (!stocks.length) return [];

const first = stocks[0];
const chatId = first.chatId;

// ---------- Fall mode: one message per stock (EOD research) ----------
if (first.mode !== 'digest') {
  return stocks.map(s => {
    const lines = [
      `🔎 <b>${esc(s.symbol)}</b>${s.name ? ' (' + esc(s.name) + ')' : ''}: ${s.day_change_pct}% ${s.section === 'position' ? 'since entry' : 'today'}`,
      '', esc(s.summary)
    ];
    if (s.links.length) { lines.push(''); if (s.heading) lines.push(s.heading); lines.push(...s.links); }
    else lines.push('', 'No recent news articles found.');
    if (s.model) lines.push('', `<i>via ${esc(s.model)}</i>`);
    return { json: { chatId: s.chatId, text: lines.join('\n') } };
  });
}

// ---------- Digest mode ----------
// One digest per style (holdings / core / watchlist / single), in the order they arrive,
// so a single call can safely produce several separate digests.
const groups = [];
for (const s of stocks) {
  let g = groups.find(x => x.style === s.style);
  if (!g) { g = { style: s.style, stocks: [] }; groups.push(g); }
  g.stocks.push(s);
}

const LIMIT = 3800;
const output = [];

// One stock card: title, performance line, 52-week-high line, then news
// fields: which performance values to show; collapsed: news in a tap-to-expand block
const card = (s, fields, collapsed) => {
  const price = num(s.price);
  const labels = { day: ['Day', s.day_pct], week: ['1W', s.week_pct], month: ['1M', s.month_pct] };
  const perf = [price !== null ? `₹${price.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : '',
    ...fields.map(f => num(labels[f][1]) !== null ? `${labels[f][0]} ${pct(labels[f][1])}` : '')].filter(Boolean).join(' · ');
  const fromHigh = num(s.from_high_pct);
  const b = [`▸ <b>${esc(s.symbol)}</b>${s.name ? ' · ' + esc(s.name) : ''}`];
  if (perf) b.push(perf);
  if (fromHigh !== null) b.push(fromHigh < 0 ? `📍 ${Math.abs(fromHigh).toFixed(1)}% below 52-week high` : '📍 at its 52-week high');
  const news = [esc(s.summary)];
  if (s.links.length) { news.push(''); if (s.heading) news.push(s.heading); news.push(...s.links); }
  b.push(collapsed ? `<blockquote expandable>${news.join('\n')}</blockquote>` : news.join('\n'));
  return b.join('\n');
};

for (const g of groups) {
  const style = g.style;
  const list = g.stocks;
  const blocks = [];
  let header;

  if (style === 'holdings') {
    // Table at the top (returns + your P&L), then collapsible cards (price, day, 52-week high)
    header = `💼 <b>HOLDINGS DIGEST</b> · ${stamp}\n<i>Last 14 days</i>`;
    const head = pad('STOCK', 10) + pad('1W%', 7, true) + pad('1M%', 7, true) + pad('ALL%', 8, true);
    const rows = list.map(s => pad(s.symbol, 10) + pad(pct1(s.week_pct), 7, true) + pad(pct1(s.month_pct), 7, true) + pad(pct1(s.overall_pnl_pct), 8, true));
    blocks.push(`<pre>${esc([head, '-'.repeat(32), ...rows].join('\n'))}</pre>`);
    for (const s of list) blocks.push(card(s, ['day'], true));
  } else if (style === 'core') {
    // v0.10.0: your core portfolio (outside Zerodha): no P&L table, full performance line, collapsible news
    header = `🏛 <b>CORE DIGEST</b> · ${stamp}\n<i>Last 14 days</i>`;
    for (const s of list) blocks.push(card(s, ['day', 'week', 'month'], true));
  } else if (style === 'single') {
    // One stock via /news SYMBOL: full performance line, news shown open
    header = `📰 <b>STOCK NEWS</b> · ${stamp}\n<i>Last 14 days</i>`;
    for (const s of list) blocks.push(card(s, ['day', 'week', 'month'], false));
  } else {
    // Watchlist: no table, full performance line on each card, collapsible news
    header = `👀 <b>WATCHLIST DIGEST</b> · ${stamp}\n<i>Last 14 days</i>`;
    for (const s of list) blocks.push(card(s, ['day', 'week', 'month'], true));
  }
  if (list[0].footer) blocks.push(`<i>${esc(list[0].footer)}</i>`);
  // Which models wrote the summaries, e.g. "Summaries by groq/model-a (4), gemini/model-b (1)"
  const counts = {};
  for (const s of list) if (s.model) counts[s.model] = (counts[s.model] || 0) + 1;
  const credit = Object.entries(counts).map(([m, n]) => `${m} (${n})`).join(', ');
  if (credit) blocks.push(`<i>Summaries by ${esc(credit)}</i>`);

  // Split into Telegram-sized parts, only between blocks
  const parts = [];
  let cur = [];
  for (const b of blocks) {
    if (cur.length && [header, ...cur, b].join('\n\n').length > LIMIT) { parts.push(cur); cur = []; }
    cur.push(b);
  }
  if (cur.length) parts.push(cur);
  parts.forEach((p, i) => {
    const h = parts.length > 1 ? `${header} · <i>part ${i + 1}/${parts.length}</i>` : header;
    output.push({ json: { chatId: list[0].chatId || chatId, text: [h, ...p].join('\n\n') } });
  });
}
return output;
```

**LLM Router** · export 17 Nov:

```js
// LLM Router: tries each model from the "LLM Chain" sheet, in order, until one answers.
// Keys come from .env: GROQ_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY, MISTRAL_API_KEY, CEREBRAS_API_KEY
const ENDPOINTS = {
  groq:       { url: 'https://api.groq.com/openai/v1/chat/completions', key: 'GROQ_API_KEY' },
  gemini:     { url: 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', key: 'GEMINI_API_KEY' },
  openrouter: { url: 'https://openrouter.ai/api/v1/chat/completions', key: 'OPENROUTER_API_KEY' },
  mistral:    { url: 'https://api.mistral.ai/v1/chat/completions', key: 'MISTRAL_API_KEY' },
  cerebras:   { url: 'https://api.cerebras.ai/v1/chat/completions', key: 'CEREBRAS_API_KEY' }
};

// The chain: enabled rows, sorted by "order", only providers that have a key in .env
const chain = $('Get LLM Chain').all().map(i => i.json)
  .filter(r => String(r.provider ?? '').trim() && String(r.model ?? '').trim())
  .filter(r => !/^(no|false|0)$/i.test(String(r.enabled ?? 'yes').trim()))
  .sort((a, b) => {
  const ord = r => { const n = parseFloat(r.order); return Number.isFinite(n) ? n : 999; };
  return ord(a) - ord(b);
  })
  .map(r => {
    // Optional per-model settings from the "options" column, e.g. {"reasoning_effort":"low"}
    let options = {};
    try { options = String(r.options ?? '').trim() ? JSON.parse(String(r.options)) : {}; } catch (e) { options = {}; }
    return { provider: String(r.provider).trim().toLowerCase(), model: String(r.model).trim(),
             maxTokens: parseInt(r.max_tokens, 10) || 1500, options };
  })
  .filter(m => ENDPOINTS[m.provider] && $env[ENDPOINTS[m.provider].key]);

// Daily quota, bad key or wrong model name: skip that model for the rest of this run
const isQuota = msg => /quota|per day|per-day|daily|tokens per day|requests per day|\bTPD\b|\bRPD\b|exceeded your current|insufficient|credits/i.test(msg);
const exhausted = new Set();

const results = [];
for (const item of $('Prepare Articles').all()) {
  const prompt = item.json.prompt;
  let answer = null, used = null;
  const tried = [];

  for (const m of chain) {
    const id = `${m.provider}/${m.model}`;
    if (exhausted.has(id)) continue;
    try {
      const res = await this.helpers.httpRequest({
        method: 'POST',
        url: ENDPOINTS[m.provider].url,
        headers: { Authorization: `Bearer ${$env[ENDPOINTS[m.provider].key]}`, 'Content-Type': 'application/json' },
        body: { model: m.model, messages: [{ role: 'user', content: prompt }], temperature: 0.3, max_tokens: m.maxTokens, ...m.options },
        json: true,
        timeout: 45000
      });
      // Some reasoning models put their thinking in <think>…</think>; keep only the answer
      const text = String(res?.choices?.[0]?.message?.content ?? '').replace(/<think>[\s\S]*?<\/think>/gi, '');
      if (text.trim()) { answer = text.trim(); used = id; break; }
      tried.push(`${id}: empty reply`);
    } catch (e) {
      const status = String(e?.httpCode || e?.response?.status || e?.statusCode || '');
      const msg = String(e?.description || e?.message || e).slice(0, 200);
      tried.push(`${id}: ${status} ${msg}`.trim());
      if (['401', '403', '404'].includes(status) || isQuota(msg)) exhausted.add(id);  // bad key, wrong model name, or daily quota
      // anything else (per-minute 429, timeout, 5xx): try the next model, keep this one for later stocks
    }
  }

  results.push({ json: answer
    ? { text: answer, model: used, tried }
    : { error: chain.length ? 'All models failed' : 'No usable models: check the LLM Chain tab and API keys', tried } });
}
return results;
```

**Log Messages Entry** · v0.7:

```js
// What was sent (the HTML we built, so links keep their addresses: decision 6A-3)
const sent = $('Build Messages').all();
return $input.all().map((it, i) => ({ json: { text: sent[i]?.json.text ?? '', workflow: 'stock_research', chatId: sent[i]?.json.chatId } }));
```

**Build Archive** · v0.7:

```js
// Every article this run used goes to the engine's archive; the engine downloads each one in full (decisions 6A-7, 6A-8)
const prepared = $('Prepare Articles').all();
const rows = [];
$input.all().forEach((it, idx) => {
  const s = prepared[idx]?.json || {};
  const summary = typeof it.json.text === 'string' ? it.json.text.replace(/SOURCES:[^\n]*\s*$/i, '').trim() : '';
  for (const src of (s.sources || [])) {
    let site = '';
    try { site = new URL(src.url).hostname.replace(/^www\./, ''); } catch (e) { site = ''; }
    rows.push({ symbol: s.symbol, url: src.url, title: src.title, site, summary,
                model: typeof it.json.model === 'string' ? it.json.model : '', mode: s.style || s.mode || '', run_id: String($execution.id) });
  }
});
return [{ json: { articles: rows } }];
```

#### Why it is built this way

- **Tavily instead of RSS or scraping:** Google News RSS returns redirect links that n8n can't follow to the article; Indian news sites block plain HTTP scrapers. Tavily returns cleaned article text in one call.
- **Trimmed to about 350 to 500 words per article:** the cause of a move is near the top, and full articles would exceed Groq's 8K tokens per minute.
- **The AI states `SOURCES:` on its last line,** so only articles it actually used are listed.
- **A Code-node router instead of n8n's LLM nodes:** n8n's built-in fallback supports one backup model; the router supports any number, configured from the sheet. Code nodes can't read n8n credentials, so keys come from `$env`.
- **Reasoning models get `reasoning_effort: low` and a higher `max_tokens`:** their thinking counts against the output limit; at 600 tokens some returned empty answers.
- **Order 0 sorts first:** the first router version used `parseFloat(order) || 999`, which treated 0 as missing and sent order-0 rows to the end.
- **Grouping by style:** one call may carry holdings and watchlist requests together; building a digest per style prevents watchlist stocks merging into the holdings digest (the duplicate-digest bug).
- **Splitting at 3,800 characters, between cards only:** Telegram's limit is 4,096 characters including collapsed text; splitting mid-card would break the HTML.
- **Blank or "Loading…" names are ignored,** so an unfinished GOOGLEFINANCE value never becomes a search query.
- **Archive Articles carries on if the engine does not answer** (On Error: Continue, 2 tries): research messages are never held up by the archive. A failure gets one Telegram warning per run (no daily limit; approved 20 Nov).
- **Archive-only runs (v0.8):** the weekly synthesis needs fresh articles for stocks the archive lacks, not another digest message.

### 6. Kite – EOD Report

The end-of-day workhorse (3:45 PM). After one Get Portfolio call it sends the report, then runs four independent branches from Send Report: history logging with the multi-day check, fall research, and the two-step stock list sync.

**Trigger:** Schedule Trigger named `EOD Schedule`, cron `45 15 * * 1-5`.

**Changes after the 17 Nov export:**

- v0.7: three logging pairs (**Log Report**, **Log Skip Notice**, **Log Multi-day Alert**, each with its Entry node) log the messages through Kite – Journal Log.
- v0.10.0: **Find Status Changes** replaced: rows with status `core` or stock_type `core` are skipped, so a core stock is never set to `held` or `sold`.

**Wiring** (`→` = connection; If nodes: true / false output):

```text
EOD Schedule → Prepare
Prepare → Get Portfolio
Get Portfolio → Report Ready?
Report Ready? (true) → Build Report
Report Ready? (false) → Skip Notice
Build Report → Send Report
Send Report → Build Log Rows
Send Report → Get Stock Names
Send Report → Get Stock List
Build Log Rows → Append EOD Log
Skip Notice → Notify Skip?
Notify Skip? (true) → Send Skip Notice
Append EOD Log → Get EOD Log
Get EOD Log → Multi-day Check
Multi-day Check → Has Multi-day Drops?
Has Multi-day Drops? (true) → Send Multi-day Alert
Get Stock Names → Pick Research Stocks
Pick Research Stocks → Run Stock Research
Get Stock List → Find Status Changes
Get Stock List → Find New Stocks
Find Status Changes → Update Stock Status
Find New Stocks → Append New Stocks
Send Report → Log Report Entry  (v0.7)
Log Report Entry → Log Report  (v0.7)
Send Skip Notice → Log Skip Entry  (v0.7)
Log Skip Entry → Log Skip Notice  (v0.7)
Send Multi-day Alert → Log Multi-day Entry  (v0.7)
Log Multi-day Entry → Log Multi-day Alert  (v0.7)
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| EOD Schedule | Schedule Trigger | Cron `45 15 * * 1-5` | export 17 Nov |
| Prepare | Code | Code (below) | export 17 Nov |
| Get Portfolio | Execute Workflow | Workflow **Kite – Get Portfolio** | export 17 Nov |
| Report Ready? | If | `{{ $json.ok }}` boolean true | export 17 Nov |
| Build Report | Code | Code (below) | export 17 Nov |
| Send Report | Telegram | Send Message; chat ID `{{ $json.chatId }}`; text `{{ $json.text }}`; parse mode HTML; attribution off; link preview off; On Error: Continue | export 17 Nov |
| Build Log Rows | Code | Code (below) | export 17 Nov |
| Append EOD Log | Google Sheets | Append Row, sheet `EOD Log`; columns: `date` = `{{ $json.date }}`, `symbol` = `{{ $json.symbol }}`, `exchange` = `{{ $json.exchange }}`, `section` = `{{ $json.section }}`, `quantity` = `{{ $json.quantity }}` (v0.10.1; `{{ $json.section }}` before, P18), `avg_price` = `{{ $json.avg_price }}`, `close_price` = `{{ $json.close_price }}`, `day_change_pct` = `{{ $json.day_change_pct }}`, `day_pnl` = `{{ $json.day_pnl }}`, `overall_pnl_pct` = `{{ $json.overall_pnl_pct }}` | export 17 Nov |
| Skip Notice | Code | Code (below) | export 17 Nov |
| Notify Skip? | If | `{{ $json.send }}` boolean true | export 17 Nov |
| Send Skip Notice | Telegram | Send Message; chat ID `{{ $json.chatId }}`; text `{{ $json.text }}`; parse mode HTML; attribution off; link preview off; On Error: Continue | export 17 Nov |
| Get EOD Log | Google Sheets | Get Row(s), sheet `EOD Log`; Execute Once | export 17 Nov |
| Multi-day Check | Code | Code (below) | export 17 Nov |
| Has Multi-day Drops? | If | `{{ $json.send }}` boolean true | export 17 Nov |
| Send Multi-day Alert | Telegram | Send Message; chat ID `{{ $json.chatId }}`; text `{{ $json.text }}`; parse mode HTML; attribution off; link preview off; On Error: Continue | export 17 Nov |
| Get Stock Names | Google Sheets | Get Row(s), sheet `Stock Names`; Execute Once; Always Output Data | export 17 Nov |
| Pick Research Stocks | Code | Code (below) | export 17 Nov |
| Get Stock List | Google Sheets | Get Row(s), sheet `Stock Names`; Execute Once; Always Output Data | export 17 Nov |
| Find Status Changes | Code | Code (below) | (v0.10.0) (`n8n/v0.10/paste/find-status-changes.js`) |
| Update Stock Status | Google Sheets | Update Row, sheet `Stock Names`; map automatically, match on `symbol`; cell format USER_ENTERED; Always Output Data | export 17 Nov |
| Find New Stocks | Code | Code (below) | export 17 Nov |
| Append New Stocks | Google Sheets | Append Row, sheet `Stock Names`; map automatically, match on `symbol`; cell format USER_ENTERED; Always Output Data | export 17 Nov |
| Run Stock Research | Execute Workflow | Workflow **Kite – Stock Research** | export 17 Nov |
| Log Report Entry | Code | Code (below) | v0.7 |
| Log Report | Execute Workflow | Workflow **Kite – Journal Log**; Wait For Sub-Workflow Completion off | v0.7 |
| Log Skip Entry | Code | Code (below) | v0.7 |
| Log Skip Notice | Execute Workflow | Workflow **Kite – Journal Log**; Wait For Sub-Workflow Completion off | v0.7 |
| Log Multi-day Entry | Code | Code (below) | v0.7 |
| Log Multi-day Alert | Execute Workflow | Workflow **Kite – Journal Log**; Wait For Sub-Workflow Completion off | v0.7 |

**P18, Append EOD Log (fixed in v0.10.1, 27 Nov):** until 27 Nov the node mapped `quantity` to `{{ $json.section }}`, so the EOD Log quantity column held `holding` or `position`; no workflow reads that column, so nothing else was affected. Fixed by hand in v0.10.1; the next export should show `{{ $json.quantity }}`.

**Prepare** · export 17 Nov:

```js
// Manual test runs bypass the weekend/holiday/market-hours checks
return [{ json: { force: ['test', 'manual'].includes($execution.mode) } }];
```

**Build Report** · export 17 Nov:

```js
// Builds the end-of-day Telegram message (Telegram HTML: bold text + monospace tables)
const p = $('Get Portfolio').first().json;
const t = p.totals;
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const money = n => (n < 0 ? '-' : '+') + '₹' + Math.abs(Math.round(n)).toLocaleString('en-IN');
const plain = n => '₹' + Math.round(n).toLocaleString('en-IN');
const pct = n => (n > 0 ? '+' : '') + Number(n).toFixed(2) + '%';
const pct1 = n => (n > 0 ? '+' : '') + Number(n).toFixed(1);
const dot = n => n > 0 ? '🟢' : n < 0 ? '🔴' : '⚪';
// Compact rupees for the table: 950, 1.2k, 3.4L
const short = n => {
  const a = Math.abs(n);
  const s = a >= 1e5 ? (a / 1e5).toFixed(1) + 'L' : a >= 1e3 ? (a / 1e3).toFixed(1) + 'k' : String(Math.round(a));
  return (n < 0 ? '-' : '+') + s;
};
const pad = (s, w, right) => {
  s = String(s);
  if (s.length > w) s = s.slice(0, w);
  return right ? s.padStart(w) : s.padEnd(w);
};
// 32-character-wide table so it fits a phone screen without wrapping
const table = (rows, h2, h3, h4, c2, c3, c4) => {
  const head = pad('STOCK', 10) + pad(h2, 7, true) + pad(h3, 8, true) + pad(h4, 7, true);
  const body = rows.map(r => pad(r.symbol, 10) + pad(c2(r), 7, true) + pad(c3(r), 8, true) + pad(c4(r), 7, true));
  return `<pre>${esc([head, '-'.repeat(32), ...body].join('\n'))}</pre>`;
};

const byWorst = (a, b) => a.day_change_pct - b.day_change_pct;
const holdings = p.items.filter(i => i.section === 'holding').sort(byWorst);
const positions = p.items.filter(i => i.section === 'position').sort(byWorst);

const lines = [];
lines.push(`📊 <b>EOD Report</b> · ${$now.toFormat('dd LLL yyyy')}`);
lines.push('');
lines.push(`${dot(t.day_change_pct)} <b>Portfolio today: ${pct(t.day_change_pct)}</b> (${money(t.day_pnl)})`);
lines.push(`Invested ${plain(t.invested)} · Current ${plain(t.current_value)}`);
lines.push(`Overall: <b>${pct(t.overall_pnl_pct)}</b> (${money(t.overall_pnl)})`);

if (holdings.length) {
  const worst = holdings[0], best = holdings[holdings.length - 1];
  lines.push('');
  lines.push(`🔻 Worst: <b>${esc(worst.symbol)}</b> ${pct(worst.day_change_pct)}`);
  if (best !== worst) lines.push(`🔺 Best: <b>${esc(best.symbol)}</b> ${pct(best.day_change_pct)}`);
  lines.push('', '<b>Holdings</b> <i>(worst first)</i>');
  lines.push(table(holdings, 'DAY%', 'DAY₹', 'ALL%',
    r => pct1(r.day_change_pct), r => short(r.day_pnl), r => pct1(r.overall_pnl_pct)));
}
if (positions.length) {
  lines.push('', "<b>Today's Positions</b> <i>(since entry)</i>");
  lines.push(table(positions, 'CHG%', 'P&L₹', 'TYPE',
    r => pct1(r.day_change_pct), r => short(r.day_pnl), r => r.product || ''));
}
if (!holdings.length && !positions.length) lines.push('', '<i>No holdings or positions found.</i>');
lines.push('', '<i>k = thousand, L = lakh. ALL% = vs your buy price.</i>');

return [{ json: { text: lines.join('\n'), chatId: p.config.chat_id } }];
```

**Build Log Rows** · export 17 Nov:

```js
// One row per stock for the EOD Log sheet (keys match the sheet headers)
const p = $('Get Portfolio').first().json;
return p.items.map(i => ({ json: {
  date: p.today,
  symbol: i.symbol,
  exchange: i.exchange,
  section: i.section,
  quantity: i.quantity,
  avg_price: i.avg_price,
  close_price: i.last_price,
  day_change_pct: i.day_change_pct,
  day_pnl: i.day_pnl,
  overall_pnl_pct: i.overall_pnl_pct
} }));
```

**Skip Notice** · export 17 Nov:

```js
// Tell the user if the report could not run (silent on weekends/holidays)
const p = $('Get Portfolio').first().json;
const cfg = p.config || {};
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const quiet = ['weekend', 'holiday'].includes(p.reason);
const text = p.reason === 'not_logged_in'
  ? "⚠️ EOD report skipped: you didn't log in to Kite today."
  : `⚠️ EOD report failed: ${esc(p.message || p.reason)}`;
return [{ json: { send: !quiet && !!cfg.chat_id, text, chatId: cfg.chat_id } }];
```

**Multi-day Check** · export 17 Nov:

```js
// Multi-day check: today's price vs the close N logged trading days ago
const p = $('Get Portfolio').first().json;
const cfg = p.config || {};
const N = Math.max(1, parseInt(cfg.multiday_window_days, 10) || 5);
const threshold = parseFloat(cfg.multiday_drop_pct) || 15;
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const num = v => parseFloat(String(v ?? '').replace(/[₹,\s]/g, ''));
const price = n => Number(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// Accept 2026-11-10 or 10/11/2026 (in case Sheets reformats the date)
const normDate = v => {
  const s = String(v ?? '').trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
  const m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  return m ? `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}` : '';
};

// History = past holding rows only (today excluded)
const history = $('Get EOD Log').all().map(i => i.json)
  .map(r => ({ date: normDate(r.date), symbol: String(r.symbol ?? '').trim(),
               section: String(r.section ?? '').trim(), close: num(r.close_price) }))
  .filter(r => r.date && r.date < p.today && r.section === 'holding' && r.close > 0);

const dates = [...new Set(history.map(r => r.date))].sort().reverse(); // newest first
const out = (send, text, info = {}) => [{ json: { send, text, chatId: cfg.chat_id, ...info } }];
if (dates.length < N) {
  return out(false, '', { reason: 'not_enough_history', daysLogged: dates.length, daysNeeded: N });
}

const refDate = dates[N - 1];
const refClose = {};
for (const r of history) if (r.date === refDate) refClose[r.symbol] = r.close; // last row wins

const lines = [];
for (const i of p.items.filter(x => x.section === 'holding')) {
  const then = refClose[i.symbol];
  if (!then) continue; // not held on the reference day
  const dropPct = (then - i.last_price) / then * 100;
  if (dropPct >= threshold) {
    lines.push(`📉 ${esc(i.symbol)} down ${dropPct.toFixed(2)}% over ${N} trading days (₹${price(then)} on ${refDate} → ₹${price(i.last_price)} today)`);
  }
}

if (!lines.length) return out(false, '', { reason: 'no_multiday_drops', refDate });
const text = [`🗓️ Multi-day drop alert (≥${threshold}% over ${N} days)`, ...lines].join('\n\n');
return out(true, text, { refDate, count: lines.length });
```

**Pick Research Stocks** · export 17 Nov:

```js
// Picks the worst fallers of the day for news research
const p = $('Get Portfolio').first().json;
const cfg = p.config || {};
const threshold = parseFloat(cfg.research_threshold_pct) || 5;
const maxStocks = parseInt(cfg.research_max_stocks, 10) || 5;

// Company names from the "Stock Names" tab give much better search results
const names = {};
for (const i of $('Get Stock Names').all()) {
  const s = String(i.json.symbol ?? '').trim(), n = String(i.json.name ?? '').trim();
  if (s && n) names[s] = n;
}

const seen = new Set();
const picks = p.items
  .filter(i => i.day_change_pct <= -threshold)
  .sort((a, b) => a.day_change_pct - b.day_change_pct)
  .filter(i => !seen.has(i.symbol) && seen.add(i.symbol))
  .slice(0, maxStocks);

return picks.map(i => {
  const name = names[i.symbol] || '';
  const query = name ? `${name} share price fall today` : `${i.symbol} NSE share price fall today`;
  return { json: {
    symbol: i.symbol, name, section: i.section, day_change_pct: i.day_change_pct,
    chatId: cfg.chat_id, query
  } };
});
```

**Find Status Changes** · (v0.10.0) (`n8n/v0.10/paste/find-status-changes.js`; replaces the export 17 Nov code):

```js
// Sync step 1: update status/last_seen for rows already in Stock Names
// v0.10.0: core rows (status 'core' or stock_type 'core', your portfolio outside Zerodha) are never touched
const p = $('Get Portfolio').first().json;
const today = p.today;

// What you hold right now: all holdings + today's delivery (CNC) buys, no intraday
const current = new Set(p.items
  .filter(i => i.section === 'holding' || (i.section === 'position' && i.product === 'CNC' && i.quantity > 0))
  .map(i => i.symbol));

const rows = $('Get Stock List').all().map(i => i.json).filter(r => String(r.symbol ?? '').trim());
const updates = [];
for (const r of rows) {
  const symbol = String(r.symbol).trim();
  const status = String(r.status ?? '').trim().toLowerCase();
  const type = String(r.stock_type ?? '').trim().toLowerCase();
  if (status === 'core' || type === 'core') continue;   // v0.10.0: not in Kite by design; never 'held' or 'sold'
  if (current.has(symbol)) {
    // held (also flips 'watch' or 'sold' to 'held' when you buy it)
    if (status !== 'held' || String(r.last_seen ?? '').trim() !== today) {
      updates.push({ symbol, status: 'held', last_seen: today });
    }
  } else if ((status === 'held' || status === '') && current.size > 0) {
    // no longer held -> sold (skipped if Kite returned nothing, as a safety net)
    updates.push({ symbol, status: 'sold' });
  }
  // 'watch' rows you don't hold are never touched
}
return updates.map(u => ({ json: u }));
```

**Find New Stocks** · export 17 Nov:

```js
// Sync step 2: add rows for stocks you hold that aren't in Stock Names yet
const p = $('Get Portfolio').first().json;
const today = p.today;

const current = [...new Set(p.items
  .filter(i => i.section === 'holding' || (i.section === 'position' && i.product === 'CNC' && i.quantity > 0))
  .map(i => i.symbol))];

const existing = new Set($('Get Stock List').all()
  .map(i => String(i.json.symbol ?? '').trim()).filter(Boolean));

// Same formulas as the sheet; they work in any row because they read column A of their own row
const T = 'LET(t,"NSE:"&REGEXREPLACE(INDIRECT("A"&ROW()),"-[A-Z0-9]+$",""),';
const f = {
  name:          `=IFERROR(${T}GOOGLEFINANCE(t,"name")),"")`,
  price:         `=IFERROR(${T}GOOGLEFINANCE(t,"price")),"")`,
  day_pct:       `=IFERROR(${T}ROUND(GOOGLEFINANCE(t,"changepct"),2)),"")`,
  week_pct:      `=IFERROR(${T}ROUND((GOOGLEFINANCE(t,"price")/INDEX(GOOGLEFINANCE(t,"close",TODAY()-7,TODAY()-2),2,2)-1)*100,2)),"")`,
  month_pct:     `=IFERROR(${T}ROUND((GOOGLEFINANCE(t,"price")/INDEX(GOOGLEFINANCE(t,"close",TODAY()-30,TODAY()-25),2,2)-1)*100,2)),"")`,
  high_52w:      `=IFERROR(${T}GOOGLEFINANCE(t,"high52")),"")`,
  from_high_pct: `=IFERROR(${T}ROUND((GOOGLEFINANCE(t,"price")/GOOGLEFINANCE(t,"high52")-1)*100,2)),"")`
};

return current.filter(s => !existing.has(s)).map(symbol => ({ json: {
  symbol, name: f.name, status: 'held', last_seen: today,
  price: f.price, day_pct: f.day_pct, week_pct: f.week_pct, month_pct: f.month_pct,
  high_52w: f.high_52w, from_high_pct: f.from_high_pct
} }));
```

**Log Report Entry** · v0.7:

```js
// What was sent (the HTML we built, so links keep their addresses: decision 6A-3)
const sent = $('Build Report').all();
return $input.all().map((it, i) => ({ json: { text: sent[i]?.json.text ?? '', workflow: 'eod_report', chatId: sent[i]?.json.chatId } }));
```

**Log Skip Entry** · v0.7:

```js
// What was sent (the HTML we built, so links keep their addresses: decision 6A-3)
const sent = $('Skip Notice').all();
return $input.all().map((it, i) => ({ json: { text: sent[i]?.json.text ?? '', workflow: 'eod_report', chatId: sent[i]?.json.chatId } }));
```

**Log Multi-day Entry** · v0.7:

```js
// What was sent (the HTML we built, so links keep their addresses: decision 6A-3)
const sent = $('Multi-day Check').all();
return $input.all().map((it, i) => ({ json: { text: sent[i]?.json.text ?? '', workflow: 'eod_report', chatId: sent[i]?.json.chatId } }));
```

#### Why it is built this way

- **Time:** 3:45 PM (confirmed in the 26 Nov export). Kite prices are final at the 3:30 PM close; index values from Google Finance can lag up to 20 minutes.
- **Branches off Send Report:** the report goes out first; a failure in research or sync can't delay it.
- **Execute Once off on the two write nodes:** Update Stock Status was once created by duplicating a read node, inherited Execute Once, and updated only the first row; Nestle was never marked sold.
- **The sold safety net:** if Kite ever returns an empty portfolio, nothing is marked sold.
- **Testing a branch without logging:** Execute step on the branch's last node (for example Run Stock Research or Send Report) runs only its ancestors, so Append EOD Log does not run and no test rows land in the history.
- **Multi-day check counts logged days,** not calendar days; weekends and holidays fall out naturally, and a missed day stretches the window by one.
- **No "Any to Research?" If node in this build:** Pick Research Stocks outputs nothing on calm days, so Run Stock Research simply doesn't run. (An optional status-item variant exists; it needs an If node gating on `research`.)

### 7. Kite – Telegram Commands

Answers every Telegram command. Messages from any chat ID other than Config's `chat_id` stop silently at Authorized?. Commands follow five routes: Kite data (/portfolio, /alerts), the sheet (/news, /watch, /unwatch, /watchlist), the risk engine (`POST /command`: /size, /stop, /risk, /review since v0.6; the journal, filings and analysis commands since v0.7; /card and /thesis since v0.8), the weekly synthesis (/synth, v0.8) and plain replies (/login, /help, usage hints).

**Trigger:** Telegram Trigger, Updates `message`, credential **Kite Monitor Bot**. It is the only trigger on this bot. After any test run, publish again so Telegram points at the production webhook.

**Changes after the 17 Nov export:**

- v0.7: **Route Command** replaced (new engine commands, `/full_A12` pattern, new `/help`); four logging pairs (typed command, snapshot, reply, sheet reply); **Has Document?** → **Make File** → **Send Document** sends a full analysis as a `.md` file.
- v0.8: **Route Command** replaced again (`/card`, `/thesis` to the engine; `/synth` its own route); **Is Synth?**, **Synth Ack**, **Synth Input**, **Run Weekly Synthesis** added; the line Needs Sheet? (false) → Send Reply now goes through Is Synth?.
- The v0.6 engine route (Is Engine?, Engine Command, Send Engine Reply) is in the export: it went live on 16 Nov.

**Wiring** (`→` = connection; If nodes: true / false output):

```text
Telegram Trigger → Get Config
Get Config → Parse Config
Parse Config → Route Command
Route Command → Authorized?
Authorized? (true) → Is Portfolio?
Is Portfolio? (true) → Prepare
Is Portfolio? (false) → Is Engine?
Prepare → Get Portfolio
Get Portfolio → Build Snapshot
Build Snapshot → Send Snapshot
Needs Sheet? (true) → Get Stock List
Get Stock List → Get EOD Log
Get EOD Log → Handle Sheet Command
Handle Sheet Command → Research?
Research? (true) → Send Ack
Research? (false) → Append?
Send Ack → Research Input
Research Input → Run Stock Research
Append? (true) → Append Row Data
Append? (false) → Update?
Append Row Data → Append Watch Row
Append Watch Row → Send Sheet Reply
Update? (true) → Update Row Data
Update? (false) → Send Sheet Reply
Update Row Data → Update Watch Row
Update Watch Row → Send Sheet Reply
Is Engine? (true) → Engine Command
Is Engine? (false) → Needs Sheet?
Authorized? (true) → Log Typed Entry  (v0.7; an extra line, Authorized? → Is Portfolio? stays)
Log Typed Entry → Log Typed Command  (v0.7)
Send Snapshot → Log Snapshot Entry  (v0.7)
Log Snapshot Entry → Log Snapshot  (v0.7)
Send Reply → Log Reply Entry  (v0.7)
Log Reply Entry → Log Reply  (v0.7)
Send Sheet Reply → Log Sheet Reply Entry  (v0.7)
Log Sheet Reply Entry → Log Sheet Reply  (v0.7)
Engine Command → Has Document?  (v0.7; replaces Engine Command → Send Engine Reply)
Has Document? (true) → Make File  (v0.7)
Make File → Send Document  (v0.7)
Has Document? (false) → Send Engine Reply  (v0.7)
Needs Sheet? (false) → Is Synth?  (v0.8; replaces Needs Sheet? (false) → Send Reply)
Is Synth? (true) → Synth Ack  (v0.8)
Synth Ack → Synth Input  (v0.8)
Synth Input → Run Weekly Synthesis  (v0.8)
Is Synth? (false) → Send Reply  (v0.8)
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| Telegram Trigger | Telegram Trigger | Updates `message` | export 17 Nov |
| Get Config | Google Sheets | Get Row(s), sheet `Config`; Execute Once | export 17 Nov |
| Parse Config | Code | Code (below) | export 17 Nov |
| Route Command | Code | Code (below) | v0.8 (`n8n/route_command.js`; full text also in Part D) |
| Authorized? | If | `{{ $json.authorized }}` boolean true | export 17 Nov |
| Is Portfolio? | If | `{{ $json.isPortfolio }}` boolean true | export 17 Nov |
| Prepare | Code | Code (below) | export 17 Nov |
| Get Portfolio | Execute Workflow | Workflow **Kite – Get Portfolio** | export 17 Nov |
| Build Snapshot | Code | Code (below) | export 17 Nov |
| Send Snapshot | Telegram | Send Message; chat ID `{{ $('Route Command').first.json.chatId }}`; text `{{ $json.text }}`; parse mode HTML; attribution off; link preview off; reply to `{{ $('Route Command').first.json.replyTo }}`; On Error: Continue | export 17 Nov |
| Needs Sheet? | If | `{{ $json.needsSheet }}` boolean true | export 17 Nov |
| Send Reply | Telegram | Send Message; chat ID `{{ $('Route Command').first.json.chatId }}`; text `{{ $('Route Command').first.json.text }}`; parse mode HTML; attribution off; link preview off; reply to `{{ $('Route Command').first.json.replyTo }}`; On Error: Continue | export 17 Nov |
| Get Stock List | Google Sheets | Get Row(s), sheet `Stock Names`; Execute Once; Always Output Data | export 17 Nov |
| Get EOD Log | Google Sheets | Get Row(s), sheet `EOD Log`; Execute Once; Always Output Data | export 17 Nov |
| Handle Sheet Command | Code | Code (below) | export 17 Nov |
| Research? | If | `{{ $json.action }}` string equals `research` | export 17 Nov |
| Send Ack | Telegram | Send Message; chat ID `{{ $('Route Command').first.json.chatId }}`; text `{{ $('Handle Sheet Command').first.json.text }}`; parse mode HTML; attribution off; link preview off; reply to `{{ $('Route Command').first.json.replyTo }}`; On Error: Continue | export 17 Nov |
| Research Input | Code | Code (below) | export 17 Nov |
| Run Stock Research | Execute Workflow | Workflow **Kite – Stock Research** | export 17 Nov |
| Append? | If | `{{ $json.action }}` string equals `append` | export 17 Nov |
| Append Row Data | Code | Code (below) | export 17 Nov |
| Append Watch Row | Google Sheets | Append Row, sheet `Stock Names`; map automatically; cell format USER_ENTERED | export 17 Nov |
| Update? | If | `{{ $json.action }}` string equals `update` | export 17 Nov |
| Update Row Data | Code | Code (below) | export 17 Nov |
| Update Watch Row | Google Sheets | Update Row, sheet `Stock Names`; map automatically, match on `symbol`; cell format USER_ENTERED | export 17 Nov |
| Send Sheet Reply | Telegram | Send Message; chat ID `{{ $('Route Command').first.json.chatId }}`; text `{{ $('Handle Sheet Command').first.json.text }}`; parse mode HTML; attribution off; link preview off; reply to `{{ $('Route Command').first.json.replyTo }}`; On Error: Continue | export 17 Nov |
| Is Engine? | If | `{{ $('Route Command').first.json.isEngine }}` boolean true | v0.6 |
| Engine Command | HTTP Request | POST `http://risk-engine:8000/command`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ JSON.stringify({ text: $('Telegram Trigger').first.json.message.text }) }}`; timeout 60 s; On Error: Continue | v0.6 |
| Send Engine Reply | Telegram | Send Message; chat ID `{{ $('Route Command').first.json.chatId }}`; text `{{ $json.message ? $json.message: '⚠️ The risk engine did not respond. Is the risk-engine container running?' }}`; parse mode HTML; attribution off; link preview off; reply to `{{ $('Route Command').first.json.replyTo }}`; On Error: Continue | v0.6 |
| Log Typed Entry | Code | Code (below) | v0.7 |
| Log Typed Command | Execute Workflow | Workflow **Kite – Journal Log**; Wait For Sub-Workflow Completion off | v0.7 |
| Log Snapshot Entry | Code | Code (below) | v0.7 |
| Log Snapshot | Execute Workflow | Workflow **Kite – Journal Log**; Wait For Sub-Workflow Completion off | v0.7 |
| Log Reply Entry | Code | Code (below) | v0.7 |
| Log Reply | Execute Workflow | Workflow **Kite – Journal Log**; Wait For Sub-Workflow Completion off | v0.7 |
| Log Sheet Reply Entry | Code | Code (below) | v0.7 |
| Log Sheet Reply | Execute Workflow | Workflow **Kite – Journal Log**; Wait For Sub-Workflow Completion off | v0.7 |
| Has Document? | If | `{{ !!$json.document }}` boolean true | v0.7 |
| Make File | Convert to File | Move Base64 String to File; Base64 input field `document.base64`; output field `data`; file name `{{ $json.document.filename }}`; MIME `text/markdown` | v0.7 |
| Send Document | Telegram | Send Document; chat ID `{{ $('Route Command').first.json.chatId }}`; binary field `data`; caption `{{ $('Engine Command').first.json.message }}`; parse mode HTML | v0.7 |
| Is Synth? | If | `{{ $('Route Command').first.json.route === 'synth' }}` boolean true | v0.8 |
| Synth Ack | Telegram | Send Message; chat ID `{{ $('Route Command').first.json.chatId }}`; text `{{ '🧭 Weekly synthesis for <b>' + $('Route Command').first.json.arg + '</b> (' + $('Route Command').first.json.weeks + ' week' + ($('Route Command').first.json.weeks > 1 ? 's' : '') + ') started. News search and Gemini take a few minutes; the result comes here.' }}`; parse mode HTML; attribution off; link preview off; reply to `{{ $('Route Command').first.json.replyTo }}` | v0.8 |
| Synth Input | Code | Code (below) | v0.8 |
| Run Weekly Synthesis | Execute Workflow | Workflow **Kite – Weekly Synthesis**; Wait For Sub-Workflow Completion off | v0.8 |

**Parse Config:** the shared code (Login Callback, above).

**Route Command** · v0.8 (`n8n/route_command.js`; full text also in Part D):

```js
// Checks the sender and works out which command was sent
const msg = $('Telegram Trigger').first().json.message || {};
const cfg = $('Parse Config').first().json.config;

// Only your own chat ID may use this bot
const chatId = String(msg.chat?.id ?? '');
const authorized = !!cfg.chat_id && chatId === String(cfg.chat_id).trim();

// "/news@YourBot icicibank" -> command "/news", arg "ICICIBANK"
const parts = String(msg.text || '').trim().split(/\s+/);
const command = (parts[0] || '').toLowerCase().replace(/@.*$/, '');
const arg = (parts[1] || '').toUpperCase().replace(/[^A-Z0-9&\-]/g, '');

const loginUrl = `https://kite.zerodha.com/connect/login?v=3&api_key=${$env.KITE_API_KEY}`;
const link = `<a href="${loginUrl.replace(/&/g, '&amp;')}">👉 Tap here to log in to Kite</a>`;

const kiteCommands = ['/portfolio', '/alerts'];
const sheetCommands = ['/news', '/watch', '/unwatch', '/watchlist'];
const engineCommands = ['/size', '/stop', '/risk', '/review', '/why', '/reason', '/noreason', '/day', '/history', '/alertstats',
                        '/calendar', '/filings', '/results', '/mgmt', '/reports', '/full', '/card', '/thesis'];   // answered by the risk engine
const weeks = Math.max(1, Math.min(parseInt(parts[2], 10) || 1, 8));   // /synth STOCK [weeks], v0.8

let route = 'reply';
let text = '';
if (engineCommands.includes(command) || /^\/full_a\d+$/.test(command)) {   // /full_A12 carries its ID
  route = 'engine';
} else if (command === '/synth' && arg) {   // v0.8: news search in n8n, synthesis in the engine (Kite – Weekly Synthesis)
  route = 'synth';
} else if (command === '/synth') {
  text = 'Please add a stock symbol, for example:\n<code>/synth ASIANPAINT</code> or <code>/synth ASIANPAINT 3</code> (weeks, up to 8)';
} else if (kiteCommands.includes(command)) {
  route = 'kite';
} else if (sheetCommands.includes(command) && !(['/watch', '/unwatch'].includes(command) && !arg)) {
  route = 'sheet';
} else if (['/watch', '/unwatch'].includes(command)) {
  text = `Please add a stock symbol, for example:\n<code>${command} ICICIBANK</code>`;
} else if (command === '/login') {
  text = `🔑 <b>Kite login</b>\n${link}`;
} else {
  text = [
    '🤖 <b>Kite Monitor</b>',
    '',
    '<b>Portfolio</b>',
    '/portfolio · live snapshot of your holdings',
    '/alerts · check alert thresholds right now',
    '',
    '<b>News</b>',
    '/news · news digest for all your holdings',
    '/news SYMBOL · news for one stock',
    '/news watchlist · news digest for your watchlist',
    '',
    '<b>Watchlist</b>',
    '/watchlist · performance of stocks you watch',
    '/watch SYMBOL · add a stock to your watchlist',
    '/unwatch SYMBOL · remove it',
    '',
    '<b>Risk</b>',
    '/size STOCK AMOUNT STOP MAXRISK [@PRICE] · how many shares fit your risk',
    '   STOP: a price (843), a % (14%) or atr',
    '/stop STOCK PRICE · chart stop for your latest buy (or 14%, or clear)',
    '/risk · heat, largest risks, stops below breakeven',
    '/review · weekly review preview (today as the week\'s close)',
    '',
    '<b>Your journal</b>',
    '/noreason [STOCK] · orders that have no reason yet, with their references (T41)',
    '/reason T41 reason · record why for that order (once; up to 100 words)',
    '/why STOCK reason · why you bought (your latest buy order)',
    '/why STOCK sell reason · why you sold (your latest sale)',
    '/why STOCK · show the reasons you recorded',
    '/day DATE · your portfolio on any past date, e.g. /day 2024-06-14',
    '/history STOCK [days] · one timeline: trades, stops, alerts, news, filings, your reasons',
    '/alertstats [days] · which alerts were useful and which were noise',
    '',
    '<b>Filings and results</b>',
    '/calendar [days] · results dates, board meetings, ex-dates (next 7 days)',
    '/filings STOCK [days] · announcements (last 30 days)',
    '/results STOCK [quarters] · quarterly numbers with year-on-year change (last 4)',
    '',
    '<b>Analysis</b>',
    '/mgmt STOCK [quarters] · what management said, and their delivery record',
    '/reports STOCK [n] · the latest analyses (10)',
    '/full_A12 · the full analysis as a file (also /full STOCK mgmt)',
    '/synth STOCK [weeks] · weekly synthesis now: what happened, thesis, sector (1 week, up to 8)',
    '/thesis STOCK · check your reasons against the latest evidence',
    '/card [month] · monthly report card (last month; /card this, /card 2026-11)',
    '',
    '/login · get the Kite login link',
    '/help · show this list'
  ].join('\n');
}

return [{ json: {
  authorized, command, arg, weeks, chatId, replyTo: msg.message_id, route,
  isPortfolio: route === 'kite',
  isEngine: route === 'engine',
  needsSheet: route === 'sheet',
  text
} }];
```

**Prepare** · export 17 Nov:

```js
// /portfolio and /alerts work any day, as long as you're logged in
return [{ json: { force: true } }];
```

**Build Snapshot** · export 17 Nov:

```js
// Builds the reply for /portfolio (snapshot) or /alerts (threshold check)
const p = $('Get Portfolio').first().json;
const command = $('Route Command').first().json.command;
const stamp = $now.toFormat('h:mm a | d LLL yyyy');
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

if (!p.ok) {
  const loginUrl = `https://kite.zerodha.com/connect/login?v=3&api_key=${$env.KITE_API_KEY}`;
  const link = `<a href="${loginUrl.replace(/&/g, '&amp;')}">👉 Tap here to log in to Kite</a>`;
  const text = p.reason === 'not_logged_in'
    ? `🔒 You haven't logged in to Kite today.\n${link}`
    : `⚠️ Couldn't fetch your portfolio: ${esc(p.message || p.reason)}\n${link}`;
  return [{ json: { text } }];
}

const t = p.totals;
const money = n => (n < 0 ? '-' : '+') + '₹' + Math.abs(Math.round(n)).toLocaleString('en-IN');
const plain = n => '₹' + Math.round(n).toLocaleString('en-IN');
const pct = n => (n > 0 ? '+' : '') + Number(n).toFixed(2) + '%';
const pct1 = n => (n > 0 ? '+' : '') + Number(n).toFixed(1);
const dot = n => n > 0 ? '🟢' : n < 0 ? '🔴' : '⚪';
const short = n => {
  const a = Math.abs(n);
  const s = a >= 1e5 ? (a / 1e5).toFixed(1) + 'L' : a >= 1e3 ? (a / 1e3).toFixed(1) + 'k' : String(Math.round(a));
  return (n < 0 ? '-' : '+') + s;
};
const pad = (s, w, right) => { s = String(s); if (s.length > w) s = s.slice(0, w); return right ? s.padStart(w) : s.padEnd(w); };
const table = (rows, h2, h3, h4, c2, c3, c4) => {
  const head = pad('STOCK', 10) + pad(h2, 7, true) + pad(h3, 8, true) + pad(h4, 7, true);
  const body = rows.map(r => pad(r.symbol, 10) + pad(c2(r), 7, true) + pad(c3(r), 8, true) + pad(c4(r), 7, true));
  return `<pre>${esc([head, '-'.repeat(32), ...body].join('\n'))}</pre>`;
};

// Market status, so you know whether prices are live
const mins = $now.hour * 60 + $now.minute;
const marketOpen = $now.weekday <= 5 && mins >= 9 * 60 + 15 && mins <= 15 * 60 + 30;
const status = marketOpen ? '🟢 market open' : '⚪ market closed, last prices';

const byWorst = (a, b) => a.day_change_pct - b.day_change_pct;
const holdings = p.items.filter(i => i.section === 'holding').sort(byWorst);
const positions = p.items.filter(i => i.section === 'position').sort(byWorst);

// ---------- /alerts: which thresholds are crossed right now ----------
// Read-only: does not change the scheduled monitor's alert memory.
if (command === '/alerts') {
  const cfg = p.config || {};
  const steps = (s, d) => String(s || d).split(',').map(x => parseFloat(x)).filter(x => x > 0).sort((a, b) => a - b);
  const stockSteps = steps(cfg.stock_drop_steps, '5,10,15');
  const portSteps = steps(cfg.portfolio_drop_steps, '3,6');
  const buySteps = steps(cfg.buy_price_drop_steps, '20');
  const crossed = (drop, st) => st.filter(x => drop >= x).pop() || 0;
  const price = n => Number(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const abs2 = n => Math.abs(n).toFixed(2);

  const hits = [];
  let lvl = crossed(-t.day_change_pct, portSteps);
  if (lvl) hits.push(`🚨 <b>Portfolio</b> down ${abs2(t.day_change_pct)}% today (${money(t.day_pnl)}), beyond -${lvl}%`);
  for (const i of holdings) {
    lvl = crossed(-i.day_change_pct, stockSteps);
    if (lvl) hits.push(`🔻 <b>${esc(i.symbol)}</b> down ${abs2(i.day_change_pct)}% today at ₹${price(i.last_price)} (${money(i.day_pnl)}), beyond -${lvl}%`);
    lvl = crossed(-i.overall_pnl_pct, buySteps);
    if (lvl) hits.push(`📉 <b>${esc(i.symbol)}</b> is ${abs2(i.overall_pnl_pct)}% below your buy price (avg ₹${price(i.avg_price)} → ₹${price(i.last_price)}), beyond -${lvl}%`);
  }
  for (const i of positions) {
    lvl = crossed(-i.day_change_pct, stockSteps);
    if (lvl) hits.push(`🔻 <b>${esc(i.symbol)}</b> (today's position, ${esc(i.product)}) down ${abs2(i.day_change_pct)}% since entry (${money(i.day_pnl)}), beyond -${lvl}%`);
  }

  const out = [`🔍 <b>Alert check</b> · ${stamp}`, `<i>${status}</i>`, ''];
  if (hits.length) {
    out.push(hits.join('\n\n'));
  } else {
    out.push('✅ No alert thresholds crossed right now.');
    const worst = holdings[0] || positions[0];
    if (worst) out.push(`Weakest: <b>${esc(worst.symbol)}</b> ${pct(worst.day_change_pct)}`);
  }
  out.push('', `<i>Thresholds: stock -${stockSteps.join('/')}% · portfolio -${portSteps.join('/')}% · buy price -${buySteps.join('/')}%</i>`);
  return [{ json: { text: out.join('\n') } }];
}

// ---------- /portfolio: snapshot ----------
const lines = [];
lines.push(`📈 <b>Portfolio snapshot</b> · ${stamp}`);
lines.push(`<i>${status}</i>`);
lines.push('');
lines.push(`${dot(t.day_change_pct)} <b>Today: ${pct(t.day_change_pct)}</b> (${money(t.day_pnl)})`);
lines.push(`Invested ${plain(t.invested)} · Current ${plain(t.current_value)}`);
lines.push(`Overall: <b>${pct(t.overall_pnl_pct)}</b> (${money(t.overall_pnl)})`);

if (holdings.length) {
  lines.push('', '<b>Holdings</b> <i>(worst first)</i>');
  lines.push(table(holdings, 'DAY%', 'DAY₹', 'ALL%',
    r => pct1(r.day_change_pct), r => short(r.day_pnl), r => pct1(r.overall_pnl_pct)));
}
if (positions.length) {
  lines.push('', "<b>Today's Positions</b> <i>(since entry)</i>");
  lines.push(table(positions, 'CHG%', 'P&L₹', 'TYPE',
    r => pct1(r.day_change_pct), r => short(r.day_pnl), r => r.product || ''));
}
if (!holdings.length && !positions.length) lines.push('', '<i>No holdings or positions found.</i>');

return [{ json: { text: lines.join('\n') } }];
```

**Handle Sheet Command** · export 17 Nov:

```js
// Handles /news, /watch, /unwatch and /watchlist using the Stock Names tab
const r = $('Route Command').first().json;
const cmd = r.command, sym = r.arg;
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const norm = v => String(v ?? '').trim();
const num = v => { const n = parseFloat(String(v ?? '').replace(/[₹%,\s]/g, '')); return isNaN(n) ? null : n; };
const pct1 = v => { const n = num(v); return n === null ? '–' : (n > 0 ? '+' : '') + n.toFixed(1); };
const pad = (s, w, right) => { s = String(s); if (s.length > w) s = s.slice(0, w); return right ? s.padStart(w) : s.padEnd(w); };
const out = (action, text, extra = {}) => [{ json: { action, text, ...extra } }];

const rows = $('Get Stock List').all().map(i => i.json).filter(x => norm(x.symbol));
const statusOf = x => norm(x.status).toLowerCase();
const find = s => rows.find(x => norm(x.symbol).toUpperCase() === s);
const cleanName = n => (/^(loading|#n\/a)/i.test(norm(n)) ? '' : norm(n));
const perf = x => ({
  symbol: norm(x.symbol), name: cleanName(x.name), price: x.price, day_pct: x.day_pct,
  week_pct: x.week_pct, month_pct: x.month_pct, from_high_pct: x.from_high_pct
});

// ---------- /watchlist ----------
if (cmd === '/watchlist') {
  const watch = rows.filter(x => statusOf(x) === 'watch')
    .sort((a, b) => (num(a.from_high_pct) ?? 0) - (num(b.from_high_pct) ?? 0)); // deepest pullback first
  if (!watch.length) return out('reply', '👀 Your watchlist is empty.\nAdd a stock with <code>/watch SYMBOL</code>');
  const head = pad('STOCK', 10) + pad('DAY%', 6, true) + pad('1W%', 6, true) + pad('1M%', 6, true) + pad('HIGH%', 6, true);
  const body = watch.map(x => pad(norm(x.symbol), 10) + pad(pct1(x.day_pct), 6, true) + pad(pct1(x.week_pct), 6, true)
    + pad(pct1(x.month_pct), 6, true) + pad(pct1(x.from_high_pct), 6, true));
  const prices = watch.map(x => {
    const p = num(x.price);
    return `▸ <b>${esc(norm(x.symbol))}</b>${p !== null ? ' ₹' + p.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : ''}${cleanName(x.name) ? ' · ' + esc(cleanName(x.name)) : ''}`;
  });
  const text = [
    `👀 <b>Watchlist</b> · ${$now.toFormat('h:mm a | d LLL yyyy')}`,
    `<pre>${esc([head, '-'.repeat(34), ...body].join('\n'))}</pre>`,
    prices.join('\n'),
    '',
    '<i>HIGH% = distance from 52-week high. Prices via Google Finance, may be ~20 min delayed.</i>'
  ].join('\n');
  return out('reply', text);
}

// ---------- /watch SYMBOL ----------
if (cmd === '/watch') {
  const row = find(sym);
  const st = row ? statusOf(row) : '';
  if (row && (st === 'held' || st === '')) return out('reply', `💼 You already hold <b>${esc(sym)}</b>, so it's tracked automatically.`);
  if (row && st === 'watch') return out('reply', `👀 <b>${esc(sym)}</b> is already on your watchlist.`);
  if (row) return out('update', `👀 Added <b>${esc(sym)}</b> back to your watchlist.`, { row: { symbol: norm(row.symbol), status: 'watch' } });

  const T = 'LET(t,"NSE:"&REGEXREPLACE(INDIRECT("A"&ROW()),"-[A-Z0-9]+$",""),';
  return out('append',
    `👀 Added <b>${esc(sym)}</b> to your watchlist.\n<i>Name and prices fill in within a minute. If the name stays blank in the sheet, check that ${esc(sym)} is a valid NSE symbol.</i>`,
    { row: {
      symbol: sym, status: 'watch', last_seen: '',
      name:          `=IFERROR(${T}GOOGLEFINANCE(t,"name")),"")`,
      price:         `=IFERROR(${T}GOOGLEFINANCE(t,"price")),"")`,
      day_pct:       `=IFERROR(${T}ROUND(GOOGLEFINANCE(t,"changepct"),2)),"")`,
      week_pct:      `=IFERROR(${T}ROUND((GOOGLEFINANCE(t,"price")/INDEX(GOOGLEFINANCE(t,"close",TODAY()-7,TODAY()-2),2,2)-1)*100,2)),"")`,
      month_pct:     `=IFERROR(${T}ROUND((GOOGLEFINANCE(t,"price")/INDEX(GOOGLEFINANCE(t,"close",TODAY()-30,TODAY()-25),2,2)-1)*100,2)),"")`,
      high_52w:      `=IFERROR(${T}GOOGLEFINANCE(t,"high52")),"")`,
      from_high_pct: `=IFERROR(${T}ROUND((GOOGLEFINANCE(t,"price")/GOOGLEFINANCE(t,"high52")-1)*100,2)),"")`
    } });
}

// ---------- /unwatch SYMBOL ----------
if (cmd === '/unwatch') {
  const row = find(sym);
  const st = row ? statusOf(row) : '';
  if (row && st === 'watch') return out('update', `✅ Removed <b>${esc(sym)}</b> from your watchlist.`, { row: { symbol: norm(row.symbol), status: 'removed' } });
  if (row && (st === 'held' || st === '')) return out('reply', `💼 You hold <b>${esc(sym)}</b>. Holdings are tracked automatically and can't be unwatched.`);
  return out('reply', `<b>${esc(sym)}</b> isn't on your watchlist.`);
}

// ---------- /news and /news SYMBOL ----------
if (cmd === '/news') {
    // /news watchlist -> the watchlist digest on demand
  if (sym === 'WATCHLIST') {
    const watch = rows.filter(x => statusOf(x) === 'watch').map(perf)
      .sort((a, b) => (num(a.from_high_pct) ?? 0) - (num(b.from_high_pct) ?? 0));
    if (!watch.length) return out('reply', '👀 Your watchlist is empty.\nAdd a stock with <code>/watch SYMBOL</code>');
    const mins = Math.max(1, Math.ceil(watch.length * 25 / 60));
    return out('research', `👀 Fetching the watchlist digest for ${watch.length} stocks… about ${mins} min.`, {
      research: { mode: 'digest', style: 'watchlist', chatId: r.chatId, stocks: watch }
    });
  }
  
  if (sym) {
    const row = find(sym);
    const st = row ? statusOf(row) : '';
    const tracked = row && ['held', 'watch', ''].includes(st);
    const stock = row ? perf(row) : { symbol: sym, name: '' };
    return out('research', `📰 Fetching news for <b>${esc(sym)}</b>… about 30 seconds.`, {
      research: { mode: 'digest', style: 'single', chatId: r.chatId, stocks: [stock],
        footer: tracked ? '' : `Not on your watchlist. Send /watch ${sym} to track it.` }
    });
  }

  // All holdings: performance from Stock Names + latest ALL% from the EOD Log
  const held = rows.filter(x => ['held', ''].includes(statusOf(x)));
  if (!held.length) return out('reply', 'No held stocks found in your Stock Names tab.');

  const normDate = v => {
    const s = norm(v);
    if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
    const m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
    return m ? `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}` : '';
  };
  const latest = {};
  for (const l of $('Get EOD Log').all().map(i => i.json)) {
    const d = normDate(l.date), s = norm(l.symbol);
    if (!d || !s || norm(l.section) !== 'holding') continue;
    if (!latest[s] || d >= latest[s].d) latest[s] = { d, v: l.overall_pnl_pct };
  }

  const stocks = held.map(x => ({ ...perf(x), overall_pnl_pct: latest[norm(x.symbol)]?.v ?? '' }));
  const mins = Math.max(1, Math.ceil(stocks.length * 25 / 60));
  return out('research', `📰 Fetching news for ${stocks.length} stocks… about ${mins} min. The digest will arrive here.`, {
    research: { mode: 'digest', style: 'holdings', chatId: r.chatId, stocks }
  });
}

return out('reply', 'Unknown command. Send /help for the list.');
```

**Research Input** · export 17 Nov:

```js
// The input for the Stock Research sub-workflow (digest mode)
return [{ json: $('Handle Sheet Command').first().json.research }];
```

**Append Row Data** · export 17 Nov:

```js
// Pass only the sheet columns to the Google Sheets node
return [{ json: $('Handle Sheet Command').first().json.row }];
```

**Update Row Data** · export 17 Nov:

```js
// Pass only the sheet columns to the Google Sheets node
return [{ json: $('Handle Sheet Command').first().json.row }];
```

**Log Typed Entry** · v0.7:

```js
// What was sent (the HTML we built, so links keep their addresses: decision 6A-3)
return [{ json: { text: $('Telegram Trigger').first().json.message?.text || '', workflow: 'you', chatId: $('Route Command').first().json.chatId, from_user: true } }];
```

**Log Snapshot Entry** · v0.7:

```js
// What was sent (the HTML we built, so links keep their addresses: decision 6A-3)
const sent = $('Build Snapshot').all();
return $input.all().map((it, i) => ({ json: { text: sent[i]?.json.text ?? '', workflow: 'telegram_commands', chatId: sent[i]?.json.chatId } }));
```

**Log Reply Entry** · v0.7:

```js
// What was sent (the HTML we built, so links keep their addresses: decision 6A-3)
return [{ json: { text: $('Route Command').first().json.text, workflow: 'telegram_commands', chatId: $('Route Command').first().json.chatId } }];
```

**Log Sheet Reply Entry** · v0.7:

```js
// What was sent (the HTML we built, so links keep their addresses: decision 6A-3)
return [{ json: { text: $('Handle Sheet Command').first().json.text, workflow: 'telegram_commands', chatId: $('Route Command').first().json.chatId } }];
```

**Synth Input** · v0.8:

```js
// v0.8: /synth STOCK [weeks]
const r = $('Route Command').first().json;
return [{ json: { symbols: [r.arg], weeks: r.weeks, chatId: r.chatId } }];
```

#### Why it is built this way

- **Silent on unknown chat IDs:** a reply of any kind would confirm the bot exists.
- **`/alerts` is read-only:** reusing the scheduled monitor's escalation logic would often answer "no new alerts" during a fall already alerted, and could consume alert memory so a scheduled alert was skipped.
- **`/unwatch` sets `removed` instead of deleting:** hand-typed names survive, `/watch` restores instantly, and the EOD sync leaves `removed` rows alone unless you buy the stock.
- **No auto-watch on `/news SYMBOL`:** one-off lookups and typos would clog the weekly digest; a hint suggests `/watch` instead.
- **The Row Data code nodes:** they pass only sheet columns to the Sheets nodes, which map automatically and would otherwise try to write `action` and `text` as columns.
- **An acknowledgement before research:** digests take about 25 seconds per stock; the ack shows the command was received.
- **The old commands workflow must be unpublished** before a new version is published: a bot's updates go to one trigger only.
- **Engine commands are answered by the engine:** n8n forwards the typed text to `POST /command` and sends back the engine's HTML; every risk rule stays in one tested place. When the reply carries a `document` (a `/full` request), the file goes out with Send Document and the reply text becomes its caption.
- **Logging never slows a reply:** the four Log … Execute Workflow nodes have Wait For Sub-Workflow Completion off.
- **`/synth` runs in the background:** Run Weekly Synthesis does not wait (the synthesis can take up to 20 minutes); the result arrives from Kite – Weekly Synthesis.
- **Make File and Send Document were written without a template from the instance** (they follow n8n's documented format); check them after any re-import.

### 8. Kite – Weekly Digest

Every Saturday at 9:00 AM, sends the holdings digest, from v0.10.0 the core digest ("🏛 CORE DIGEST", when there are core rows), and then the watchlist digest. It needs no Kite login: stock lists and performance come from the Stock Names tab, returns and weekly P&L from the EOD Log. Since v0.7 it opens with the engine's "📢 This week's filings" message.

**Trigger:** Schedule Trigger named `Saturday 9 AM`, cron `0 9 * * 6`.

**Changes after the 17 Nov export:**

- v0.7: **Get Filings Opening** (`GET /digest/filings`), **Has Opening?**, **Send Filings Opening**: the week's results, announcements, ownership changes and next week's calendar, sent before the research digests.
- v0.8: unchanged. The 9:00 AM digest still runs alongside the weekly synthesis (2:00 PM since v0.8.1.1; 9:30 AM before) until the line Build Digest Requests → Run Weekly Research is removed (an open question).
- v0.10.0: **Build Digest Requests** replaced: up to three requests, holdings (status `held` or empty, not core), core (status or stock_type `core`), watchlist (status `watch`, not core), in that order.

**Wiring** (`→` = connection; If nodes: true / false output):

```text
Saturday 9 AM → Get Config
Get Config → Parse Config
Parse Config → Get Stock List
Get Stock List → Get EOD Log
Get EOD Log → Build Digest Requests
Build Digest Requests → Run Weekly Research
Parse Config → Get Filings Opening  (v0.7; an extra line, Parse Config → Get Stock List stays)
Get Filings Opening → Has Opening?  (v0.7)
Has Opening? (true) → Send Filings Opening  (v0.7)
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| Saturday 9 AM | Schedule Trigger | Cron `0 9 * * 6` | export 17 Nov |
| Get Config | Google Sheets | Get Row(s), sheet `Config`; Execute Once | export 17 Nov |
| Parse Config | Code | Code (below) | export 17 Nov |
| Get Stock List | Google Sheets | Get Row(s), sheet `Stock Names`; Execute Once; Always Output Data | export 17 Nov |
| Get EOD Log | Google Sheets | Get Row(s), sheet `EOD Log`; Execute Once; Always Output Data | export 17 Nov |
| Build Digest Requests | Code | Code (below) | (v0.10.0) (`n8n/v0.10/paste/build-digest-requests.js`) |
| Run Weekly Research | Execute Workflow | Workflow **Kite – Stock Research** | export 17 Nov |
| Get Filings Opening | HTTP Request | GET `http://risk-engine:8000/digest/filings`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; timeout 60 s | v0.7 |
| Has Opening? | If | `{{ $json.ok === true && !!$json.message }}` boolean true | v0.7 |
| Send Filings Opening | Telegram | Send Message; chat ID `{{ $('Parse Config').first.json.config.chat_id }}`; text `{{ $json.message }}`; parse mode HTML; attribution off; link preview off | v0.7 |

**Parse Config:** the shared code (Login Callback, above).

**Build Digest Requests** · (v0.10.0) (`n8n/v0.10/paste/build-digest-requests.js`; replaces the export 17 Nov code):

```js
// Builds the weekly digest requests: holdings first, then core (v0.10.0), then watchlist
const cfg = $('Parse Config').first().json.config;
const norm = v => String(v ?? '').trim();
const num = v => { const n = parseFloat(String(v ?? '').replace(/[₹%,\s]/g, '')); return isNaN(n) ? null : n; };
const rows = $('Get Stock List').all().map(i => i.json).filter(x => norm(x.symbol));
const statusOf = x => norm(x.status).toLowerCase();
const isCore = x => statusOf(x) === 'core' || norm(x.stock_type).toLowerCase() === 'core';   // v0.10.0
const cleanName = n => (/^(loading|#n\/a)/i.test(norm(n)) ? '' : norm(n));
const perf = x => ({
  symbol: norm(x.symbol), name: cleanName(x.name), price: x.price, day_pct: x.day_pct,
  week_pct: x.week_pct, month_pct: x.month_pct, from_high_pct: x.from_high_pct
});

// Latest ALL% per stock from the EOD Log (no Kite login needed on Saturdays)
const normDate = v => {
  const s = norm(v);
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
  const m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  return m ? `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}` : '';
};
const latest = {};
for (const l of $('Get EOD Log').all().map(i => i.json)) {
  const d = normDate(l.date), s = norm(l.symbol);
  if (!d || !s || norm(l.section) !== 'holding') continue;
  if (!latest[s] || d >= latest[s].d) latest[s] = { d, v: l.overall_pnl_pct };
}

const held = rows.filter(x => ['held', ''].includes(statusOf(x)) && !isCore(x))
  .map(x => ({ ...perf(x), overall_pnl_pct: latest[norm(x.symbol)]?.v ?? '' }));
const core = rows.filter(isCore).map(perf);
const watch = rows.filter(x => statusOf(x) === 'watch' && !isCore(x))
  .map(perf)
  .sort((a, b) => (num(a.from_high_pct) ?? 0) - (num(b.from_high_pct) ?? 0)); // deepest pullback first

const out = [];
if (held.length) out.push({ json: { mode: 'digest', style: 'holdings', chatId: cfg.chat_id, stocks: held } });
if (core.length) out.push({ json: { mode: 'digest', style: 'core', chatId: cfg.chat_id, stocks: core } });
if (watch.length) out.push({ json: { mode: 'digest', style: 'watchlist', chatId: cfg.chat_id, stocks: watch } });
return out;
```

#### Why it is built this way

- **No Kite on Saturdays:** you don't log in at weekends, so the stock list comes from Stock Names and ALL% from Friday's EOD Log.
- **One call, "Run once with all items":** "Run once for each item" still delivered both requests to each call in this setup, producing the holdings digest twice and no watchlist digest. One call plus per-style grouping in Build Messages is deterministic.
- **Weekly portfolio return is compounded daily:** each day's P&L is divided by that day's starting value (yesterday's close for holdings, entry cost for positions), so mid-week buys and sells don't distort it. Fewer than 5 logged days adds a note to the line.
- **Watchlist sorted by pullback:** the deepest distance below the 52-week high comes first, the most likely entry candidates.
- **Cost:** about 2 Tavily credits per stock per run; 10 stocks is about 85 credits a month.
- **The filings opening sits above the research branch on the canvas:** n8n runs the upper branch first, so the opening arrives before the digests. The engine logs it itself.

### 9. Kite – Stop Check

Runs the engine's daily sync after the close and sends the engine's message. The engine writes the whole message (stops, GTT advice, Friday review, filings section, reason prompts, replayed journal writes); this workflow only adds the chat ID and handles errors.

**Trigger:** Schedule Trigger named `After Market Close`, cron `15 16 * * 1-5`.

**Changes after the 17 Nov export:**

- None in n8n since v0.2. Everything new in the 4:15 PM message since v0.7 comes from the engine.

**Wiring** (`→` = connection; If nodes: true / false output):

```text
After Market Close → Engine Sync
Engine Sync → Get Config
Get Config → Parse Config
Parse Config → Build Message
Build Message → Send Stop Check
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| After Market Close | Schedule Trigger | Cron `15 16 * * 1-5` | v0.2 (13 Nov), unchanged |
| Engine Sync | HTTP Request | POST `http://risk-engine:8000/sync`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; timeout 180 s; On Error: Continue | v0.2 (13 Nov), unchanged |
| Get Config | Google Sheets | Get Row(s), sheet `Config`; Execute Once | v0.2 (13 Nov), unchanged |
| Parse Config | Code | Code (below) | v0.2 (13 Nov), unchanged |
| Build Message | Code | Code (below) | v0.2 (13 Nov), unchanged |
| Send Stop Check | Telegram | Send Message; chat ID `{{ $json.chatId }}`; text `{{ $json.text }}`; parse mode HTML; attribution off; link preview off; On Error: Continue | v0.2 (13 Nov), unchanged |

**Parse Config:** the shared code (Login Callback, above).

**Build Message** · v0.2 (13 Nov), unchanged:

```js
// The engine already wrote the message; this adds the chat ID and handles errors
const r = $('Engine Sync').first().json;
const cfg = $('Parse Config').first().json.config;
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const reason = r.error ? (r.error.message || JSON.stringify(r.error)) : '';
const text = r.message
  ? r.message
  : `⚠️ <b>Stop check failed</b>: ${esc(reason || 'the risk engine did not respond')}.\nIs the risk-engine container running? Check with: docker ps`;
return [{ json: { chatId: cfg.chat_id, text } }];
```

#### Why it is built this way

- **Timeout 180 s, On Error: Continue:** the sync downloads missing NSE days (and, from v0.8, index closes); a slow or absent engine still produces a message ("Stop check failed … Is the risk-engine container running?").
- **The engine logs the stop-check message itself** (capture on), so no Journal Log step is needed here.

## C. Workflows added in v0.7 and v0.8

Imported from files (`Workflows → Import from file`); credentials are set after import. IDs are assigned by n8n at import and are not yet recorded.

### 10. Kite – Journal Log (v0.7, sub-workflow)

Logs one sent message in the engine's journal (`POST /journal/message`), then resends anything still waiting. When the engine does not answer after 4 tries, the message is kept in the Data Table `journal_failed` and resent automatically later; when the engine answers but cannot store it, the engine keeps its own copy (replayed at the next stop check) and n8n records it as `engine_kept`. At most 3 Telegram warnings a day. Called (without waiting) by 9 Execute Workflow nodes: Telegram Commands (4), EOD Report (3), Intraday Monitor (1), Stock Research (1).

**Trigger:** Execute Workflow Trigger (`When Called`), Accept all data. Callers send `{ text, workflow, kind?, from_user?, sent_at?, chatId }`. It does not need to be activated.

**Changes after the 17 Nov export:**

- v0.7 deployment fix (20 Nov): **Mark Sent** column values re-entered (they were emptied when the table was picked); `status` is now an expression that marks a resend `sent` only when the engine stored it.
- v0.7 deployment fix (20 Nov): **Engine Kept It?** added between Post to Engine and Get Waiting; **Prepare Failure** code replaced; **Warn Logging Failed** text replaced (two kinds of failure).

**Wiring** (`→` = connection; If nodes: true / false output):

```text
When Called → Post to Engine
Post to Engine (error output) → Prepare Failure
Get Waiting → Any Waiting?
Any Waiting? (true) → Resend Waiting
Resend Waiting (success) → Mark Sent
Prepare Failure → Get Today Failures
Get Today Failures → Decide Warning
Decide Warning → Save Failure
Save Failure → Warn?
Warn? (true) → Warn Logging Failed
Post to Engine (success) → Engine Kept It?  (DF-4)
Engine Kept It? (true) → Prepare Failure  (DF-4)
Engine Kept It? (false) → Get Waiting  (DF-4)
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| When Called | Execute Workflow Trigger | When executed by another workflow; Accept all data (passthrough) | v0.7 |
| Post to Engine | HTTP Request | POST `http://risk-engine:8000/journal/message`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ JSON.stringify({ text: $json.text \|\| '', workflow: $json.workflow \|\| '', kind: $json.kind \|\| null, from_user: !!$json.from_user, sent_at: $json.sent_at \|\| null }) }}`; timeout 60 s; On Error: Continue (using error output); Retry On Fail, Max Tries 4, Wait 5000 ms | v0.7 |
| Get Waiting | Data Table | Get, table `journal_failed`; where `status` = `waiting`; Always Output Data | v0.7 |
| Any Waiting? | If | `{{ !!$json.key }}` boolean true | v0.7 |
| Resend Waiting | HTTP Request | POST `http://risk-engine:8000/journal/message`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ $json.payload }}`; timeout 60 s; On Error: Continue (using error output) | v0.7 |
| Mark Sent | Data Table | Upsert, table `journal_failed`; where `key` = `{{ $('Get Waiting').item.json.key }}`; columns: `key` = `{{ $('Get Waiting').item.json.key }}`, `status` = `{{ $json.ok === false ? ($json.reason === 'disabled' ? 'capture_off' : 'engine_kept') : 'sent' }}`, `sent_at` = `{{ $now.setZone('Asia/Kolkata').toFormat('yyyy-MM-dd HH:mm:ss') }}` | v0.7 (values per DF-2 fix) |
| Prepare Failure | Code | Code (below) | v0.7 (`prepare-failure-df4.js`) |
| Get Today Failures | Data Table | Get, table `journal_failed`; where `failed_day` = `{{ $('Prepare Failure').first.json.failed_day }}`; Always Output Data | v0.7 |
| Decide Warning | Code | Code (below) | v0.7 |
| Save Failure | Data Table | Upsert, table `journal_failed`; where `key` = `{{ $json.key }}`; columns: `key` = `{{ $json.key }}`, `failed_day` = `{{ $json.failed_day }}`, `failed_at` = `{{ $json.failed_at }}`, `status` = `{{ $json.status }}`, `warned` = `{{ $json.warned }}`, `payload` = `{{ $json.payload }}`, `error` = `{{ $json.error }}` | v0.7 |
| Warn? | If | `{{ $('Decide Warning').first.json.warn }}` boolean true | v0.7 |
| Warn Logging Failed | Telegram | Send Message; chat ID `{{ $('Decide Warning').first.json.chatId }}`; text: see below; parse mode HTML; attribution off; link preview off | v0.7 |
| Engine Kept It? | If | `{{ $json.ok === false && $json.reason !== 'disabled' }}` boolean true | v0.7 |

**Prepare Failure** · v0.7 (`prepare-failure-df4.js`):

```js
// Keep a message that could not be logged, and warn (decisions B2, 6A-D; DF-4, 20 Nov):
// - the risk engine did not answer after 4 tries: kept here as 'waiting' and resent automatically;
// - the engine answered but could not store it (ok: false): the engine kept it itself (its failed/ folder,
//   eng journal-replay), so it is recorded here as 'engine_kept' and NOT resent (no duplicates).
const input = $('When Called').first().json;
const e = $input.first().json || {};
const engineKept = e.ok === false;
let raw;
if (engineKept) {
  raw = (e.error || 'the engine could not store it')
      + (e.failure_id ? ` (engine failure ID ${e.failure_id})` : '')
      + (e.saved_for_replay === false ? ' (the engine could NOT save it for replay)' : '');
} else {
  raw = e.error ? (e.error.message || e.error.description || JSON.stringify(e.error)) : (e.message || 'the risk engine did not answer');
}
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const payload = { text: input.text || '', workflow: input.workflow || '', kind: input.kind || null,
                  from_user: !!input.from_user, sent_at: input.sent_at || $now.setZone('Asia/Kolkata').toFormat("yyyy-MM-dd'T'HH:mm:ss") };
return [{ json: { key: `${$execution.id}-${Date.now()}`, failed_day: $now.setZone('Asia/Kolkata').toFormat('yyyy-MM-dd'),
                  failed_at: $now.setZone('Asia/Kolkata').toFormat('yyyy-MM-dd HH:mm:ss'),
                  status: engineKept ? 'engine_kept' : 'waiting', engine_kept: engineKept,
                  payload: JSON.stringify(payload), error: esc(String(raw).slice(0, 500)), chatId: input.chatId || '' } }];
```

**Decide Warning** · v0.7:

```js
// At most 3 warnings a day in Telegram (decision 6A-D); every failure is still kept
const f = $('Prepare Failure').first().json;
const warnedToday = $input.all().map(i => i.json).filter(r => r.key && r.warned === 'yes').length;
const warn = warnedToday < 3 && !!f.chatId;
return [{ json: { ...f, warned: warn ? 'yes' : 'no', warn } }];
```

**Warn Logging Failed**, field Text · v0.7:

```text
{{ $('Decide Warning').first().json.engine_kept ? '⚠️ <b>Message logging failed</b> at ' + $('Decide Warning').first().json.failed_at + ': the risk engine answered but could not store the message. The engine kept it; recover it on the Mac with: eng journal-replay\nError: ' + $('Decide Warning').first().json.error : '⚠️ <b>Message logging failed</b> at ' + $('Decide Warning').first().json.failed_at + ': the risk engine did not answer after 4 tries. The message is kept in n8n (Data Table journal_failed) and will be resent automatically when the engine answers.\nError: ' + $('Decide Warning').first().json.error }}
```

#### Why it is built this way

- **4 tries, 5 s apart, then keep it:** "retry 3–4 times; if it still fails, keep the exact error and the full payload, carry on, and make it replayable".
- **No duplicates:** a message the engine kept is not resent by n8n; the engine's copy is replayed instead (approved 20 Nov).
- **Capture switched off (`reason: disabled`) gives no warning:** it is deliberate.
- **At most 3 warnings a day** (decision 6A-D), counted over both kinds of failure.
- **After picking the Data Table in Mark Sent or Save Failure, check the column values are still filled**.

### 11. Kite – Morning Brief (v0.7)

Sends the engine's Morning Brief at 8:50 AM on weekdays, with or without a Kite login: today's and this week's calendar, new filings, results and ownership changes not announced before, new analyses with `/full` links, and NSE problems. "Nothing today" doubles as a heartbeat. The engine logs the brief itself.

**Trigger:** Schedule Trigger `Weekdays 8:50`, cron `50 8 * * 1-5`.

**Wiring** (`→` = connection; If nodes: true / false output):

```text
Weekdays 8:50 → Get Config
Get Config → Parse Config
Parse Config → Get Brief
Get Brief → Brief Ready?
Brief Ready? (true) → Send Brief
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| Weekdays 8:50 | Schedule Trigger | Cron `50 8 * * 1-5` | v0.7 |
| Get Config | Google Sheets | Get Row(s), sheet `Config` | v0.7 |
| Parse Config | Code | Code (below) | v0.7 |
| Get Brief | HTTP Request | POST `http://risk-engine:8000/brief`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ JSON.stringify({ watchlist: [] }) }}`; timeout 60 s | v0.7 |
| Brief Ready? | If | `{{ $json.ok === true }}` boolean true | v0.7 |
| Send Brief | Telegram | Send Message; chat ID `{{ $('Parse Config').first.json.config.chat_id }}`; text `{{ $json.message }}`; parse mode HTML; attribution off; link preview off | v0.7 |

**Parse Config:** the shared code (Login Callback, above).

#### Why it is built this way

- **The watchlist is not sent here** (`watchlist: []`): the engine uses the last list Kite – Filings Fetch sent.
- **Brief Ready? stops quietly when filings are switched off** (`ok: false, reason: disabled`).
- **Announced once:** each filing, result or ownership change appears in whichever comes first, the 8:50 brief or the 4:15 PM stop check.

### 12. Kite – Filings Fetch (v0.7; Build Fetch Request replaced in v0.8 and v0.10.0)

Three schedules in one workflow: the NSE fetch for holdings and watchlist (8:30 AM and 4:00 PM weekdays, 8:30 AM Saturday), the nightly back-fill (8:30 PM, the next round due), and the AI queue (every hour at:05, 7 AM to 10 PM). Every engine call returns at once; the engine works in the background.

**Trigger:** Three Schedule Triggers: `Fetch Times` (`30 8 * * 1-5`, `0 16 * * 1-5`, `30 8 * * 6`), `Nightly Back-fill` (`30 20 * * *`), `AI Every Hour` (`5 7-22 * * *`).

**Changes after the 17 Nov export:**

- v0.8: **Build Fetch Request** replaced: it also sends the Stock Names `sector_index` column (`sectors`).
- v0.10.0: **Build Fetch Request** replaced again: it also sends `core` (rows with status or stock_type `core`), and such rows are no longer in `watchlist`. The engine remembers the list (journal meta key `core`). Build Back-fill Request is unchanged: the nightly back-fill uses the remembered core list.

**Wiring** (`→` = connection; If nodes: true / false output):

```text
Fetch Times → Get Stock List
Get Stock List → Build Fetch Request
Build Fetch Request → Fetch Filings
Nightly Back-fill → Get Stock List (Back-fill)
Get Stock List (Back-fill) → Build Back-fill Request
Build Back-fill Request → Back-fill Filings
AI Every Hour → Run AI Queue
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| Fetch Times | Schedule Trigger | Cron `30 8 * * 1-5`, `0 16 * * 1-5`, `30 8 * * 6` | v0.7 |
| Get Stock List | Google Sheets | Get Row(s), sheet `Stock Names` | v0.7 |
| Build Fetch Request | Code | Code (below) | (v0.10.0) (`n8n/v0.10/paste/build-fetch-request.js`) |
| Fetch Filings | HTTP Request | POST `http://risk-engine:8000/filings/fetch`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ JSON.stringify($json) }}`; timeout 60 s | v0.7 |
| Nightly Back-fill | Schedule Trigger | Cron `30 20 * * *` | v0.7 |
| Get Stock List (Back-fill) | Google Sheets | Get Row(s), sheet `Stock Names` | v0.7 |
| Build Back-fill Request | Code | Code (below) | v0.7 |
| Back-fill Filings | HTTP Request | POST `http://risk-engine:8000/filings/backfill`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ JSON.stringify($json) }}`; timeout 60 s | v0.7 |
| AI Every Hour | Schedule Trigger | Cron `5 7-22 * * *` | v0.7 |
| Run AI Queue | HTTP Request | POST `http://risk-engine:8000/ai/run`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ JSON.stringify({}) }}`; timeout 60 s | v0.7 |

**Build Fetch Request** · (v0.10.0) (`n8n/v0.10/paste/build-fetch-request.js`; replaces the v0.8 code):

```js
// Picks the fetch from the time (Indian time) and sends the watchlist: Stock Names rows marked 'watch' (decision R3)
// v0.8: also sends each stock's sector_index column (the NSE index you chose for it; decision V8-F1)
// v0.10.0: also sends the core stocks: rows with status 'core' or stock_type 'core' (your portfolio outside Zerodha)
const now = $now.setZone('Asia/Kolkata');
const mode = now.weekday === 6 ? 'saturday' : (now.hour < 12 ? 'morning' : 'evening');
const rows = $input.all().map(i => i.json);
const isCore = r => String(r.status ?? '').trim().toLowerCase() === 'core' || String(r.stock_type ?? '').trim().toLowerCase() === 'core';
const core = [...new Set(rows.filter(isCore)
  .map(r => String(r.symbol ?? '').trim().toUpperCase()).filter(Boolean))];
const watchlist = [...new Set(rows
  .filter(r => String(r.status ?? '').trim().toLowerCase() === 'watch' && !isCore(r))
  .map(r => String(r.symbol ?? '').trim().toUpperCase()).filter(Boolean))];
const sectors = {};
for (const r of rows) {
  const sym = String(r.symbol ?? '').trim().toUpperCase();
  const idx = String(r.sector_index ?? '').trim();
  if (sym && idx) sectors[sym] = idx;
}
return [{ json: { mode, watchlist, core, sectors, holdings: true, wait: false } }];
```

**Build Back-fill Request** · v0.7:

```js
// Nightly: the engine runs the next back-fill round that is due (round 1, then round 2, then nothing) (decision 6B-4)
const watchlist = [...new Set($input.all().map(i => i.json)
  .filter(r => String(r.status ?? '').trim().toLowerCase() === 'watch')
  .map(r => String(r.symbol ?? '').trim().toUpperCase()).filter(Boolean))];
return [{ json: { watchlist, holdings: true, wait: false } }];
```

#### Why it is built this way

- **The fetch mode comes from the clock** (Indian time): Saturday → `saturday`, before noon → `morning`, else `evening`.
- **The watchlist travels with each fetch** and the engine remembers it for the brief and the 4:15 PM section.
- **The hourly AI run** resumes work stopped by Gemini's daily limits, so the queue finishes by itself.
- **The 4:00 PM fetch** leaves 15 minutes before the stop check, so the day's filings make the 4:15 PM section.

### 13. Kite – Weekly Synthesis (v0.8)

Saturday 2:00 PM (Indian time) for holdings and the watchlist, and `/synth STOCK [weeks]` from Telegram: engine prepare → a news search only for stocks with fewer than 2 archived articles in a week (Stock Research in archive-only mode) → the engine runs the synthesis (up to 20 minutes) → the messages, split under 3,800 characters. On the first Saturday of a month it also sends the report card (`/card`).

**Trigger:** Schedule Trigger `Saturday 14:00` (cron `0 14 * * 6`, Saturday 2:00 PM Indian time; the first-Saturday report card moves with it), and Execute Workflow Trigger `When Called` (from Telegram Commands, for `/synth`). Must be **active**.

**v0.10.0:** **Build Saturday Request** replaced: each row sent in `stocks` also carries `stock_type`, so the engine adds core rows (🏛 blocks after holdings, before the watchlist).

**Schedule from 25 Nov 2026 (v0.8.1.1):** the trigger's cron is now **`0 14 * * 6` (Saturday 2:00 PM)**, after Google's daily Gemini reset at 1:30 PM Indian time; the first-Saturday report card moves with it. Before this change the trigger was named `Saturday 9:30` with cron `30 9 * * 6` (Saturday 9:30 AM, v0.8); that is historical. The importable workflow file of 26 Nov names the node `Saturday 14:00`, as the wiring and node table below do. The change is in `n8n/v0.8.1.1/n8n-changes.md`.

**Message log (P17, fixed in v0.10.1):** The workflow sends the synthesis messages through Telegram and still does not call the Journal Log workflow; from v0.10.1 the **engine** logs each message it returns from `POST /synthesis/run` (capture on), so `/history` shows the Saturday and `/synth` messages. No n8n change was needed.

**Wiring** (`→` = connection; If nodes: true / false output):

```text
Saturday 14:00 → Get Config
Get Config → Parse Config
Parse Config → Get Stock List
Get Stock List → Build Saturday Request
Build Saturday Request → Prepare
Build Saturday Request → First Saturday?
When Called → Build Manual Request
Build Manual Request → Prepare
Prepare → Synthesis On?
Synthesis On? (true) → Need News?
Synthesis On? (false) → Off Message
Need News? (true) → News Search Input
Need News? (false) → Run Synthesis
News Search Input → Search News
Search News → Run Synthesis
Run Synthesis → Split Messages
Split Messages → Send Synthesis
First Saturday? (true) → Get Card
Get Card → Card On?
Card On? (true) → Send Card
Off Message → Send Synthesis
```

| Node | Type | Configuration | Since |
| --- | --- | --- | --- |
| Saturday 14:00 | Schedule Trigger | Cron `0 14 * * 6` (Saturday 2:00 PM; `Saturday 9:30`, `30 9 * * 6` before 25 Nov) | v0.8; schedule v0.8.1.1 |
| Get Config | Google Sheets | Get Row(s), sheet `Config` | v0.8 |
| Parse Config | Code | Code (below) | v0.8 |
| Get Stock List | Google Sheets | Get Row(s), sheet `Stock Names` | v0.8 |
| Build Saturday Request | Code | Code (below) | (v0.10.0) (`n8n/v0.10/paste/build-saturday-request.js`) |
| When Called | Execute Workflow Trigger | When executed by another workflow; Accept all data (passthrough) | v0.8 |
| Build Manual Request | Code | Code (below) | v0.8 |
| Prepare | HTTP Request | POST `http://risk-engine:8000/synthesis/prepare`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ JSON.stringify({ stocks: $json.stocks, symbols: $json.symbols, weeks: $json.weeks, sectors: $json.sectors, chat_id: $json.chat_id }) }}`; timeout 60 s | v0.8 |
| Synthesis On? | If | `{{ $json.ok === true }}` boolean true | v0.8 |
| Need News? | If | `{{ ($json.search \|\| []).length > 0 }}` boolean true | v0.8 |
| News Search Input | Code | Code (below) | v0.8 |
| Search News | Execute Workflow | Workflow **Kite – Stock Research**; Wait For Sub-Workflow Completion on; Always Output Data | v0.8 |
| Run Synthesis | HTTP Request | POST `http://risk-engine:8000/synthesis/run`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ JSON.stringify({ symbols: $('Prepare').first.json.symbols, weeks: $('Prepare').first.json.ends.length, end: $('Prepare').first.json.ends.slice(-1)[0], chat_id: $('Prepare').first.json.chat_id, fresh: !!$('Prepare').first.json.fresh }) }}`; timeout 1200 s; On Error: Continue; Execute Once | v0.8 |
| Split Messages | Code | Code (below) | v0.8 |
| Send Synthesis | Telegram | Send Message; chat ID `{{ $json.chatId }}`; text `{{ $json.text }}`; parse mode HTML; attribution off; link preview off | v0.8 |
| First Saturday? | If | `{{ $json.firstSaturday === true }}` boolean true | v0.8 |
| Get Card | HTTP Request | POST `http://risk-engine:8000/command`; header `X-Engine-Key` = `{{ $env.ENGINE_KEY }}`; body (JSON) `{{ JSON.stringify({ text: '/card' }) }}`; timeout 120 s | v0.8 |
| Card On? | If | `{{ $json.ok === true && !String($json.message \|\| '').includes('switched off') }}` boolean true | v0.8 |
| Send Card | Telegram | Send Message; chat ID `{{ $('Build Saturday Request').first.json.chat_id }}`; text `{{ $json.message }}`; parse mode HTML; attribution off; link preview off | v0.8 |
| Off Message | Code | Code (below) | v0.8 |

**Parse Config:** the shared code (Login Callback, above).

**Build Saturday Request** · (v0.10.0) (`n8n/v0.10/paste/build-saturday-request.js`; replaces the v0.8 code):

```js
// v0.8: the Saturday run: holdings and watchlist from Stock Names, with each stock's sector_index (decisions V8-3, V8-F1)
const rows = $input.all().map(i => i.json).filter(r => String(r.symbol ?? '').trim());
const stocks = rows.map(r => ({ symbol: String(r.symbol).trim().toUpperCase(), status: String(r.status ?? '').trim().toLowerCase(),
                               stock_type: String(r.stock_type ?? '').trim().toLowerCase() }));   // v0.10.0: core rows
const sectors = {};
for (const r of rows) {
  const s = String(r.sector_index ?? '').trim();
  if (s) sectors[String(r.symbol).trim().toUpperCase()] = s;
}
const now = $now.setZone('Asia/Kolkata');
return [{ json: { stocks, symbols: [], weeks: 1, sectors, chat_id: String($('Parse Config').first().json.config.chat_id ?? ''),
                  firstSaturday: now.day <= 7 } }];
```

**Build Manual Request** · v0.8:

```js
// v0.8: /synth STOCK [weeks] from Telegram (decision V8-F3)
const i = $input.first().json;
const symbols = (Array.isArray(i.symbols) ? i.symbols : [i.symbol]).map(s => String(s ?? '').trim().toUpperCase()).filter(Boolean);
const weeks = Math.max(1, Math.min(parseInt(i.weeks, 10) || 1, 8));
return [{ json: { stocks: [], symbols, weeks, sectors: {}, chat_id: String(i.chatId ?? ''), fresh: true, firstSaturday: false } }];
```

**News Search Input** · v0.8:

```js
// v0.8: only stocks with too few archived articles this week get a fresh news search (decision V8-2); archive only, no message
const p = $('Prepare').first().json;
return [{ json: { mode: 'digest', style: 'archive', chatId: p.chat_id, stocks: p.search.map(s => ({ symbol: s })) } }];
```

**Split Messages** · v0.8:

```js
// One Telegram message per item; a failure is reported, never silent
const r = $input.first().json;
const chatId = $('Prepare').first().json.chat_id;
if (r.ok !== true) {
  const why = r.error ? (r.error.message || r.error.description || 'no answer') : (r.message || r.reason || 'unknown');
  const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  return [{ json: { chatId, text: `⚠️ <b>Weekly synthesis failed</b>: ${esc(String(why).slice(0, 300))}. On the Mac: ai-status, ai-calls` } }];
}
return (r.messages || []).map(text => ({ json: { chatId, text } }));
```

**Off Message** · v0.8:

```js
// /synth while the synthesis is switched off: say so (the Saturday run stays silent)
let chatId = '';
try { chatId = $('Build Manual Request').first().json.chat_id; } catch (e) { return []; }
return [{ json: { chatId, text: '⚠️ The weekly synthesis is switched off. On the Mac: <code>settings --synthesis-enabled on</code> (analysis must be on too).' } }];
```

#### Why it is built this way

- **The archive first:** most weeks need no extra search, because Stock Research archives every article it uses.
- **Search News waits** for Stock Research to finish (so the new articles are archived before the synthesis runs); Telegram's Run Weekly Synthesis does not wait for this workflow.
- **Run Synthesis has a 20-minute timeout and continues on error;** the engine waits up to 15 minutes for another AI run to finish first.
- **A failed or switched-off run says so** (Off Message → Send Synthesis).
- **First Saturday = day 1–7 of the month** (Indian time), decision C6.

## D. Route Command (current) and the BotFather menu

**Route Command** (Kite – Telegram Commands), v0.8, file `n8n/route_command.js`. Replace the node's whole JavaScript with this text. (The v0.7 version is `n8n/v0.7/route_command.js`; the v0.6 version is in the 17 Nov export.)

```js
// Checks the sender and works out which command was sent
const msg = $('Telegram Trigger').first().json.message || {};
const cfg = $('Parse Config').first().json.config;

// Only your own chat ID may use this bot
const chatId = String(msg.chat?.id ?? '');
const authorized = !!cfg.chat_id && chatId === String(cfg.chat_id).trim();

// "/news@YourBot icicibank" -> command "/news", arg "ICICIBANK"
const parts = String(msg.text || '').trim().split(/\s+/);
const command = (parts[0] || '').toLowerCase().replace(/@.*$/, '');
const arg = (parts[1] || '').toUpperCase().replace(/[^A-Z0-9&\-]/g, '');

const loginUrl = `https://kite.zerodha.com/connect/login?v=3&api_key=${$env.KITE_API_KEY}`;
const link = `<a href="${loginUrl.replace(/&/g, '&amp;')}">👉 Tap here to log in to Kite</a>`;

const kiteCommands = ['/portfolio', '/alerts'];
const sheetCommands = ['/news', '/watch', '/unwatch', '/watchlist'];
const engineCommands = ['/size', '/stop', '/risk', '/review', '/why', '/reason', '/noreason', '/day', '/history', '/alertstats',
                        '/calendar', '/filings', '/results', '/mgmt', '/reports', '/full', '/card', '/thesis'];   // answered by the risk engine
const weeks = Math.max(1, Math.min(parseInt(parts[2], 10) || 1, 8));   // /synth STOCK [weeks], v0.8

let route = 'reply';
let text = '';
if (engineCommands.includes(command) || /^\/full_a\d+$/.test(command)) {   // /full_A12 carries its ID
  route = 'engine';
} else if (command === '/synth' && arg) {   // v0.8: news search in n8n, synthesis in the engine (Kite – Weekly Synthesis)
  route = 'synth';
} else if (command === '/synth') {
  text = 'Please add a stock symbol, for example:\n<code>/synth ASIANPAINT</code> or <code>/synth ASIANPAINT 3</code> (weeks, up to 8)';
} else if (kiteCommands.includes(command)) {
  route = 'kite';
} else if (sheetCommands.includes(command) && !(['/watch', '/unwatch'].includes(command) && !arg)) {
  route = 'sheet';
} else if (['/watch', '/unwatch'].includes(command)) {
  text = `Please add a stock symbol, for example:\n<code>${command} ICICIBANK</code>`;
} else if (command === '/login') {
  text = `🔑 <b>Kite login</b>\n${link}`;
} else {
  text = [
    '🤖 <b>Kite Monitor</b>',
    '',
    '<b>Portfolio</b>',
    '/portfolio · live snapshot of your holdings',
    '/alerts · check alert thresholds right now',
    '',
    '<b>News</b>',
    '/news · news digest for all your holdings',
    '/news SYMBOL · news for one stock',
    '/news watchlist · news digest for your watchlist',
    '',
    '<b>Watchlist</b>',
    '/watchlist · performance of stocks you watch',
    '/watch SYMBOL · add a stock to your watchlist',
    '/unwatch SYMBOL · remove it',
    '',
    '<b>Risk</b>',
    '/size STOCK AMOUNT STOP MAXRISK [@PRICE] · how many shares fit your risk',
    '   STOP: a price (843), a % (14%) or atr',
    '/stop STOCK PRICE · chart stop for your latest buy (or 14%, or clear)',
    '/risk · heat, largest risks, stops below breakeven',
    '/review · weekly review preview (today as the week\'s close)',
    '',
    '<b>Your journal</b>',
    '/noreason [STOCK] · orders that have no reason yet, with their references (T41)',
    '/reason T41 reason · record why for that order (once; up to 100 words)',
    '/why STOCK reason · why you bought (your latest buy order)',
    '/why STOCK sell reason · why you sold (your latest sale)',
    '/why STOCK · show the reasons you recorded',
    '/day DATE · your portfolio on any past date, e.g. /day 2024-06-14',
    '/history STOCK [days] · one timeline: trades, stops, alerts, news, filings, your reasons',
    '/alertstats [days] · which alerts were useful and which were noise',
    '',
    '<b>Filings and results</b>',
    '/calendar [days] · results dates, board meetings, ex-dates (next 7 days)',
    '/filings STOCK [days] · announcements (last 30 days)',
    '/results STOCK [quarters] · quarterly numbers with year-on-year change (last 4)',
    '',
    '<b>Analysis</b>',
    '/mgmt STOCK [quarters] · what management said, and their delivery record',
    '/reports STOCK [n] · the latest analyses (10)',
    '/full_A12 · the full analysis as a file (also /full STOCK mgmt)',
    '/synth STOCK [weeks] · weekly synthesis now: what happened, thesis, sector (1 week, up to 8)',
    '/thesis STOCK · check your reasons against the latest evidence',
    '/card [month] · monthly report card (last month; /card this, /card 2026-11)',
    '',
    '/login · get the Kite login link',
    '/help · show this list'
  ].join('\n');
}

return [{ json: {
  authorized, command, arg, weeks, chatId, replyTo: msg.message_id, route,
  isPortfolio: route === 'kite',
  isEngine: route === 'engine',
  needsSheet: route === 'sheet',
  text
} }];
```

**BotFather** → `/setcommands` → the bot → paste this list (`n8n/botfather_commands.txt`, v0.8):

```text
portfolio - Live snapshot of your holdings
alerts - Check alert thresholds right now
news - News digest (add a symbol, or "watchlist")
watchlist - Performance of stocks you watch
watch - Add a stock to your watchlist
unwatch - Remove a stock from your watchlist
size - How many shares fit your risk: STOCK AMOUNT STOP MAXRISK
stop - Set the chart stop for your latest buy: STOCK PRICE
risk - Heat, largest risks, stops below breakeven
review - Weekly review preview
noreason - Orders without a reason, with their references
reason - Record why for one order: T41 reason
why - Record why for your latest buy or sale: STOCK reason
day - Your portfolio on a past date: 2024-06-14
history - One stock's timeline: STOCK [days]
alertstats - Which alerts were useful and which were noise
calendar - Results dates, board meetings, ex-dates: [days]
filings - A stock's announcements: STOCK [days]
results - A stock's quarterly numbers: STOCK [quarters]
mgmt - What management said: STOCK [quarters]
reports - A stock's analyses: STOCK [n]
full - A full analysis as a file: A12 or STOCK mgmt
synth - Weekly synthesis now: STOCK [weeks]
thesis - Check your reasons against the latest evidence: STOCK
card - Monthly report card: [month]
login - Get the Kite login link
help - Show all commands
```

The v0.6 paste file for the engine route, `n8n/engine_command_nodes.json` (Is Engine?, Engine Command, Send Engine Reply), is already part of workflow 7 above.

## E. Change map since the 17 Nov export

| Version | Workflow | Node(s) | Change | File |
| --- | --- | --- | --- | --- |
| v0.7 | Kite – Journal Log | whole workflow | New sub-workflow | `n8n/v0.7/new-workflows/Kite – Journal Log.json` |
| v0.7 | Kite – Morning Brief | whole workflow | New | `n8n/v0.7/new-workflows/Kite – Morning Brief.json` |
| v0.7 | Kite – Filings Fetch | whole workflow | New | `n8n/v0.7/new-workflows/Kite – Filings Fetch.json` |
| v0.7 | Kite – Telegram Commands | Route Command | Replaced | `n8n/v0.7/route_command.js` |
| v0.7 | Kite – Telegram Commands | Log Typed/Snapshot/Reply/Sheet Reply (+ Entry), Has Document?, Make File, Send Document | Added | `n8n/v0.7/paste/telegram-commands.json` |
| v0.7 | Kite – EOD Report | Log Report, Log Skip Notice, Log Multi-day Alert (+ Entry) | Added | `n8n/v0.7/paste/eod-report.json` |
| v0.7 | Kite – Intraday Monitor | Log Alerts (+ Entry) | Added | `n8n/v0.7/paste/intraday-monitor.json` |
| v0.7 | Kite – Stock Research | Log Messages (+ Entry), Build Archive, Archive Articles | Added | `n8n/v0.7/paste/stock-research.json` |
| v0.7 | Kite – Weekly Digest | Get Filings Opening, Has Opening?, Send Filings Opening | Added | `n8n/v0.7/paste/weekly-digest.json` |
| v0.7 | Kite – Journal Log | Mark Sent | Column values re-entered; status expression | `n8n/v0.7/n8n-changes.md` §9 a |
| v0.7 | Kite – Journal Log | Engine Kept It?, Prepare Failure, Warn Logging Failed | Added / replaced | `n8n/v0.7/paste/journal-log-df4.json`, `prepare-failure-df4.js`, §9 b |
| v0.7 (after v0.7.1) | Kite – Stock Research | Archive Failed?, Warn Archive Failed | Added | `n8n/v0.7/paste/stock-research-df4.json` |
| v0.8 | Stock Names sheet | `sector_index` | New column | — |
| v0.8 | Kite – Filings Fetch | Build Fetch Request | Replaced | `n8n/v0.8/paste/build-fetch-request.js` |
| v0.8 | Kite – Stock Research | Build Messages | Replaced (archive-only mode) | `n8n/v0.8/paste/build-messages.js` |
| v0.8 | Kite – Weekly Synthesis | whole workflow | New, active | `n8n/v0.8/new-workflows/Kite – Weekly Synthesis.json` |
| v0.8 | Kite – Telegram Commands | Route Command | Replaced | `n8n/route_command.js` |
| v0.8 | Kite – Telegram Commands | Is Synth?, Synth Ack, Synth Input, Run Weekly Synthesis | Added; Needs Sheet? (false) rewired | `n8n/v0.8/paste/telegram-commands-v08.json` |
| v0.8 | BotFather | command menu | Replaced | `n8n/botfather_commands.txt` |
| v0.8.1.1 | Kite – Weekly Synthesis | Saturday 9:30 (Schedule Trigger) | Cron `30 9 * * 6` → `0 14 * * 6` | `n8n/v0.8.1.1/n8n-changes.md` |
| v0.10.0 | Stock Names sheet | `stock_type`; status `core` | New column and status value | `n8n/v0.10/n8n-changes.md` |
| v0.10.0 | Kite – EOD Report | Find Status Changes | Replaced (skips core rows) | `n8n/v0.10/paste/find-status-changes.js` |
| v0.10.0 | Kite – Filings Fetch | Build Fetch Request | Replaced (sends `core`) | `n8n/v0.10/paste/build-fetch-request.js` |
| v0.10.0 | Kite – Weekly Synthesis | Build Saturday Request | Replaced (sends `stock_type`) | `n8n/v0.10/paste/build-saturday-request.js` |
| v0.10.0 | Kite – Weekly Digest | Build Digest Requests | Replaced (third digest, core) | `n8n/v0.10/paste/build-digest-requests.js` |
| v0.10.0 | Kite – Stock Research | Build Messages | Replaced ("🏛 CORE DIGEST") | `n8n/v0.10/paste/build-messages.js` |

**Unchanged since the export:** Kite – Login Callback, Kite – Login Reminders, Kite – Get Portfolio, Kite – Stop Check.

