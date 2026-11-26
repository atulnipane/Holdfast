"""Command line: import a tradebook, set stops and prices, and see the final stop per position."""
from __future__ import annotations

import argparse
import json
import csv
import sys

from .importer import load_many, to_number
from .ledger import build_ledgers
from .rules import candidates, evaluate, heat, journal, size
from .store import Store


def inr(v, d=2):
    if v is None:
        return "–"
    return ("-" if v < 0 else "") + "₹" + f"{abs(v):,.{d}f}"


def rf(v):
    return "–" if v is None else f"{v:+.2f}R"


def table(headers, rows):
    rows = [[str(c) for c in r] for r in rows]
    w = [max(len(str(h)), *(len(r[i]) for r in rows)) if rows else len(str(h)) for i, h in enumerate(headers)]
    line = lambda cells: "  ".join(c.rjust(w[i]) if i else c.ljust(w[i]) for i, c in enumerate(cells))
    print(line([str(h) for h in headers]))
    print("  ".join("-" * x for x in w))
    for r in rows:
        print(line(r))


def _views(st: Store):
    from .sync import evaluate_all
    s, evaluated = evaluate_all(st)
    ledgers = {e["ledger"].key: e["ledger"] for e in evaluated}
    return s, ledgers, [(e["ledger"], e["view"]) for e in evaluated]


def cmd_import(a):
    st = Store(a.db)
    try:
        trades, warnings = load_many(a.files)                           # all files are read before anything is stored
    except (ValueError, OSError) as e:                                  # P10: a clear message, nothing stored
        print(f"error: {e}. Nothing was imported.", file=sys.stderr)
        sys.exit(1)
    if a.replace:                                                       # only after every file was read
        st.clear_trades()
    added = st.add_trades(trades)
    for w in warnings:
        print("warning:", w, file=sys.stderr)
    print(f"Read {len(trades)} trades, stored {added} new ({len(trades) - added} already present).")


def cmd_stop(a):
    Store(a.db).set_stop(a.trade_id, None if a.clear else a.price)
    print("Saved.")


def cmd_stops(a):
    st = Store(a.db)
    with open(a.file, newline="", encoding="utf-8-sig") as f:
        n = 0
        for row in csv.DictReader(f):
            tid, stop = (row.get("trade_id") or "").strip(), to_number(row.get("stop"))
            if tid and stop is not None:
                st.set_stop(tid, stop); n += 1
    print(f"Saved {n} stops.")


def cmd_price(a):
    st = Store(a.db)
    vals = {}
    for k in ("price", "high", "previous_stop", "override", "extra_booked"):
        v = getattr(a, k)
        if v is not None:
            vals[k] = None if v == "-" else float(v)
    st.set_input(a.symbol.upper(), **vals)
    print("Saved.")


def cmd_prices(a):
    st = Store(a.db)
    with open(a.file, newline="", encoding="utf-8-sig") as f:
        n = 0
        for row in csv.DictReader(f):
            sym = (row.get("symbol") or "").strip().upper()
            if not sym:
                continue
            st.set_input(sym, **{k: to_number(row.get(k)) for k in ("price", "high", "previous_stop", "override", "extra_booked")})
            n += 1
    print(f"Saved inputs for {n} stocks.")


def cmd_report(a):
    st = Store(a.db)
    s, ledgers, views = _views(st)
    rows = []
    for lg, v in sorted(views, key=lambda x: x[1].symbol):
        if v.qty <= 0:
            continue
        rows.append([v.symbol, f"{v.qty:g}", inr(v.avg), inr(v.price), rf(v.current_r), inr(v.highest_tranche_stop),
                     inr(v.ladder_stop), inr(v.final), v.source, inr(v.breakeven_held), rf(v.locked_r),
                     f"{v.risk_pct:.2%}", "; ".join(v.checks) or "OK"])
    table(["Stock", "Qty", "Avg", "Price", "Now", "Top tranche", "Ladder", "FINAL STOP", "Won by", "Breakeven", "Locked", "Risk", "Check"], rows)
    total, pct = heat([v for _, v in views], s)
    print(f"\nHeat: {inr(total, 0)} = {pct:.2%} of capital (cap {s.heat_cap:.1%})")
    j = journal(list(ledgers.values()))
    if j.closed:
        print(f"Journal: {j.closed} closed tranches, win rate {j.win_rate:.0%}, avg win {rf(j.avg_win)}, "
              f"avg loss {rf(j.avg_loss)}, expectancy {rf(j.expectancy)}, realized {inr(j.realized, 0)}")


def cmd_show(a):
    st = Store(a.db)
    s, ledgers, views = _views(st)
    match = [(lg, v) for lg, v in views if lg.symbol.upper() == a.symbol.upper() or lg.key == a.symbol]
    if not match:
        sys.exit(f"No trades for {a.symbol}")
    lg, v = match[0]
    print(f"{v.symbol} ({lg.key})\n")
    rows = [[f"T{i}", t.trade.trade_date, t.trade.trade_id or "–", f"{t.trade.qty:g}", f"{t.sold:g}", f"{t.held:g}", inr(t.price),
             inr(t.stop) + ("" if t.stop_source == "own" else " (default)"), inr(t.r1), inr(t.realized) if t.sold else "–",
             rf(t.realized_r), inr((v.final - t.price) * t.held) if t.held and v.final is not None else "–"]
            for i, t in enumerate(lg.tranches, 1)]
    table(["#", "Date", "Trade ID", "Bought", "Sold", "Held", "Buy", "Stop", "1R", "Realized", "Real. R", "P&L at final"], rows)
    if v.qty:
        print()
        table(["Rule", "Stop", "Note"], [[c.rule, inr(c.stop), c.note] for c in candidates(v)])
        print(f"\nFINAL STOP {inr(v.final)} ({v.source}). Avg {inr(v.avg)}, 1R {inr(v.r1)}, now {rf(v.current_r)}, "
              f"peak {rf(v.peak_r)}.\nBreakeven held {inr(v.breakeven_held)}, whole trade {inr(v.breakeven_trade)}: {v.breakeven_status}.")
    for c in v.checks:
        print("check:", c)


def cmd_size(a):
    st = Store(a.db)
    s, ledgers, views = _views(st)
    eq, ea = 0.0, 0.0
    if a.symbol:
        for lg, v in views:
            if lg.symbol.upper() == a.symbol.upper() and v.qty:
                eq, ea = v.qty, v.avg
    r = size(s, a.entry, a.stop, a.qty, eq, ea)
    print(f"Stop {inr(r.stop)}, 1R {inr(r.r1)} per share, budget {inr(s.stock_budget, 0)}")
    print(f"Max qty as a new position: {r.max_new_position}")
    print(f"Max qty to add to the existing {eq:g} shares: {r.max_add}")
    if r.combined_qty:
        print(f"After buying {a.qty:g}: {r.combined_qty:g} shares, avg {inr(r.new_avg)}, loss vs cost at stop {inr(r.combined_loss)} "
              f"({r.combined_risk_pct:.2%}): {'within budget' if r.within_budget else 'OVER budget'}. "
              f"Lowest whole-position stop in budget: {inr(r.lowest_stop_in_budget)}")


