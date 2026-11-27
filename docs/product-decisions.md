# Product decisions

Why Holdfast is the way it is: the problem, who it is for, the decisions that shaped it and what each one cost. Written for this public repository; the private project kept a full decision register (each question, the answer, whether it can be changed and how), from which these are the decisions that matter most to a reader.

## The problem

A retail investor with a satellite portfolio of mid-sized Indian stocks, held at Zerodha, alongside a job.

| What went wrong | Why it matters |
|---|---|
| Stocks fell 20–30% between the days the broker app was opened | Losses grew larger than ever planned |
| A stop-loss trigger (GTT) was set at each purchase and never updated | One holding ended up split across several triggers, older shares behind stale stops, some short on quantity, some unprotected |
| Daily-close stop monitoring could flag temporary weakness | An investor could exit a good stock prematurely, then buy it back higher |
| News was followed; the companies' own filings were not | Results, large orders, promoter selling and what management promised on earnings calls went unread |
| Nothing was remembered | Months later, nobody knew why a stock was bought, so nobody could say whether that reason still held |

## Who it is for

**One user first:** the person who built it, every trading day, on a phone. Telegram is the only daily interface; the Mac runs the system and is where settings change. **Then others like them:** retail investors in India who hold stocks, not traders. The tool explains and remembers; it never acts, and it never recommends buying or selling securities. Every investment decision stays with the user.

## The decisions that shaped it

| # | Decision | Why | What it cost |
|---|---|---|---|
| 1 | **Monitoring and information, never buy/sell recommendations; read-only towards the broker.** Holdfast reports portfolio risk, calculated stop levels, stop-condition status, GTT alignment and company information. It never recommends buying or selling securities and never places, modifies or deletes an order or GTT | The product informs the investor; it does not make investment decisions on the investor's behalf. Broker access that could execute orders would create a different product with different risks | The user independently interprets the information and makes every investment decision. Every GTT change, if desired, is a manual step. A one-tap approval stage is designed but not built |
| 2 | **One thesis stop per stock, judged on weekly closes; the GTT sits one risk unit lower as a disaster stop.** Two consecutive weekly closes below the thesis stop are reported as a stop-condition notification in the next scheduled check | Weekly closes reduce intraday noise; the GTT provides a separate disaster-stop level for a collapse while the user is away | The rule can take up to two weekly closes to report the condition. The notification is informational, not a sell recommendation; the user decides what to do |
| 3 | **The rules were tested before going live**, by replaying past prices through them in a replay lab (versions 0.4–0.5) | Rules that feel right are often wrong; the live rules are the ones the replay supported | Time before the first live version |
| 4 | **Zero running cost:** free tiers only (Kite's personal plan, Gemini's and Groq's free tiers, NSE public data) | A personal tool should not need a subscription to be useful | Quotas shape the design: AI jobs queue and wait; the Saturday synthesis moved to 2:00 PM after a morning run hit the previous day's exhausted quota |
| 5 | **Telegram gets summaries; analyses are written in full and stored once** | A chat message is the wrong place for a five-page results analysis | A `/full_A12` link per analysis, and a small store of reports |
| 6 | **Every part behind its own switch**, deployed off and switched on after checks on the live system | A new feature must never stop the 4:15 PM stop check from arriving | More settings to explain; the guide lists every switch |
| 7 | **Someone must know when something fails:** failures go to Telegram as well as the log, and failed writes keep their full payload to be replayed | Silent failure is the worst kind for a tool you rely on daily | Some noise, capped (at most three logging warnings a day) |
| 8 | **The companies' own filings, not only news:** NSE announcements, results, calendar, ownership changes, earnings calls | Filings are first-hand and dated; news is second-hand | NSE has no public API: unofficial endpoints, read politely, every failure reported |
| 9 | **AI analyses are checked by code, not trusted:** quotes must be found in the source document, numbers must match the reported figures | An analysis that misquotes management is worse than none | A check step per analysis; findings shown as ⚠️ lines |
| 10 | **Your reasons are recorded** for every order, and checked against the evidence after each result (`/thesis`) | The question that matters later is "is the reason I bought still true?" | One reply per order, prompted in the stop check |
| 11 | **Core stocks** (held outside the broker) get the research but never stops or sizing | A long-term holding needs the reading, not the trading rules | Two kinds of stock to keep apart everywhere; a stock held at the broker always counts as a trading position |

## How it was built

In November 2026. The author set the requirements, made every decision, and checked and deployed every release, under a written process:

1. **Assess, specify, then build.** Each version began with a requirements document. Every question went to a decision register; anything unanswered was not built.
2. **Tests from the requirements, before the code**, run in a clean environment from pinned dependencies; a mutation check after each build (each new rule broken on purpose, a test must fail); property-based tests for the money and stop arithmetic; tests of the n8n Code nodes.
3. **Runbooks for every deployment** (do, expect, verify, if it fails, rollback), run by the user; new parts deployed switched off.
4. **Guides rewritten after every release:** a product and user guide, and an architecture and rebuild guide.
5. **Mistakes recorded and corrected openly.** The history of the project, including what went wrong (an expired Google login that silenced the bot for a day; an AI quota that reset at 1:30 PM, not midnight), is part of how the design changed.

The result is in this repository: [CHANGELOG.md](../CHANGELOG.md) lists each release, and each one is a commit with its own passing tests.
