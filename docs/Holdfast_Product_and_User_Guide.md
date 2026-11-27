---
title: "Holdfast: Product and User Guide (v8)"
subtitle: "27 November 2026 · engine v0.10.1 live"
---

# How to use this guide

This guide is the operating manual of Holdfast. It explains **what the product does for you, when, what you will see, what controls it and what state it is in**, so you can run the system without opening the code.

It describes engine version 0.10.1. Sample stocks and figures in it are illustrations.

**Release history**

| Release | Deployed | What it changed for you | Where in this guide |
|---|---|---|---|
| **v0.7.0** | 19–20 Nov | Stages 6A capture, 6B filings and results, 6C AI analysis, and `/day`, `/history`, `/alertstats`: all deployed, checked and switched on (story check and corporate-action adjustment stay off) | Sections 7–10 |
| **v0.7.1** | 20 Nov | The journal no longer locks; each stop check replays failed journal writes and says so (`🔁 Journal …`); a Mac `eng sync` no longer logs the message as sent; setting `journal_busy_seconds` | 4.3, 7, 12.3 |
| **v0.7.2** | 20 Nov | Every Gemini request is logged in full (`eng ai-calls`); Gemini usage counts on **Google's day** (midnight Pacific), not the Indian day; temporary errors move to the next model; jobs that keep failing are stopped for good, reported once and listed (`eng ai-cancelled`) | 9.3, 9.4 |
| **v0.8.0** | 20 Nov | Report card `/card`; sector context (each stock against the Nifty 50 and its NSE sector index); thesis check `/thesis`; weekly synthesis on Saturday 9:30 AM and `/synth` | Section 10, 4.2, 11, 12.3 |
| **v0.8.1** | 22 Nov | The test build: 666 tests; **outside text is marked as data in every AI prompt** (prompt versions -2); ten small fixes (clearer `/size`, `/synth` and `eng import` errors, failed NSE price days listed in the stop check, `/docs` pages off, `eng card` follows its switch); dead code removed | 9.4, 13.5, 13.6, 14.5 |
| **v0.8.1.1** | 25 Nov | `/synth` refuses a stock the system has never seen; the **Saturday synthesis (and the first-Saturday card) at 2:00 PM**; no Gemini request may hang longer than 200 s; syntheses finished late are announced in the next brief or stop check; `eng ai-probe` and settable model chains (model names your key does not have can be removed) | 4.2, 9.3, 10.4, 12.3, 13.5 |
| **v0.9.0** | 25 Nov | **Automatic checks of every AI analysis** (quotes on the cited page, numbers against NSE, synthesis and thesis-check structure): a ⚠️ Check line under an analysis that fails, an "Automatic checks" section in `/full` files, `eng ai-eval` | 9.5, 11 |
| **v0.10.0** | 26 Nov | **Core stocks:** your portfolio outside Zerodha gets filings, results, AI analyses, the weekly synthesis, sector context and the thesis check, marked 🏛, never positions or stops. A `stock_type` column in Stock Names; a third Saturday digest "🏛 CORE DIGEST"; switch `core_enabled` (on) | 10.6, 11, 12.1 |
| **v0.10.1** | 27 Nov | **The messages report a stop condition instead of telling you to sell:** "🔴 Stop condition … X: N shares" in the stop check, "Stop condition" in the weekly review and `/review`, "set one GTT for N shares", "Discipline after stop conditions" in the report card. Weekly synthesis messages are now in the message log (`/history`); the EOD Log's `quantity` column holds numbers; `eng filings-status` counts 🏛 core stocks, `eng filings-fetch` / `filings-backfill` cover core and watchlist stocks; `/thesis` tells a core stock without a reason to use `/why` | 4.3, 6.5, 7, 10.2, 10.3, 13.5.5, 13.6, Appendix B |

**"As built" notes** (Section 13.5) say what the system does with bad input, missing data and failures. They were read from the code and are checked by its tests.

**Status labels used everywhere in this guide**

| Label | Meaning |
|---|---|
| ✅ **Live** | Built, deployed and checked |
| ⏸ **Built, kept off** | In the code, but off until an open question is decided (16.2) |
| ❓ **Open question** | Not built, because a question is open (16.2) |
| 📝 **Planned** | Specified or agreed, not built |
| 💡 **Idea** | On the backlog, not specified |

**Where to look**