def cmd_token(a):
    from datetime import date
    Store(a.db).set_session(a.date or date.today().isoformat(), a.token.strip())
    print("Saved today's token.")


def cmd_sync(a):
    import os
    from datetime import date
    from .kite import KiteClient
    from .sync import run_sync
    st = Store(a.db)
    sess = st.session(date.today().isoformat())
    if not sess:
        sys.exit("No token for today. Run: python -m risk_engine token <ACCESS_TOKEN>")
    key = os.environ.get("KITE_API_KEY") or sys.exit("Set KITE_API_KEY in the environment first.")
    from . import capture
    j = capture.journal_for(st) if st.settings().capture_enabled else None
    out = run_sync(st, KiteClient(key, sess["access_token"]), fetch_prices=not a.no_prices, log=print,
                   force_review=a.review, journal=j, sent=False)       # not sent to Telegram: not logged (DF-1)
    print(out["steps"])
    for p in out["positions"]:
        print(f"{p['symbol']:12} {p['action']:7} {p['advice']}")
    for i in out["issues"]:
        print("check:", i)


def cmd_backfill(a):
    from datetime import date, timedelta
    from .bhavcopy import fetch_days, fetch_range
    st = Store(a.db)
    tot = {"days": 0, "kept": 0, "dropped": 0}

    def save(d, rows, replace):
        k, x = st.add_price_day(d.isoformat(), rows, replace=replace)
        tot.update(days=tot["days"] + 1, kept=tot["kept"] + k, dropped=tot["dropped"] + x)
        print(f"{d}: kept {k}, dropped {x}")
    if a.refill:
        days = [date.fromisoformat(d) for d in st.days_needing_refill()]
        print(f"Refilling {len(days)} days...")
        fetch_days(days, on_day=lambda d, rows: save(d, rows, True))
    elif a.since:
        fetch_range(date.fromisoformat(a.since), date.today() - timedelta(days=1), st.price_dates(),
                    on_day=lambda d, rows: save(d, rows, False))
    else:
        sys.exit("Give --since YYYY-MM-DD, or --refill")
    print(f"Done: {tot['days']} days, {tot['kept']:,} rows kept, {tot['dropped']:,} dropped.")


def cmd_prices_info(a):
    st = Store(a.db)
    i = st.price_stats()
    print(f"prices.db: {i['rows']:,} rows, {i['stocks']:,} stocks, {i['days']} trading days ({i['from']} to {i['to']})")
    print("by series: " + ", ".join(f"{k} {v:,}" for k, v in i["by_series"].items()))
    print(f"keeping series: {', '.join(st.settings().price_series)}; days still needing refill: {i['days_needing_refill']}")


def cmd_dbbackup(a):
    Store(a.db).backup_to(a.dest, a.prices)
    print(f"Backed up account data to {a.dest}" + (f" and prices to {a.prices}" if a.prices else ""))
    if a.journal:
        _journal(a).backup_to(a.journal)
        print(f"Backed up the journal to {a.journal} (full analyses are stored inside it; the .md files can be rebuilt)")


def cmd_import_telegram(a):
    """Import a Telegram Desktop export (HTML or JSON) into the message log. Safe to repeat: duplicates are skipped."""
    from . import capture
    from .journal import Journal
    from .telegram_import import import_export
    st = Store(a.db)
    j = Journal(":memory:") if a.dry_run else _journal(a)
    known = capture.known_symbols(st, extra=[x for x in (a.symbols or "").split(",") if x.strip()], journal=j)
    out = import_export(j, a.file, known)
    print(("DRY RUN (nothing stored). " if a.dry_run else "") +
          f"read {out['read']}, added {out['added']}, skipped {out['skipped']} duplicates; bot sender: {out['bot']}")
    if out.get("skipped_kinds"):
        print("skipped (not logged live either): " + ", ".join(f"{k} {n}" for k, n in sorted(out["skipped_kinds"].items())))
    if out.get("skipped_overlap"):
        print(f"skipped {out['skipped_overlap']} messages dated from {out['first_live']} on: live logging already has them")
    print(f"period: {out['from']} to {out['to']}")
    for k, n in sorted(out["kinds"].items(), key=lambda kv: -kv[1]):
        print(f"  {k:16} {n}")
    if out["kinds"].get("other"):
        print(f"  ({out['kinds']['other']} messages not recognised as a known kind: stored as 'other')")


def cmd_articles(a):
    """Download queued news articles now (normally automatic after research archives them)."""
    from . import articles
    st, j = Store(a.db), _journal(a)
    out = articles.run(j, st.settings(), limit=a.limit)
    print(f"articles-fetch: processed {out['processed']}, outcomes {out['outcomes'] or '{}'}, still queued {out['still_queued']}")
    for r in j.db.execute("SELECT symbol, url, fetch_status, fetch_note FROM articles WHERE fetch_status IN ('blocked','failed') "
                          "ORDER BY downloaded_at DESC LIMIT 10"):
        print(f"  {r['fetch_status']:8} {r['symbol']:12} {r['fetch_note'] or ''}  {r['url'][:80]}")


def cmd_journal_backup(a):
    """A consistent copy of journal.db only (backup.sh retries this step; decision B2)."""
    _journal(a).backup_to(a.dest)
    print(f"Backed up the journal to {a.dest}")


def cmd_journal_replay(a):
    """Failed journal writes, saved with their exact error and payload: list, show one, or replay them all."""
    from pathlib import Path
    from . import capture
    folder = Path(a.db).with_name("failed")
    entries = capture.read_failures(folder)
    if a.list or a.show:
        if not entries:
            print("No failed journal writes saved."); return
        for e in entries:
            if a.show and e["id"] != a.show:
                continue
            print(f"{e['id']}  {e['at']}  {e['what']:20} attempts {e.get('attempts', 1)}  {e['error_type']}: {e['error'][:100]}")
            if a.show:
                print("\nPAYLOAD:\n" + json.dumps(e["payload"], indent=2, ensure_ascii=False, default=str))
                print("\nTRACEBACK:\n" + e.get("traceback", ""))
        return
    if not entries:
        print("No failed journal writes saved."); return
    out = capture.replay_failures(Store(a.db), _journal(a), folder)
    print(f"journal-replay: replayed {out['replayed']}, still failing {out['still_failing']}"
          + (" (see: journal-replay --list)" if out["still_failing"] else ""))


