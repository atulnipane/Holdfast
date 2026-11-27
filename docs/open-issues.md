# Open issues

Known bugs and small follow-ups in Holdfast 0.10.1 that are not fixed yet. None of these issues places, modifies or cancels an order or GTT, or produces a buy/sell recommendation. P4 can make a notification incorrectly report that a position has remained below its stop for two consecutive weeks when the two observations were actually from non-consecutive weeks. This is a notification-accuracy issue only; it does not change the stop level or trigger any action in Kite. Planned features are in the [roadmap](Holdfast_Product_and_User_Guide.md#16-roadmap-and-open-questions); parts that are built but switched off until a question is decided are in [section 16.2](Holdfast_Product_and_User_Guide.md#162-open-questions-parts-built-off-or-not-built-until-decided) of the Product and User Guide.

**IDs used here**

| ID | Means | Defined in |
|---|---|---|
| P2 … P14 | Known problems from the code review of 22 Nov 2026 (P1 to P19; the fixed ones are not repeated here) | [Product and User Guide, section 13.6](Holdfast_Product_and_User_Guide.md#136-known-problems-found-on-22-nov-2026) |
| F4, F5 | Follow-ups found after release, numbered in this file (F1–F3 are fixed) | This file |

**Tests that document a problem.** Five problems have a test marked `xfail(strict=True)`: the test describes the correct behaviour and is expected to fail until the problem is fixed. When a fix lands, the test starts passing, the strict marker turns that into a failure, and the marker must be removed. This keeps the list and the code in step.

## Bugs

| ID | What is wrong | Impact | Test | Possible fix (not yet decided) |
|---|---|---|---|---|
| P2 | A sale larger than the holding is never reported in Telegram; the report card leaves the extra quantity out silently | A wrong trade import can go unnoticed | [`test_v081_money.py`](../risk-engine/tests/test_v081_money.py) (xfail) | Report it in the stop check; needs a decision on how |
| P4 | A missed Friday review can cause two below-stop weekly closes from non-consecutive weeks to be counted as consecutive | The notification can incorrectly report that a position has been below its stop for two consecutive weeks. This is a reporting-accuracy issue only; it does not change the stop, issue a buy/sell recommendation or trigger any action in Kite. | [`test_v081_time_failures.py`](../risk-engine/tests/test_v081_time_failures.py) (xfail) | Count only closes from consecutive weeks |
| P5 | The stop check runs on NSE holidays | The 4:15 PM workflow does not read the Holidays tab and the engine has no holiday list, so the check runs anyway (without a Kite login it says "Stop check skipped: no Kite login today") | [`test_v081_time_failures.py`](../risk-engine/tests/test_v081_time_failures.py) (xfail) | Skip the check on NSE holidays |
| P6 | A thesis-check failure inside a weekly synthesis fails that stock's whole synthesis; a retry can run the thesis check twice | One stock missing from the Saturday synthesis; a duplicate AI call | [`test_v081_time_failures.py`](../risk-engine/tests/test_v081_time_failures.py) (xfail) | Keep the synthesis and report the thesis check as failed |
| P8 | The sector mapping is cleared when no index data exists yet | On a fresh setup, before the index history is loaded, every sector name counts as unknown and the stored mapping is cleared; stocks are compared with the Nifty 50 only until the column is sent again | [`test_v081_time_failures.py`](../risk-engine/tests/test_v081_time_failures.py) (xfail) | Keep the mapping and report that index data is missing |
| P14 | `story_check_enabled` and the `ai_limits` settings cannot be changed with `eng settings` (the model chains and the request time limit can, since 0.8.1.1) | These need a direct database change | – | Add the command-line flags |

## Follow-ups

| ID | What | Impact | Possible fix (not yet decided) |
|---|---|---|---|
| F4 | `eng ai-probe` waits for every model's full time limit | The probe can take minutes when a model hangs | Give up on a model after about 20 seconds |
| F5 | For a single share the stop check, GTT advice and `/stop` say "1 shares" (the 0.10.1 wording) | Cosmetic | "1 share" / "N shares" |

**Fixed in 0.10.1:** P17 (the weekly synthesis messages are now in the message log), P18 (the EOD Log `quantity` column), F1–F3 (core stocks in `eng filings-status`, `eng filings-fetch` and `filings-backfill`; `/thesis` points a core stock without a reason to `/why`).

## AI quality problems

The automatic checks found four kinds of problem in the AI analyses, all with planned prompt fixes that are not live yet: pages cited from the document's printed numbers, quotes not word for word, quarters labelled a year off, and last quarter's results reported as the week's news. They are described, with their numbers, in [section 9.5.2](Holdfast_Product_and_User_Guide.md#952-how-it-was-done) of the Product and User Guide.
