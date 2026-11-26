"""Live rules after Stage 2.X: weekly ATR default stops, weekly peaks, a remembered thesis stop that never moves
down, a weekly review (two weekly closes below the stop → sell Monday), a disaster GTT 1R below the thesis stop,
and the Telegram commands /size, /stop, /risk and /review."""
from __future__ import annotations

import html
import math
import re
from datetime import date, timedelta

from . import indicators as ind
from .ledger import build_ledgers
from .rules import evaluate, heat

TICK = 0.05
esc = lambda x: html.escape(str(x), quote=False)


def floor_tick(p: float) -> float:
    return math.floor(p / TICK + 1e-9) * TICK


def inr(v, d=2):
    return "–" if v is None else ("-" if v < 0 else "") + "₹" + f"{abs(v):,.{d}f}"


def week_id(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


# ---------- default initial stop: weekly ATR × k ----------

def default_stop_factory(store, s):
    """Returns f(trade) -> (stop, how). Weekly ATR from completed weeks before the buy; % fallback."""
    cache: dict[str, list] = {}

    def f(t):
        pct = (t.price * (1 - s.default_stop), f"{s.default_stop:.0%} (default)")
        if s.stop_method != "atr" or not t.isin:
            return pct
        if t.isin not in cache:
            cache[t.isin] = ind.weekly_bars(store.price_rows(t.isin, "1900-01-01"))
        bars = [b for b in cache[t.isin] if b["key"] < ind.week_key(t.trade_date.isoformat())]
        a = ind.atr(bars)
        if a and t.price - s.atr_k * a > 0:
            return t.price - s.atr_k * a, f"weekly ATR×{s.atr_k:g} (ATR {inr(a)})"
        return (pct[0], f"{s.default_stop:.0%} (not enough history for ATR)")
    return f


def weekly_peak(store, isin: str, since: str, today: date) -> tuple[float | None, str]:
    """Highest weekly close since `since`, from weeks completed before this one. A split-like drop
    (close below 60% of the previous) restarts the measurement after it."""
    rows = store.price_rows(isin, since)
    note = ""
    for i in range(1, len(rows)):
        if rows[i - 1]["close"] and rows[i]["close"] < store.SPLIT_DROP * rows[i - 1]["close"]:
            rows, note = rows[i:], f"Possible split/bonus on {rows[i]['date']}: peak measured from then"
            break
    this_week = ind.week_key(today.isoformat())
    closes = [b["close"] for b in ind.weekly_bars(rows) if b["key"] < this_week]
    return (max(closes) if closes else None), note


# ---------- evaluating every position ----------

def evaluate_positions(store, today: date | None = None, review: bool = False):
    """All positions with live inputs. On a review (the week's close), today's price joins the peak."""
    today = today or date.today()
    s = store.settings()
    ledgers = build_ledgers(store.trades(), s, store.stops(), default_stop_factory(store, s))
    manual, live, thesis = store.inputs(), store.live(), store.thesis()
    gtts = [g for g in store.gtts() if g["status"] == "active"]
    out = []
    for lg in ledgers.values():
        m = manual.get(lg.symbol, {})
        lv = live.get(lg.key) or next((x for x in live.values() if x["symbol"] == lg.symbol), {})
        mine = [g for g in gtts if (g["isin"] and g["isin"] == lg.key) or g["symbol"] == lg.symbol]
        price = m.get("price") if m.get("price") is not None else lv.get("price")
        held = lg.held
        peak, note = m.get("high"), ""
        if peak is None and held:
            since = min(t.trade.trade_date for t in held).isoformat()
            peak, note = weekly_peak(store, lg.key, since, today)
        # never move down: the engine's own memory; on first run, a stop-style GTT you set yourself
        prev = m.get("previous_stop")
        if prev is None:
            prev = thesis.get(lg.key)
        if prev is None:
            gstops = [g["stop_trigger"] for g in mine if g["stop_trigger"] is not None]
            prev = max(gstops) if gstops else None
        v = evaluate(lg, s, price, peak, prev, m.get("override"), m.get("extra_booked") or 0, price_in_peak=review)
        if note:
            v.checks.append(note)
        out.append({"ledger": lg, "view": v, "gtts": mine, "live": lv, "price": price,
                    "sources": {"price": "manual" if m.get("price") is not None else ("kite" if lv else "none"),
                                "peak": "manual" if m.get("high") is not None else ("nse weekly" if peak is not None else "price"),
                                "previous_stop": "manual" if m.get("previous_stop") is not None
                                else ("engine" if lg.key in thesis else ("gtt" if prev is not None else "none"))}})
    return s, out


def remember(store, evaluated):
    """Store each thesis stop (so it never moves down) and forget closed positions."""
    for e in evaluated:
        v = e["view"]
        store.set_thesis(v.key, v.final if v.qty > 0 and v.final is not None and v.override is None else None)


def disaster_spec(v, s) -> dict | None:
    """The GTT for this position: the disaster stop, 1R below the thesis stop, limit slightly lower."""
    if v.qty <= 0 or v.final is None or not v.r1:
        return None
    trigger = floor_tick(v.final - s.disaster_r * v.r1)
    if trigger <= 0:
        return None
    return {"trigger": trigger, "limit": floor_tick(trigger * (1 - s.limit_buffer)), "qty": v.qty, "thesis": v.final}


def gtt_advice(v, gtts, s) -> tuple[str, str]:
    stop_gtts = [g for g in gtts if g["stop_trigger"] is not None]
    if v.qty <= 0:
        return ("delete", f"Position closed: delete {len(gtts)} leftover GTT(s)") if gtts else ("none", "")
    spec = disaster_spec(v, s)
    if not spec:
        return "none", ""
    set_line = f"set one GTT for {spec['qty']:g} shares, trigger {inr(spec['trigger'])}, limit {inr(spec['limit'])}"   # v0.10.1 W4
    if not stop_gtts:
        return "create", f"No GTT: {set_line}"
    cur = max(g["stop_trigger"] for g in stop_gtts)
    covered = sum(g["sell_qty"] for g in stop_gtts)
    notes = []
    if len(stop_gtts) > 1:
        notes.append(f"consolidate {len(stop_gtts)} GTTs into one")
    if abs(covered - v.qty) > 1e-9:
        notes.append(f"quantity {covered:g} → {v.qty:g}")
    if spec["trigger"] > cur + TICK / 2:
        notes.append(f"raise trigger {inr(cur)} → {inr(spec['trigger'])}")
    elif cur > spec["thesis"] + TICK / 2 or cur > spec["trigger"] + TICK / 2 and cur > spec["trigger"] * 1.02:
        notes.append(f"move trigger {inr(cur)} → {inr(spec['trigger'])} (disaster level; the thesis stop "
                     f"{inr(spec['thesis'])} is checked weekly, so a higher GTT only adds intraday shake-outs)")
    if not notes:
        return "ok", f"GTT {inr(cur)} for {covered:g} is correct"
    cap = lambda x: x[:1].upper() + x[1:]
    return "change", f"{cap('; '.join(notes))}. {cap(set_line)}"


# ---------- weekly review ----------

def weekly_review(store, evaluated, today: date, record: bool = True) -> list[dict]:
    """Compare this week's close with the thesis stop that was in force during the week."""
    s = store.settings()
    wk = week_id(today)
    rows = []
    for e in evaluated:
        v = e["view"]
        if v.qty <= 0 or v.price is None:
            continue
        stop = store.thesis().get(v.key, v.final)          # the thesis stop in force during this week
        below = v.price <= stop
        prev = store.last_review(v.key, wk)
        count = (prev["below_count"] + 1 if prev and below and prev["below_count"] else (1 if below else 0))
        row = {"isin": v.key, "week": wk, "symbol": v.symbol, "close": v.price, "stop": stop, "below": int(below),
               "below_count": count, "reviewed": today.isoformat()}
        if record:
            store.save_review(row)
        row["sell"] = count >= s.exit_closes
        row["r"] = v.current_r
        rows.append(row)
    return rows


def sell_today(store, evaluated, s) -> list[dict]:
    """Positions whose last review called for a sale and are still held."""
    out = []
    for e in evaluated:
        v = e["view"]
        r = store.last_review(v.key)
        if v.qty > 0 and r and r["below_count"] >= s.exit_closes:
            out.append({"symbol": v.symbol, "qty": v.qty, "close": r["close"], "stop": r["stop"], "week": r["week"]})
    return out


def new_buys(evaluated, today: date, days: int = 4) -> list[dict]:
    out = []
    for e in evaluated:
        for t in e["ledger"].held:
            if t.stop_source != "own" and (today - t.trade.trade_date).days <= days:
                out.append({"symbol": e["view"].symbol, "qty": t.held, "price": t.price, "date": t.trade.trade_date,
                            "stop": t.stop, "how": t.how})
    return out


# ---------- commands ----------

def _amount(x: str) -> float:
    x = x.lower().replace(",", "").replace("₹", "")
    mult = 1
    if x.endswith("k"):
        mult, x = 1_000, x[:-1]
    elif x.endswith("l"):
        mult, x = 100_000, x[:-1]
    return float(x) * mult


def _price_for(store, symbol: str):
    """(price, note): live price for holdings, else yesterday's NSE close."""
    for lv in store.live().values():
        if lv["symbol"] == symbol and lv["price"]:
            return lv["price"], "live price"
    lc = store.last_close(symbol)
    if lc:
        return lc[0], f"NSE close of {lc[1]}"
    return None, ""


def _isin_for(store, symbol: str) -> str | None:
    m = store.isin_map()
    if symbol in m:
        return m[symbol]
    r = store.pdb.execute("SELECT isin FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1", (symbol,)).fetchone()
    return r["isin"] if r else None


def cmd_size(store, args: list[str], today: date) -> str:
    usage = ("Usage: <code>/size STOCK AMOUNT STOP MAXRISK [@PRICE]</code>\n"
             "STOP is a price (843), a percentage (14%) or <code>atr</code>. Example: <code>/size HINDUNILVR 20000 843 2000</code>")
    if len(args) < 4:
        return usage
    sym = args[0].upper()
    try:
        amount, maxrisk = _amount(args[1]), _amount(args[3])
    except ValueError:
        return "Couldn't read the amount or max risk.\n" + usage
    if not (math.isfinite(amount) and math.isfinite(maxrisk)):          # P1: nan, inf
        return "Couldn't read the amount or max risk.\n" + usage
    if maxrisk <= 0:                                                    # P9
        return "Max risk must be more than zero.\n" + usage
    at = next((a for a in args[4:] if a.startswith("@")), None)
    if at:
        try:
            price, pnote = float(at[1:].replace(",", "")), "your price"
        except ValueError:                                              # P1: @abc
            return f"Couldn't read the price {esc(at)}.\n" + usage
        if not math.isfinite(price):
            return f"Couldn't read the price {esc(at)}.\n" + usage
    else:
        price, pnote = _price_for(store, sym)
    if not price:
        return f"No price for <b>{esc(sym)}</b> (not held, and not in NSE data). Add your buy price: <code>@960</code>"
    s = store.settings()
    tok = args[2].lower()
    if tok == "atr":
        isin = _isin_for(store, sym)
        bars = [b for b in ind.weekly_bars(store.price_rows(isin, "1900-01-01")) if b["key"] < ind.week_key(today.isoformat())] if isin else []
        a = ind.atr(bars)
        if not a:
            return f"Not enough NSE history for {esc(sym)} to measure ATR. Give a price or %."
        stop, snote = price - s.atr_k * a, f"weekly ATR×{s.atr_k:g}"
    elif tok.endswith("%"):
        try:
            pct = float(tok[:-1])
        except ValueError:                                              # P1: x%
            return f"Couldn't read the stop {esc(args[2])}.\n" + usage
        if not 0 < pct < 100:                                           # also refuses nan%
            return "The stop percentage must be between 0% and 100%."
        stop, snote = price * (1 - pct / 100), f"{pct:g}% below"
    else:
        try:
            stop, snote = float(tok.replace(",", "")), "your chart stop"
        except ValueError:                                              # P1: abc
            return f"Couldn't read the stop {esc(args[2])}.\n" + usage
        if not math.isfinite(stop):                                     # P1: nan, inf
            return f"Couldn't read the stop {esc(args[2])}.\n" + usage
        if stop <= 0:                                                   # P9
            return "The stop must be above zero.\n" + usage
    stop = floor_tick(stop)
    if stop >= price:
        return f"The stop {inr(stop)} must be below the buy price {inr(price)}."
    r1 = price - stop
    qty = math.floor(amount / price)
    if qty < 1:
        return f"{inr(amount, 0)} is less than one share at {inr(price)}."
    risk = qty * r1
    head = (f"📐 <b>{esc(sym)}</b> at {inr(price)} ({pnote}) · stop {inr(stop)} ({r1 / price:.1%}, {snote}) · "
            f"1R = {inr(r1)}/share")
    lines = [head]
    if risk <= maxrisk:
        lines.append(f"✅ {inr(amount, 0)} → <b>{qty} shares</b> ({inr(qty * price, 0)}), risk <b>{inr(risk, 0)}</b> "
                     f"within your {inr(maxrisk, 0)} limit")
        final_risk = risk
    else:
        lines.append(f"❌ {inr(amount, 0)} → {qty} shares, risk <b>{inr(risk, 0)}</b>: over your {inr(maxrisk, 0)} limit")
        qa = math.floor(maxrisk / r1)
        if qa >= 1:
            lines.append(f"<b>A. Invest less (keeps your stop):</b> {qa} shares, {inr(qa * price, 0)}, risk {inr(qa * r1, 0)} ✅")
        else:
            lines.append(f"<b>A.</b> Even 1 share risks {inr(r1, 0)}, above your limit")
        sb = floor_tick(price - maxrisk / qty)
        lines.append(f"<b>B. Tighter stop (keeps your amount):</b> {qty} shares, stop {inr(sb)}, risk "
                     f"{inr(qty * (price - sb), 0)} ⚠️ {inr(sb - stop)} above your stop at {inr(stop)}")
        final_risk = qa * r1 if qa >= 1 else risk
    if stop < 0.5 * price:
        lines.append(f"⚠️ The stop is more than 50% below the price. Typo?")
    if final_risk > s.stock_budget:
        lines.append(f"⚠️ Risk above your per-stock budget of {inr(s.stock_budget, 0)}")
    _, ev = evaluate_positions(store, today)
    total, _ = heat([e["view"] for e in ev], s)
    if total + final_risk > s.heat_budget:
        lines.append(f"⚠️ Total portfolio risk would be {inr(total + final_risk, 0)}, above the {inr(s.heat_budget, 0)} heat cap")
    held = next((e["view"] for e in ev if e["view"].symbol == sym and e["view"].qty > 0), None)
    if held:
        lines.append(f"You already hold {held.qty:g} at avg {inr(held.avg)} (thesis stop {inr(held.final)}).")
    return "\n".join(lines)


def cmd_stop(store, args: list[str], today: date) -> str:
    usage = "Usage: <code>/stop STOCK PRICE</code> (or <code>14%</code>, or <code>clear</code>) sets the chart stop for your latest buy."
    if len(args) < 2:
        return usage
    sym, tok = args[0].upper(), args[1].lower()
    s, ev = evaluate_positions(store, today)
    e = next((x for x in ev if x["view"].symbol == sym and x["ledger"].held), None)
    if not e:
        return f"You don't hold <b>{esc(sym)}</b>."
    t = max(e["ledger"].held, key=lambda x: x.trade.sort_key)
    if not t.trade.trade_id:
        return "That buy has no trade ID, so its stop can't be stored."
    if tok == "clear":
        store.set_stop(t.trade.trade_id, None)
        what = "cleared (back to the default)"
    else:
        try:
            stop = t.price * (1 - float(tok[:-1]) / 100) if tok.endswith("%") else float(tok.replace(",", ""))
        except ValueError:
            return usage
        stop = floor_tick(stop)
        if not 0 < stop < t.price:
            return f"The stop must be below that buy's price {inr(t.price)}."
        store.set_stop(t.trade.trade_id, stop)
        what = f"set to <b>{inr(stop)}</b>"
    store.set_thesis(e["view"].key, None)        # recalculate: a chart stop may legitimately lower the thesis
    s, ev = evaluate_positions(store, today)
    v = next(x["view"] for x in ev if x["view"].symbol == sym)
    remember(store, ev)
    g = disaster_spec(v, s)
    lines = [f"🎯 <b>{esc(sym)}</b>: chart stop for your buy of {t.held:g} @ {inr(t.price)} ({t.trade.trade_date:%-d %b}) {what}.",
             f"Thesis stop for the position: <b>{inr(v.final)}</b> ({esc(v.source.lower())}), checked weekly."]
    if g:
        lines.append(f"GTT (disaster stop): {g['qty']:g} shares, trigger {inr(g['trigger'])}, limit {inr(g['limit'])}.")   # W5
    return "\n".join(lines)


def cmd_risk(store, today: date) -> str:
    s, ev = evaluate_positions(store, today)
    views = [e["view"] for e in ev if e["view"].qty > 0]
    total, pct = heat(views, s)
    lines = [f"⚖️ <b>Risk</b> · heat {inr(total, 0)} = <b>{pct:.2%}</b> of capital (cap {s.heat_cap:.0%})"]
    top = sorted([v for v in views if v.loss_vs_cost > 0], key=lambda v: -v.loss_vs_cost)[:3]
    if top:
        lines.append("\n<b>Largest risks</b> (loss vs cost if the thesis stop hits)")
        lines += [f"• {esc(v.symbol)}: {inr(v.loss_vs_cost, 0)} ({v.risk_pct:.2%}) · stop {inr(v.final)}" for v in top]
    below = [v for v in views if v.breakeven_status.startswith("Below")]
    if below:
        lines.append("\n<b>Stop below breakeven</b>")
        lines += [f"• {esc(v.symbol)}: {esc(v.breakeven_status.lower())}" for v in below]
    watch = [(v, store.last_review(v.key)) for v in views]
    watch = [(v, r) for v, r in watch if r and r["below_count"] >= 1]
    if watch:
        lines.append("\n<b>Weekly closes below the stop</b>")
        lines += [f"• {esc(v.symbol)}: {r['below_count']} of {s.exit_closes} (week {r['week']})" for v, r in watch]
    if not top and not below and not watch:
        lines.append("Every stop is above your cost and no stock has closed below its stop. ✅")
    return "\n".join(lines)


def cmd_review(store, today: date) -> str:
    s, ev = evaluate_positions(store, today, review=True)
    rows = weekly_review(store, ev, today, record=False)
    return review_text(rows, s, today, preview=True)


def review_text(rows: list[dict], s, today: date, preview: bool = False) -> str:
    lines = [f"🗓 <b>Weekly review</b> · {today:%-d %b %Y}" + (" (preview: today's price as the week's close)" if preview else "")]
    sell = [r for r in rows if r["sell"]]
    first = [r for r in rows if r["below_count"] >= 1 and not r["sell"]]
    ok = [r for r in rows if r["below_count"] == 0]
    if sell:
        lines.append("\n🔴 <b>Stop condition</b> (closed below the stop {0} weeks running)".format(s.exit_closes))   # W6
        lines += [f"• <b>{esc(r['symbol'])}</b>: close {inr(r['close'])} ≤ stop {inr(r['stop'])}" for r in sell]
    if first:
        lines.append("\n🟡 <b>Below the stop this week</b> (watch: one more weekly close below is a stop condition)")   # W7
        lines += [f"• <b>{esc(r['symbol'])}</b>: close {inr(r['close'])} ≤ stop {inr(r['stop'])}" for r in first]
    if ok:
        lines.append("\n🟢 <b>Above the stop</b>")
        lines += [f"• {esc(r['symbol'])}: {('%+.2fR' % r['r']) if r['r'] is not None else '–'} · close {inr(r['close'])} "
                  f"· stop {inr(r['stop'])}" for r in ok]
    return "\n".join(lines)


def handle_command(store, text: str, today: date | None = None, journal=None) -> str:
    today = today or date.today()
    parts = text.strip().split()
    if not parts:
        return "Empty command."
    cmd = parts[0].lower().split("@")[0]
    args = parts[1:]
    if cmd == "/size":
        return cmd_size(store, args, today)
    if cmd == "/stop":
        return cmd_stop(store, args, today)
    if cmd == "/risk":
        return cmd_risk(store, today)
    if cmd == "/review":
        return cmd_review(store, today)
    if cmd == "/why":
        from .capture import cmd_why
        return cmd_why(store, journal, args)
    if cmd == "/reason":
        from .capture import cmd_reason
        return cmd_reason(store, journal, args)
    if cmd == "/noreason":
        from .capture import cmd_noreason
        return cmd_noreason(store, journal, args, today)
    if cmd in ("/mgmt", "/reports") or cmd.startswith("/full"):
        from . import delivery
        from .capture import journal_for
        jr = journal if journal is not None else journal_for(store, create=False)
        if jr is None:
            return "No analyses yet."
        if cmd.startswith("/full"):
            a, msg = delivery.full_target(jr, cmd, args)
            return msg if a is None else f"📄 {a['id']} · {esc(a['title'])} (full analysis attached)"
        return {"/mgmt": delivery.cmd_mgmt, "/reports": delivery.cmd_reports}[cmd](store, jr, args, today)
    if cmd in ("/calendar", "/filings", "/results"):
        from . import delivery
        from .capture import journal_for
        jr = journal if journal is not None else journal_for(store, create=False)
        if jr is None:
            return "No filings stored yet: the filings fetch has not run."
        return {"/calendar": delivery.cmd_calendar, "/filings": delivery.cmd_filings,
                "/results": delivery.cmd_results}[cmd](store, jr, args, today)
    if cmd == "/thesis":
        from .capture import journal_for
        from .synthesis import queue_thesis, reasons
        if not store.settings().thesis_enabled:
            return "The thesis check is switched off. Turn on from the Mac: <code>settings --thesis-enabled on</code>"
        if not args:
            return "Usage: <code>/thesis ASIANPAINT</code>"
        jr = journal if journal is not None else journal_for(store, create=False)
        sym = args[0].upper()
        if jr is None or not reasons(jr, sym):
            from .core import is_core
            if is_core(store, jr, sym):                                   # v0.10.1 F3: a core stock has no orders
                return f"No reason recorded for {esc(sym)} yet: <code>/why {esc(sym)} your reason</code> records one."
            return f"No reason recorded for {esc(sym)} yet: <code>/noreason</code> lists the orders, <code>/reason T12 why</code> records one."
        queue_thesis(store, jr, sym, "manual", priority=0)
        return (f"🔎 Thesis check for <b>{esc(sym)}</b> started. It usually takes 1–2 minutes; it arrives in the next brief or "
                f"stop check, or ask <code>/reports {esc(sym)}</code>.")
    if cmd == "/card":
        from .capture import journal_for
        from .card import cmd_card
        jr = journal if journal is not None else journal_for(store, create=False)
        return cmd_card(store, jr, args, today)
    if cmd in ("/day", "/history", "/alertstats"):
        from . import timeline
        from .capture import journal_for
        jr = journal if journal is not None else journal_for(store, create=False)     # imported history counts even if capture is off
        return {"/day": timeline.cmd_day, "/history": timeline.cmd_history, "/alertstats": timeline.cmd_alertstats}[cmd](store, jr, args, today)
    return f"Unknown command {esc(cmd)}."