def cmd_brief(a):
    """Preview the Morning Brief (or the Saturday filings opening) from here. Note: it marks shown items as announced."""
    import re
    from datetime import date
    from . import delivery
    st, j = Store(a.db), _journal(a)
    if a.watchlist:
        j.set_meta("watchlist", sorted({x.strip().upper() for x in a.watchlist.split(",") if x.strip()}))
    text = delivery.weekly_filings(st, j, date.today()) if a.weekly else delivery.morning_brief(st, j, date.today())
    print(re.sub(r"<[^>]+>", "", text))


def cmd_synth(a):
    """v0.8 from the Mac: a thesis check, or the weekly synthesis for some stocks and weeks (archived news only)."""
    import re
    from datetime import date
    from . import ai, analyst
    from .synthesis import digest, queue_thesis, queue_weeks, reasons, week_ends
    st, j = Store(a.db), _journal(a)
    s = st.settings()
    if a.cmd == "thesis":
        sym = a.symbol.upper()
        if not s.thesis_enabled:
            sys.exit("The thesis check is off: settings --thesis-enabled on")
        if not reasons(j, sym):
            sys.exit(f"No reason recorded for {sym}: record one with /reason or /why first.")
        queue_thesis(st, j, sym, "manual", priority=0)
        out = ai.run(st, j, analyst.HANDLERS, limit=1)
        if out.get("already_running"):
            sys.exit("Another AI run is in progress; the check is queued and runs next.")
        a_ = j.analyses(sym, kind="thesis", limit=1)
        print(a_[0]["summary_text"] + f"\nFull: /full_{a_[0]['id']}" if a_ and out["done"] else f"Not done: {out['errors'] or out}")
        return
    if not (s.synthesis_enabled and s.analysis_enabled):
        sys.exit("The weekly synthesis is off: settings --synthesis-enabled on (and analysis on)")
    syms = [x.upper() for x in a.symbols]
    ends = week_ends(date.fromisoformat(a.end) if a.end else date.today(), a.weeks)
    queue_weeks(j, syms, ends, fresh=a.fresh)
    out = ai.run(st, j, analyst.HANDLERS, limit=len(syms) * len(ends) + 5)
    if out.get("already_running"):
        sys.exit("Another AI run is in progress; the weeks are queued and run next (or try again in a few minutes).")
    for m in digest(st, j, syms, ends)["messages"]:
        print(re.sub(r"<[^>]+>", "", m) + "\n")
    for e in out["errors"]:
        print(f"  error #{e['job']} {e['kind']} {e['symbol']}: {e['error']}")


def cmd_card(a):
    """v0.8: the report card for a month, printed in full (the same card /card stores and sends)."""
    from datetime import date
    from .card import card_data, parse_month, render_markdown
    st, today = Store(a.db), date.today()
    if not st.settings().card_enabled:                                  # P16: the same switch as /card
        sys.exit("The report card is switched off. Turn on: settings --card-enabled on")
    month, err = parse_month(a.month, today)
    if err:
        sys.exit("Give a month like 2026-11, nov, or this.")
    if month > f"{today.year}-{today.month:02d}":
        sys.exit("That month has not started yet.")
    print(render_markdown(card_data(st, _journal(a), month, today)))


def cmd_sector(a):
    """v0.8: NSE index closes (download, list the valid names) and the sector index set for each stock."""
    from datetime import date, timedelta
    from . import sector
    st = Store(a.db)
    if a.cmd == "index-backfill":
        since = date.fromisoformat(a.since)
        n = sector.fetch_range(st, since, date.today() - timedelta(days=1), log=print)
        print(f"index-backfill: {n} day(s) stored; {len(sector.days(st))} day(s) in total")
        return
    names = sector.names(st)
    if not names:
        sys.exit("No index closes stored yet. Run: index-backfill --since 2024-01-01 (or switch sector on and wait for the stop check).")
    j = _journal(a)
    mapping = j.get_meta(sector.SECTOR_MAP) or {}
    print("Sector index set for each stock (from the Stock Names sheet, column sector_index):")
    for sym in sorted(mapping):
        print(f"  {sym:12} {mapping[sym]}")
    if not mapping:
        print("  (none yet: fill the sector_index column; n8n sends it with the next filings fetch)")
    unknown = j.get_meta("sector_map_unknown") or {}
    for sym, name in sorted(unknown.items()):
        print(f"  {sym:12} '{name}' is not an NSE index name: copy one from the list below")
    print(f"\nValid index names ({len(names)}), copy exactly:")
    for n in names:
        print("  " + n)