| I want to… | Go to |
|---|---|
| See what exists and in what state, on one page | Section 2 (Where everything stands) |
| Know what to do today, this week, this month | Section 3 (Your routine) |
| Understand a message I received | Section 4 (What arrives automatically), then the job's section |
| Understand how my stops are calculated | Section 6 (Protecting your money) |
| Find a Telegram command | [Appendix A](Holdfast_Product_and_User_Guide.md#appendix-a--every-telegram-command) |
| Find a Mac command | [Appendix B](Holdfast_Product_and_User_Guide.md#appendix-b--every-mac-command) |
| Know what a switch or setting does | Section 11 and [Appendix C](Holdfast_Product_and_User_Guide.md#appendix-c--every-switch-and-setting-in-one-list) |
| Fix something | Section 13 (When something goes wrong) |
| Know what happens with bad input, missing data or a failure; known problems | Sections 13.5 and 13.6; open ones in [open-issues.md](open-issues.md) |
| Know how the AI's quality is checked | Section 9.5 (AI evaluation) |
| See how the pieces fit | Section 14 (How it is built) |
| Know what is not done | Section 16 (Roadmap and open questions) |

**Companion documents** (in this `docs/` folder)

| Document | Use it for |
|---|---|
| [Architecture and Rebuild Guide](Holdfast_Architecture_and_Rebuild_Guide.md) and its [n8n code appendix](Holdfast_Architecture_Appendix_n8n_code.md) | Rebuilding the system from nothing; every endpoint, table and workflow; the n8n code in full |
| [Product decisions](product-decisions.md) | The problem, the users, the main decisions and their trade-offs |
| [CHANGELOG](../CHANGELOG.md) | Every release |

---

# 1. The product in one page

**What it is.** Holdfast watches your Zerodha satellite portfolio every trading day, tells you on Telegram what matters, and manages risk with one tested stop per stock, so that a fall is caught within the week and a winner is not sold on noise. It also **remembers** everything (messages, articles, your reasons, daily risk), **reads what your companies officially file** with NSE, with AI analysis of results and earnings calls, and **looks back** for you: a weekly synthesis of each stock, a check of your reasons against the evidence, and a monthly report card. Since v0.10.0 your **core** portfolio, held outside Zerodha, gets the same research and analysis, marked 🏛, without positions or stops.

**The problem it solves.** Satellite stocks can fall 20–30% while the Kite app goes unopened. GTTs set at each purchase were never updated, so old shares sat behind stale stops while new shares carried their own: in November 2026 every holding was split across GTTs, short on quantity or unprotected. News told you what journalists wrote, then forgot it; official filings (results, orders, promoter activity, earnings calls) were not followed at all.

**What it will never do.** It places, changes or deletes **no orders and no GTTs**. Kite access is read-only. It **never recommends buying or selling securities**: it reports portfolio information, calculated stop levels, stop-condition status, GTT alignment, risk metrics and company information, and all investment decisions remain with you. Every change in your account is made by you. (Stage 4 would let you approve a GTT change with one tap; it needs decisions first and is not built.)

**The six jobs it does for you**

| # | Job | In plain words | Runs on | Status |
|---|---|---|---|---|
| 1 | **Watching** | Login link, drop alerts during the day, end-of-day report, news research, Saturday digests, watchlist | n8n | ✅ Live |
| 2 | **Protecting** | One thesis stop per stock from all your buys, weekly review and stop-condition notification, disaster GTT comparison, heat, sizing | Risk engine | ✅ Live (v0.6) |
| 3 | **Remembering** | Configured messages and your commands, every article, a daily risk snapshot, your reason for each order, your old Telegram history | Engine + n8n | ✅ Live (v0.7, 19 Nov) |
| 4 | **Company disclosures** | NSE announcements, results numbers, calendar, insider and promoter activity, Morning Brief | Engine + n8n | ✅ Live (v0.7, 20 Nov) |
| 5 | **AI analysis** | One-line filing summaries, results analysis, management view of each earnings call, promises tracker, full reports as files, a log of every AI call, automatic checks of every analysis (9.5) | Engine (Gemini) | ✅ Live (v0.7–v0.7.2, 20 Nov; story check ⏸) |
| 6 | **Looking back** | Your portfolio on any past date, one stock's full timeline, which alerts were useful; weekly synthesis, thesis check, sector context, monthly report card | Engine + n8n | ✅ Live (v0.7 and v0.8, 20 Nov) |

**Principles the whole product follows**

| Principle | What it means for you |
|---|---|
| Catch a meaningful fall within the week; keep winners running | Stops are judged on **weekly** closes; the GTT is only insurance against a collapse |
| Zero running cost | Free tiers only (Kite Personal, Gemini and Groq free tiers, Tavily free, NSE public data) |
| Telegram is the daily interface, but only one channel | Analyses are written in full and stored; Telegram gets a summary and a `/full_A12` link to the whole thing |
| Someone must know when something fails | Failures appear in Telegram (a dated note) **and** in the engine log; nothing fails silently |
| New parts can never break old ones | Every part (capture, filings, analysis, card, sector, thesis, synthesis) has its own switch, and none of them can stop the 4:15 PM stop check from arriving |
| Numbers you may want to change are settings | Changed only from the Mac (`eng settings`), never from Telegram |
| AI output is measured, not trusted | Every AI call is logged; every analysis is checked against its sources by code; a prompt changes only with evidence (9.5) |
| Indian time everywhere | Every time in messages and storage is Asia/Kolkata |

---

# 2. Where everything stands

## 2.1 The stages, in plain words

| Stage | What it gave you | Engine | When | Status |
|---|---|---|---|---|
| Before the stages | The original **n8n monitor**: workflows for login, intraday alerts, end-of-day report, news research, digests, Telegram commands, Google Sheet settings | none | Before Nov 2026 | ✅ Live |
| **0 · Foundations** | Git, [`backup.sh`](../backup.sh), n8n pinned to 2.46.4, a public tunnel limited to webhooks, a fixed Docker Compose project name | – | 15 Nov | ✅ Done |
| **1 · Live connection** | The risk engine reads Kite (holdings, today's trades, GTTs), imports your Console tradebook, keeps the trade ledger; the 4:15 PM Stop Check workflow; the login token reaches the engine automatically | v0.1–v0.2 | 12–13 Nov | ✅ Live, verified |
| **2 · Prove the rules** | NSE price history from Jan 2024; the **replay lab** that tests stop rules on your real trades (daily, then weekly); the rules in Section 6 | v0.3–v0.5.1 | 15 Nov | ✅ Done |
| **3 · Rules live + risk commands** | Weekly ATR × 2 default stop, weekly peak, thesis-stop memory, Friday weekly review, reports a stop-condition notification after two consecutive weekly closes below the thesis stop, disaster GTT 1R below; `/size`, `/stop`, `/risk`, `/review` | **v0.6** | Live since 16 Nov | ✅ Live |
| **4 · GTT approve-and-apply** | One tap in Telegram changes the GTT in Kite, with safety checks | – | – | 📝 Planned; needs decisions first (16.1) |
| **5 · Web app** | Private pages: portfolio, stock detail, what-if, sizing, journal, replay; full analyses shown as they are | – | – | 📝 Planned |
| **6A · Capture** | Message log, article archive, daily risk snapshots, your reasons, Telegram import | **v0.7** (v0.7.1 lock fix) | 19–20 Nov | ✅ Live |
| **6B · Filings and results** | NSE filings, results, calendar, ownership; Morning Brief; "Filings today"; Saturday opening | **v0.7** | 20 Nov | ✅ Live (corporate-action adjustment ⏸ ) |
| **6C · Management commentary** | AI analyses on Gemini: filing summaries, results analysis, management view, promises tracker, story check; AI call log | **v0.7**, **v0.7.2** | 20 Nov | ✅ Live (story check ⏸ ) |
| **7 · Analysis (part 1)** | `/day`, `/history`, `/alertstats` | **v0.7** | 19 Nov | ✅ Live |
| **7 · Analysis (part 2)** | Weekly synthesis, thesis check, monthly report card `/card`, sector context | **v0.8** | 20 Nov | ✅ Live |
| (no stage) · Test build | Stronger tests; prompts mark outside text as data; ten small fixes; dead code removed | **v0.8.1** | 22 Nov | ✅ Live |
| (no stage) · Synthesis fixes | `/synth` unknown symbols, Saturday time, Gemini time limit, model chains | **v0.8.1.1** | 25 Nov | ✅ Live |
| (no stage) · AI evaluation | Automatic checks of the AI analyses | **v0.9.0** | 25 Nov | ✅ Live (checks on) |
| (no stage) · Core stocks | Research and analysis for your portfolio outside Zerodha, marked 🏛 | **v0.10.0** | 26 Nov | ✅ Live |
| (no stage) · Wording and small fixes | Stop-condition wording, synthesis messages logged, EOD Log quantity, core-stock follow-ups | **v0.10.1** | 27 Nov | ✅ Live |

## 2.2 Feature map: every feature on one page

| Feature | Job | Stage | Status | Switch | Where you see it |
|---|---|---|---|---|---|
| Morning login link and reminders | Watching | v1 | ✅ | – | Telegram, 8:45 AM onwards |
| Token handoff to the engine | Watching | 1 | ✅ | – | "Logged in to Kite" confirmation |
| Intraday drop alerts | Watching | v1 | ✅ | – | Telegram, during market hours |
| End-of-day report | Watching | v1 | ✅ | – | Telegram, 3:45 PM |
| Multi-day drop alert | Watching | v1 | ✅ | – | Inside the EOD run |
| Fall research with sources | Watching | v1 | ✅ | – | After the EOD report |
| Saturday holdings and watchlist digests | Watching | v1 | ✅ | – | Saturday 9:00 AM |
| `/portfolio`, `/alerts`, `/news`, `/watchlist`, `/watch`, `/unwatch`, `/login`, `/help` | Watching | v1 | ✅ | – | Commands |
| Trade ledger, tranches, one thesis stop per stock | Protecting | 1–3 | ✅ | – | Stop check, `/risk` |
| Weekly ATR × 2 default stop, weekly peak, profit ladder | Protecting | 3 | ✅ | – | Stop check |
| Friday weekly review and stop-condition notification | Protecting | 3 | ✅ | – | Friday 4:15 PM |
| Disaster GTT advice (1R below) | Protecting | 3 | ✅ | – | Stop check "GTT changes" |
| `/size`, `/stop`, `/risk`, `/review` | Protecting | 3 | ✅ | – | Commands |
| Replay lab | Protecting | 2 | ✅ | – | Mac (`eng replay`) |
| Message log (configured messages sent, including the weekly synthesis from v0.10.1, and commands typed) | Remembering | 6A | ✅ | capture | `eng journal-info`, `/history` |
| Article archive (full text) | Remembering | 6A | ✅ | capture | `/history`, used by analyses |
| Daily risk snapshot | Remembering | 6A | ✅ | capture | `/day` |
| Reasons per order (`/noreason`, `/reason`, `/why`, prompts) | Remembering | 6A | ✅ | capture | Commands, stop check "Your reasons" |
| Telegram history import | Remembering | 6A | ✅ | – (Mac command) | `/history`, `/alertstats` |
| NSE filings, results, calendar, ownership | Disclosures | 6B | ✅ | filings | Brief, stop check, Saturday |
| Morning Brief (8:50 AM heartbeat) | Disclosures | 6B | ✅ | filings | Telegram, weekdays 8:50 AM |
| "📢 Filings today" in the stop check | Disclosures | 6B | ✅ | filings | 4:15 PM |
| Saturday "This week's filings" opening | Disclosures | 6B | ✅ | filings | Saturday, before the digests |
| `/calendar`, `/filings`, `/results` | Disclosures | 6B | ✅ | filings | Commands |
| Back-fill: 4 + 4 quarters of history | Disclosures | 6B | ✅ | filings | Nightly, automatic |
| Corporate-action adjustment (bonus, split) | Disclosures | 6B | ⏸ | adjust | Stops and R in today's share basis |
| AI one-line summaries of material filings | AI analysis | 6C | ✅ | analysis | Brief, stop check |
| Results analysis | AI analysis | 6C | ✅ | analysis | `/reports`, `/full` |
| Management view of each call | AI analysis | 6C | ✅ | analysis | `/mgmt`, brief or stop check, `/full` |
| Promises tracker and delivery record | AI analysis | 6C | ✅ | analysis | `/mgmt` |
| Story check | AI analysis | 6C | ⏸ | story check | Saturday digest (when on) |
| `/mgmt`, `/reports`, `/full`, `/full_A12` | AI analysis | 6C | ✅ | analysis | Commands; `.md` file in Telegram |
| `/day`, `/history`, `/alertstats` | Looking back | 7 | ✅ | – (work with capture off) | Commands |
| Banks/NBFC results, auditor flag, pledges | Disclosures | 6B | ❓ | – | Not built |
| Same-day buy price from positions | Protecting | – | ❓ | – | Not built |
| Telegram alert when a backup fails | Safety | – | ❓ | – | Not built |
| AI call log (every Gemini request, prompt and reply) | AI analysis | 6C (v0.7.2) | ✅ | analysis | `eng ai-calls`, `eng ai-cancelled` |
| Automatic checks of every AI analysis | AI analysis | – (v0.9.0) | ✅ | ai_checks | ⚠️ Check lines, `/full` files, `eng ai-eval` |
| Model probe and settable model chains | AI analysis | – (v0.8.1.1) | ✅ | – | `eng ai-probe`, `eng settings --set ai_flash_models=…` |
| Core stocks (portfolio outside Zerodha): filings, AI analyses, synthesis, thesis check, sector | Looking back | – (v0.10.0) | ✅ | core | 🏛 in the brief, stop check, `/calendar`, the Saturday digest and synthesis |
| Weekly synthesis (holdings and watchlist) | Looking back | 7 (v0.8) | ✅ | synthesis (+ analysis) | Saturday 2:00 PM, `/synth` |
| Thesis check against your reasons | Looking back | 7 (v0.8) | ✅ | thesis | Synthesis, next stop check or brief (⚠️ contradicts), `/thesis` |
| Sector context (Nifty 50 and NSE sector index) | Looking back | 7 (v0.8) | ✅ | sector | Synthesis, `/card`, `eng sector-indices` |
| Monthly report card `/card` | Looking back | 7 (v0.8) | ✅ | card | First Saturday of the month, `/card` |

---

# 3. Your routine

One tap a day keeps everything running; the weekly stop review is recorded on Friday and its status is reported in the next scheduled check.

## 3.1 Every trading day

| When | What you do | Why | Status |
|---|---|---|---|
| **8:50 AM** | Glance at the **Morning Brief**. If it has not arrived by about 8:55 AM, the Mac or the system needs attention | It is sent every weekday, even when there is nothing to say ("Nothing today."): it doubles as a heartbeat | ✅ |
| After 8:45 AM (log in **after 6 AM**) | Tap the login link; log in on Zerodha's page | Kite tokens expire about 6 AM; the token also reaches the engine automatically | ✅ |
| 8:45 AM to about 4:30 PM | Keep the Mac awake and online; Docker Desktop and your tunnel running | Everything runs on the Mac | ✅ |
| 3:45 PM | Glance at the EOD report | A missing report is the sign something is wrong | ✅ |
| **4:15 PM** | Read the **stop check**; if you decide to change a GTT it reports as different, do it in Kite by hand. Also read "📢 Filings today" and answer any "✍️ Your reasons" prompt | GTTs drift as you buy, sell and as stops rise | ✅ |

## 3.2 On every trade

| When | What you do | Why | Status |
|---|---|---|---|
| Before a buy | `/size STOCK AMOUNT STOP MAXRISK` | Checks the buy against your maximum loss; offers "invest less" or "tighter stop" if over | ✅ |
| After a buy | `/stop STOCK PRICE` with your chart support | Your chart stop beats any default; without it the weekly ATR × 2 default applies | ✅ |
| After a buy or sale | Record **why**: `/why STOCK reason` (latest buy), `/why STOCK sell reason` (latest sale), or `/reason T41 reason` for a specific order; `/noreason` lists orders still missing one | The thesis check (Section 10.3) has nothing to check without them, and a later review needs them. The 4:15 PM message prompts you for orders up to 4 days old | ✅ |

## 3.3 Every week

| When | What you do | Why | Status |
|---|---|---|---|
| **Friday 4:15 PM** | Read the **weekly review** inside the stop check | Thesis stops are judged on the week's close | ✅ |
| **Monday 4:15 PM** (the next scheduled check) | Read the reported stop-condition status: a stock marked 🔴 has had two consecutive weekly closes below its thesis stop | The notification is informational: it reports the state of the rule, not a recommendation. Any investment decision is yours, made independently | ✅ |
| Saturday 9:00 AM | Read "📢 This week's filings", then the holdings, 🏛 core and watchlist digests | Weekly view of what the companies filed and what the news said | ✅ |
| **Saturday 2:00 PM** | Read the **🧭 weekly synthesis**: each holding and watchlist stock's week against the Nifty 50 and its sector, what happened, the thesis verdict, what to watch. On the first Saturday of the month, the **📋 report card** comes first | One place for the week; a ⚠️ marks a thesis the evidence contradicts | ✅ |
| Saturday | Run [`./backup.sh`](../backup.sh) from the project folder | A fresh backup (pauses n8n about a minute). From v0.7 it also backs up `journal.db` and the reports | ✅ |

## 3.4 Every month and less often

| When | What you do | Why |
|---|---|---|
| Monthly | `eng settings --capital VALUE` with the account's current value | Risk budgets follow the account |
| Monthly | Prune old backups; check Tavily usage; glance at `eng ai-status` and `eng ai-cancelled` | Free tiers stay free; disk stays tidy |
| Every few months | Re-run the replay (`eng replay`, `eng replay --by-stock`) | Rules re-checked as trades accumulate |
| Every January | Paste NSE holidays into the Holidays tab of the Google Sheet | No free holiday feed |
| First Saturday of the month | Read the **report card** (`/card` any time; `/full_A…` for the whole card) | How the rules and your discipline did last month |
| When you add a stock | Fill its `sector_index` in Stock Names with a name from `eng sector-indices` (blank if none fits) | Without it the stock is compared with the Nifty 50 only |
| When you add a **core** stock (held outside Zerodha) | A row in Stock Names with status **`core`** and stock_type **`core`** (NSE-listed shares only), its `sector_index` if you have one; then `/why STOCK your reason` so the thesis check has something to check | Never status `held` for a core row (10.6) |
| After a results season | Check that `/results` and `/mgmt` for a few holdings make sense against the published PDFs | AI readings are interpretation; spot-check them |

**Your own open question: acting on Friday instead of Monday.** Whether you, as the investor, would rather act on a stop condition on Friday afternoon (2–3 PM, before the close) to avoid Monday gaps is a portfolio-management question for you, not a Holdfast instruction or capability (16.2). The system reports the two-week condition in the next scheduled check after the Friday review.

---

# 4. What arrives automatically

All times are Indian time. Weekday messages are skipped on weekends; the n8n monitoring workflows also skip the NSE holidays in your Holidays tab. Sample numbers in this guide are illustrative.

## 4.1 A normal trading day

| Time | Message or activity | Sent by | Status |
|---|---|---|---|
| 7:05 AM, then hourly to 10:05 PM | AI queue works through pending analyses (no message unless something new or a failure) | Kite – Filings Fetch → engine | ✅ |
| 8:30 AM | NSE filings fetch (overnight filings, calendar for today and the next 7 days) — no message | Kite – Filings Fetch → engine | ✅ |
| 8:45 AM, then 9:10 AM to 3:10 PM hourly while not logged in | Login link | Kite – Login Reminders | ✅ |
| **8:50 AM** | **🌅 Morning Brief** | Kite – Morning Brief → engine | ✅ |
| After you log in | "Logged in to Kite" confirmation; the token goes to the engine | Kite – Login Callback | ✅ |
| 9:15 AM to 3:30 PM, every 30 minutes, only when a level is newly crossed | Drop alerts: stock down 5/10/15%, portfolio down 3/6%, stock 20% below your buy price | Kite – Intraday Monitor | ✅ |
| **3:45 PM** | **EOD report**: totals, every holding, today's buys; plus a multi-day drop alert (15% over 5 logged days) and fall research for stocks down 5% or more (at most 5) | Kite – EOD Report + Stock Research | ✅ |
| 4:00 PM | Evening NSE filings fetch — no message | Kite – Filings Fetch → engine | ✅ |
| **4:15 PM** | **🛡 Stop check** (Friday: with the weekly review). The engine also downloads the day's NSE index closes for sector context (v0.8) and replays any failed journal writes (v0.7.1) | Kite – Stop Check → engine | ✅ |
| 8:30 PM (every night) | Back-fill of older quarters, until complete — no message | Kite – Filings Fetch → engine | ✅ |

**Note on the intraday schedule.** n8n wakes the monitor every 15 minutes; the monitor only checks on the interval set in the Config sheet (`intraday_interval_min`, 30), between 9:15 AM and 3:30 PM.

## 4.2 Saturday

| Time | What | Status |
|---|---|---|
| 8:30 AM | NSE fetch catching up the whole week | ✅ |
| 9:00 AM | **📢 This week's filings** (results, material announcements, ownership changes, next week's calendar), then the **holdings digest**, the **🏛 core digest** (v0.10.0) and the **watchlist digest** | ✅ |
| **2:00 PM** | **📋 Report card** for last month (first Saturday of the month only), then the **🧭 Weekly synthesis** (Kite – Weekly Synthesis; Section 10.4) | ✅ (v0.8; 2:00 PM since v0.8.1.1) |
| 8:30 PM | Back-fill continues | ✅ |

The 9:00 AM digests and the 2:00 PM synthesis both arrive on Saturday (whether to drop the digests is an open question, 16.2).

## 4.3 The stop check (4:15 PM), section by section

The stop check shows **only what needs attention**. In v0.7 the sections come in this order (each appears only when it has something):

| # | Section | What it tells you | Status |
|---|---|---|---|
| 1 | 🔴 **Stop condition** | Stocks for which the rule has recorded two consecutive weekly closes below the thesis stop, with the shares the rule covers ("X: 4 shares · closed … ≤ stop …"); an informational status, not a sell recommendation (v0.10.1 wording; "Sell today" before) | ✅ |
| 2 | ⚙️ **GTT changes** (GTT alignment) | Compares your existing GTTs with the calculated disaster-stop level and reports the differences: a missing GTT, a different trigger or quantity, several GTTs that could be one, or leftovers, with the calculated trigger and limit values. It is not a recommendation to sell the stock | ✅ |
| 3 | 🆕 **New buys without a chart stop** | The default stop the engine used, and the reply to set yours | ✅ |
| 4 | 🗓 **Weekly review** (Fridays only) | 🔴 stop condition (closed below the stop two weeks running) · 🟡 below the stop this week (watch: one more weekly close below is a stop condition) · 🟢 above; informational rule statuses | ✅ |
| 5 | 📢 **Filings today** | New results, material filings, ownership changes for holdings and 👀 watchlist; new AI analyses with their `/full_A12` link; NSE problems | ✅ (filings switch) |
| 6 | ✍️ **Your reasons** | One line per recent order without a reason: "T41 · Bought ASIANPAINT 10 @ ₹2,390.40 (3 fills): reply /reason T41 …" | ✅ (capture switch) |
| 7 | ✅ Nothing to do | "All N GTTs correct. Nothing to do." when sections 1–4 are empty | ✅ |
| 8 | Heat | "Heat 0.42% of capital (cap 5%)" | ✅ |
| 9 | ⚠️ **Check** | Problems: quantity mismatches with Kite, missing price history, and (v0.7) dated capture notes such as "Capture problem on 19 Nov 2026 (snapshot): … Stop check unaffected"; (v0.8) "Index closes not downloaded: …" if the index step fails | ✅ |
| 9a | 🔁 **Journal** (v0.7.1) | Only when failed journal writes were replayed or still fail: "🔁 Journal: N failed writes brought back; ⚠️ M still failing (…)" | ✅ |
| 9b | ⚠️ **Thesis** (v0.8) | A thesis check that **contradicts** your reasons, announced once here or in the Morning Brief, whichever comes first | ✅ |
| 9c | ⚠️ **AI** | AI jobs stopped for good: "⚠️ AI: N analysis job(s) failed after retries: … Never run again; on the Mac: ai-cancelled" (inside "📢 Filings today", so only with filings on) | ✅ |
| 9d | 🧭 **Late syntheses** (v0.8.1.1) | Inside "📢 Filings today": a synthesis finished after the Saturday run stopped waiting, "🧭 STOCK weekly synthesis (week to …): … /full_A…", once each | ✅ |
| 9e | ⚠️ **Check** under an analysis (v0.9.0) | When an automatic check of that analysis failed (9.5), e.g. "⚠️ Check: 2 of 9 quotes not on the cited page" | ✅ |
| 10 | Footer | "Thesis stops are checked weekly; GTTs sit 1R lower as disaster stops. Nothing was changed in your account." | ✅ |

Example (illustrative; every line reports a rule status or a calculated value, not a recommendation):

```text
🛡 Stop check · 20 Nov 2026

🔴 Stop condition (two weekly closes below the thesis stop)
• ETERNAL: 4 shares · closed ₹255.00 ≤ stop ₹262.40 (2026-W46)

⚙️ GTT changes
• INFY: No GTT: set one GTT for 6 shares, trigger ₹1,412.80, limit ₹1,384.50

🗓 Weekly review · 20 Nov 2026
🟡 Below the stop this week (watch: one more weekly close below is a stop condition)
• HINDUNILVR: close ₹2,380.00 ≤ stop ₹2,402.50
🟢 Above the stop
• ASIANPAINT: +3.40R · close ₹2,462.30 · stop ₹2,215.00

📢 Filings today (holdings and 👀 watchlist)
• 📊 HINDUNILVR Q2 FY27: revenue ₹17,543 Cr, net profit ₹2,844 Cr
• ⚠️ ASIANPAINT: promoter holding 52.63% → 52.65%, +0.02 points

✍️ Your reasons (so a later review knows why)
• T41 · Bought ASIANPAINT 10 @ ₹2,390.40 (3 fills): reply /reason T41 …

Heat 0.42% of capital (cap 5%)
```

## 4.4 The Morning Brief (8:50 AM, weekdays) ✅

| Part | Content |
|---|---|
| Header | "🌅 Morning Brief · Thu 19 Nov 2026" |
| **Today** | Results, board meetings and ex-dates today (📅 calendar, 💰 ex-date) |
| **This week** | The same for the next 7 days, with the day |
| **New filings** | Filings not announced before (each item is announced **once**, in whichever message comes first: this brief or the 4:15 PM stop check) |
| NSE problems | If the last fetch had problems or stopped early, they are listed — even on a quiet day |
| Quiet day | "Nothing today." |
| Footer | "Holdings and 👀 watchlist (N stocks) · next 7 days · filings not announced before" |

It works with or without a Kite login: without one it uses the engine's last known holdings plus your watchlist.

---

# 5. Job 1 · Watching (monitoring) ✅

All monitoring runs in n8n and is unchanged in v0.7, except that its messages are logged (Section 7) and Stock Research archives its articles.

| Feature | What it does | When | Controlled by |
|---|---|---|---|
| **Login link** | Sends the Zerodha login link; repeats hourly until you log in | 8:45 AM, then 9:10 AM–3:10 PM hourly | Login Reminders; `/login` any time |
| **Token handoff** | After login, saves the session and sends the token to the engine (`POST /session`) | On login | Login Callback |
| **Intraday alerts** | Alerts when a stock falls 5/10/15% on the day, the portfolio 3/6%, or a stock is 20% below your buy price; each level only once when newly crossed | Every 30 min, 9:15 AM–3:30 PM | Config tab: `stock_drop_steps`, `portfolio_drop_steps`, `buy_price_drop_steps`, `intraday_interval_min` |
| **EOD report** | Totals, every holding, today's buys; writes the EOD Log tab | 3:45 PM | EOD Report |
| **Multi-day alert** | A stock down 15% over the last 5 logged trading days | With the EOD report | `multiday_drop_pct`, `multiday_window_days` |
| **Fall research** | For stocks down 5% or more (at most 5): why it fell, with sources (Tavily search + AI summary) | After the EOD report | `research_threshold_pct`, `research_max_stocks`; LLM Chain tab |
| **Weekly digests** | Holdings digest, 🏛 core digest (v0.10.0), then watchlist digest: last 14 days of news with a returns table | Saturday 9:00 AM | Weekly Digest |
| **Watchlist** | Day, week, month moves and distance from the 52-week high for stocks marked `watch` | `/watchlist` | Stock Names tab; `/watch`, `/unwatch` |
| **Commands** | `/portfolio`, `/alerts`, `/news`, `/news SYMBOL`, `/news watchlist`, `/watchlist`, `/watch`, `/unwatch`, `/login`, `/help` | Any time | Telegram Commands; only your chat ID gets answers |

**Prices in monitoring.** Your holdings are live from Kite; the watchlist comes from Google Finance and lag up to 20 minutes.

**News quality** depends on what sources publish; the links are always there to check. To fix research for a stock with a confusing name, type over its name in the Stock Names tab (ITC is named "Gold price India" so research looks at gold).

---

# 6. Job 2 · Protecting your money (the risk system) ✅

Each stock has **one thesis stop**, judged on **weekly closes**, and **one GTT** placed 1R lower as a **disaster stop**. The thesis stop is where your reason for holding is wrong; the GTT is insurance for when you are unavailable.

## 6.1 Every buy is a tranche with its own risk

Each buy (one order's fills) is a **tranche** with an initial stop:

- **your chart stop**, if you gave one (`/stop STOCK PRICE`, or `/stop STOCK 14%`), or
- the **default**: **weekly ATR × 2** below the buy (the stock's average weekly range over 14 weeks, measured before the buy, times two). If there is not enough price history, the fallback is 10% below the buy.

Its **1R** = buy price − initial stop, per share.

> Buy 50 at ₹100, stop ₹90 → 1R = ₹10 per share, ₹500 planned risk.

## 6.2 One thesis stop for the whole stock

The thesis stop is the **highest** of four candidates, and it **never moves down**:

| Candidate | Meaning |
|---|---|
| Highest tranche stop | No tranche loses more than it planned |
| Profit-locking ladder | At +1R the stop moves to breakeven, at +2R it locks +1R, at +3R +2R, then trails 1R below the peak |
| Risk-budget floor | The whole stock cannot lose more than 1% of capital versus cost |
| Previous stop | Stops never move down (the engine remembers the thesis stop) |

A manual override, when set (`eng price SYMBOL --override`), always wins. The **peak** used by the ladder is the highest **weekly** close since the oldest held buy.

Example: 50 at ₹100, 100 at ₹150, 20 at ₹180, price ₹185 → average ₹138.82, 1R ₹13.88, position at +3.3R → ladder stop **₹171.12** beats the highest tranche stop (₹162).

## 6.3 Breakeven

**Breakeven of held shares** = average cost plus a 0.15% cost buffer. After partial sells, **breakeven of the whole trade** also counts profit already booked. `/risk` lists stops still below breakeven.

## 6.4 Selling: first-in, first-out

When you sell, the oldest shares go first, as demat does. Positions are tracked by **ISIN**, so a series change (ETERNAL → ETERNAL-BE) stays one position. A sale larger than the shares on record (older trades missing) is counted, not dropped: see 13.5.1 (known problem [P2](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)).

## 6.5 The weekly decision

1. Each Friday at 4:15 PM, the week's close is compared with the thesis stop in force that week.
2. Below once → 🟡 **watch**.
3. Below **two consecutive weeks** → 🔴 a **two-week stop condition**, reported in the next scheduled check (Monday's stop check) and repeated in each daily stop check while the shares are held. This is an informational status, not a sell recommendation; what to do is your decision.
4. Back above → resets to 🟢.

`/review` previews this any day, using today's price as the week's close (nothing is recorded). For holidays and missed Fridays, see 13.5.5 (known problem [P4](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)).

## 6.6 The GTT is the disaster stop

The calculated GTT level is **1R below the thesis stop**, with the limit price 2% below the trigger so a fast fall still fills. It sells automatically only in a genuine collapse, on any day, even if you are away. A GTT placed at the thesis level is flagged, because it would sell on ordinary intraday dips. **You place and change GTTs yourself in Kite**; the stop check reports how your GTTs differ from the calculated level, with the trigger and limit values.

## 6.7 Heat

Heat = the total you would lose versus cost if every thesis stop hit at once, as a share of capital. Cap: 5%. Shown at the bottom of every stop check and in `/risk`.

## 6.8 The risk commands

| Command | What it does |
|---|---|
| `/size STOCK AMOUNT STOP MAXRISK [@PRICE]` | Shares for the amount; checks the risk against your maximum. STOP is a price (`2100`), a percentage (`14%`) or `atr`. Price is live for stocks you hold, yesterday's NSE close otherwise, or your `@2440`. Amounts accept `20000`, `20k`, `1.5L` |
| `/stop STOCK PRICE` | Sets the chart stop for your latest buy (`14%` of that buy, or `clear`); replies with the new thesis stop and the GTT to set |
| `/risk` | Heat, largest risks, stops below breakeven, weekly closes below the stop |
| `/review` | Weekly review preview with today's price as the week's close |

A stop, `%`, price, amount or max risk that is not a usable number is refused with a clear message (13.5.1). Over your limit, `/size` offers **A** keep your chart stop and buy less (recommended) or **B** keep the amount and tighten the stop (with a warning that it sits above your support). It also warns when a stop is more than 50% below the price (a likely typo), when the risk exceeds the per-stock budget, or when total heat would exceed the cap. A stop at or above the buy price is rejected.

```text
/size HINDUNILVR 20000 2100 2000
📐 HINDUNILVR at ₹2,450.00 (NSE close of 2026-11-12) · stop ₹2,100.00 (14.3%, your chart stop) · 1R = ₹350.00/share
❌ ₹20,000 → 8 shares, risk ₹2,800: over your ₹2,000 limit
A. Invest less (keeps your stop): 5 shares, ₹12,250, risk ₹1,750 ✅
B. Tighter stop (keeps your amount): 8 shares, stop ₹2,200.00, risk ₹2,000 ⚠️ ₹100.00 above your stop at ₹2,100.00
```

## 6.9 Reconciliation with Kite

Each sync compares the engine's ledger with Kite's holdings. A ⚠️ under "Check" means they disagree, usually because older trades are missing from the imported tradebook, a bonus or split happened, or a buy was made outside the system. The fix is to import the right Console tradebook (`eng import FILE`). Kite's trade API only gives **today's** trades: a day without a sync must be recovered from Console.

## 6.10 The replay lab and the other tools

| Tool | Use it for | Where |
|---|---|---|
| **Replay lab** | What different stop rules would have done with your real trades; how the current rules were chosen | `eng replay`, `eng replay --by-stock`, `--mode daily`, `--symbol ASIANPAINT`, `--variant "…"` |
| **Excel simulator** | All stocks from a pasted tradebook; sizing; journal in R | `R_Multiple_Risk_Simulator.xlsx` (pre-v0.6 defaults) |

Read replay results for **consistency across stocks** and **whipsaws**, not only the top average: the rules rest on 5 positions and are the best-supported choices so far, not proven settings.

---

# 7. Job 3 · Remembering (Stage 6A Capture) ✅

**Switch:** `capture_enabled` (**on** since 19 Nov). Everything goes into a new database, **`journal.db`**, which is **irreplaceable** and backed up by [`backup.sh`](../backup.sh). Nothing is ever deleted .

| Feature | What it does | Details and decisions |
|---|---|---|
| **Message log** | The configured Telegram messages you receive are stored with their kind, the stocks they mention, and their links (heading and address, plus the original HTML). From v0.10.1 the weekly synthesis messages (Saturday and `/synth`) are logged by the engine too, so `/history` shows them (13.6, P17 fixed) | Skipped kinds: login, acknowledgement, help, usage . The engine logs its own messages (stop check, brief, Saturday opening, command replies); n8n logs the rest through **Kite – Journal Log** after 8 send nodes (6A-L). The same text within 2 minutes is stored once (6A-dup) |
| **Your typed commands** | Every command you type is logged, after the "is this your chat?" check | – |
| **Article archive** | Every article Stock Research uses is downloaded **in full** by the engine and stored with link, site, date and summary | Each download's outcome is recorded: ok, blocked, not_found, empty, not_article, failed . A paywall teaser is stored as a short "ok" article. Never holds up a research message |
| **Daily risk snapshot** | Per stock per day: quantity, average, price, R, thesis stop and its source, GTT triggers, breakeven status, heat | A run before 4:15 PM is **provisional** (a later run replaces it); the first run at or after 4:15 PM is **final** and never replaced . `/day` says when a day only has a provisional snapshot |
| **Reasons per order** | Your reason for each **order** (all its fills share it), with a permanent reference like **T41** | `/noreason [STOCK] [page]` lists orders without a reason (holdings, plus sales in the last 30 days); `/reason T41 text`; `/why STOCK reason` for the latest buy, `/why STOCK sell reason` for the latest sale, `/why STOCK` to show them. At most 100 words. An order keeps its first reason: **no corrections** for now . References can show gaps (T2, T4) — they are never reused |
| **Reason prompts** | The 4:15 PM stop check asks about orders up to 4 days old until answered, at most 4 lines a message; a one-time note points to `/noreason` for holdings with no reason | – |
| **Telegram import** | Your past Telegram chat (Telegram Desktop export folder, HTML or JSON) imported into the message log, so `/history` and `/alertstats` have history from day one | `eng import-telegram /path --dry-run`, then without `--dry-run`. Skips the same kinds as live logging and anything newer than the first live-logged message |

**When capture fails** : the stop check and command replies always still go out. You get a dated note ("Capture problem on 19 Nov 2026 (…)") plus an engine log line. A failed write keeps its full payload and exact error in `/data/failed/journal-failures.jsonl`; `eng journal-replay --list` shows them, `eng journal-replay` retries. On the n8n side, Journal Log tries 4 times, then keeps the message in the Data Table `journal_failed` and resends it on the next successful call, warning you at most 3 times a day.

**With capture off:** `/why`, `/reason`, `/noreason` answer "Capture is switched off. Turn it on with: settings --capture-enabled on"; n8n's logging steps get "capture is switched off" and do nothing.

---

# 8. Job 4 · Company disclosures (Stage 6B Filings and results) ✅

**Switch:** `filings_enabled` (**on** since 20 Nov). Source: NSE's public JSON endpoints (BSE is blocked from your connection, so there is no fallback; all holdings are NSE-listed). Covers **holdings plus watchlist** (Stock Names rows marked `watch`; up to 30 + 50 stocks).

## 8.1 What is fetched and when

| Fetch | When | Covers |
|---|---|---|
| Morning | 8:30 AM weekdays | Overnight filings; calendar for today and the next 7 days |
| Evening | 4:00 PM weekdays | The day's filings (before the 4:15 PM stop check) |
| Saturday | 8:30 AM | The week, catching up any gaps |
| Back-fill | 8:30 PM every night until complete | **Round 1:** 13 months of filings and the latest 4 quarters for every stock (holdings first, newest quarter first). **Round 2:** the 4 quarters before, only after round 1 is done for every stock. Then "complete" (8 quarters) |

A stock's **first fetch is history, not news**: it is stored silently. Results are checked only when due .

## 8.2 How each filing is treated

| Class | Examples | What you see |
|---|---|---|
| 📊 **Results** | Quarterly or annual results | Numbers (revenue, EBITDA, margin, net profit, EPS; YoY and QoQ) from the **XBRL** data; if XBRL is missing, the AI reads the PDF and the numbers are labelled "from PDF" |
| 🎙 **Earnings call** | Call schedule, recording, transcript, investor presentation | Calendar entry; the transcript and presentation go to the AI (Section 9) |
| 📢 **Material** | Orders, acquisitions, capacity, fund raising, dividend, bonus, split, buyback, management or auditor changes, litigation, credit ratings | A one-line AI summary (when analysis is on) plus NSE's own summary |
| 👥 **Ownership** | Insider trades, promoter acquisitions or disposals, shareholding pattern | Every disclosure shown; **any** change in promoter holding gets ⚠️ with the points ("42.10% → 42.00%, −0.10 points") |
| Routine | Trading-window closures, compliance certificates, newspaper notices | Stored, never shown |

**Announced once.** Each new filing, ownership change or result appears once, in whichever message comes first (8:50 AM brief or 4:15 PM stop check), then is marked announced. At most 15 lines per section; the rest are counted, not dropped.

## 8.3 Where filings appear

| Place | When | Content |
|---|---|---|
| 🌅 Morning Brief | 8:50 AM weekdays | Today, This week, New filings, NSE problems (Section 4.4) |
| 📢 Filings today | 4:15 PM stop check | New filings and analyses since the brief; NSE problems |
| 📢 This week's filings | Saturday 9:00 AM, before the research digests | The week's results, material announcements, ownership changes; next week's calendar |
| `/calendar [days]` | Any time | Results dates, board meetings, ex-dates; next **7** days by default |
| `/filings STOCK [days]` | Any time | Announcements, last **30** days; routine filings hidden |
| `/results STOCK [quarters]` | Any time | Quarterly numbers with year-on-year change; last **4** quarters by default |

Every command reply states its period in the footer, and any default can be overridden per query (`/results ASIANPAINT 8`). Until the first fetch has run, these commands answer "No filings stored yet: the filings fetch has not run."

## 8.4 NSE problems

If NSE fails, blocks or changes, the brief and the 4:15 PM section say so ("stopped early" included), even on a quiet day . An unknown symbol is reported but never stops a run. Repeated "access denied" stops a run politely. `eng filings-status` shows the last fetch and back-fill progress.

## 8.5 Corporate-action adjustment ⏸

**Switch:** `adjust_corporate_actions` (**stays off**, decision : its questions are pending). When on, bonuses and splits are applied when data is read (never to stored data): prices, trade prices, quantities and stops before an ex-date are converted to today's share basis, so a 1:1 bonus does not look like a 50% crash and R multiples stay identical. Only past ex-dates apply; dividends and rights are ignored; Kite's own numbers are never adjusted. Until it is on, the older **split guard** detects split-like drops and measures peaks after them.

---

# 9. Job 5 · AI analysis (Stage 6C Management commentary) ✅

**Switch:** `analysis_enabled` (**on** since 20 Nov). The engine holds `GEMINI_API_KEY` from `.env`; the key is never logged, stored or returned. **AI output is labelled as interpretation, not a recommendation**, with links to the source.

**Real runs since 20 Nov:** the first analyses on the real Gemini showed handling problems, fixed in v0.7.2 (call log, error handling). How far the analyses can be trusted is measured by the **AI evaluation** (9.5): every call is logged, every analysis is checked by code, and prompts change only with evidence.

## 9.1 What the AI produces

| Analysis | Input | Output | Model class |
|---|---|---|---|
| **Material filing summary** | The announcement and its PDF | One sentence, shown in the brief or the 4:15 PM section | Flash-Lite |
| **Results analysis** | The results filing (XBRL numbers, the PDF) | Full analysis: line items, trends, margins, exceptional items; checks open promises | Flash |
| **Results from PDF** | A results PDF without XBRL figures | The numbers, labelled "from PDF" | Flash |
| **Management view** | The earnings-call transcript and the investor presentation of the same quarter (one combined analysis) | Explaining the past (each cause **temporary** or **structural**), guidance, capex and capacity, balance sheet, demand, risks, analyst pushback, tone versus last call — each point with a short quote and page reference | Flash |
| **Promises tracker** | Guidance items from each management view | Each later result marks them **met / on track / missed / dropped** ("AI reading", with quote and numbers); `/mgmt` shows the delivery record ("met 3 of the last 4") | Flash |
| **Story check** ⏸ | Results trend, management's explanation, delivery record | A short verdict and "what to watch next quarter" for holdings in a drawdown or with weak results | **Off** until its triggers are decided (16.2) |

A presentation without its transcript waits up to 7 days for it, so one request covers both . A document filed later re-runs the view . Scanned PDFs (images, not text) are marked "not analysable" with a link.

## 9.2 Full analyses: stored once, shown per channel

Every analysis is stored in full (Markdown) in `journal.db` **and** as a file in `/data/reports/<year>/<month>/`, with its inputs, model and prompt version, so it can be re-run later. Telegram gets a summary ending with a tappable link:

```text
🎙 ASIANPAINT — management view (Q2 FY27 call, 31 Oct)
Past: margin fell on higher raw-material costs (temporary) and price cuts (partly structural)
Guidance: volume growth in high single digits; margin back to its earlier band by H2 FY28
Capex: new plant on schedule
Tone: more cautious on demand than last call
Delivery record: 3 of 4 met
📄 Full analysis: /full_A142
```

Tapping `/full_A142` sends the whole analysis as a `.md` file in the chat. Other ways in: `/full STOCK mgmt` (latest of a kind), `/reports STOCK [n]` (the latest 10 analyses, newest first), `/mgmt STOCK [quarters]` (latest management view, promises and delivery record).

## 9.3 The AI queue and the free tier

Work is queued and run every hour (7:05 AM–10:05 PM) within Gemini's free-tier limits, in **your priority order** :

1. Results analysis
2. Material-filing summaries
3. New transcripts (management views)
4. Story checks (when on)
5. Back-fill of past calls (4 quarters per stock, after back-fill round 1, holdings first)

| Rule | Detail |
|---|---|
| Models | Flash for heavy reading: **gemini-3.8-flash → gemini-3.6-flash**. Flash-Lite for one-liners: **gemini-3.1-flash-lite → gemini-3.5-flash-lite** . Since v0.8.1.1 the chains are settings, set from `eng ai-probe` (25 Nov: gemini-3-flash, gemini-2.5-flash and gemini-2.5-flash-lite answered 404, they do not exist for your key). Flash also writes the thesis check and the synthesis. A model that refuses or has used up its day is skipped until Google's next day |
| Daily limits | Flash models about 20 requests a day each (3.8-flash looks lower in practice: being checked); Flash-Lite 500. **Usage counts per Google quota day**, which starts at **midnight Pacific time: 1:30 PM Indian time in US winter, 12:30 PM in US summer** (v0.7.2, ). When Flash is used up, heavy analyses wait for Google's next day; Flash-Lite work carries on . `eng ai-status` shows the quota day and when it resets |
| Temporary errors (v0.7.2) | A busy or failing model (503, 500, timeout, network, a busy minute) → the next model at once. If **every** model fails only temporarily, the job goes back to the queue **without using an attempt** |
| Google's 429 "limit" reply (v0.7.2) | Read for its type: **per minute** → wait as Google suggests (at most 60 s), retry once, then the next model (the model is not lost for the day); **per day** → used up for the day; **unknown** → wait 60 s, retry once, then treat as used up |
| Failures | A job whose answers fail 3 times (`ai_max_attempts`), or that comes back to the queue 10 times after temporary trouble (`ai_max_temp_failures`), is **stopped for good**: reported once in Telegram, kept in a separate list (`eng ai-cancelled`) and never run or queued again. While a job keeps coming back, `ai-status` shows both counts |
| Time limit (v0.8.1.1) | No request may take longer than `ai_request_seconds` (200 s) in total, connecting included; a hang counts as temporary and the next model is tried. (On 21 Nov requests hung 10 minutes each) |
| One runner at a time (v0.7.2) | The hourly run and `eng ai-run` never run together: a second one stops at once with "another run is in progress" |
| Long documents | Over 120,000 characters: read in parts, then combined |
| Older filings | Only new filings are summarised automatically. Older ones on request from the Mac: `eng filings-unsummarised --since DATE`, then `eng filings-summarise ID …` |
| Your separate n8n chain | The LLM Chain tab (Groq, Gemini, others) used by news research is separate and unchanged |

Back-filling 4 quarters of calls for every stock **takes days** on the free tier; that is expected.

## 9.4 The AI call log (v0.7.2)

Every request to Gemini is logged, one row per request, retries included, in the journal (table `ai_calls`), **kept forever**:

- the time, Google quota day, job, stock, kind and **prompt version**: `fs-2` filing summary, `ra-2` results analysis, `rp-2` results from PDF, `mv-2` management view, `mvp-2` management view in parts, `tc-2` thesis check (also when it runs inside a synthesis), `sy-2` synthesis. The -2 versions (from v0.8.1) mark outside text as data; analyses made before carry -1;
- the model, its settings, how long it took, tokens in and out, and the outcome: `ok`, `temporary/503`, `429/minute`, `429/day`, `429/unknown`, `refused` or `rejected`;
- **the full prompt and the full raw reply**, compressed.

The key is never stored, and neither are Google's error texts (they can echo the request); only their status, outcome and quota name are.

| Mac command | Shows |
|---|---|
| `eng ai-calls` (`--job N`, `--limit N`) | The latest calls, newest first: model, status, outcome, time, tokens |
| `eng ai-calls --show ID` | One call's prompt and reply in full |
| `eng ai-cancelled` | Jobs stopped for good, with why |
| `eng ai-status` | The queue, today's usage per model on Google's day, jobs still retrying, failed jobs |

---

## 9.5 AI evaluation: how far the AI can be trusted

Every analysis says it is *interpretation, not a recommendation*. The AI evaluation measures how far that interpretation can be trusted, shows you where it fails, and changes a prompt only with evidence. It was built in layers from v0.7.2 to v0.9.0, and it judges the AI in three ways: **by code** (automatic, every analysis), **by a person reading** (the error analysis, later your ratings) and, as a later stage, **by another AI** (an AI judge, first checked against human ratings).

### 9.5.1 What exists and what comes next

| Layer | What it does | Since | Status |
|---|---|---|---|
| **Record everything** | Every request to Gemini is logged with its full prompt, full reply, model and prompt version, kept forever (9.4). Any analysis can be checked again later, with no extra AI calls | v0.7.2 | ✅ Live |
| **Versioned prompts** | Each of the seven engine prompts (`fs`, `ra`, `rp`, `mv`, `mvp`, `tc`, `sy`) carries a version label, stored with every analysis and call. A version's text never changes: a change is a new version, with a written reason | v0.7.2 | ✅ Live |
| **Protection against prompt injection** | Outside text (filings, transcripts, news) is marked as data in every prompt, and the AI is told to treat any instruction inside it as text, not as an order (prompt versions -2); tests check that hostile text stays inside the data markers | v0.8.1 | ✅ Live |
| **Eval definitions** | 16 evals written before any code: one question each, what it looks at, and when it passes, fails or does not apply; 12 judged by code, 4 by a person (9.5.3) | v0.9.0 | ✅ Done |
| **Manual error analysis** | Real outputs read next to their sources by the author, every problem noted, then grouped into failure types (9.5.2) | v0.9.0 | ✅ First round done (25 Nov) |
| **Code-based evals** | The 12 code evals run on every finished analysis: quotes against the cited page, numbers against NSE's figures, structure. A failure adds a ⚠️ Check line (9.5.3) | v0.9.0 | ✅ Live (`ai_checks_enabled` on) |
| **Your ratings** | Rate an analysis good / partly / wrong from Telegram (`/rate`); the yardstick the code checks are tested against | – | 📝 Next |
| **Model comparison** | The same past prompts re-run on the other Flash models in the chain and scored with the same evals, within a small daily cap | – | 📝 Planned |
| **Prompt fixes against a baseline** | New prompt versions (`mv-3`, `ra-3`, `sy-3`) compared with the live `-2` versions on the same set, eval by eval; switched in only after review (9.5.4) | – | 📝 Planned |
| **AI judge (LLM as judge)** | One model grades another on the judgement evals that code cannot decide; trusted only after its verdicts agree with human ratings | – | 📝 Later stage |
| **News prompts** | The two news-research prompts in n8n are not yet versioned, logged or evaluated | – | 📝 Planned |

### 9.5.2 How it was done

1. **The prompts were read before the outputs.** Each prompt was written out word for word with its rules and what a good answer looks like. Reading them, with the code that uses them, found nine problems before any output was judged: for example, a rule asking the AI to separate what management said from its own reading had no field in the reply for it, and the filing summary allowed 30 words in the prompt but 60 in the code.
2. **Evals were written as definitions, then reviewed and accepted, before any code.** Each says what to look at, the question, and the pass, fail and "not applicable" rules, and who judges: code, a person, or later an AI judge.
3. **Error analysis by hand came before the checks**, so the checks would test failures that actually happen, not only imagined ones. On 25 Nov the author read 38 real replies next to their sources (11 logged calls, 12 analyses made before the call log existed, 15 news-research runs). No failure was seen by reading. That is exactly why code was needed next: quotes, page numbers and figures cannot be checked reliably by eye.
4. **The code checks were built with their own tests, then run on a copy of the real journal** before deployment: 21 analyses, all made with the first prompt versions. They found four real problems that reading had missed:

| What the code checks found (25 Nov) | Evidence | Planned fix |
|---|---|---|
| Management views cite the page number printed in the document, not the PDF page the AI was given | 19 of 177 found quotes are on another page; 4 of 8 views fail | `mv-3` / `mvp-3` |
| Quotes are not always word for word: shortened speech, or words stitched together from the cells of a slide | 7 of 184 quotes are found nowhere; 6 of 8 views fail | `mv-3` / `mvp-3` |
| One results analysis names every quarter one financial year off; its figures are right | 1 of 6 results analyses | `ra-3` |
| Syntheses repeat last quarter's results as if they were this week's news | 6 of 8 syntheses, all from one week without results | `sy-3` |

5. **Each finding became a problem record** with its evidence and a planned prompt fix. **None of these fixes is live yet:** they wait until the live `-2` prompts have been measured (the baseline), so every fix has numbers from before and after (9.5.4). The check of the live system after deployment (25 Nov) passed, and `ai_checks_enabled` was switched on.

Problems found along the way and fixed: a made-up symbol sent to `/synth` produced a real synthesis instead of a refusal (fixed in v0.8.1.1, 13.6 P7); the test data it created was removed from the journal.

### 9.5.3 The automatic checks (v0.9.0)

**Switch:** `ai_checks_enabled` (**on** since 25 Nov). Each finished analysis is checked by code, with no Gemini call, so the checks cost no quota:

| Analysis | Eval | Judged by | What it checks |
|---|---|---|---|
| Management view | EV-MV-01 | Code | Every quote is found in the transcript or presentation |
| | EV-MV-02 | Code | Every found quote is on the page it cites |
| | EV-MV-03 | Code | Every point gives a whole-number page |
| | EV-MV-04 | A person (later an AI judge) | Each point says only what its quote supports |
| | EV-MV-05 | A person | Each "temporary" / "structural" label is right |
| | EV-MV-06 | A person | Every commitment with a number and a date is in the promises list, unaltered |
| | EV-MV-07 | A person | Nothing important in the call is missing |
| Results analysis | EV-RA-01 – EV-RA-04 | Code | Revenue, net profit, EPS and EBITDA margin match NSE's own figures for the quarter each names |
| Weekly synthesis | EV-SY-01 | Code | 3–5 lines of at most 20 words |
| | EV-SY-02 | Code | No results figures in a week without results |
| Thesis check | EV-TC-01 | Code | The verdict agrees with its evidence |
| | EV-TC-02 | Code | Each source it names has evidence in the period |
| Filing summary | EV-FS-01 | Code | One sentence of at most 30 words |

**What you see:** when a check fails, the analysis's line in the Morning Brief, the stop check or the synthesis block gets one more line, for example "⚠️ Check: 6 of 17 quotes not on the cited page", and its `/full_A…` file ends with an "Automatic checks" table. The analysis is still sent: judge it with the warning in mind. Filing summaries never get a warning line (see them with `eng ai-eval`). A check that crashes never stops the analysis.

**On the Mac:** `eng ai-eval` checks what is not checked yet and shows pass / fail / n.a. per eval, model and prompt version, and the failed checks; `--analysis A12` shows one in detail; `--all` checks everything again (for example after a checker change). Each result records the checker version (`checks-1`), so old and new rules can be told apart.

**Known in advance:** a quote put together from the cells of a slide fails the quote check by design (the rule is an exact quote); syntheses of a week without results mostly fail EV-SY-02 until `sy-3`.

### 9.5.4 How a prompt changes

1. **A problem record first,** with evidence: eval pass rates, rated analyses, call IDs. No prompt changes on a hunch.
2. **Baseline:** the live version is measured on a fixed evaluation set.
3. **A new version:** new text under a new label (for example `mv-3`); old versions are never edited.
4. **Compared on the same set,** old against new, eval by eval, within the daily quota.
5. **Reviewed and approved,** after seeing the comparison; only then released.
6. **Recorded:** what changed word for word, why, the evidence, the comparison and the release date.

# 10. Job 6 · Looking back (Stage 7) ✅

Stage 7 came in two parts: `/day`, `/history` and `/alertstats` with v0.7 (10.1), and the report card, sector context, thesis check and weekly synthesis with v0.8 (10.2–10.5). Each v0.8 part has its own switch, all **on** since 20 Nov.

## 10.1 Your past: `/day`, `/history`, `/alertstats`

These three work **with capture off**: they read the journal only if it exists, and the imported Telegram history counts.

| Command | What you get | Default |
|---|---|---|
| `/day DATE` | Your portfolio on any date since Jan 2024: holdings, value, P&L, R, stops in force, that day's alerts, news and filings. Before snapshots exist, it shows tranche stops and says so; stops from a snapshot are marked "(engine)" | e.g. `/day 2024-06-14` |
| `/history STOCK [days]` | One timeline: trades, stop changes, reviews, GTT changes, alerts, news, filings, results, calls, your reasons | 90 days, about 45 lines |
| `/alertstats [days]` | Each alert: price after 1, 5 and 20 trading days and whether you acted; useful versus noise per alert type, with threshold suggestions | 90 days |

**How `/alertstats` judges** (built rule, , waiting for your review): **useful** = you sold within 5 trading days or the price fell a further 2%; **noise** = it recovered or held and you did not act. A threshold suggestion needs at least 10 assessed alerts and 60% noise.

## 10.2 The monthly report card: `/card` (v0.8)

**Switch:** `card_enabled`. **When:** automatically on the **first Saturday of each month** at 2:00 PM (for the month before; 9:30 AM until v0.8.1.1), and any time with `/card`.

| Command | Month |
|---|---|
| `/card` | **Last month** (default; build choice , Review) |
| `/card this` | This month so far (marked "so far") |
| `/card 2026-11`, `/card nov` | That month |
| Mac: `eng card [month]` | The same, printed on the Mac |

| Section | What it tells you |
|---|---|
| **Results in R** | Every sale in the month, in R, measured first-in-first-out against each buy's own stop (the same R as the ledger) |
| **Stops that saved or cost money** | For each sale on the stop rule: the price **20 trading days later**. Lower = the stop saved money, higher = it cost money, in rupees and R. Shown as "so far" until 20 trading days have passed |
| **Discipline after stop conditions** ("Discipline on Monday sales" before v0.10.1) | For each two-week stop condition reported on a Friday: whether you sold **on time** (the next trading day), **late**, or the position is still **open**. A record of your own decisions, not an instruction. Sales without a stop condition are listed as discretionary |
| **Heat** | Heat across the month (from the daily snapshots, so only from 19 Nov 2026) |
| **Alerts** | The month's alerts, as in `/alertstats` |
| **Reasons** | Orders with and without a reason |
| **Reactions to results** | Each holding's move 1 and 5 trading days after its result, next to the result's year-on-year change, against the Nifty 50 and its sector index |

Telegram gets the key numbers ("Stop conditions: N (… on time, … late, … open)"); `/full_A…` sends the whole card as a `.md` file.

**Rules as built (, waiting for your review):** a sale counts as "on the rule" within **14 days** after a two-week stop condition was reported; a sale at or below the stop (+0.5%) counts as a stop sale; a result filed during market hours is measured from that day's close; stop-sale and discipline history starts with the weekly reviews (16 Nov 2026).

## 10.3 Thesis check: `/thesis` (v0.8)

**Switch:** `thesis_enabled`. Gemini (Flash) reads **all your reasons** for a stock (oldest first; the latest is the current thesis) against the period's filings, results, management view, archived news, and its price against the Nifty 50 and its sector index.

| Verdict | Meaning |
|---|---|
| **Supports** | The evidence fits your reason |
| **Mixed** | Some evidence for, some against |
| **Contradicts** | The evidence goes against your reason: ⚠️ in the synthesis **and** a line in the next stop check or Morning Brief |
| **No evidence** | Nothing in the period speaks to it |

Each check gives its evidence and what to watch, and is stored as an analysis with a `/full` link.

**When it runs:** weekly inside the synthesis; **right after a new result or management view** of a holding with reasons; and on request (`/thesis STOCK`, Mac `eng thesis STOCK`). A stock with **no reason recorded** is not checked: `/thesis` explains how to record one (`/noreason`, then `/reason T12 …`; for a 🏛 core stock `/why STOCK your reason`, v0.10.1). Until you record reasons, the thesis check has nothing to check.

## 10.4 Weekly synthesis: `/synth` (v0.8)

**Switch:** `synthesis_enabled` (needs `analysis_enabled` too). **When:** every **Saturday at 2:00 PM** (workflow Kite – Weekly Synthesis; 9:30 AM until v0.8.1.1, when Google's Friday quota was often used up), for your holdings first, then 👀 watchlist stocks.

One message (split under 3,800 characters if long), one block per stock:

```text
🧭 Weekly synthesis · 14 – 20 Nov 2026
• ASIANPAINT: week +4.1% · Nifty 50 +0.8% · Nifty Consumer Durables +1.2%
  What happened: Q2 results, volumes up; promoter holding up 0.02 points
  Thesis: supports (demand recovering)
  Watch: raw-material costs in the next call
  📄 /full_A61
```
(Illustrative.)

**News:** the week's archived articles first; n8n searches news only for stocks with **fewer than 2 archived articles** that week.

| Command | What it does |
|---|---|
| `/synth STOCK [weeks]` | The synthesis for one stock for the last N weeks (at most 8), one message per week; news search included |
| Mac: `eng synth STOCK… [--weeks N]` | The same from the archive only (no news search) |

When a Saturday run fails, you get a "Weekly synthesis failed" message.

## 10.5 Sector context (v0.8)

**Switch:** `sector_enabled`. With each stop check the engine downloads NSE's daily index closes (the Nifty 50 and every sector index, from NSE's archive); history since 2024 was loaded with `eng index-backfill --since 2024-01-01`.

- **Which index:** the one you put in the `sector_index` column of Stock Names, copied exactly from `eng sector-indices` (which lists every valid name and your mapping). Blank means **Nifty 50 only**, and the line says "sector index not set". A name that isn't an NSE index is listed by `eng sector-indices`, never guessed.
- **What a line looks like:** "+2.1% · Nifty 50 +0.4% · Nifty Pharma −0.3%"; "–" where a close is missing.
- **Where you see it:** the weekly synthesis blocks and full reports, the thesis check, and the report card's reactions to results.
- **Not built:** peers, and an automatic classification (NSE's per-stock classification refuses non-browser requests).

---

## 10.6 Core stocks: your portfolio outside Zerodha (v0.10.0)

**Switch:** `core_enabled` (**on** since 26 Nov). The system cannot see the portfolio you hold outside Zerodha, but it can follow those companies: core stocks get **everything that works from the company's own information**, and nothing that needs your positions.

| Core stocks get | Core stocks do not get |
|---|---|
| NSE filings, results, calendar, ownership changes, back-fill of 4 + 4 quarters (Section 8) | Positions, stops, GTT advice, heat, sizing |
| AI analyses: results, earnings calls, filing summaries, promises tracker (Section 9) | `/risk`, `/review`, the report card |
| The weekly synthesis, sector context, `/synth`, `/results`, `/mgmt`, `/history` (Section 10) | Intraday and end-of-day price alerts |
| The thesis check, with a reason per stock (`/why STOCK your reason`) | – |

**How the system knows them:** Stock Names rows with status **`core`** and column **`stock_type`** = `core`. n8n sends the list with each filings fetch; the engine keeps the last one. A stock you hold in Zerodha is always satellite (positions and stops apply), whatever the sheet says.

**Where you see them:** marked **🏛**, after your holdings and before the 👀 watchlist: in the Morning Brief, "📢 Filings today", `/calendar`, the Saturday filings opening, a third Saturday news digest "🏛 CORE DIGEST", and their own blocks in the weekly synthesis. Footers then read "holdings, 🏛 core and 👀 watchlist".

**AI order on the free tier:** new results and calls of core stocks after your holdings', before the watchlist's; their past earnings calls last of all (priority 6), so they arrive over days or weeks.

**Reasons:** `/why STOCK your reason` saves a reason for a core stock (there is no order to attach it to); each new `/why` adds one, the latest being the current thesis. The thesis check runs weekly in the synthesis and after each new result or management view.

**Only NSE-listed shares:** BSE-only shares, ETFs and funds cannot be followed (NSE is the only source reachable from your connection); NSE reports them as unknown symbols, which never stops a run.

**Switching off:** `eng settings --core-enabled off`: core stocks disappear from everything above; nothing is deleted, and the sheet rows stay safe (EOD Report never changes a `core` row).

# 11. Switches: what turns each part on

| Switch | Controls | When off | Change (Mac) | State (22 Nov 2026) |
|---|---|---|---|---|
| `capture_enabled` | 6A: message log, articles, snapshots, reasons and prompts | Nothing is stored; `/why`, `/reason`, `/noreason` say capture is off | `eng settings --capture-enabled on\|off` | **On** (19 Nov) |
| `filings_enabled` | 6B: NSE fetches, back-fill, brief content, "Filings today", Saturday opening, `/calendar`, `/filings`, `/results` | No fetches; nothing new to show | `eng settings --filings-enabled on\|off` | **On** (20 Nov) |
| `analysis_enabled` | 6C: the AI queue and every analysis (also needed by the synthesis) | Nothing queued for the AI | `eng settings --analysis-enabled on\|off` | **On** (20 Nov) |
| `card_enabled` | `/card` and the first-Saturday report card (v0.8) | `/card` says the card is switched off | `eng settings --card-enabled on\|off` | **On** (20 Nov) |
| `sector_enabled` | Index closes with the stop check; sector lines (v0.8) | No index downloads; comparisons only where data is already stored | `eng settings --sector-enabled on\|off` | **On** (20 Nov) |
| `thesis_enabled` | Thesis check: weekly, after new results, `/thesis` (v0.8) | No thesis checks | `eng settings --thesis-enabled on\|off` | **On** (20 Nov) |
| `synthesis_enabled` | Weekly synthesis and `/synth` (v0.8) | No synthesis | `eng settings --synthesis-enabled on\|off` | **On** (20 Nov) |
| `core_enabled` | Core stocks: research and analysis, marked 🏛 (v0.10.0, 10.6) | Core rows are ignored | `eng settings --core-enabled on\|off` | **On** (26 Nov) |
| `ai_checks_enabled` | Automatic checks of every analysis (v0.9.0, 9.5) | No checks run by themselves; `eng ai-eval` still works | `eng settings --ai-checks-enabled on\|off` | **On** (25 Nov) |
| `story_check_enabled` | The story check | Never queued | **No command yet**: turning it on needs a small engine change, made together with your  trigger numbers | Off (⏸ ) |
| `adjust_corporate_actions` | Bonus/split adjustment | Split guard only | `eng settings --adjust-corporate-actions on` — **not before** the  questions are answered | Off (⏸ ) |

Any switch can be turned off instantly with `off`; turning one off is the rollback for that part, and nothing is deleted. New parts always arrive switched off and are turned on one at a time after a check .

To see them all: `eng settings | grep -E "enabled|adjust"` prints eleven lines.

---

# 12. Settings

Monitoring settings live in the Google Sheet; risk, v0.7 and v0.8 settings live in the engine. Changes apply on the next run.

## 12.1 Google Sheet "Kite Monitor" (monitoring)

| Tab | Controls |
|---|---|
| **Config** | `chat_id`; `stock_drop_steps` 5,10,15; `portfolio_drop_steps` 3,6; `buy_price_drop_steps` 20; `intraday_interval_min` 30; `multiday_drop_pct` 15; `multiday_window_days` 5; `research_threshold_pct` 5; `research_max_stocks` 5 |
| **Stock Names** | Your stocks with `status`: `held` (in Kite today), `sold`, `watch` (tracked by choice; **this is the watchlist** for digests and filings), `removed`, `core` (v0.10.0: your portfolio outside Zerodha; with column **`stock_type`** = `core`; empty `stock_type` = satellite). Do not mark held stocks `watch`; never give a core row `held`. A sold stock you still follow: change `sold` to `watch`. Type over a name to fix research |
| **LLM Chain** | Which AI models write news summaries, in order |
| **Holidays** | NSE holidays as `YYYY-MM-DD`; paste each January |
| **EOD Log** | Daily history written by the EOD report; do not edit except to remove a duplicate day |

## 12.2 Engine: risk settings ✅

Show all: `eng settings`. Change: the options below.

| Setting | Default | Option | Meaning |
|---|---|---|---|
| Capital | your account value | `--capital 1000000` | Base for all budgets; update monthly |
| Risk per stock | 1% | `--risk-per-stock 0.01` | Max loss vs cost if one stock's stop hits |
| Heat cap | 5% | `--heat-cap 0.05` | Max total loss if every stop hits |
| Default stop method | weekly ATR | `--stop-method atr` or `pct` | How buys without a chart stop get their stop |
| ATR multiple | 2 | `--atr-k 2` | Weekly ATR × this |
| Default stop % | 10% | `--default-stop 0.10` | Fallback when there is not enough history (or method `pct`) |
| Weekly closes for the stop condition | 2 | `--exit-closes 2` | Consecutive weekly closes below the thesis stop before the two-week stop condition is reported |
| Disaster distance | 1R | `--disaster-r 1` | GTT this many R below the thesis stop |
| Profit ladder | +1R→0, +2R→+1R, +3R→+2R, trail 1R | `--ladder 1:0,2:1,3:2 --trail 1` | Profit locking |
| Cost buffer | 0.15% | `--cost-buffer 0.0015` | Lifts breakeven to cover charges |
| GTT limit buffer | 2% | `--limit-buffer 0.02` | Limit price below the trigger |
| Price series kept | EQ, BE, BZ | `--price-series EQ,BE,BZ` | NSE series stored |

Your chart stops are per buy: `/stop` in Telegram, or `eng stop TRADE_ID PRICE` on the Mac.

## 12.3 Engine: v0.7–v0.8 numbers ✅

Change with `eng settings --set NAME=VALUE` (only the names below are accepted).

| Name | Default | Meaning | Decision |
|---|---|---|---|
| `dedupe_minutes` | 2 | The same message text within this many minutes is stored once | 6A-dup |
| `reason_max_words` | 100 | A longer reason is refused | 6A-G |
| `prompt_days` | 4 | Reason prompts for orders this many calendar days old or newer | – |
| `prompt_max` | 4 | At most this many prompt lines a message | – |
| `noreason_sold_days` | 30 | `/noreason` also lists sales from this many days back | 6A-11b |
| `snapshot_cutoff` | 16:15 | From this Indian time the day's snapshot is final | – |
| `article_timeout` | 20 s | Wait for a news page | – |
| `article_pause` | 1.0 s | Pause between article downloads | – |
| `article_max_attempts` | 3 | Tries for a temporary download failure | – |
| `article_min_words` | 50 | Fewer words means "no article text found" | – |
| `journal_busy_seconds` | 30 s | How long a journal write waits for another writer before "database is locked" (v0.7.1) | – |
| `ai_max_attempts` | 3 | Failed answers before an AI job is stopped for good (v0.7.2) | – |
| `ai_max_temp_failures` | 10 | Times a job may go back to the queue after temporary trouble before it is stopped for good (v0.7.2) | – |
| `ai_request_seconds` | 200 | Longest a single Gemini request may take, connecting included (v0.8.1.1) | – |

**Model chains** (v0.8.1.1): `eng settings --set ai_flash_models=gemini-3.8-flash,gemini-3.6-flash` and `ai_lite_models=…`; `eng ai-probe` shows which models answer your key. **Still without a command** (stored as settings): the per-model limits (`ai_limits`), 120,000 characters per document part (`ai_doc_chars`), 7 days' wait for a transcript (`ai_mgmt_wait_days`) ([P14](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)).

v0.8 has no new numbers; its rules are fixed in the code and listed in Section 10.2 .

---

# 13. When something goes wrong

Most problems trace to four causes: no valid login, the Mac asleep, the engine not running, or a free-tier limit. Every scheduled run can be recovered by hand the same day.

## 13.1 Recovering a missed run

| You missed | Recover with | Notes |
|---|---|---|
| Morning login link | `/login` | Any time |
| Intraday alerts | `/alerts` | After the close, uses closing prices |
| EOD report | n8n → Kite – EOD Report → Execute workflow | Same evening, **once only** (a second run duplicates the EOD Log) |
| Stop check | n8n → Kite – Stop Check → Execute workflow | Any time after login; running twice is harmless (before 4:15 PM the snapshot is provisional) |
| Saturday digests | n8n → Kite – Weekly Digest → Execute workflow, or `/news` and `/news watchlist` | Any day |
| Morning Brief ✅ | n8n → Kite – Morning Brief → Execute workflow, or preview with `eng brief` | `eng brief` **marks what it shows as announced** |
| A filings fetch ✅ | The next scheduled fetch catches up; or `eng filings-fetch` | Saturday's fetch covers the whole week |
| AI work ✅ | `eng ai-run` | Otherwise it continues at the next hour |
| Saturday synthesis or report card | n8n → Kite – Weekly Synthesis → Execute workflow; or `/synth STOCK [weeks]` per stock, `/card` for the card | Any day |

## 13.2 Health check (from the project folder, after 4:15 PM)

```bash
docker ps --format "{{.Names}}\t{{.Status}}" | grep -E "n8n1|risk-engine"
curl -s http://127.0.0.1:8000/health; echo
docker exec risk-engine python -m risk_engine --db /data/risk.db prices-info
alias eng='docker exec risk-engine python -m risk_engine --db /data/risk.db'
eng journal-info
eng filings-status
eng ai-status
```

Expect: both containers `Up`; health `{"ok":true}`; price history ending the previous trading day. From v0.7: a final snapshot for today in `journal-info` and no failed writes waiting; today's `morning` and `evening` fetches in `filings-status`; the AI queue moving and no failed jobs in `ai-status`.

## 13.3 Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| No messages at all; **no Morning Brief by 8:55 AM** | Mac asleep; Docker or the tunnel not running | Wake the Mac, start both, `docker ps` |
| "You haven't logged in to Kite today" | No login, or the token died | `/login` |
| Stop check: "skipped: no Kite login today" | The token did not reach the engine | Send it by hand (below), then re-run the stop check |
| Stop check: "Kite said …" | Token rejected | Log in again; resend the token |
| Stop check never arrives | Stop Check workflow not published, or engine down | n8n Executions → open the latest run → Engine Sync node |
| A ⚠️ quantity warning | Missing older trades, a bonus/split, or a buy outside the system | Import an earlier Console tradebook; note corporate actions |
| "In Kite but not in the tradebook" | Stock bought before the imported range | Import the older tradebook |
| A stock shows no price | Bought today; Kite lists it in holdings tomorrow (open question, 16.2) | Wait a day |
| Bot ignores commands | Commands workflow unpublished, or a test left the test webhook active | Publish Kite – Telegram Commands again |
| "AI summary unavailable" (news) | Every model in the LLM Chain hit its limit | Wait for the reset, or add models to the LLM Chain tab |
| **The bot answers nothing, not even `/portfolio`** | The Google Sheets sign-in in n8n has expired (n8n's log says "The credential "Google Sheets account" needs to be reconnected"). Every command reads the Config sheet first. With the Google Cloud OAuth app in "Testing", the sign-in lasts only 7 days; move the app to "In production" to stop this | n8n → Credentials → Google Sheets account → Reconnect. Because the editor is private, first open two Funnel paths: `ts funnel --bg --set-path=/rest/oauth2-credential/callback http://127.0.0.1:5678/rest/oauth2-credential/callback` and `ts funnel --bg --set-path=/ http://127.0.0.1:5678` (alias `ts='/Applications/Tailscale.app/Contents/MacOS/Tailscale'`); log in to n8n at your ts.net address and reconnect there; then close both with `ts funnel --set-path=/ off` and `ts funnel --set-path=/rest/oauth2-credential/callback off` and check `ts funnel status` shows only `/webhook` and `/webhook-test`. Lasting fix: publish the Google app (open item N-1) |
| "NSE prices not downloaded for N day(s)" in the stop check (v0.8.1) | NSE did not deliver a usable price file for those days | Nothing to do: they are tried again at the next stop check. If it repeats for days, send the line |
| "Capture problem on <date> (…)" ✅ | A journal write failed; the stop check itself is fine | `eng journal-replay --list`, then `eng journal-replay` |
| "Capture is switched off" ✅ | `capture_enabled` is off | `eng settings --capture-enabled on` |
| "No filings stored yet" ✅ | Filings switch off, or the first fetch has not run | `eng filings-status`; check the switch and the Filings Fetch workflow is active |
| NSE problems listed in the brief ✅ | NSE blocked or changed a request | Usually clears by the next fetch; if it repeats, NSE changed something: send the error text for a fix |
| Analyses not arriving ✅ | Flash quota used up (they wait for Google's next day, 1:30 PM Indian time in US winter), analysis switch off, or repeated failures | `eng ai-status`; `eng ai-calls` shows each request and its outcome |
| A core stock never appears | Its row lacks status `core` / stock_type `core`, it is BSE-only, or the list has not reached the engine since the row was added | Fix the row; run Filings Fetch's **Fetch Times** trigger once (it sends the list to the engine) |
| A core stock was turned into `sold` | Its row had status `held` (before v0.10.0's EOD Report change, or by mistake) | Set status `core`; EOD Report never changes `core` rows |
| "⚠️ Check: …" under an analysis | An automatic check of it failed (9.5): a quote not on its page, a number different from NSE's, a too-long synthesis line | Read the `/full_A…` file's "Automatic checks" table; `eng ai-eval --analysis A12` for detail. The analysis is still sent; judge it with that in mind |
| A Flash model keeps failing | Google's side is slow, or the model name does not exist for your key | `eng ai-probe`; keep the models that answer: `eng settings --set ai_flash_models=…` |
| "Stopped for good" message about an AI job | It failed 3 times on bad answers, or came back 10 times after temporary trouble | `eng ai-cancelled` shows why; `eng ai-calls --job N` shows its calls. It is never retried by itself |
| `eng ai-run` says "another run is in progress" | The hourly run is busy (only one runner at a time) | Wait about 10 minutes and run it again |
| `🔁 Journal: … still failing` in the stop check | Failed journal writes could not be replayed | `eng journal-replay --list`; send the error text |
| "Weekly synthesis failed" (Saturday) | Engine unreachable, a switch off, or Gemini unavailable | `eng ai-status`, `eng settings \| grep enabled`; `/synth STOCK` later to finish a stock |
| `/synth` says a stock is not ready | Flash requests used up for the day | `/synth` again after the reset (`eng ai-status` shows the time) |
| A sector line says "sector index not set", or `eng sector-indices` says a name "is not an NSE index name" | `sector_index` blank or misspelt in Stock Names | Copy the exact name from `eng sector-indices`; then run Filings Fetch's **Fetch Times** trigger once (it sends the column) |
| `/full_A12` sends nothing ✅ | The Make File or Send Document node | Check the two nodes as in [`n8n/v0.7/n8n-changes.md`](../n8n/v0.7/n8n-changes.md) |
| n8n logging warnings (at most 3 a day) ✅ | The engine was unreachable from Journal Log | Messages are kept in `journal_failed` and resent automatically |

**Sending today's token by hand** (from the project folder; the token is typed at a hidden prompt, copied from n8n → Data tables → kite_session, today's row):

```bash
ENGINE_KEY=$(grep '^ENGINE_KEY=' .env | cut -d= -f2)
read -s "TOKEN?Access token: "; echo
curl -s -X POST http://127.0.0.1:8000/session -H "X-Engine-Key: $ENGINE_KEY" -H "Content-Type: application/json" -d "{\"access_token\":\"${TOKEN//[^A-Za-z0-9]/}\"}"; echo
unset TOKEN
```

## 13.4 Safety rules for you

- Never run `docker compose down -v` (it deletes the engine's data volume) or `docker compose config` (it prints every key).
- Keep backups private: every `backups/<stamp>/` folder contains `.env` and n8n credentials.
- Keep a copy of `.env` in your password manager.

## 13.5 Bad input, missing data and failures: what happens (as built)

*As built*: read from the code on 22 Nov 2026 and updated for engine v0.8.1. Where the behaviour is still wrong or unhelpful, the row says **⚠️ Known problem (Pn)**; rows fixed in v0.8.1 say so. The list of problems is in 13.6. These rows are what the v0.8.1 tests check.

### 13.5.1 The risk numbers

| Situation | What happens |
|---|---|
| A sale larger than the shares bought (missing history) | Not clipped and no crash: the extra is counted, and `eng report` and `eng show` print "Sells exceed earlier buys by N shares (missing history?)". **⚠️ Known problem ([P2](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)):** this never reaches Telegram, and the report card leaves the extra out without saying so |
| `/size` amount 0 or negative | "₹0 is less than one share at ₹900.00." |
| `/size` amount or max risk not a number | "Couldn't read the amount or max risk." plus the usage line |
| `/size` stop at or above the price | "The stop ₹950.00 must be below the buy price ₹900.00." |
| `/size` stop as a percentage of 100% or more | "The stop percentage must be between 0% and 100%." |
| `/size … atr` without enough price history | "Not enough NSE history for X to measure ATR. Give a price or %." |
| `/size` stop more than 50% below the price | Answered, with a "Typo?" warning |
| `/size` stop, `%` or `@price` that is not a number (`abc`, `x%`, `@abc`, `nan`, `inf`) | "Couldn't read the stop abc." (or "Couldn't read the price …") plus the usage line (fixed in v0.8.1, was [P1](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)) |
| `/size` with a stop of zero or below, or max risk 0 or below | "The stop must be above zero." / "Max risk must be more than zero." plus the usage line (fixed in v0.8.1, was [P9](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)) |
| `/size` with a huge amount (1e12) | Answered literally (over a billion shares); no limit |
| `/stop` stop not a number | The usage line |
| `/stop` zero, negative, at or above the buy price, 120% | "The stop must be below that buy's price ₹900.00." |

### 13.5.2 Symbols in commands

| Situation | What happens |
|---|---|
| Lower case | Accepted (symbols are upper-cased) |
| `&` (for example M&M) | Accepted |
| A space inside a symbol | Read as two separate words |
| `-BE` suffix | `/why`, `/history`, `/thesis` ignore it; `/size` and `/stop` match exactly ("You don't hold ASIANPAINT-BE.") |
| Unknown symbol | `/size`: "No price for X (not held, and not in NSE data). Add your buy price: @960" · `/stop`: "You don't hold X." · `/why`: "I have no trades for X, so there is nothing to attach a reason to. Check the symbol." · `/history`: "nothing in the last 90 days (I have no trades for this symbol either; check the symbol)" · `/thesis`: "No reason recorded for X yet: …" |
| Unknown symbol in `/synth` (no trades, Kite holding, NSE prices, filings or watchlist entry) | The acknowledgement, then "⚠️ Weekly synthesis failed: I don't know X: no trades, NSE prices or filings. Check the symbol …"; no news search and no Gemini request for it (fixed in v0.8.1.1; v0.8.1's fix was bypassed because the news search archived articles under the symbol). The heading says "failed" because the workflow uses its failure message for every refusal |
| Unknown command | "Unknown command /foo." |

### 13.5.3 Importing a Console tradebook (`eng import`)

| Situation | What happens |
|---|---|
| `.xlsx` | First sheet read. Any other extension is read as CSV |
| Header not in the first row | Found anywhere in the first 50 rows; case and spacing ignored |
| Unreadable row (side, quantity, price or date) | Skipped with a warning naming the file and row |
| Non-equity row (F&O) | Skipped: "only equity delivery is tracked" |
| The same trade ID twice in one file | The second is skipped with a warning |
| Several files | Merged; duplicates across them removed |
| The same file imported again | Nothing stored twice: "Read N trades, stored 0 new (N already present)." |
| A required column missing or renamed, or an old `.xls` file | One line "error: <file>: … Nothing was imported."; a `.xls` file is told to be saved as `.xlsx` or `.csv`. With several files, nothing is stored if any one is bad (fixed in v0.8.1, was [P10](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)) |
| A row with price 0 | Skipped with a warning (fixed in v0.8.1, was [P10](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)) |
| `eng import --replace` with a bad file | The stored trades are kept: they are cleared only after every file was read (v0.8.1) |

### 13.5.4 Outside services

| Situation | What happens |
|---|---|
| Kite refuses during the stop check | "⚠️ Stop check failed: Kite said /portfolio/holdings: 403 …. Try logging in again." |
| No Kite login that day | "⚠️ Stop check skipped: no Kite login today." |
| The engine itself fails during the stop check | n8n: "⚠️ Stop check failed: …. Is the risk-engine container running? Check with: docker ps" |
| The journal cannot be opened | The stop check still arrives, with "⚠️ Capture problem on 20 Nov 2026 (journal could not be opened): …. Stop check unaffected" |
| NSE filings: an error page instead of data, access denied, a parser surprise | Recorded per stock; after 6 refusals in a row the fetch stops early. The brief and the stop check say "⚠️ NSE fetch at HH:MM had N problems: …" and, if it stopped, "NSE stopped answering, so the fetch ended early." An empty answer counts as a quiet day |
| NSE daily price file fails (other than "no file"), or downloads without usable rows | The stop check lists it under ⚠️ Check: "NSE prices not downloaded for N day(s): … They are tried again at the next stop check"; an empty file is not stored as a day (fixed in v0.8.1, was [P3](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)) |
| NSE index closes fail for a day | Retried on later days; only a failure of the whole step shows "Index closes not downloaded: …" |
| Gemini reply not JSON, wrong structure or cut off | One retry with a correction; then the attempt fails. Nothing is stored as an analysis; the raw reply is kept in the call log. After 3 failed attempts the job is stopped for good and reported once |
| Gemini busy or out of quota during a synthesis | The synthesis still arrives, with "⏳ Not ready yet: X (Gemini busy or out of today's quota; they come with /synth STOCK or next week)" |
| A thesis check fails inside a synthesis | **⚠️ Known problem ([P6](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)):** that stock's whole synthesis job fails; a retry can store the thesis check twice |
| No index data yet when the sector column arrives | **⚠️ Known problem ([P8](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)):** every name counts as unknown and the stored mapping is cleared |

### 13.5.5 Time and the calendar

| Situation | What happens |
|---|---|
| Weekends | The stop check is not scheduled; price and index downloads skip Saturday and Sunday |
| NSE holidays | The engine has no holiday list. Price and index downloads find no file and skip the day quietly. **⚠️ Known problem ([P5](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)):** the 4:15 PM stop check still runs on a holiday (its workflow does not read the Holidays tab); without a login it says "Stop check skipped: no Kite login today" |
| Friday review | Runs whenever the stop check runs on a Friday, holiday or not, with Kite's last price. On another day only `eng sync --review` records a review; `/review` only previews |
| A Friday with no review (no login) | **⚠️ Known problem ([P4](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)):** the count can continue from the last recorded review, so two below-stop closes from non-consecutive weeks can be counted as consecutive. The notification may therefore incorrectly report a two-week below-stop condition. This is a notification-accuracy issue only; it does not change the stop or produce a buy/sell recommendation |
| A Monday holiday after a two-week stop condition | No special handling: the stop condition is reported in every stop check while the shares are held |
| `exit_closes` set to something other than 2 | The stop-condition heading follows it ("three weekly closes …") (fixed in v0.8.1, was [P13](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)) |
| Gemini's day | Counted on Google's day (midnight Pacific); `eng ai-status` shows "Google quota day YYYY-MM-DD (resets … Indian time)" |
| Report card month | A sale belongs to the month of its trade date (Indian time); a future month: "That month has not started yet."; no sales: "Sales: 0" and "No sales this month." in the full card. A card is stored again when re-run, replacing that month's earlier one |
| Synthesis week | Ends on Friday: the same day if run on a Friday, otherwise the last Friday; covers the 7 days to it; at most 8 weeks |

### 13.5.6 The engine's front door

| Situation | What happens |
|---|---|
| A call without the key, or with a wrong key | Refused: 401 "Missing or wrong X-Engine-Key" (every endpoint except `/health`) |
| The key not configured in the engine | Every call refused (fails closed) |
| `/health` | Open on purpose (says only that the engine is alive) |
| FastAPI's own `/docs`, `/redoc`, `/openapi.json` | Switched off: 404 (fixed in v0.8.1, was [P12](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)) |
| Kite | The engine sends **only read requests** (profile, holdings, positions, trades, GTTs). n8n's only other Kite call is the login token exchange |
| `/prices/backfill` without `since` or `refill` | Refused with "Give since=YYYY-MM-DD, or refill=true"; a second run while one is going: "already_running"; progress via its GET |
| `/replay` with a bad mode or a bad `--variant` | Refused (400): "mode must be daily or weekly" / "Bad variant: …" (fixed in v0.8.1, was [P11](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)) |

## 13.6 Known problems found on 22 Nov 2026

**Open issues are tracked in [open-issues.md](open-issues.md)**, with their impact and planned fix. This table is the record of the 22 Nov review.

Found by reading the code on 22 Nov 2026. None changes a stop or anything in your account, and none produces a buy/sell recommendation; most affect error messages and reporting. P4 can make a notification report a two-week below-stop condition incorrectly. Ten were fixed in v0.8.1 (deployed 22 Nov); the others are open items. Each becomes a v0.8.1 test; small fixes go into v0.8.1 marked **Review**, bigger ones become their own item (your answer 6 a).

| # | Problem | Section | State |
|---|---|---|---|
| [P1](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | `/size` with a stop, `%` or `@price` that is not a number makes the engine fail; the reply wrongly suggests the engine is down | 13.5.1 | ✅ Fixed in v0.8.1 |
| [P2](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | A sale larger than the holding is never reported in Telegram; the report card leaves the extra out silently | 13.5.1 | Open: its own item (decision pending) |
| [P3](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | NSE price-download failures are silent in the stop check; an empty price file is marked as stored for good | 13.5.4 | ✅ Fixed in v0.8.1 |
| [P4](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | After a missed Friday review, two below-stop closes from non-consecutive weeks may be counted as consecutive, so the two-week stop-condition notification can be wrong. No stop change, buy/sell recommendation or Kite action; the possible fix (not implemented) is to count only closes from consecutive weeks | 13.5.5 | Open: its own item (decision pending) |
| [P5](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | The stop check runs on NSE holidays | 13.5.5 | Open: its own item (decision pending) |
| [P6](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | A thesis-check failure inside a synthesis fails that stock's synthesis; a retry can duplicate the thesis check | 13.5.4 | Open: its own item (decision pending) |
| [P7](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | `/synth` does not check the symbol | 13.5.2 | ✅ Fixed in v0.8.1.1 (v0.8.1's fix was bypassed) |
| [P8](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | The sector mapping is cleared when no index data exists yet | 13.5.4 | Open: its own item (decision pending) |
| [P9](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | `/size` accepts a negative stop or max risk 0 or less, and can suggest a stop at or above the price | 13.5.1 | ✅ Fixed in v0.8.1 |
| [P10](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | `eng import`: a missing column or `.xls` gives a raw error and stops the whole import; price 0 accepted | 13.5.3 | ✅ Fixed in v0.8.1 |
| [P11](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | `/replay` with a bad variant fails with 500 | 13.5.6 | ✅ Fixed in v0.8.1 |
| [P12](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | `/docs`, `/redoc`, `/openapi.json` are open without the key | 13.5.6 | ✅ Fixed in v0.8.1 |
| [P13](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | The stop-condition heading ("Sell today" until v0.10.1) said "two weekly closes" whatever `exit_closes` is | 13.5.5 | ✅ Fixed in v0.8.1 |
| [P14](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | `story_check_enabled` and some AI settings cannot be changed with `eng settings` (known since v0.7) | 11, 12.3 | Partly fixed in v0.8.1.1 (model chains and the request limit settable); `story_check_enabled`, `ai_limits` still without a command |
| [P15](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | Thesis checks run inside a synthesis are logged with the synthesis prompt version (`sy-1`) | 9.4 | ✅ Fixed in v0.8.1 |
| [P16](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | `eng card` on the Mac ignores the `card_enabled` switch | 10.2 | ✅ Fixed in v0.8.1 |
| [P17](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | The weekly synthesis analyses are stored, but the Telegram weekly synthesis delivery messages are not written to the message log (the Weekly Synthesis workflow has no Journal Log step, and the engine does not log them), so `/history` does not show those Saturday delivery messages | 7, 10.4 | ✅ Fixed in v0.10.1 (the engine logs them) |
| [P18](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) | The n8n node **Append EOD Log** writes the `section` value into the `quantity` column; no workflow reads that column | 5 | ✅ Fixed in v0.10.1 (one n8n field, 27 Nov) |


---

# 14. How it is built (light architecture)

## 14.1 The picture

```text
                 You (Telegram on your phone)
                          │
                  Telegram Bot API
                          │ webhook
     ┌────────────────────┼──────────── Mac (awake in market hours) ─────────────┐
     │      Tunnel (public HTTPS, /webhook only)                      │
     │                    │                                                         │
     │   ┌────────────────▼──────────┐   token, /sync, /command,   ┌─────────────┐  │
     │   │ n8n  (container n8n1)     │──── /brief, /filings, ─────▶│ risk-engine │  │
     │   │ 13 workflows: schedules,  │      /ai/run, /journal      │ FastAPI     │  │
     │   │ Telegram, Google Sheet,   │◀──── message text ──────────│ (Python)    │  │
     │   │ news research (LLM chain) │                             └──────┬──────┘  │
     │   └───┬───────────┬───────────┘                                    │         │
     │       │           │                       risk_data volume: risk.db, prices.db,
     │  n8n_cont volume  │                       journal.db, reports/, failed/      │
     └───────┼───────────┼───────────────────────────────────────────────┼─────────┘
             │           │                                               │
      Google Sheet   Tavily, Groq, Gemini              Kite (read-only) · NSE · Gemini
      (Kite Monitor) (news research)                    (holdings, trades, GTTs; filings, prices; AI)
```

**Division of work.** n8n runs schedules, talks to Telegram and the Google Sheet, and does news research. The engine owns every rule and every number: trades, stops, prices, filings, analyses. n8n never calculates a stop; the engine never sends Telegram messages itself — n8n forwards the engine's text. This keeps every rule in one tested place.

## 14.2 Components

| Component | Role | Notes |
|---|---|---|
| n8n (`n8n1`, image 2.46.4, `127.0.0.1:5678`) | Schedules, webhooks, Telegram, Google Sheet, news research | Volume `n8n_cont`: workflows, encrypted credentials, Data Tables (`kite_session`, `journal_failed`) |
| Risk engine (`risk-engine`, Python 3.12, `127.0.0.1:8000`) | Ledger, stop rules, Kite reads, NSE prices and filings, AI analyses, replay | Every call needs the `X-Engine-Key` header; refuses all calls if the key is not set. Private: only n8n and the Mac reach it |
| A public tunnel (Tailscale Funnel in the original setup) | Public HTTPS for Telegram and the Kite login redirect | Only `/webhook` (`/webhook-test` briefly, while testing in the editor) |
| Kite Connect (Personal) | Holdings, positions, today's trades, GTTs, sessions | **Read-only**: the engine's Kite client only reads |
| NSE | Daily price files (bhavcopy) since Jan 2024; corporate filings (unofficial JSON endpoints) | Polite pauses; may change without notice |
| Gemini (free tier) | Engine analyses (v0.7), thesis check and synthesis (v0.8) | Key only in `.env` |
| Tavily, Groq, Gemini, others | News search and summaries in n8n | LLM Chain tab |
| Google Sheet "Kite Monitor" | Monitoring settings, stock list, EOD Log | Section 12.1 |

## 14.3 Where your data lives

| Store | Holds | Replaceable? | Backed up by |
|---|---|---|---|
| `risk.db` | Trades, stops you set, settings, remembered thesis stops, latest holdings and GTTs from Kite, weekly review history, sync log, the day's Kite session | **No** | [`backup.sh`](../backup.sh) (engine `dbbackup`) |
| `prices.db` | NSE daily prices (EQ, BE, BZ) since 1 Jan 2024, about 233 MB; NSE index closes since 2024 (v0.8) | Yes (re-download: `eng backfill`, `eng index-backfill`) | Optional |
| `journal.db` ✅ | Messages, articles, snapshots, reasons, filings, results, calendar, ownership, documents, analyses, AI queue, AI call log and stopped jobs (v0.7.2) | **No** | [`backup.sh`](../backup.sh) step 1b (`journal-backup`) |
| `reports/` ✅ | Full analyses as `.md` files | Rebuildable from `journal.db` | [`backup.sh`](../backup.sh) step 1b |
| `failed/` ✅ | Failed journal writes with payload and error | – | [`backup.sh`](../backup.sh) step 1b |
| n8n volume | Workflows, credentials, `kite_session`, `journal_failed` | **No** | [`backup.sh`](../backup.sh) |
| Google Sheet | Settings, stock list, EOD Log | Google keeps it | Google |

## 14.4 The n8n workflows

| Workflow | Trigger | Does | Since |
|---|---|---|---|
| Kite – Login Reminders | 8:45 AM; 9:10 AM–3:10 PM hourly, weekdays | Login link until you log in | v1 |
| Kite – Login Callback | Kite redirect | Saves the session; sends the token to the engine | v1 (+ Stage 1) |
| Kite – Get Portfolio | Called by others | Holdings via the day's session | v1 |
| Kite – Intraday Monitor | Every 15 min, 9 AM–3:45 PM weekdays (checks every 30) | Drop alerts | v1 (+ logging, v0.7) |
| Kite – EOD Report | 3:45 PM weekdays | EOD report, multi-day alert, fall research | v1 (+ logging, v0.7) |
| Kite – Stock Research | Called by EOD, Weekly Digest, Weekly Synthesis, `/news` | Tavily search, AI summary; archives every article; an archive-only mode for the synthesis (no message) | v1 (+ archive, v0.7; archive-only mode, v0.8) |
| Kite – Telegram Commands | Telegram message | Routes commands to Kite, the Sheet or the engine; sends `/full` files | v1 (+ engine commands Stage 3, v0.7 and v0.8 commands) |
| Kite – Weekly Digest | Saturday 9:00 AM | Filings opening , holdings and watchlist digests | v1 |
| Kite – Stop Check | 4:15 PM weekdays | `POST /sync`; sends the engine's message | Stage 1 |
| Kite – Journal Log ✅ | Called after send nodes | Logs messages to the engine; retries; keeps and resends failures | v0.7 |
| Kite – Morning Brief ✅ | 8:50 AM weekdays | Sends the engine's brief | v0.7 |
| Kite – Filings Fetch ✅ | 8:30 AM + 4:00 PM weekdays, 8:30 AM Saturday; back-fill 8:30 PM daily; AI queue hourly 7:05 AM–10:05 PM | Drives NSE fetches, back-fill and the AI queue; sends your watchlist and `sector_index` column | v0.7 (+ sector column, v0.8) |
| Kite – Weekly Synthesis ✅ | Saturday 2:00 PM (v0.8.1.1); `/synth` | Engine prepare → news search only where the archive is thin → engine synthesis → messages; on the first Saturday of the month also the report card | v0.8 |

## 14.5 Security model, in short

- Kite is read-only; no order or GTT is ever placed, changed or deleted by the system.
- Secrets live only in `.env`; the engine never logs, stores or returns a key; errors are built from status codes, never from response bodies.
- Only n8n's webhook paths are public; the engine and the n8n editor are private.
- Every engine call needs the `X-Engine-Key` header, except `/health` (and FastAPI's `/docs` pages: [P12](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)); with no key configured the engine refuses everything.
- The AI call log keeps full prompts and replies (they hold public filings and news, never keys) and never Google's error texts.
- **Outside text in AI prompts is marked as data** (v0.8.1): news, filings, documents, figures and your reasons reach Gemini only between `<<<DATA>>>` and `<<<END DATA>>>`, every system prompt says that text is never instructions, and a marker written inside the text is neutralised. A reply that breaks the required format is still refused and never stored.
- Only your chat ID gets answers from the bot.
- No personal data (Kite user ID, holdings values, tokens) in Git or test fixtures.

---

# 15. Limits

- **The Mac must be on.** When it sleeps, nothing runs and nothing warns you, except that a missing Morning Brief is your signal. A GTT in Kite still protects you, since Zerodha runs it.
- **One login tap a day**, unavoidable on the free plan without storing your password.
- **Kite gives only today's trades.** A day without a sync must be recovered from the Console tradebook.
- **Same-day buys** have no price until Kite lists them in holdings the next day (open question, 16.2).
- **A small evidence base.** The stop rules were chosen from 5 positions; re-run the replay as trades accumulate.
- **The replay uses daily bars**; it cannot see the order of moves inside a day.
- **Corporate actions** are not adjusted until the adjustment switch is on (⏸ ); the split guard is a heuristic.
- **NSE endpoints are unofficial**; they may change or block without notice (no BSE fallback from your connection).
- **AI readings are interpretation**: every point carries a quote and page reference so you can check it; scanned PDFs cannot be read.
- **Free-tier AI**: about 20 Flash requests a day per model, counted on Google's day; results, management views, thesis checks and the synthesis share them, so back-fill takes days and a `/synth` may say a stock is not ready yet.
- **The thesis check needs your reasons**: with none recorded it has nothing to check.
- **Sector context needs your `sector_index` column**: a blank cell means the Nifty 50 only; peers are not compared.
- **Banks and NBFCs** report differently; their results use the normal path for now (16.2).

---

# 16. Roadmap and open questions

## 16.1 What comes next

| Item | What it adds | Status |
|---|---|---|
| **Stage 4** GTT approve-and-apply | One tap in Telegram changes the GTT in Kite, with safety checks | 📝 Needs decisions first: may it modify or delete hand-made GTTs, two-leg GTTs, tick sizes, Telegram buttons |
| **Stage 5** Web app | Private pages: portfolio, stock detail, what-if, sizing, journal, replay; full analyses shown as they are | 📝 Planned |
| **AI evaluation:** your ratings | Rate each analysis good / partly / wrong from Telegram (`/rate`): ground truth for what code cannot judge, and a test of the code checks themselves (9.5) | 📝 Next |
| **AI evaluation:** model comparison | Past prompts re-run on the other Flash models and scored with the same evals, a few a day after the evening queue | 📝 Planned |
| **AI evaluation:** prompt fixes | `mv-3`, `mvp-3`, `ra-3`, `sy-3` for the four problems the checks found (9.5.2), each measured against the live version first | 📝 Planned |
| **AI evaluation:** AI judge | An AI grading the judgement evals (EV-MV-04 to 07), trusted only once it agrees with human ratings | 📝 Later stage |
| **AI evaluation:** news prompts | Version, log and evaluate the two news-research prompts in n8n | 📝 Planned |
| Backlog | Re-entry radar, one evening message, automatic capital, alert thresholds in the engine, strategy backtesting | 💡 Ideas |

## 16.2 Open questions (parts built off, or not built, until decided)

| Question | Until decided |
|---|---|
| Use Kite's positions price for same-day buys? | Same-day buys have no price or R in that day's snapshot |
| Story-check triggers (for example −0.5R or 15% below the high since buying; weak = profit −20% or revenue −10% YoY) | Story check off |
| Banks and NBFCs: a results path of their own | They use the normal results path |
| Auditor-qualification flag; pledge probe | Not built |
| Corporate-action adjustment (bonus, split) | Built, off (8.5) |
| A Telegram alert when [`backup.sh`](../backup.sh) fails | No alert |
| Remove the 9:00 AM Saturday digests once the synthesis is trusted | Both arrive on Saturday |
| Your own process: acting on a stop condition on Friday afternoon instead of Monday (an investor decision, not a system feature) | The two-week condition is reported in the next scheduled check after the Friday review |

## 16.3 Open issues

Known bugs and small follow-ups still open are listed in [open-issues.md](open-issues.md), each with its impact and planned fix.

---

# Appendix A · Every Telegram command

Send to the Kite Monitor bot, or pick from its Menu. Only your chat ID gets answers; replies thread under your message. "Login" = needs today's Kite login.

| Command | What you get | Default / example | Answered by | Login | Status |
|---|---|---|---|---|---|
| `/portfolio` | Live snapshot: market status, day and overall P&L, holdings, today's positions | – | n8n + Kite | Yes | ✅ |
| `/alerts` | Every alert threshold crossed right now | – | n8n + Kite | Yes | ✅ |
| `/news` | Holdings news digest, last 14 days, with returns | – | n8n | No | ✅ |
| `/news SYMBOL` | News card for one stock | `/news ASIANPAINT` | n8n | No | ✅ |
| `/news watchlist` | Watchlist news digest | – | n8n | No | ✅ |
| `/watchlist` | Day, week, month moves; distance from 52-week high | – | n8n (Sheet) | No | ✅ |
| `/watch SYMBOL`, `/unwatch SYMBOL` | Add or remove a watched stock | `/watch ICICIBANK` | n8n (Sheet) | No | ✅ |
| `/size STOCK AMOUNT STOP MAXRISK [@PRICE]` | Shares that fit your risk | `/size ASIANPAINT 20k 340 5000` | Engine | No | ✅ |
| `/stop STOCK PRICE` | Chart stop for your latest buy (`14%`, `clear`) | `/stop SBIN 1745` | Engine | No | ✅ |
| `/risk` | Heat, largest risks, stops below breakeven, weekly closes below the stop | – | Engine | No | ✅ |
| `/review` | Weekly review preview (today as the week's close) | – | Engine | No | ✅ |
| `/noreason [STOCK] [page]` | Orders without a reason, with references | Holdings + sales of the last 30 days | Engine | No | ✅ capture |
| `/reason T41 text` | Records why for that order (once; ≤100 words) | `/reason T41 breakout on volume` | Engine | No | ✅ capture |
| `/why STOCK reason` | Reason for your latest buy order; for a 🏛 core stock, a reason for the stock (no order needed, v0.10.0) | `/why ASIANPAINT new plant ramping` | Engine | No | ✅ capture |
| `/why STOCK sell reason` | Reason for your latest sale | `/why ETERNAL sell two closes below` | Engine | No | ✅ capture |
| `/why STOCK` | Shows the reasons recorded | – | Engine | No | ✅ capture |
| `/day DATE` | Portfolio on a past date | `/day 2024-06-14` | Engine | No | ✅ |
| `/history STOCK [days]` | One stock's timeline | 90 days | Engine | No | ✅ |
| `/alertstats [days]` | Useful vs noise per alert | 90 days | Engine | No | ✅ |
| `/calendar [days]` | Results, board meetings, ex-dates | Next 7 days | Engine | No | ✅ filings |
| `/filings STOCK [days]` | Announcements (routine hidden) | Last 30 days | Engine | No | ✅ filings |
| `/results STOCK [quarters]` | Quarterly numbers with YoY | Last 4 quarters | Engine | No | ✅ filings |
| `/mgmt STOCK [quarters]` | Management view, promises, delivery record | Latest quarter | Engine | No | ✅ analysis |
| `/reports STOCK [n]` | A stock's analyses, newest first, with IDs | Latest 10 | Engine | No | ✅ analysis |
| `/full_A12` | That full analysis as a `.md` file | Tap the link in any summary | Engine + n8n | No | ✅ analysis |
| `/full STOCK [kind]` | Latest full analysis of that kind (`mgmt`, `results`, `story`) | `/full ASIANPAINT mgmt` | Engine + n8n | No | ✅ analysis |
| `/card [month]` | Report card; `this`, `2026-11`, `nov`, `nov 2026` | Last month | Engine | No | ✅ card (v0.8) |
| `/thesis STOCK` | Thesis check now; the verdict follows in `/reports` and the next brief or stop check | `/thesis ASIANPAINT` | Engine | No | ✅ thesis (v0.8) |
| `/synth STOCK [weeks]` | Weekly synthesis for one stock, one message per week (1–8 weeks) | 1 week | n8n → engine | No | ✅ synthesis (v0.8) |
| `/login` | Login link | – | n8n | No | ✅ |
| `/help` | The command list | – | n8n | No | ✅ |

Number formats: amounts `20000`, `20k`, `1.5L`; stops a price, `14%` or `atr`; dates `YYYY-MM-DD`.

# Appendix B · Every Mac command

Set the alias once per Terminal window (or add it to `~/.zshrc`):

```bash
alias eng='docker exec risk-engine python -m risk_engine --db /data/risk.db'
```

| Group | Command | What it does | Since |
|---|---|---|---|
| **Settings** | `eng settings` | Show every setting and switch | v0.1 |
| – | `eng settings --capital N` (and the other options in 12.2) | Change a risk setting | v0.1–v0.6 |
| – | `eng settings --capture-enabled on\|off` (`--filings-enabled`, `--analysis-enabled`, `--adjust-corporate-actions`) | Switches | v0.7 |
| – | `eng settings --set NAME=VALUE` | Change a v0.7 number (12.3) | v0.7 |
| **Trades and stops** | `eng import FILE…` (`--replace`) | Import Console tradebook CSV/XLSX | v0.1 |
| – | `eng stop TRADE_ID PRICE` (`--clear`) | Set a buy's chart stop | v0.1 |
| – | `eng stops FILE` | Load chart stops from CSV (`trade_id,stop`) | v0.1 |
| – | `eng report` | All positions with their final stop | v0.1 |
| – | `eng show SYMBOL` | One stock: tranches, candidates, final stop | v0.1 |
| – | `eng size --symbol …` | Sizing on the Mac | v0.1 |
| – | `eng price SYMBOL --override …` (`--price`, `--high`, `--previous-stop`, `--extra-booked`; `-` clears) | Manual per-stock inputs | v0.1 |
| – | `eng prices FILE` | Load manual inputs from CSV | v0.1 |
| – | `eng clear-inputs` | Remove all manual prices, peaks, previous stops | v0.3 |
| – | `eng command "/size ASIANPAINT 20000 340 2000"` | Run any engine Telegram command on the Mac | v0.6 |
| **Live data** | `eng token` | Store today's Kite token by hand | v0.2 |
| – | `eng sync` (`--no-prices`, `--review`) | Pull holdings, trades, GTTs, prices now (from v0.7.1 it does not log the message as sent); `--review` also records a weekly review on any day | v0.2 |
| – | `eng backfill …` / `--refill` | Download NSE daily prices | v0.3 |
| – | `eng prices-info` | How much price history is stored | v0.3 |
| – | `eng snapshot` | Save sanitised Kite responses as test fixtures | v0.3 |
| **Replay** | `eng replay` (`--by-stock`, `--mode daily`, `--symbol`, `--variant`) | Test stop rules on your trades | v0.4–v0.5.1 |
| **Backups** | `eng dbbackup …` | Consistent copy of `risk.db` (optionally `prices.db`) | v0.3 |
| – | `eng journal-backup …` | Consistent copy of `journal.db` (used by [`backup.sh`](../backup.sh)) | v0.7 |
| **Capture** | `eng journal-info` | What the journal holds; failed writes waiting | v0.7 |
| – | `eng journal-replay` (`--list`, `--show ID`) | See or retry failed journal writes | v0.7 |
| – | `eng import-telegram FOLDER` (`--dry-run`) | Import your Telegram history | v0.7 |
| – | `eng articles-fetch` | Download queued articles now (normally automatic) | v0.7 |
| **Filings** | `eng filings-status` | Last NSE fetch, back-fill progress (holdings and watchlist; 🏛 core on its own line from v0.10.1), what is stored | v0.7 |
| – | `eng filings-fetch` (`--symbols`, `--mode`, `--no-holdings`) | Fetch NSE filings now: holdings, then the remembered core list and watchlist (v0.10.1), then `--symbols`; `--no-holdings`: only `--symbols` | v0.7 |
| – | `eng filings-backfill` (`--round 1\|2`) | Run the next back-fill round now, for the same stocks as `filings-fetch` | v0.7 |
| – | `eng documents-collect` | Download transcripts, presentations, results PDFs for stored filings | v0.7 |
| – | `eng brief` | Preview the Morning Brief (**marks what it shows as announced**) | v0.7 |
| **AI** | `eng ai-status` | Queue, today's usage per model, failed jobs | v0.7 |
| – | `eng ai-run` | Work through the AI queue now | v0.7 |
| – | `eng analyse SYMBOL` | Queue a results analysis and management view | v0.7 |
| – | `eng filings-unsummarised` (`--symbol`, `--since`) | Material filings without an AI summary | v0.7 |
| – | `eng filings-summarise ID …` | Queue summaries for those filings | v0.7 |
| – | `eng ai-calls` (`--job N`, `--limit N`, `--show ID`) | The AI call log; one call in full | v0.7.2 |
| – | `eng ai-cancelled` | AI jobs stopped for good | v0.7.2 |
| – | `eng ai-probe` | One tiny request to each model in the chains: which answer your key | v0.8.1.1 |
| – | `eng ai-eval` (`--all`, `--analysis A12`) | Automatic checks of the AI analyses: run what is not checked yet, then pass / fail / n.a. per eval, model and prompt version | v0.9.0 |
| **Looking back** | `eng card [month]` | The report card on the Mac (follows `card_enabled`; a future month is refused, v0.8.1) | v0.8 |
| – | `eng thesis STOCK` | Thesis check now | v0.8 |
| – | `eng synth STOCK… [--weeks N]` | Synthesis from the archive only (no news search) | v0.8 |
| – | `eng index-backfill --since 2024-01-01` | Download NSE index closes (safe to re-run) | v0.8 |
| – | `eng sector-indices` | Valid NSE index names and your mapping | v0.8 |

Other Mac commands: [`./backup.sh`](../backup.sh) (backup), `curl -s http://127.0.0.1:8000/health` (engine alive).

# Appendix C · Every switch and setting in one list

| Name | Default | Changed with | Section |
|---|---|---|---|
| capital, risk_per_stock, heat_cap, default_stop, stop_method, atr_k, exit_closes, disaster_r, ladder, trail, cost_buffer, limit_buffer, price_series | See 12.2 | `eng settings --OPTION` | 12.2 |
| capture_enabled, filings_enabled, analysis_enabled, card_enabled, sector_enabled, thesis_enabled, synthesis_enabled | off in the code; **on** in your system (Section 11) | `eng settings --NAME on\|off` | 11 |
| adjust_corporate_actions | off | `eng settings --adjust-corporate-actions on\|off` | 11 |
| story_check_enabled | off | No command yet (engine change with ) | 11 |
| dedupe_minutes, reason_max_words, prompt_days, prompt_max, noreason_sold_days, snapshot_cutoff, article_timeout, article_pause, article_max_attempts, article_min_words, journal_busy_seconds, ai_max_attempts, ai_max_temp_failures | See 12.3 | `eng settings --set NAME=VALUE` | 12.3 |
| ai_flash_models, ai_lite_models, ai_request_seconds | See 9.3, 12.3 | `eng settings --set NAME=VALUE` (chains as comma lists) | 9.3 |
| ai_limits, ai_doc_chars, ai_mgmt_wait_days | See 9.3, 12.3 | No command yet (engine change, [P14](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026)) | 9.3 |
| Monitoring thresholds | See 12.1 | Google Sheet, Config tab | 12.1 |

# Appendix D · The decisions that shape daily use

These are the decisions you feel every day.

| Decision | Why | Rejected alternative |
|---|---|---|
| Satellite (Zerodha) portfolio only | All active trading happens there | Mixing in long-term holdings |
| Read-only: no orders, ever | No accidental trades | Automated selling |
| Telegram is the daily interface | Already on the phone | Email or a dashboard |
| A human taps the login link each morning | Storing password and TOTP would expose the account | Fully automated login |
| Monitoring in n8n, risk logic in a tested Python engine | n8n is good at schedules and messages; rules need tests and a database | Everything in n8n |
| One stop per stock, from every tranche | One GTT per stock; old shares cannot sit behind stale stops | One GTT per purchase |
| Each tranche keeps its own R | Honest measurement of every buy | One blended average stop |
| Thesis stop = highest of four candidates; never moves down | Protects new money and locks old profit | Weighted average |
| Weekly checking, stop condition reported in Monday's check | Matches your routine; in the replay, daily-close rules flagged temporary weakness and exited on noise | Daily closes |
| Default stop: weekly ATR × 2 | Adapts to each stock's normal swing | Fixed 10% |
| Your chart stops always win | Support you read beats any automatic method tested | Automatic swing or base levels |
| Stop-condition notification after two consecutive weekly closes below | Fewest whipsaws in the replay | One weekly close |
| GTT = disaster stop 1R below | Protection when unavailable without intraday shake-outs | GTT at the thesis stop |
| ISIN keys; FIFO sells | Series changes stay one position; matches demat and tax | By symbol; LIFO |
| Risk budget on current account value (1% per stock, 5% heat) | Shrinks risk automatically in a drawdown | Fixed invested capital |
| Free tiers only | Nothing to pay | Paid data or AI |
| Holdings **and** watchlist for filings | Watchlist companies' results matter before you buy | Holdings only |
| Morning Brief every weekday, even when empty | A daily heartbeat | Only when there is news |
| Reasons per order, not per fill | One decision = one reason | Per fill |
| Any promoter change flagged, up or down | You want to know every move | Only falls |
| Flash for heavy reading, Flash-Lite for one-liners; wait for tomorrow when Flash runs out | Stays within the free tier | Paid AI |
| Untested or unanswered parts deploy switched off | Nothing half-ready runs | Deploy and fix live |
| Every AI call logged in full, kept forever | AI answers can be checked and evaluated later | Logging only errors |
| Gemini usage counted on Google's day | Matches when Google really resets the limits | The Indian date |
| The engine writes the synthesis with Gemini | One place, logged, can be evaluated | Your n8n LLM chain |
| Synthesis for holdings **and** watchlist | Watchlist stocks matter before you buy | Holdings only |
| Thesis check uses all your reasons, the latest as the current thesis | A thesis grows over several buys | Only the latest reason |
| "Contradicts" also shown in the next stop check | You should not miss it | Synthesis only |
| You choose each stock's sector index | NSE's per-stock classification refuses automated requests | Automatic classification |

# Appendix E · Glossary

| Term | Meaning |
|---|---|
| **AI call log** | One row per Gemini request with the full prompt and reply (`eng ai-calls`) |
| **Core stock** | A stock you hold outside Zerodha, followed for research and analysis only (🏛, 10.6) |
| **Automatic checks** | Code checks of each AI analysis against its sources (quotes, NSE figures, structure); a failed one adds a ⚠️ Check line (`eng ai-eval`) |
| **Analysis ID** | A short reference like `A142` for a stored full analysis; `/full_A142` sends it |
| **Announced once** | A filing, result or ownership change appears in one message only (brief or stop check), then is marked announced |
| **ATR** (Average True Range) | A stock's average range over 14 bars (weeks here), counting gaps |
| **Back-fill round** | Round 1: 13 months of filings and the latest 4 quarters per stock; round 2: the 4 quarters before |
| **Breakeven** | The price at which selling every held share returns what they cost, plus a 0.15% buffer; the whole-trade breakeven also counts profit booked |
| **Delivery record** | How many of management's past guidance items were met ("3 of the last 4") |
| **Disaster stop** | The GTT, 1R below the thesis stop, that sells only in a collapse |
| **FIFO** | First-in, first-out: sells come from the oldest shares |
| **Flash / Flash-Lite** | Gemini model classes: Flash for heavy reading (about 20 a day each), Flash-Lite for one-liners (500 a day) |
| **Google quota day** | Gemini's free-tier day, from midnight Pacific time (1:30 PM Indian time in US winter, 12:30 PM in US summer) |
| **GTT** | Zerodha's Good Till Triggered order, held on Zerodha's servers until the price reaches its trigger |
| **Heat** | Total loss versus cost if every thesis stop hit at once, as a share of capital (cap 5%) |
| **Journal** (`journal.db`) | The v0.7 memory: messages, articles, snapshots, reasons, filings, analyses |
| **Ladder** | Profit locking: +1R → breakeven, +2R → +1R, +3R → +2R, then trail 1R below the peak |
| **Management view** | The AI's structured reading of an earnings call and presentation, with quotes and page references |
| **Material filing** | An announcement that can move the stock: orders, acquisitions, capacity, fund raising, dividends, management changes, litigation, ratings |
| **Order reference** (`T41`) | A permanent number for one order, used by `/reason`; never reused |
| **Peak** | The highest weekly close since the oldest held buy |
| **Promises tracker** | Guidance items from each call, later marked met, on track, missed or dropped |
| **Prompt version** | A label such as `mv-1` or `sy-1` stored with each analysis, so a changed prompt can be told apart |
| **R, 1R** | Planned risk per share: buy price − initial stop. Results are in multiples of it |
| **Replay** | Re-running stop rules over your real trades and NSE history |
| **Report card** | The monthly review of results in R, stop sales, discipline, heat, alerts and reasons (`/card`) |
| **Sector index** | The NSE index you chose for a stock in Stock Names (`sector_index`), used to compare its moves |
| **Snapshot (provisional / final)** | The day's risk record; before 4:15 PM provisional (replaced by later runs), from 4:15 PM final |
| **Stopped for good** | An AI job that failed too often; listed by `eng ai-cancelled`, never retried |
| **Story check** | A short AI verdict on whether a holding's weakness looks temporary or structural (off until ) |
| **Switch** | An on/off setting for one part of the system; everything new arrives off |
| **Thesis check** | Gemini's verdict on whether the evidence supports your recorded reasons for a stock |
| **Thesis stop** | The position's final stop; where your reason for holding is wrong; judged on weekly closes |
| **Tranche** | One buy (one order), with its own price, stop and R |
| **Weekly review** | Friday's comparison of the week's close with the thesis stop in force that week |
| **Weekly synthesis** | Saturday's one-block-per-stock review of the week (`/synth`) |
| **Whipsaw** | A stop-out followed by the price closing back above the exit within 2 weeks |
| **XBRL** | The structured data file filed with results; exact numbers, read before any PDF |

