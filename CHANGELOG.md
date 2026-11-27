# Changelog

Holdfast (formerly Aerohero Trader) was built and run privately from November 2026. **This repository's history was replayed from that private repository on publication, with personal data removed:** each release below is one commit carrying the date the release was built, and the tests of every release pass as published. Versions 0.1–0.5 were built before the project had a git repository and are described, not published.

All versions are read-only towards the broker: nothing places, changes or deletes orders or GTTs.

## 0.10.1 (27 Nov 2026): stop conditions reported, not "sell"

- The messages report the rule's state instead of telling you to sell: the stop check's "🔴 Stop condition (two weekly closes below the thesis stop) · X: N shares", "Stop condition" in the weekly review and `/review`, "set one GTT for N shares" in GTT advice, "Discipline after stop conditions" in the report card. The rules, settings and data are unchanged.
- The weekly synthesis messages are written to the message log, so `/history` shows them.
- The n8n EOD report writes the quantity, not the section, into the EOD Log's `quantity` column.
- `eng filings-status` counts core stocks; `eng filings-fetch` and `filings-backfill` cover the core list and the watchlist; `/thesis` points a core stock without a reason to `/why`.

## 0.10.0 (26 Nov 2026): core stocks

- Stocks held outside the broker account ("core", marked 🏛 in a new `stock_type` column of the stock sheet) get the research of a holding: NSE filings, results, calendar, AI analyses of results and earnings calls, the weekly synthesis, the thesis check and sector context.
- They never get positions, stops, GTT advice, heat, sizing or the report card. A stock held in the broker account is never core.
- Behind the switch `core_enabled` (off by default).

## 0.9.0 (25 Nov 2026): checks of the AI analyses

- Code checks of every AI analysis: quotes must appear in the source, numbers must match the reported figures, the structure must be complete. Findings are shown as ⚠️ Check lines and logged.
- `eng ai-eval` reports on them. Behind the switch `ai_checks_enabled`.

## 0.8.1.1 (25 Nov 2026): fixes to the weekly synthesis and the AI calls

- `/synth` refuses symbols the system does not know.
- The Saturday synthesis moves to 2:00 PM (after the AI provider's daily quota resets).
- A 200-second limit per AI request; late syntheses are announced instead of lost.
- `eng ai-probe` tests each model; the model chains are settings.

## 0.8.1 (22 Nov 2026): hardening

- More than 650 tests, including property-based tests, plus tests of the n8n Code nodes (Node's built-in test runner).
- Every AI prompt carries a version mark; ten small fixes; dead code removed.

## 0.8.0 (20 Nov 2026): report card, sector context, thesis check, weekly synthesis

- `/card`: how your rules and decisions have worked out.
- Sector context next to each stock's moves.
- `/thesis`: is the reason you bought still true, after each result or management view.
- `/synth` and a Saturday synthesis per stock.

## 0.7.2 (20 Nov 2026): AI call log

- Every AI call is logged with its cost and outcome.
- Quota errors are told apart from temporary ones; the model chain moves on only on temporary errors; one background runner; stopped jobs are kept and resume.

## 0.7.1 (20 Nov 2026): journal fix

- A locked journal no longer loses writes; failed writes are replayed automatically at the next stop check; `eng sync` fix.

## 0.7.0 (20 Nov 2026): the journal, NSE filings and AI analyses

- A journal of everything: trades, alerts, decisions, articles, imported Telegram history.
- NSE filings, results (XBRL), corporate actions, ownership changes and the results calendar for every holding and watched stock.
- Gemini analyses of each new result and earnings call, stored in full; Telegram gets a summary with a link.
- The Morning Brief; `/day`, `/history`, `/alertstats`.

## 0.6.0 (18 Nov 2026; live from 16 Nov): the risk rules, live

- Weekly ATR × 2 trailing stops, the weekly peak, thesis-stop memory, the Friday review and the Monday sale rule, disaster-GTT advice.
- `/size`, `/stop`, `/risk`, `/review` in Telegram.

## Before git (described, not published)

| Version | What it brought |
|---|---|
| 0.1 | Trade ledger, tranche stops, tradebook import, sizing and reports |
| 0.2 | Kite reads (holdings, today's trades, GTTs), session token, `sync` |
| 0.3 | NSE price history from January 2024, database backup |
| 0.4–0.5.1 | A replay lab that tested the stop rules against past prices (from January 2024) before they went live |