def cmd_ai(a):
    """6C from the Mac: run the queue, show its state, queue analyses, and summarise older filings on request."""
    from . import ai, analyst
    st, j = Store(a.db), _journal(a)
    if a.cmd == "ai-status":
        s = ai.status(j, st.settings())
        print(f"AI status · Google quota day {s['day']} (resets {s['resets']} Indian time)")
        for k, n in sorted(s["jobs"].items()):
            print(f"  {k:28} {n}")
        for m, left in s["requests_left_today"].items():
            u = s["usage_today"].get(m, {})
            print(f"  {m:24} used {u.get('requests', 0):3}  left {left:3}" + (f"  ({u.get('note')})" if u.get("note") else ""))
        mx, mt = st.settings().ai_max_attempts, st.settings().ai_max_temp_failures
        for r in s["retrying"]:
            print(f"  RETRYING #{r['id']} {r['kind']} {r['symbol']} {r['ref']}: tries {r['attempts']}/{mx}, "
                  f"temporary failures {r['temp_failures'] or 0}/{mt}: {(r['last_error'] or '')[:120]}")
        if s["cancelled"]:
            print(f"  STOPPED FOR GOOD: {s['cancelled']} job(s), never run again (list: ai-cancelled)")
        return
    if a.cmd == "ai-probe":                                       # v0.8.1.1 (FX5): which models answer this key
        from .gemini import GeminiClient, GeminiError
        s = st.settings()
        ai.ensure(j)                                              # the call log may not exist yet on a fresh journal
        models = list(dict.fromkeys(list(s.ai_flash_models) + list(s.ai_lite_models)))

        def record(call):
            ai.count(j, call["model"])
            ai.record_call(j, call, {"kind": "probe", "prompt_version": "probe"})
        for m in models:
            c = GeminiClient(models=(m,), observer=record, deadline=s.ai_request_seconds)
            if not c.configured:
                sys.exit("GEMINI_API_KEY is not set in the engine.")
            try:
                c.chat("Reply with exactly one word.", "Say: pong", max_tokens=16)
                verdict = "answers"
            except GeminiError:
                why = c.dead.get(m) or c.temporary.get(m) or ", ".join(c.failures) or "failed"
                verdict = ("refused or used up for today: " if m in c.dead else "temporary trouble: ") + why
            print(f"  {m:24} {verdict}")
        print("Keep the models that answer, in your order, e.g.: settings --set ai_flash_models=gemini-3.8-flash,gemini-3.6-flash")
        return
    if a.cmd == "ai-cancelled":
        rows = ai.cancelled(j)
        for r in rows:
            why = "failed after bad answers" if r["reason"] == "bad_answers" else "cancelled after temporary failures"
            print(f"#{r['job_id']} {r['cancelled_at']}  {r['kind']} {r['symbol']} {r['ref']}: {why} "
                  f"(tries {r['attempts']}, temporary {r['temp_failures']}): {(r['last_error'] or '')[:150]}")
        print(f"{len(rows)} job(s) stopped for good." if rows else "No jobs stopped for good.")
        return
    if a.cmd == "ai-calls":
        if a.show:
            c = ai.call(j, a.show)
            if c is None:
                sys.exit(f"No AI call #{a.show}.")
            print(f"#{c['id']} {c['at']}  job {c['job_id']} {c['kind']} {c['symbol']} {c['ref']}  prompt {c['prompt_version']}")
            print(f"model {c['model']} · status {c['status']} {c['outcome']}" + (f" · quota {c['quota']}" if c['quota'] else "")
                  + f" · {c['duration_ms']} ms · tokens in {c['tokens_in']} out {c['tokens_out']} · finish {c['finish_reason']}")
            print(f"temperature {c['temperature']} · max tokens {c['max_tokens']} · JSON mode {bool(c['json_mode'])}")
            print("\nPROMPT (messages sent):\n" + c["prompt"])
            print("\nREPLY (raw response):\n" + (c["reply"] or "(none: only successful answers are kept)"))
            return
        rows = ai.calls(j, job=a.job, limit=a.limit)
        for r in rows:
            print(f"#{r['id']:<5} {r['at'][5:16]}  job {str(r['job_id']):4} {(r['symbol'] or '-'):11} {(r['kind'] or '-'):17} "
                  f"{r['model']:22} {str(r['status']):3} {r['outcome']:14} {r['duration_ms']:>6} ms  "
                  f"tok {r['tokens_in'] or '-'}/{r['tokens_out'] or '-'}" + (f"  {r['quota']}" if r["quota"] else ""))
        print(f"{len(rows)} call(s) shown (newest first). One in full: ai-calls --show ID" if rows else "No AI calls recorded yet.")
        return
    if a.cmd == "ai-run":
        out = ai.run(st, j, analyst.HANDLERS, limit=a.limit)
        if out.get("already_running"):
            print(f"ai-run: another run is in progress (the engine's hourly run or another window); nothing done. "
                  f"Still queued {out['still_queued']}. Try again later.")
            return
        print(f"ai-run: done {out['done']}, waiting for tomorrow {out['waiting']}, deferred {out.get('deferred', 0)}, "
              f"back in queue after temporary trouble {out.get('temporary', 0)}, failed {out['failed']}, "
              f"cancelled {out.get('cancelled', 0)}, still queued {out['still_queued']}")
        for e in out["errors"]:
            print(f"  error #{e['job']} {e['kind']} {e['symbol']}: {e['error']}")
        return
    if a.cmd == "analyse":
        sym = a.symbol.upper()
        n = 0
        if a.kind in ("results", "both"):
            rows = analyst.quarters(j, sym, n=1) if not a.period else [{"period_end": a.period}]
            for r in rows:
                n += ai.enqueue(j, "results_analysis", sym, r["period_end"])
        if a.kind in ("mgmt", "both"):
            n += analyst.enqueue_mgmt_backfill(j, [sym], quarters_back=1) if not a.period else analyst.enqueue_mgmt(j, sym, a.period)
        print(f"analyse {sym}: {n} job(s) queued. Run them now with: ai-run")
        return
    if a.cmd == "filings-unsummarised":
        rows = analyst.unsummarised(j, a.symbol, a.since)
        for r in rows:
            print(f"{r['id']:40} {r['filed_at'][:10]}  {r['symbol']:12} {(r['summary'] or r['category'] or '')[:80]}")
        print(f"{len(rows)} material filing(s) without an AI summary. Summarise chosen ones: filings-summarise ID [ID ...]")
        return
    if a.cmd == "filings-summarise":
        n = 0
        for fid in a.ids:
            row = j.db.execute("SELECT symbol FROM filings WHERE id=?", (fid,)).fetchone()
            if row is None:
                print(f"  unknown filing {fid}")
                continue
            n += ai.enqueue(j, "filing_summary", row["symbol"], fid)
        print(f"{n} summary job(s) queued. Run them now with: ai-run")


def cmd_filings_status(a):
    """The last NSE fetch, its problems, back-fill progress and what is stored (for the runbook's checks)."""
    from .filings import holdings_symbols
    st, j = Store(a.db), _journal(a)
    last = j.get_meta("filings:last_run") or {}
    print(f"last fetch: {last.get('at', 'never')} mode {last.get('mode', '–')}, {last.get('symbols', 0)} stocks, "
          f"{last.get('errors', 0)} problem(s){', stopped early' if last.get('stopped_early') else ''}")
    for e in (last.get("error_list") or [])[:10]:
        print(f"  {e['symbol']} {e['dataset']}: {e['error'][:100]}")
    syms = holdings_symbols(st) + [w for w in (j.get_meta("watchlist") or []) if w not in holdings_symbols(st)]
    states = {s_: j.get_meta(f"backfill:{s_}", {}) for s_ in syms}
    r1 = sum(1 for v in states.values() if v.get("round1")); r2 = sum(1 for v in states.values() if v.get("round2"))
    print(f"back-fill: round 1 done for {r1} of {len(syms)} stocks, round 2 for {r2} of {len(syms)}"
          + ("  (complete)" if syms and r2 == len(syms) else ""))
    from .core import core_list                                  # v0.10.1 F1: core stocks counted on their own line
    core = [c for c in core_list(st, j) if c not in syms]
    if core:
        cs = {c: j.get_meta(f"backfill:{c}", {}) for c in core}
        c1 = sum(1 for v in cs.values() if v.get("round1")); c2 = sum(1 for v in cs.values() if v.get("round2"))
        print(f"🏛 core: round 1 done for {c1} of {len(core)}, round 2 for {c2} of {len(core)}"
              + ("  (complete)" if c2 == len(core) else ""))
        syms = syms + core
    pdf = sum(len(j.get_meta(f"needs_pdf:{s_}", {}) or {}) for s_ in syms)
    st_ = j.stats()
    print(f"stored: {st_['filings']} filings, {st_['results']} results, {st_['calendar']} calendar entries, "
          f"{st_['ownership']} ownership rows, {st_['documents']} documents; quarters waiting for the PDF route: {pdf}")
    print(f"watchlist remembered: {len(j.get_meta('watchlist') or [])} stocks · filings switch "
          f"{'on' if st.settings().filings_enabled else 'off'}")


