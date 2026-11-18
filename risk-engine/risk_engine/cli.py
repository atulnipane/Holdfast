"""Command line: import a tradebook, set stops and prices, and see the final stop per position."""
from __future__ import annotations

import argparse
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
    if a.replace:
        st.clear_trades()
    trades, warnings = load_many(a.files)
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
    out = run_sync(st, KiteClient(key, sess["access_token"]), fetch_prices=not a.no_prices, log=print,
                   force_review=a.review)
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
    x.set_defaults(f=cmd_settings)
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
    x.add_argument("dest"); x.add_argument("--prices", help="also copy prices.db to this path"); x.set_defaults(f=cmd_dbbackup)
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
