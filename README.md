# Holdfast

**AI-powered investment research and portfolio risk intelligence, integrated with Zerodha Kite.**

Holdfast follows an Indian share portfolio every trading day. It brings together three things an investor usually does in separate places, or not at all: **monitoring** the portfolio held at Zerodha, **researching** the companies owned and followed from their own NSE disclosures, with AI analysis of results and earnings calls, and **managing risk** with one rule-based stop per stock, checked against the broker-side stop orders (GTTs). What needs attention arrives on Telegram.

AI and rules have separate jobs. **Gemini does the company research**, and every analysis is checked against its sources ([AI evaluation](#ai-evaluation)). **Deterministic Python code does every risk calculation:** stops, sizing, portfolio heat and the GTT comparison. Neither recommends buying or selling.

**What Holdfast does not do.** It does not recommend buying or selling securities. It does not place, modify or cancel orders or GTTs: Kite access is read-only. It reports portfolio information, calculated stop levels, stop-condition status, GTT alignment, risk metrics and company research; every investment decision and every change in your account is made by you.

*Status: a personal, self-hosted project (formerly Aerohero Trader), published as is. It is not a supported product. Not investment advice.*

**Contents:** [What Holdfast does](#what-holdfast-does) · [Portfolio coverage](#portfolio-coverage) · [The problem](#the-problem) · [What it sends you](#what-it-sends-you) · [Features](#features) · [AI evaluation](#ai-evaluation) · [How it works](#how-it-works) · [Engineering approach](#engineering-approach) · [Getting started](#getting-started) · [Testing](#testing) · [Security, data and limitations](#security-data-and-limitations) · [Roadmap and open issues](#roadmap-and-open-issues) · [What's inside](#whats-inside) · [Documentation](#documentation) · [Licence and disclaimer](#licence-and-disclaimer)

## What Holdfast does

<p align="center">
  <img src="images/holdfast-overview.svg" width="620" alt="Holdfast in four parts: Monitor (alerts and reports for Zerodha holdings), Protect (deterministic stop rules, sizing, heat and GTT comparison), Research (NSE disclosures and AI analysis checked by code) and Remember (reasons, journal, thesis checks and weekly synthesis); read-only, no buy or sell recommendations">
</p>

- **Monitor:** portfolio activity and prices from Kite, price-drop alerts during market hours, an end-of-day report, a Morning Brief each weekday. → [Reports and commands](#reports-and-commands-telegram)
- **Protect:** deterministic risk rules: one thesis stop per stock from all your buys, judged on weekly closes; position sizing; total portfolio risk ("heat"); a daily comparison of your GTTs with the calculated disaster-stop levels. → [Risk and stops](#risk-and-stops-rules-in-python-no-ai)
- **Research:** NSE announcements, quarterly results, board meetings, corporate actions and ownership changes, followed first-hand; AI analysis of results and earnings calls, with the promises management made. → [Company research](#company-research-nse), [AI analysis](#ai-analysis-gemini-checked-by-code)
- **Remember:** your reason for every order, a journal of messages, articles and daily risk snapshots, a check of your reasons against later evidence, a weekly synthesis of each stock and a monthly report card. → [Journal and reasons](#journal-and-reasons)

| Work | Done by | Checked by |
|---|---|---|
| Stops, sizing, heat, GTT comparison, stop conditions | Python rules in the risk engine (no AI) | Unit and property-based tests |
| Results analyses, management views, thesis checks, weekly synthesis | Gemini, through the risk engine | Code checks of quotes, figures and structure on every analysis |
| Every investment decision and every change in your account | You | – |

## Portfolio coverage

Holdfast knows three kinds of stock, set per row in its Google Sheet:

- **Satellite:** the shares you hold at Zerodha, read from Kite. Only these have positions, stops and GTTs.
- **Core** (🏛): shares you hold outside Zerodha. Holdfast cannot see that portfolio, so it researches these companies but calculates no risk for them.
- **Watchlist** (👀): stocks you follow but do not hold.

| Capability | Satellite | Core | Watchlist |
|---|---|---|---|
| Price alerts and the end-of-day report | Yes | No | No (a weekly returns table in the Saturday digest) |
| Thesis stops, weekly stop conditions, heat, sizing | Yes | No | No |
| GTT comparison | Yes | No | No |
| NSE filings, results, calendar, ownership changes | Yes | Yes | Yes |
| News-research digest (Saturday) | Yes | Yes | Yes |
| AI analysis of results and earnings calls | Yes | Yes | Yes (queued after holdings and core) |
| Weekly synthesis | Yes | Yes | Yes |
| Thesis check of your recorded reasons | Yes (a reason per order) | Yes (a reason per stock, `/why`) | No |

A stock you hold at Zerodha is always satellite, whatever the sheet says.

## The problem

Investors need more than price tracking and a broker dashboard. They need to understand their portfolio's risk, keep researching the companies they own, follow official disclosures, remember why they invested, and check whether the evidence still supports that reason. Holdfast brings these activities together in one self-hosted system. It grew out of these specific problems:

- **Falls went unnoticed.** Mid-sized stocks fell 20–30% between the days the broker app was opened.
- **Stops went stale.** A GTT set at each purchase was never updated, so one holding ended up split across several GTTs: older shares behind old stops, some short on quantity, some unprotected.
- **Daily-close stop monitoring could flag temporary weakness.** This could lead an investor to exit a winning position prematurely; Holdfast judges stops on weekly closes to reduce that noise.
- **Filings went unread.** News was followed; the companies' own results, orders, promoter selling and earnings calls were not.
- **Reasons were forgotten.** Months later, nobody knew why a stock was bought, so nobody could say whether that reason still held.

Holdfast delivers this where the investor already looks: Telegram.

## What it sends you

| Stop check, 4:15 PM | Morning Brief, 8:50 AM | Weekly synthesis |
|---|---|---|
| <a href="images/telegram-examples/stop-check.png"><img src="images/telegram-examples/stop-check.png" width="240" alt="Stop check in Telegram: GTT changes for four stocks (move a trigger to the disaster level, merge three GTTs into one, change a quantity), two trades waiting for a reason, heat 2.84% of capital against a 5% cap"></a> | <a href="images/telegram-examples/morning-brief.png"><img src="images/telegram-examples/morning-brief.png" width="240" alt="Morning Brief in Telegram: new quarterly results for five stocks, quarter to 30 Sep 2026, with revenue, net profit, year-on-year change and EPS"></a> | <a href="images/telegram-examples/weekly-synthesis.png"><img src="images/telegram-examples/weekly-synthesis.png" width="240" alt="Weekly synthesis in Telegram for two stocks: the week's move against the Nifty 50 and the sector index, the AI's points, the thesis status and what to watch, marked as AI interpretation and not a recommendation"></a> |

*Made by Holdfast's own message code ([source](docs/diagrams/telegram/make_messages.py)). Click an image for full size.*

The 4:15 PM stop check, every trading day, shows only what needs attention. This is an illustration: the stocks and figures are examples, not a real account.

```text
🛡 Stop check · 20 Nov 2026

🔴 Stop condition (two weekly closes below the thesis stop)
• ETERNAL: 4 shares · closed ₹255.00 ≤ stop ₹262.40 (2026-W46)

⚙️ GTT changes
• INFY: No GTT: set one GTT for 6 shares, trigger ₹1,412.80, limit ₹1,384.50

🗓 Weekly review · 20 Nov 2026
🟢 Above the stop
• ASIANPAINT: +3.40R · close ₹2,462.30 · stop ₹2,215.00

📢 Filings today (holdings and 👀 watchlist)
• 📊 HINDUNILVR Q2 FY27: revenue ₹17,543 Cr, net profit ₹2,844 Cr
• ⚠️ ASIANPAINT: promoter holding 52.63% → 52.65%, +0.02 points

✍️ Your reasons (so a later review knows why)
• T41 · Bought ASIANPAINT 10 @ ₹2,390.40 (3 fills): reply /reason T41 …

Heat 0.42% of capital (cap 5%)
```

The stop-condition status and the GTT alignment are calculated by fixed rules in the risk engine from your trades and market data, not by AI. They are informational: they report the state of the rules and how your GTTs compare with the calculated levels, and they are not buy/sell recommendations. "Stop condition" means two consecutive weekly closes below the thesis stop, with the shares the rule covers; "GTT changes" lists where your GTTs differ from the calculated disaster-stop level, with the trigger and limit values. Nothing is changed in your account, and the decision is yours.

## Features

### Risk and stops (rules in Python, no AI)

- **Tranches and 1R.** Every buy is a tranche with an initial stop: your chart stop, or by default weekly ATR × 2 below the buy (10% when there is too little price history). 1R is the buy price minus that stop.
- **One thesis stop per stock**, the highest of: the highest tranche stop; a profit-locking ladder (breakeven at +1R, then +1R locked at +2R, and so on, trailing 1R below the weekly peak); a floor so the whole stock never loses more than 1% of capital versus cost; and the previous stop, because it never moves down.
- **Weekly stop-condition monitoring.** Each Friday's close is compared with the thesis stop. One weekly close below the stop is reported as a watch condition; two consecutive weekly closes below it are reported as a two-week stop condition on the next scheduled check. These are informational rule statuses, not buy/sell recommendations.
- **The GTT as a disaster stop**, 1R below the thesis stop, only for a collapse while you are away. The daily stop check compares your GTTs in Kite with this level and reports the differences, with the calculated trigger and limit values.
- **Heat:** what you would lose versus cost if every stop hit at once, as a share of capital (cap 5%).
- **First-in, first-out selling**, positions tracked by ISIN; reconciliation with Kite's holdings.
- **Replay lab** (`eng replay`): what different stop rules would have done with your real trades.

All of these numbers (capital, risk per stock, heat cap, ATR multiple and others) are settings, changed from the command line.

### Company research (NSE)

- Announcements, classified as results, material, ownership, calls or routine; each announced once.
- Quarterly results from NSE's XBRL filings, with a results calendar.
- Board meetings, ex-dates and corporate actions; insider trades, large-holder disclosures and shareholding changes.
- Fetched for holdings, core stocks and the watchlist, in that order, with a nightly back-fill of history.

### AI analysis (Gemini; checked by code)

- A results analysis for each new quarter, and a management view of each earnings call (with the promises made, tracked against later results).
- `/thesis`: are your recorded reasons still supported by the latest results and calls?
- `/synth` and the Saturday synthesis: one stock's week in one view.
- Each analysis is stored in full; Telegram gets a summary and a `/full_A12` link to the whole text.
- **Every analysis is checked by code:** quotes must be found on the cited page of the source document, numbers must match the reported figures, the structure must be complete. Failures appear as ⚠️ Check lines.
- AI does not make portfolio stop calculations or issue buy/sell recommendations. Stop levels and risk metrics come from deterministic rules; company analysis is informational. The user makes all investment decisions.

### Reports and commands (Telegram)

- **Scheduled:** the Kite login link each morning; price-drop alerts during market hours; the 4:15 PM stop check; an end-of-day report; the Morning Brief (8:50 AM: today's results and ex-dates, the week ahead, new filings); on Saturdays a digest per stock with news research and a weekly synthesis.
- **On request:** `/risk`, `/size`, `/stop`, `/review`, `/why`, `/reason`, `/thesis`, `/synth`, `/card`, `/history`, `/day`, `/alertstats`, `/calendar`, `/filings`, `/results`, `/watch`, `/unwatch` and more (the full list is in the Product and User Guide).

### Journal and reasons

- Configured Telegram messages and commands, articles, daily risk snapshots and recorded trade reasons are captured in the journal; old Telegram history can also be imported. Some acknowledgement messages are excluded, such as Kite login confirmations; from 0.10.1 the weekly synthesis messages are logged too.
- `/why STOCK reason` records why you bought; the stop check asks for a reason for each new order.
- `/history` shows one stock's full timeline, `/day` your portfolio on any past date, `/alertstats` which alerts were useful.

Core stocks get the research above, never positions, stops, GTT advice, heat or sizing ([Portfolio coverage](#portfolio-coverage)).

## AI evaluation

Holdfast's AI reads results filings and earnings calls and writes analyses that a person may act on, so its output is **measured, not trusted**. The evaluation was designed as part of the product, not added afterwards. It judges the AI in three ways: **by code** on every analysis, **by a person** reading outputs next to their sources, and, as the next stage, **by another AI** (an LLM as judge).

| Layer | What it does | Status |
|---|---|---|
| **Every engine AI call logged** | For the engine's Gemini calls: full prompt, full reply, model, prompt version, tokens and outcome, kept forever; any analysis can be re-checked later at no AI cost. The two news-research prompts in n8n are not covered by this log | ✅ Since 0.7.2 |
| **Versioned prompts** | Seven engine prompts, each with a version label stored on every output; a change is a new version with a written reason (the two news-research prompts in n8n are not covered yet). Outside text (filings, transcripts, news) is marked as data against prompt injection | ✅ Since 0.7.2 / 0.8.1 |
| **Evals defined before code** | 16 evaluation criteria, each one question with pass, fail and "not applicable" rules: 12 judged by code, 4 intended for human judgement (is each point faithful to its quote, is anything important missing …). The 4 human-judged criteria do not yet have a completed, systematic rating process | ✅ Defined (0.9.0) |
| **Manual error analysis** | An initial exercise: 38 real AI replies reviewed by hand against their sources before any check was built, so the checks would test failures that actually happen | ✅ First round done |
| **Code-based evals** | The 12 code-judged criteria run automatically on every analysis: quotes must be on the page they cite, figures must match NSE's own numbers, structure and length rules must hold. A failure adds a ⚠️ Check line; `eng ai-eval` shows pass rates by model and prompt version | ✅ Live since 0.9.0 |
| **Human ratings** | Rate an analysis good / partly / wrong from Telegram (`/rate`): the ground truth the code checks are themselves tested against. Not live yet | 📝 Next |
| **Model comparison** | Past prompts re-run on other models and scored with the same evals, within a daily cap | 📝 Planned |
| **Prompt fixes against a baseline** | A new prompt version is compared with the live one on the same set, eval by eval, and released only after review | 📝 Planned |
| **LLM as judge** | An AI grades the judgement criteria that code cannot decide; trusted only once its verdicts agree with human ratings. Not live yet | 📝 Later stage |

**What it found.** Reading 38 replies by eye found no failure. The code checks, run on 21 real analyses before release, found four problems that reading had missed:

- management views citing the page number printed in the document instead of the PDF page (4 of 8 views);
- quotes not word for word, shortened or stitched from slide cells (6 of 8 views);
- one results analysis naming every quarter a year off, with the right figures (1 of 6);
- weekly syntheses repeating last quarter's results as the week's news (6 of 8).

Each became a problem record with a planned prompt fix. None is released yet: each fix must first be measured against the current prompt. No overall accuracy figure is claimed: the evaluation reports pass and fail counts per criterion.

**How a prompt changes:** a problem record with evidence → the live version measured (baseline) → a new version under a new label → both compared on the same set → reviewed and approved → released, with the change, the reason and the numbers recorded.

Details: [Product and User Guide, section 9.5](docs/Holdfast_Product_and_User_Guide.md#95-ai-evaluation-how-far-the-ai-can-be-trusted); the checks' code is [`risk-engine/risk_engine/evals.py`](risk-engine/risk_engine/evals.py).

## How it works

<p align="center">
  <img src="images/holdfast-architecture.svg" width="720" alt="Holdfast architecture: Telegram and n8n orchestration above one Python service that holds two separate engines, a deterministic risk engine and an AI analysis engine, with shared data and SQLite storage; Kite access is read-only">
</p>

*One Python service, two separate engines: the **risk engine** (blue) is deterministic code with no AI; the **AI analysis engine** (purple) runs Gemini and the evaluation of its output. Arrows point from the side that makes the call. Source: [`docs/diagrams/holdfast-architecture.d2`](docs/diagrams/holdfast-architecture.d2).*

**Division of work.** n8n owns orchestration: schedules, webhooks, Telegram delivery, the Google Sheet and outside integrations. The Python engine owns the domain logic and the stored state: the trade ledger, the risk rules, stops, sizing, heat, the GTT comparison, filings, the journal and the engine's AI analyses. n8n calls the engine and forwards its text and files; the engine never sends Telegram messages itself. Keeping the financial rules in Python makes them testable on their own, so the workflows never become the source of truth for a risk calculation.

| Component | Responsibility |
|---|---|
| **Telegram** | The interface: messages, alerts, commands |
| **n8n** (container `n8n1`, 13 workflows) | Schedules every job; runs the Telegram bot; reads settings and the stock list from a Google Sheet; the Kite login; news research through a chain of free AI models with fallback; calls the engine for everything else |
| **Risk engine** (container `risk-engine`, Python 3.12, FastAPI) | All rules and calculations: trade ledger, stops, sizing, heat, GTT comparison; Kite reads; NSE filings, results and prices; the journal; Gemini analyses with a call log and code checks; report card, thesis check, synthesis. A command line: `python -m risk_engine` |
| **SQLite** (volume `risk_data`) | `risk.db` (trades, settings), `prices.db` (price history, index closes), `journal.db` (journal, filings, analyses), plus report files |
| **Kite Connect** | Read-only: holdings, positions, today's trades, GTTs |
| **NSE** | Public, unofficial endpoints for filings, results and prices ([NSE data](#nse-data)) |
| **Gemini** | Engine analyses, through a chain of Flash models and Flash-Lite fallbacks (settings) |

## Engineering approach

The author set the requirements, made every decision, and checked and deployed every release, following these practices:

- **Specification first.** Each version began as a requirements document; every open question went into a decision register with its answer. Anything unanswered was not built. The main decisions are summarised in [docs/product-decisions.md](docs/product-decisions.md).
- **Tests from the requirements, before the code**, run in a clean environment from pinned dependencies.
- **Property-based tests** ([`risk-engine/tests/test_v081_money.py`](risk-engine/tests/test_v081_money.py), Hypothesis) for the money arithmetic: stops below the buy and never moving down, sizing within the risk budget, heat as the sum of each loss, first-in-first-out selling.
- **Tests of the n8n code:** the workflows' Code nodes are tested with Node's built-in test runner ([`n8n/tests/`](n8n/tests)).
- **Every new part behind its own switch** (`capture_enabled`, `filings_enabled`, `analysis_enabled`, `card_enabled`, `sector_enabled`, `thesis_enabled`, `synthesis_enabled`, `ai_checks_enabled`, `core_enabled`, …), all off by default, switched on after checks on the live system.
- **Deployments by written runbook** (do, expect, verify, if it fails, rollback), with a backup first.
- **AI evaluation built in:** evals defined before code, a manual error analysis before automatic checks, every analysis checked by code, prompts changed only against a baseline ([AI evaluation](#ai-evaluation)).
- **This repository replays the real releases**, 0.6.0 to 0.10.1, each a commit with the date it was built. Before publication, every release's full test suite was run and passed (see [CHANGELOG.md](CHANGELOG.md)).

## Getting started

### Prerequisites

| You need | For |
|---|---|
| Docker Desktop (developed, tested and run on macOS) | Running the two containers |
| A Zerodha account with a [Kite Connect](https://kite.trade/) app (personal plan) | Reading holdings, trades and GTTs; a login each trading day |
| A Telegram bot ([BotFather](https://t.me/BotFather)) and your chat ID | Messages and commands |
| A Google account and one Google Sheet | Settings and the stock list |
| A [Gemini API key](https://aistudio.google.com/) (free tier) | The engine's analyses and the news research |
| Optional: Groq, OpenRouter, Mistral, Cerebras and Tavily keys (free tiers) | The rest of the news-research chain |
| A public HTTPS address for n8n, e.g. [Tailscale Funnel](https://tailscale.com/kb/1223/funnel) or a Cloudflare Tunnel | Telegram's webhook and Kite's login callback |

### 1. Infrastructure

```
git clone https://github.com/atulnipane/Holdfast.git
cd Holdfast
cp .env.example .env
```

**Fill in `.env` now, before starting anything** (each line of [`.env.example`](.env.example) says what it is). Then create the n8n volume, build and start:

```
docker volume create n8n_cont
docker compose build risk-engine
docker compose up -d
curl -s http://127.0.0.1:8000/health
```

The n8n volume is created by hand because the compose file declares it external, so a rebuild never touches it. **Expect** `{"ok":true}`; n8n opens at http://127.0.0.1:5678 (create its owner account on first visit). Both containers listen on 127.0.0.1 only.

### 2. Integrations

1. **Expose n8n's webhooks** at the host in `N8N_PUBLIC_HOST`, and **only the path `/webhook`**: Telegram's bot webhook and Kite's login callback (`/webhook/kite-callback`) live there. Keep the n8n editor private; open `/webhook-test` only briefly while testing a workflow in the editor.
2. **Import the workflows** from [`n8n/workflows/`](n8n/workflows) (*Import from File*, one per file).
3. **Create the credentials** in n8n (Telegram, Google Sheets, the AI providers) and pick them in each node that needs one; after picking, check the node's other fields are still filled.
4. **Replace `YOUR_SHEET_ID`** in the Google Sheets nodes with your Sheet's ID.
5. **In your Kite Connect app**, set the redirect URL to `https://<N8N_PUBLIC_HOST>/webhook/kite-callback`.
6. **Activate** the workflows.

### 3. Portfolio

1. **The Google Sheet:** tabs `Config` (chat ID, thresholds) and `Stock Names` (symbol, name, status `held` / `watch` / `core`, `stock_type`, `sector_index`), as in the Product and User Guide, section 12.1.
2. **Your trades:** export the tradebook from Zerodha Console (keep the file outside this folder) and import it, then set your capital:
   ```
   alias eng='docker exec risk-engine python -m risk_engine --db /data/risk.db'
   docker cp ~/Downloads/tradebook.csv risk-engine:/data/tradebook.csv
   eng import /data/tradebook.csv
   eng settings --capital 1000000
   ```
3. **Switch on the parts you want**, e.g. `eng settings --filings-enabled on` (every switch is listed in the Product and User Guide, section 11).

### 4. Check it works

- `eng settings` lists your settings and switches.
- Log in to Kite from the link the bot sends; `/risk` in Telegram answers with your positions.
- The next trading day at 4:15 PM, the stop check arrives.

The full rebuild, every setting and every workflow are in the [Architecture and Rebuild Guide](docs/Holdfast_Architecture_and_Rebuild_Guide.md).

## Testing

```
cd risk-engine
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
cd .. && node --test n8n/tests/*.test.mjs
```

At 0.10.1: 772 engine tests pass; 5 further engine tests are expected failures (marked `xfail`) that document known open problems and are not counted as passing; 31 n8n tests pass. Tests use fixed clocks, saved NSE responses and fake clients in place of Kite, NSE and the AI providers, so no account is needed.

## Security, data and limitations

### Security and data

What Holdfast handles is sensitive: your Kite keys and daily access token, holdings and trade history, your Telegram bot token and chat ID, Google credentials, AI keys, the journal and analyses, and backups of all of these.

- **Keys live only in `.env`** (ignored by git) and n8n's encrypted credential store. Never commit `.env`; keep a copy in a password manager. The Gemini key is sent only in the Authorization header.
- **Nothing listens publicly except n8n's `/webhook` path.** n8n and the engine bind to 127.0.0.1; the engine rejects any request without the `X-Engine-Key` header and has no open API pages.
- **The broker connection is read-only:** the code only reads from Kite (holdings, positions, trades, GTTs), apart from exchanging the daily login for a session token; it calls no endpoint that places, changes or deletes orders or GTTs.
- **Backups:** [`backup.sh`](backup.sh) copies the workflows, n8n's credentials, the engine's databases and your `.env` into `backups/<date>` (ignored by git) and restricts the folder to your user. **A backup holds all your keys and is not encrypted:** keep it on an encrypted disk, never commit or share it. Take one before every upgrade; the restore steps are in the Architecture and Rebuild Guide ("Restore on a new Mac").
- **Data stays on your machine,** in the `risk_data` volume, apart from what each service needs: symbols and documents sent to the AI providers, requests to NSE and Kite, messages to Telegram, the stock list in your Google Sheet.
- **If you share workflow exports**, remove keys first; n8n exports can also contain your Sheet ID and account details.

### Known limitations

- **Zerodha only.** Kite Connect is the only broker; a Kite login is needed each trading day (the bot sends the link).
- **NSE endpoints are unofficial** and may change or block automated requests (below).
- **Free tiers shape the timing.** AI jobs queue for the providers' quotas; Gemini's daily quota resets at 1:30 PM India time, which is why the Saturday synthesis runs at 2:00 PM.
- **One user, one chat.** Indian time (Asia/Kolkata) throughout.
- **Developed, tested and run on macOS** with Docker Desktop.
- **Google Sheets login (met during development).** While the Google Cloud OAuth app behind n8n's Google Sheets credential was in *Testing* mode, Google expired its login every 7 days and the scheduled workflows stopped reading the sheet until it was reconnected. Moving the app from *Testing* to *In production* (Google Cloud console, OAuth consent screen) removes this; do it when you set up your own.
- Some parts are switched off pending checks or decisions (corporate-action price adjustment, a story check); known bugs are listed in [docs/open-issues.md](docs/open-issues.md).

### NSE data

Filings, results and prices come from NSE's public website endpoints and archives. They are **unofficial**: NSE offers no public API for them, they may change or block automated requests, and NSE's terms may not allow automated use. The engine reads them politely (one request at a time, with pauses), reports every failure and never depends on them for the stop check. Check NSE's terms before you use this.

## Roadmap and open issues

**Next**

- **AI evaluation:** human ratings from Telegram, model comparison, the four prompt fixes measured against a baseline, then an LLM as judge ([above](#ai-evaluation)).
- **One-tap GTT changes** (Stage 4): approve a suggested GTT change in Telegram. It would be the first write to Kite, so it needs decisions first (hand-made GTTs, two-leg GTTs, tick sizes).
- **A private web app** (Stage 5): portfolio, stock detail, what-if, sizing, journal and full analyses.

**Open issues:** [docs/open-issues.md](docs/open-issues.md) lists the known bugs and small follow-ups still open, each with its impact; none of them places, modifies or cancels an order or GTT or produces a buy/sell recommendation (P4 can make a two-week stop-condition notification inaccurate; it is a notification-accuracy issue only). Five are documented by tests that are expected to fail until they are fixed. Parts that are built but switched off until a question is decided (a story check, corporate-action price adjustment) are in the [Product and User Guide, section 16.2](docs/Holdfast_Product_and_User_Guide.md#162-open-questions-parts-built-off-or-not-built-until-decided).

## What's inside

| Path | What it holds |
|---|---|
| [`risk-engine/risk_engine/`](risk-engine/risk_engine) | The Python risk engine (FastAPI service and command line): ledger, stop rules, sizing, heat, GTT comparison, Kite reads, NSE filings and prices, the journal, Gemini analyses and their code checks ([`evals.py`](risk-engine/risk_engine/evals.py)) |
| [`risk-engine/tests/`](risk-engine/tests) | The engine's tests (pytest and Hypothesis), with saved NSE responses as fixtures |
| [`risk-engine/examples/`](risk-engine/examples) | Sample tradebook, price and stop files in the formats the engine imports |
| `risk-engine/Dockerfile`, `requirements.txt`, `requirements-dev.txt` | The engine's container and its pinned dependencies |
| [`n8n/workflows/`](n8n/workflows) | The 13 n8n workflows, ready to import |
| [`n8n/tests/`](n8n/tests) | Tests of the workflows' Code nodes (Node's built-in test runner) |
| [`n8n/route_command.js`](n8n/route_command.js), [`n8n/botfather_commands.txt`](n8n/botfather_commands.txt), [`n8n/engine_command_nodes.json`](n8n/engine_command_nodes.json) | How Telegram commands are routed to n8n or the engine; the bot's command menu |
| `n8n/v0.7/`, `n8n/v0.8/`, `n8n/v0.8.1.1/`, `n8n/v0.10/` | The workflow changes of each release (change notes and the Code nodes to paste) |
| [`docs/`](docs) | The guides, product decisions and open issues ([Documentation](#documentation)) |
| [`docker-compose.yml`](docker-compose.yml), [`.env.example`](.env.example) | The two containers, and every setting they read |
| [`backup.sh`](backup.sh) | Backs up the workflows, n8n's credentials, the databases and `.env` |
| [`CHANGELOG.md`](CHANGELOG.md), [`LICENSE`](LICENSE) | Every release since 0.6.0; the MIT licence |

## Documentation

| Document | What it covers |
|---|---|
| [Product and User Guide](docs/Holdfast_Product_and_User_Guide.md) | Every feature, command, setting and switch; the AI evaluation (section 9.5); what happens when something fails |
| [Architecture and Rebuild Guide](docs/Holdfast_Architecture_and_Rebuild_Guide.md) and its [n8n code appendix](docs/Holdfast_Architecture_Appendix_n8n_code.md) | Components, endpoints, data, workflows; rebuilding and restoring from nothing |
| [Product decisions](docs/product-decisions.md) | The problem, the users, the main decisions and their trade-offs |
| [Open issues](docs/open-issues.md) | Known bugs and small follow-ups, with their impact |
| [CHANGELOG.md](CHANGELOG.md) | Every release since 0.6.0 |

Issues are welcome; as a personal project, pull requests may not be reviewed.

## Licence and disclaimer

[MIT](LICENSE). This software is provided as it is, without warranty. It is not investment advice, not a recommendation to buy or sell any security, and not affiliated with Zerodha, NSE or any company named in it; stocks in examples and tests are illustrations. You are responsible for every decision in your account.