def cmd_journal_info(a):
    j = _journal(a)
    s = j.stats()
    print(f"journal.db: {s.get('size_mb', 0)} MB")
    for k in ("messages", "articles", "snapshots", "decisions", "filings", "results", "calendar", "corporate_actions",
              "ownership", "documents", "analyses"):
        print(f"  {k:18} {s[k]}")
    if s["messages_from"]:
        print(f"  messages span      {s['messages_from'][:10]} to {s['messages_to'][:10]}")
    sn = j.db.execute("SELECT COUNT(DISTINCT date) n, MIN(date) a, MAX(date) b FROM snapshots").fetchone()
    if sn["n"]:
        prov = j.db.execute("SELECT COUNT(DISTINCT date) n FROM snapshots WHERE final=0").fetchone()["n"]
        print(f"  snapshot days      {sn['n']} ({sn['a']} to {sn['b']})" + (f", {prov} provisional (no run after the cutoff)" if prov else ""))
    from pathlib import Path
    from . import capture
    nf = len(capture.read_failures(Path(a.db).with_name("failed")))
    if nf:
        print(f"  FAILED WRITES      {nf} saved for replay (journal-replay --list)")
    kinds = j.db.execute("SELECT kind, COUNT(*) n FROM messages GROUP BY kind ORDER BY n DESC").fetchall()
    if kinds:
        print("  message kinds      " + ", ".join(f"{r['kind']} {r['n']}" for r in kinds))
    arts = j.article_status_counts()
    if arts:
        print("  article downloads  " + ", ".join(f"{k} {v}" for k, v in sorted(arts.items())))
    print(f"  filings last run   {j.get_meta('filings:last_run')}")
    print(f"  reasons prompt     {'sent ' + j.get_meta('why_backfill_sent') if j.get_meta('why_backfill_sent') else 'not sent yet'}")
    print(f"  capture switch     {'on' if Store(a.db).settings().capture_enabled else 'off'}")


def cmd_snapshot(a):
    """Save sanitized Kite responses (IDs and your user ID replaced) for use as test fixtures."""
    import json
    import os
    from datetime import date
    from .kite import KiteClient
    st = Store(a.db)
    sess = st.session(date.today().isoformat()) or sys.exit("No token for today.")
    k = KiteClient(os.environ.get("KITE_API_KEY", ""), sess["access_token"])
    ids: dict[str, str] = {}

    def clean(x, key=""):
        if isinstance(x, dict):
            return {kk: clean(v, kk) for kk, v in x.items()}
        if isinstance(x, list):
            return [clean(v, key) for v in x]
        if key in ("user_id", "placed_by", "trade_id", "order_id", "exchange_order_id", "id", "parent_trigger",
                   "guid", "tag") and x not in (None, ""):
            return ids.setdefault(f"{key}:{x}", f"{key.upper()}_{len(ids) + 1}")
        return x
    os.makedirs(a.out, exist_ok=True)
    for name, data in (("holdings", k.holdings()), ("trades", k.trades()), ("gtts", k.gtts()), ("positions", k.positions())):
        with open(os.path.join(a.out, f"{name}.json"), "w") as f:
            json.dump(clean(data), f, indent=2, default=str)
    print(f"Saved sanitized holdings, trades, GTTs and positions to {a.out}")


def cmd_clear_inputs(a):
    st = Store(a.db)
    n = st.db.execute("DELETE FROM inputs").rowcount
    st.db.commit()
    print(f"Cleared manual inputs for {n} stocks: prices, peaks and previous stops now come from Kite and NSE.")


def cmd_replay(a):
    from .replay import BASELINE, SETS, actual_summary, parse_spec, replay, summarise
    st = Store(a.db)
    mode = a.mode
    variants = list(SETS[mode])
    if a.variant:
        base_key = BASELINE[mode]
        variants = [v for v in SETS[mode] if v.key == base_key] + \
                   [parse_spec(spec, mode, f"custom{i + 1}", f"Custom {i + 1}") for i, spec in enumerate(a.variant)]
    results, excluded = replay(st.trades(), st.price_rows, st.settings(), st.stops(), mode=mode,
                               variants=variants, only=a.symbol)
    baseline = BASELINE[mode] if any(v.key == BASELINE[mode] for v in variants) else None
    if not results:
        for e in excluded:
            print(f"Excluded {e.symbol}: {e.reason}")
        sys.exit("Nothing to replay.")
    print(f"Mode: {mode}. " + ("Thesis stop checked on each week's last close; sold at the next open (Monday)."
                               if mode == "weekly" else "Thesis stop checked on every daily close; sold at the next open."))
    print("Disaster GTTs (where used) work every day, intraday. R = result ÷ planned risk of your real buys.\n")

    if a.symbol:
        r = results[0]
        print(f"{r.symbol} ({r.key}), {r.first} to {r.last}. Planned risk {inr(r.planned_risk, 0)} = 1R. "
              f"Actual: {inr(r.actual.pnl, 0)} ({rf(r.actual.r)}), holding {r.actual.held_qty:g}\n")
        for v in variants:
            o = r.variants[v.key]
            print(f"{v.name} [{v.describe()}]")
            print(f"   result {inr(o.pnl, 0)} ({rf(o.r)}), {o.stops} exit(s), {o.whipsaws} whipsaw(s), holding {o.held_qty:g}")
            for d, price, stp, how in o.initial:
                print(f"   initial stop for buy {d} @ {inr(price)}: {inr(stp)} ({how})")
            for e in o.events:
                if e.kind in ("stop", "disaster", "ignored-sell") or a.all_events:
                    flag = "  ← whipsaw: closed back above within the window" if e.whipsaw else ""
                    print(f"   {e.date}  {e.kind:12} {e.qty:>6g} @ {inr(e.price)}  {e.note}{flag}")
            if a.stops:
                for d, c, stp, q in o.daily:
                    print(f"      {d}  close {inr(c)}  stop {inr(stp)}  held {q:g}")
            print()
        return

    if a.by_stock:
        syms = [r.symbol for r in sorted(results, key=lambda x: x.symbol)]
        by = {r.symbol: r for r in results}
        rows = [["Actual"] + [rf(by[s].actual.r) for s in syms]]
        for v in variants:
            cells = [v.name]
            for sym in syms:
                o = by[sym].variants[v.key]
                extra = f" ({o.stops}x" + (f", {o.whipsaws}w)" if o.whipsaws else ")") if o.stops else ""
                cells.append(rf(o.r) + extra)
            rows.append(cells)
        table(["Variant"] + syms, rows)
        print("\n(2x, 1w) = two exits, one of them a whipsaw.")
    else:
        sm = summarise(results, variants, baseline)
        act = actual_summary(results)
        n = len(results)
        rows = [["Actual (you)", rf(act["avg_r"]), inr(act["total_pnl"], 0), "–", "–", rf(act["worst_r"]), "–"]]
        for x in sm:
            rows.append([x["name"], rf(x["avg_r"]), inr(x["total_pnl"], 0), str(x["stops"]), str(x["whipsaws"]),
                         rf(x["worst_r"]), "–" if x["key"] == baseline or not baseline else f"{x['beats_baseline']} of {n}"])
        table(["Variant", "Avg R", "Total P&L", "Exits", "Whipsaws", "Worst stock", "Beats baseline"], rows)
        print("\nWhipsaw = exited, then closed back above the exit price within "
              + ("2 weeks." if mode == "weekly" else "10 trading days."))
        if baseline:
            print(f"Baseline = {next(v.name for v in variants if v.key == baseline)}. "
                  "Use --by-stock for every stock, --symbol X for one stock's exits and initial stops.")
    for e in excluded:
        print(f"Excluded {e.symbol}: {e.reason}")


def cmd_command(a):
    import re
    from .live import handle_command
    text = handle_command(Store(a.db), a.text)
    print(re.sub(r"<[^>]+>", "", text))


def _journal(a):
    from pathlib import Path
    from .journal import Journal
    return Journal(Path(a.db).with_name("journal.db"), timeout=Store(a.db).settings().journal_busy_seconds)


def cmd_filings(a):
    """Fetch (or back-fill) NSE filings from here. Manual runs ignore the filings switch: it only gates n8n's runs."""
    from .filings import FilingsService, holdings_symbols
    st, j = Store(a.db), _journal(a)
    held = [] if a.no_holdings else holdings_symbols(st)
    remembered = []                                  # v0.10.1 F2: the remembered core list and watchlist, as n8n sends
    if not a.no_holdings:                            # (--no-holdings: only the symbols given, as before)
        from .core import core_list
        for s_ in core_list(st, j) + list(j.get_meta("watchlist") or []):
            if s_ not in held and s_ not in remembered:
                remembered.append(s_)
    given = sorted({x.strip().upper() for x in (a.symbols or "").split(",") if x.strip()} - set(held) - set(remembered))
    symbols = held + remembered + given              # holdings, then core and watchlist, then extra symbols
    if not symbols:
        print("No symbols: give --symbols A,B or hold something."); return
    from pathlib import Path
    svc = FilingsService(j, isin_map=st.isin_map(), log=lambda m: print("  ..", m),
                         save_unparsed=Path(a.db).with_name("fixtures"))
    out = svc.backfill(symbols, round_=a.round) if a.cmd == "filings-backfill" else svc.fetch(symbols, mode=a.mode)
    if out.get("complete"):
        print("Back-fill complete: both rounds (8 quarters) done for every stock."); return
    print(f"\n{a.cmd}: {len(symbols)} symbols")
    for k in ("new_filings", "new_ownership", "new_results"):
        for r in out.get(k, []):
            print(f"  {k[4:]:10} {r.get('symbol')}: {(r.get('subject') or r.get('kind') or '')} "
                  f"{(r.get('summary') or r.get('person') or r.get('period_end') or '')[:90]}")
    for k in ("seeded", "done", "skipped"):
        if out.get(k):
            print(f"  {k}: {', '.join(out[k])}")
    print(f"  stored: {out.get('stored') or ''}  journal: {j.stats()['filings']} filings, {j.stats()['results']} results")
    for e in out.get("errors", []):
        print(f"  ERROR {e['symbol']} {e['dataset']}: {e['error']}")
    for n in out.get("needs_pdf", []):
        print(f"  NEEDS PDF {n['symbol']} {n['period_end']}: XBRL had no figures the parser knows (file saved in fixtures/)")
    if out.get("stopped_early"):
        print("  STOPPED EARLY: NSE kept refusing. Try again later.")


def cmd_documents(a):
    """Download and extract transcripts, presentations and results PDFs for filings already stored."""
    from .documents import DocumentService
    j = _journal(a)
    out = DocumentService(j, log=lambda m: print("  ..", m)).collect(
        a.symbol.upper() if a.symbol else None, tuple(k for k in a.kinds.split(",") if k), a.limit)
    print(f"documents-collect: fetched {out['fetched']}, not analysable (scanned) {len(out['unreadable'])}, "
          f"errors {len(out['errors'])}, still waiting {out['remaining']}")
    for u in out["unreadable"]:
        print("  scanned:", u)
    for e in out["errors"]:
        print("  ERROR:", e["url"], e["error"])
    d = j.db.execute("SELECT COUNT(*) n, SUM(readable) r, SUM(words) w FROM documents").fetchone()
    print(f"  stored: {d['n']} documents, {d['r'] or 0} readable, {d['w'] or 0:,} words")


def cmd_ai_eval(a):
    """v0.9 (AE1–AE3): run the code checks, then show pass / fail / n.a. per eval, model and prompt version."""
    import json as _json
    from . import evals
    st, j = Store(a.db), _journal(a)
    out = evals.run_all(st, j, everything=a.all, aid=a.analysis)
    print(f"ai-eval ({evals.CHECKER}): checked {out['analyses']} analysis(es) and {out['filings']} filing summary(ies) now; "
          f"{out['failed_evals']} failed check(s) among them")
    if a.analysis:
        rows = evals.results_for(j, a.analysis.upper())
        if not rows:
            print(f"  No checks for {a.analysis.upper()} (no such analysis, or a kind without checks).")
        for r in rows:
            print(f"\n{r['eval_id']}  {r['verdict'].upper()}  {r['summary']}")
            d = _json.loads(r["detail"] or "{}")
            for it in d.pop("items", []):
                print("   ", _json.dumps(it, ensure_ascii=False, default=str))
            if d:
                print("   ", _json.dumps(d, ensure_ascii=False, default=str))
        return
    rows = evals.summary(j)
    print(f"\n{'Eval':10} {'Model':24} {'Prompt':8} {'Pass':>5} {'Fail':>5} {'N.a.':>5}")
    for r in rows:
        print(f"{r['eval_id']:10} {(r['model'] or '?'):24} {(r['prompt_version'] or '?'):8} {r['p']:5} {r['f']:5} {r['n']:5}")
    if not rows:
        print("  (nothing checked yet)")
    fails = [dict(r) for r in j.db.execute("SELECT target, symbol, eval_id, summary FROM ai_checks WHERE checker=? AND verdict='fail' "
                                           "ORDER BY eval_id, target", (evals.CHECKER,))]
    if fails:
        print(f"\nFailed checks ({len(fails)}; details: ai-eval --analysis A12):")
        for r in fails[:a.failures]:
            print(f"  {r['eval_id']:10} {r['target']:22} {r['symbol'] or '':12} {r['summary']}")
        if len(fails) > a.failures:
            print(f"  … and {len(fails) - a.failures} more (--failures {len(fails)})")


SWITCHES = ("capture_enabled", "filings_enabled", "analysis_enabled", "adjust_corporate_actions", "card_enabled",
            "sector_enabled", "thesis_enabled", "synthesis_enabled", "ai_checks_enabled", "core_enabled")
def model_list(value: str) -> list[str]:
    """'gemini-3.8-flash, gemini-3.6-flash' -> a model chain, in order (v0.8.1.1, FX5). Empty is refused."""
    out = [m.strip() for m in value.split(",") if m.strip()]
    if not out:
        raise ValueError("empty")
    return out


model_list.__name__ = "comma-separated list of model names"

NUMBERS = {"dedupe_minutes": int, "reason_max_words": int, "prompt_days": int, "prompt_max": int,
           "article_timeout": int, "article_pause": float, "article_max_attempts": int, "article_min_words": int,
           "noreason_sold_days": int, "snapshot_cutoff": str, "journal_busy_seconds": int,
           "ai_max_attempts": int, "ai_max_temp_failures": int, "ai_request_seconds": int,
           "ai_flash_models": model_list, "ai_lite_models": model_list}     # settings --set name=value


def cmd_settings(a):
    st = Store(a.db)
    s = st.settings()
    changed = False
    for k in ("capital", "risk_per_stock", "heat_cap", "default_stop", "cost_buffer", "trail", "limit_buffer", "atr_k", "disaster_r"):
        v = getattr(a, k)
        if v is not None:
            setattr(s, k, v); changed = True
    if a.ladder:
        s.ladder = [tuple(float(x) for x in step.split(":")) for step in a.ladder.split(",")]; changed = True
    if a.stop_method:
        s.stop_method = a.stop_method; changed = True
    if a.exit_closes:
        s.exit_closes = a.exit_closes; changed = True
    if a.price_series:
        s.price_series = [x.strip().upper() for x in a.price_series.split(",") if x.strip()]; changed = True
    for k in SWITCHES:
        v = getattr(a, k)
        if v is not None:
            setattr(s, k, v == "on"); changed = True
    for item in a.set or []:
        name, _, value = item.partition("=")
        name = name.strip().replace("-", "_")
        if name not in NUMBERS:
            sys.exit(f"--set: unknown name {name!r}. Changeable: {', '.join(sorted(NUMBERS))}")
        if name == "snapshot_cutoff":
            import re as _re
            if not _re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value.strip()):
                sys.exit("--set snapshot_cutoff: give a time like 16:15 (Indian time)")
        try:
            setattr(s, name, NUMBERS[name](value.strip())); changed = True
        except ValueError:
            sys.exit(f"--set {name}: {value!r} is not a {NUMBERS[name].__name__}")
    if changed:
        st.save_settings(s)
    for k, v in vars(s).items():
        print(f"{k:16} {v}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="risk_engine", description="Tranche R accounting and one final stop per position.")
    p.add_argument("--db", default="risk.db", help="SQLite file (default ./risk.db)")
    sub = p.add_subparsers(dest="cmd", required=True)
    x = sub.add_parser("import", help="Import Console tradebook CSV/XLSX files"); x.add_argument("files", nargs="+")
    x.add_argument("--replace", action="store_true", help="Clear stored trades first"); x.set_defaults(f=cmd_import)
    x = sub.add_parser("stop", help="Set a buy's initial (chart) stop by trade ID"); x.add_argument("trade_id")
    x.add_argument("price", type=float, nargs="?"); x.add_argument("--clear", action="store_true"); x.set_defaults(f=cmd_stop)
    x = sub.add_parser("stops", help="Load initial stops from CSV (trade_id,stop)"); x.add_argument("file"); x.set_defaults(f=cmd_stops)
    x = sub.add_parser("price", help="Set a stock's price/high/previous stop/override ('-' clears)"); x.add_argument("symbol")
    for k in ("price", "high", "previous_stop", "override", "extra_booked"):
        x.add_argument("--" + k.replace("_", "-"), dest=k)
    x.set_defaults(f=cmd_price)
    x = sub.add_parser("prices", help="Load per-stock inputs from CSV (symbol,price,high,previous_stop,override,extra_booked)")
    x.add_argument("file"); x.set_defaults(f=cmd_prices)
    sub.add_parser("report", help="All positions with their final stop").set_defaults(f=cmd_report)
    x = sub.add_parser("show", help="One stock: tranches, candidates, final stop"); x.add_argument("symbol"); x.set_defaults(f=cmd_show)
    x = sub.add_parser("size", help="How many shares fit the risk budget"); x.add_argument("--symbol")
    x.add_argument("--entry", type=float, required=True); x.add_argument("--stop", type=float); x.add_argument("--qty", type=float)
    x.set_defaults(f=cmd_size)
    x = sub.add_parser("settings", help="Show or change settings")
    for k in ("capital", "risk_per_stock", "heat_cap", "default_stop", "cost_buffer", "trail", "limit_buffer", "atr_k", "disaster_r"):
        x.add_argument("--" + k.replace("_", "-"), dest=k, type=float)
    x.add_argument("--ladder", help="e.g. 1:0,2:1,3:2")
    x.add_argument("--price-series", help="NSE series kept in prices.db, e.g. EQ,BE,BZ")
    x.add_argument("--stop-method", choices=["atr", "pct"]); x.add_argument("--exit-closes", type=int)
    for k in SWITCHES:
        x.add_argument("--" + k.replace("_", "-"), dest=k, choices=["on", "off"], help="Stage 6 switch")
    x.add_argument("--set", action="append", metavar="NAME=VALUE", help="change a Stage 6 number, e.g. --set prompt_days=5")
    x.set_defaults(f=cmd_settings)
    for name, helptext in (("filings-fetch", "Fetch NSE filings for holdings, the remembered core list and watchlist (+ --symbols) into journal.db"),
                           ("filings-backfill", "Back-fill: round 1 = latest 4 quarters for all stocks, round 2 = the 4 before")):
        x = sub.add_parser(name, help=helptext)
        x.add_argument("--symbols", help="comma-separated extra symbols (your watchlist)")
        x.add_argument("--no-holdings", action="store_true", help="only the symbols given")
        x.add_argument("--mode", choices=["morning", "evening", "saturday"], default="saturday")
        x.add_argument("--round", type=int, choices=[1, 2], help="back-fill round (default: the next one due)")
        x.set_defaults(f=cmd_filings)
    x = sub.add_parser("documents-collect", help="Download transcripts/presentations/results PDFs for stored filings")
    x.add_argument("--symbol"); x.add_argument("--limit", type=int, default=10)
    x.add_argument("--kinds", default="transcript,presentation,results_pdf", help="also: filing (material announcements)")
    x.set_defaults(f=cmd_documents)
    x = sub.add_parser("token", help="Store today's Kite access token by hand"); x.add_argument("token")
    x.add_argument("--date"); x.set_defaults(f=cmd_token)
    x = sub.add_parser("sync", help="Pull holdings, today's trades, GTTs and prices from Kite/NSE")
    x.add_argument("--no-prices", action="store_true")
    x.add_argument("--review", action="store_true", help="run the weekly review today (normally Fridays)")
    x.set_defaults(f=cmd_sync)
    x = sub.add_parser("backfill", help="Download NSE daily prices since a date, or --refill days missing series/volume")
    x.add_argument("--since", help="YYYY-MM-DD"); x.add_argument("--refill", action="store_true"); x.set_defaults(f=cmd_backfill)
    sub.add_parser("prices-info", help="How much NSE price history is stored").set_defaults(f=cmd_prices_info)
    x = sub.add_parser("dbbackup", help="Consistent copy of risk.db (and optionally prices.db), safe while running")
    x.add_argument("dest"); x.add_argument("--prices", help="also copy prices.db to this path")
    x.add_argument("--journal", help="also copy journal.db to this path"); x.set_defaults(f=cmd_dbbackup)
    x = sub.add_parser("import-telegram", help="Import a Telegram Desktop chat export (HTML or JSON) into the message log")
    x.add_argument("file"); x.add_argument("--symbols", help="extra comma-separated symbols (your watchlist) to recognise")
    x.add_argument("--dry-run", action="store_true", help="count and classify without storing"); x.set_defaults(f=cmd_import_telegram)
    sub.add_parser("journal-info", help="What journal.db holds").set_defaults(f=cmd_journal_info)
    sub.add_parser("filings-status", help="Last NSE fetch, back-fill progress, what is stored").set_defaults(f=cmd_filings_status)
    x = sub.add_parser("brief", help="Preview the Morning Brief (marks what it shows as announced)")
    x.add_argument("--watchlist", help="comma-separated watchlist symbols"); x.add_argument("--weekly", action="store_true",
                   help="the Saturday filings opening instead"); x.set_defaults(f=cmd_brief)
    sub.add_parser("ai-status", help="AI queue, today's usage per model, jobs being retried").set_defaults(f=cmd_ai)
    x = sub.add_parser("thesis", help="v0.8: run a thesis check for one stock now"); x.add_argument("symbol")
    x.set_defaults(f=cmd_synth)
    x = sub.add_parser("synth", help="v0.8: weekly synthesis for some stocks now (archived news only)")
    x.add_argument("symbols", nargs="+"); x.add_argument("--weeks", type=int, default=1); x.add_argument("--end")
    x.add_argument("--fresh", action="store_true", help="re-do weeks already done"); x.set_defaults(f=cmd_synth)
    x = sub.add_parser("card", help="v0.8: the report card for a month, in full"); x.add_argument("month", nargs="*")
    x.set_defaults(f=cmd_card)
    x = sub.add_parser("index-backfill", help="v0.8: download NSE index closes since a date")
    x.add_argument("--since", default="2024-01-01"); x.set_defaults(f=cmd_sector)
    sub.add_parser("sector-indices", help="v0.8: valid NSE index names, and the sector index set per stock").set_defaults(f=cmd_sector)
    sub.add_parser("ai-cancelled", help="AI jobs stopped for good (never run again)").set_defaults(f=cmd_ai)
    x = sub.add_parser("ai-calls", help="Every request sent to Gemini: list, or one in full with --show")
    x.add_argument("--job", type=int); x.add_argument("--limit", type=int, default=20)
    x.add_argument("--show", type=int, metavar="ID", help="one call in full: prompt and reply"); x.set_defaults(f=cmd_ai)
    sub.add_parser("ai-probe", help="One tiny request to each Gemini model in the chains: which ones answer your key "
                   "(uses one request per model)").set_defaults(f=cmd_ai)
    x = sub.add_parser("ai-run", help="Work through the AI queue now"); x.add_argument("--limit", type=int, default=100)
    x.set_defaults(f=cmd_ai)
    x = sub.add_parser("analyse", help="Queue a results analysis and/or management view for a stock")
    x.add_argument("symbol"); x.add_argument("--kind", choices=["results", "mgmt", "both"], default="both")
    x.add_argument("--period", help="quarter end, e.g. 2026-09-30 (default: the latest)"); x.set_defaults(f=cmd_ai)
    x = sub.add_parser("filings-unsummarised", help="Material filings without an AI summary (older ones, on request)")
    x.add_argument("--symbol"); x.add_argument("--since", help="e.g. 2025-04-01"); x.set_defaults(f=cmd_ai)
    x = sub.add_parser("filings-summarise", help="Queue AI summaries for the filing IDs given")
    x.add_argument("ids", nargs="+"); x.set_defaults(f=cmd_ai)
    x = sub.add_parser("ai-eval", help="v0.9: code checks of the AI analyses (quotes, numbers, structure), then counts per eval")
    x.add_argument("--all", action="store_true", help="re-check everything (default: only what is not checked yet)")
    x.add_argument("--analysis", metavar="A12", help="check one analysis and show every result in detail")
    x.add_argument("--failures", type=int, default=30, metavar="N", help="list at most N failed checks (default 30)")
    x.set_defaults(f=cmd_ai_eval)
    x = sub.add_parser("journal-backup", help="Consistent copy of journal.db (used by backup.sh)"); x.add_argument("dest")
    x.set_defaults(f=cmd_journal_backup)
    x = sub.add_parser("journal-replay", help="Retry journal writes that failed (saved with their error and payload)")
    x.add_argument("--list", action="store_true", help="list them, do not retry"); x.add_argument("--show", metavar="ID", help="show one in full")
    x.set_defaults(f=cmd_journal_replay)
    x = sub.add_parser("articles-fetch", help="Download queued news articles now (normally automatic)")
    x.add_argument("--limit", type=int, default=100); x.set_defaults(f=cmd_articles)
    x = sub.add_parser("snapshot", help="Save sanitized Kite responses as test fixtures"); x.add_argument("--out", default="/data/fixtures")
    x.set_defaults(f=cmd_snapshot)
    sub.add_parser("clear-inputs", help="Remove all manual prices/peaks/previous stops (use live data instead)").set_defaults(f=cmd_clear_inputs)
    x = sub.add_parser("replay", help="What stop rules would have done with your real trades (daily or weekly mode)")
    x.add_argument("--mode", choices=["weekly", "daily"], default="weekly")
    x.add_argument("--symbol"); x.add_argument("--by-stock", action="store_true")
    x.add_argument("--variant", action="append", help='custom spec, e.g. "stop=swing,trail=atr:3,exit=close+disaster"; repeatable')
    x.add_argument("--stops", action="store_true", help="with --symbol: active stop day by day")
    x.add_argument("--all-events", action="store_true", help="with --symbol: list buys and sells too")
    x.set_defaults(f=cmd_replay)
    x = sub.add_parser("command", help='Run a Telegram command here, e.g. command "/size ASIANPAINT 20000 340 2000"')
    x.add_argument("text"); x.set_defaults(f=cmd_command)
    a = p.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
