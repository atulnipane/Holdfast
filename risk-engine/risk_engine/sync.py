"""Daily sync with Kite and NSE, plus the read-only comparison of each final stop with your actual GTTs."""
from __future__ import annotations

import html
import math
from datetime import date, datetime, timedelta

from .bhavcopy import fetch_range
from .kite import KiteClient
from .ledger import build_ledgers
from .models import Trade
from .rules import evaluate, heat
from .journal import ist_now
from .store import Store

TICK = 0.05


def floor_tick(p: float, tick: float = TICK) -> float:
    return math.floor(p / tick + 1e-9) * tick


# ---------- turning Kite data into our rows ----------

def live_rows(holdings: list[dict], now: str) -> list[dict]:
    rows = []
    for h in holdings:
        if not h.get("isin"):
            continue
        rows.append({"isin": h["isin"], "symbol": h.get("tradingsymbol", ""), "price": h.get("last_price"),
                     "close": h.get("close_price"), "kite_qty": (h.get("quantity") or 0) + (h.get("t1_quantity") or 0),
                     "kite_avg": h.get("average_price"), "updated": now})
    return rows


def api_trades(raw: list[dict], imap: dict[str, str]) -> list[Trade]:
    """Today's delivery (CNC) equity trades from Kite, in the same shape as tradebook rows."""
    out = []
    for i, t in enumerate(raw):
        if (t.get("product") or "").upper() != "CNC" or (t.get("exchange") or "").upper() not in ("NSE", "BSE"):
            continue
        side = (t.get("transaction_type") or "").lower()
        if side not in ("buy", "sell"):
            continue
        ts = t.get("fill_timestamp") or t.get("exchange_timestamp") or t.get("order_timestamp")
        try:
            when = datetime.fromisoformat(str(ts).replace(" ", "T")) if ts else datetime.now()
        except ValueError:
            when = datetime.now()
        sym = t.get("tradingsymbol", "")
        out.append(Trade(symbol=sym, isin=imap.get(sym, ""), trade_date=when.date(), side=side, qty=float(t.get("quantity") or 0),
                         price=float(t.get("average_price") or 0), exchange=t.get("exchange", ""), segment="EQ",
                         trade_id=str(t.get("trade_id") or ""), order_id=str(t.get("order_id") or ""), exec_time=when, seq=100000 + i))
    return [t for t in out if t.qty > 0 and t.price > 0]


def gtt_rows(raw: list[dict], imap: dict[str, str], prices: dict[str, float], now: str) -> list[dict]:
    """Active sell GTTs, with the trigger that acts as a stop (below the price). A single trigger above
    the price is a profit target, not a stop; for a two-leg GTT the lower trigger is the stop."""
    rows = []
    for g in raw:
        c = g.get("condition") or {}
        sym = c.get("tradingsymbol", "")
        sells = [o for o in g.get("orders") or [] if (o.get("transaction_type") or "").upper() == "SELL"]
        if not sells:
            continue
        trig = sorted(float(x) for x in c.get("trigger_values") or [])
        isin = imap.get(sym, "")
        ref = prices.get(isin) or c.get("last_price")
        if g.get("type") == "two-leg" and trig:
            stop = trig[0]
        elif trig and (ref is None or trig[0] < ref):
            stop = trig[0]
        else:
            stop = None
        rows.append({"gtt_id": str(g.get("id")), "symbol": sym, "isin": isin, "type": g.get("type", ""),
                     "status": g.get("status", ""), "triggers": ",".join(f"{x:g}" for x in trig),
                     "sell_qty": max(float(o.get("quantity") or 0) for o in sells), "stop_trigger": stop, "updated": now})
    return rows


# ---------- evaluating every position with live inputs ----------

def evaluate_all(store: Store, today: date | None = None, review: bool = False):
    """Every position with live inputs, under the Stage 2.X rules (see live.py)."""
    from .live import evaluate_positions
    return evaluate_positions(store, today, review)


def gtt_spec(v, s) -> dict:
    """A GTT at the thesis stop itself (pre-2.X behaviour; the live advice now uses live.disaster_spec)."""
    trigger = floor_tick(v.final)
    limit = floor_tick(trigger * (1 - s.limit_buffer))
    return {"trigger": trigger, "limit": limit, "qty": v.qty}


def recommend(v, gtts: list[dict], s=None) -> tuple[str, str]:
    """What to do with the GTTs for this position. Read-only advice; nothing is changed."""
    from .models import Settings
    s = s or Settings()
    stop_gtts = [g for g in gtts if g["stop_trigger"] is not None]
    if v.qty <= 0:
        return ("delete", f"Position closed: delete {len(gtts)} leftover GTT(s)") if gtts else ("none", "")
    spec = gtt_spec(v, s)
    target = spec["trigger"]
    set_line = f"set one GTT: sell {spec['qty']:g}, trigger ₹{spec['trigger']:,.2f}, limit ₹{spec['limit']:,.2f}"
    if not stop_gtts:
        return "create", f"No stop GTT: {set_line}"
    cur = max(g["stop_trigger"] for g in stop_gtts)
    covered = sum(g["sell_qty"] for g in stop_gtts)
    notes = []
    if len(stop_gtts) > 1:
        notes.append(f"consolidate {len(stop_gtts)} GTTs into one")
    if abs(covered - v.qty) > 1e-9:
        notes.append(f"quantity {covered:g} → {v.qty:g}")
    if target > cur + TICK / 2:
        notes.append(f"raise trigger ₹{cur:,.2f} → ₹{target:,.2f}")
    if not notes:
        return "ok", f"GTT ₹{cur:,.2f} for {covered:g} is correct"
    cap = lambda x: x[:1].upper() + x[1:]
    return "change", f"{cap('; '.join(notes))}. {cap(set_line)}"


def reconcile(store: Store, evaluated, holdings_isins: dict[str, dict], traded_today: set[str]) -> list[str]:
    issues = []
    seen = set()
    for e in evaluated:
        lg, v = e["ledger"], e["view"]
        seen.add(lg.key)
        lv = holdings_isins.get(lg.key)
        if lg.symbol in traded_today or lg.key in traded_today:
            continue  # holdings lag today's trades; check again tomorrow
        kq = lv["kite_qty"] if lv else 0
        if abs(kq - v.qty) > 1e-9:
            issues.append(f"{lg.symbol}: engine holds {v.qty:g}, Kite shows {kq:g}")
    for isin, lv in holdings_isins.items():
        if isin not in seen and lv["kite_qty"]:
            issues.append(f"{lv['symbol']}: in Kite ({lv['kite_qty']:g}) but not in the tradebook. Import older history")
    return issues


# ---------- the daily sync ----------

def run_sync(store: Store, client: KiteClient, today: date | None = None, fetch_prices: bool = True,
             log=lambda *_: None, force_review: bool = False, journal=None, filings_journal=None,
             sent: bool = True) -> dict:
    """`journal`: pass a Journal to capture (daily snapshot, reason prompts, the message log). Capture can never
    break the stop check: any failure there is reported as a note in the message and the check carries on.
    `sent=False`: the message is not going to Telegram (`sync` run from the Mac), so it is not logged as sent and
    the one-time reasons note is not used up (DF-1, found 19 Nov)."""
    today = today or date.today()
    now = datetime.now().isoformat(timespec="seconds")
    summary = {"ok": True, "as_of": now, "steps": {}, "issues": [], "positions": []}

    holdings = client.holdings()
    for h in holdings:
        store.set_isin(h.get("tradingsymbol", ""), h.get("isin", ""))
    lrows = live_rows(holdings, now)
    store.replace_live(lrows)
    imap = store.isin_map()
    summary["steps"]["holdings"] = len(lrows)

    raw_trades = client.trades()
    todays = api_trades(raw_trades, imap)
    summary["steps"]["trades_today"] = len(todays)
    summary["steps"]["trades_new"] = store.add_trades(todays, source="api")
    traded_today = {t.symbol for t in todays} | {t.isin for t in todays if t.isin}

    prices = {r["isin"]: r["price"] for r in lrows if r["price"]}
    grows = gtt_rows(client.gtts(), imap, prices, now)
    store.replace_gtts(grows)
    summary["steps"]["gtts"] = len(grows)

    if fetch_prices:
        have = store.price_dates()
        last = max(have) if have else None
        start = (date.fromisoformat(last) + timedelta(days=1)) if last else today - timedelta(days=14)
        start = max(start, today - timedelta(days=14))
        got = []
        fetch_range(start, today - timedelta(days=1), have, log=log,
                    on_day=lambda d, rows: (store.add_price_day(d.isoformat(), rows), got.append(d)))
        summary["steps"]["price_days"] = len(got)
        if store.settings().sector_enabled:                              # v0.8: NSE index closes, same days
            try:
                from . import sector
                summary["steps"]["index_days"] = sector.fetch_range(store, start, today - timedelta(days=1), log=log)
            except Exception as e:                                       # never breaks the stop check
                summary["issues"].append(f"Index closes not downloaded: {type(e).__name__}")
        if not have and not got:
            summary["issues"].append("No NSE price history yet: run a backfill so the ladder knows past peaks")

    from .live import disaster_spec, gtt_advice, new_buys, remember, sell_today, weekly_review
    is_review = today.weekday() == 4 or force_review
    s, evaluated = evaluate_all(store, today, review=is_review)
    summary["issues"] += reconcile(store, evaluated, {r["isin"]: r for r in lrows}, traded_today)
    if is_review:
        summary["review"] = weekly_review(store, evaluated, today, record=True)
    remember(store, evaluated)
    summary["sell_today"] = sell_today(store, evaluated, s)
    summary["new_buys"] = [{**b, "date": b["date"].isoformat()} for b in new_buys(evaluated, today)]
    for e in sorted(evaluated, key=lambda x: x["view"].symbol):
        v = e["view"]
        action, text = gtt_advice(v, e["gtts"], s)
        if v.qty <= 0 and action == "none":
            continue
        summary["positions"].append({
            "symbol": v.symbol, "isin": v.key, "qty": v.qty, "avg": v.avg, "price": v.price, "current_r": v.current_r,
            "thesis": v.final, "final": v.final, "source": v.source, "breakeven": v.breakeven_held,
            "breakeven_status": v.breakeven_status, "locked_r": v.locked_r, "risk_pct": v.risk_pct, "checks": v.checks,
            "action": action, "advice": text, "sources": e["sources"],
            "gtt_triggers": [g["stop_trigger"] for g in e["gtts"] if g["stop_trigger"] is not None],
            "gtt": disaster_spec(v, s)})
    total, pct = heat([e["view"] for e in evaluated], s)
    summary["heat"] = {"rupees": total, "pct": pct, "cap": s.heat_cap}
    if journal is not None:
        from . import capture
        failed = capture.failure_folder(store.path)
        taken = capture.now_ist()
        try:
            summary["steps"]["snapshots"] = capture.record_snapshots(journal, summary, today, s.snapshot_cutoff, taken)
        except Exception as e:                              # capture must never break the stop check
            h, m = (int(x) for x in s.snapshot_cutoff.split(":"))
            capture.save_failure(failed, "snapshot", {"kind": "snapshot", "rows": capture.snapshot_rows(summary, today),
                                                      "taken_at": taken.isoformat(timespec="seconds"),
                                                      "final": (taken.hour, taken.minute) >= (h, m)}, e)
            summary["issues"].append(capture.problem("snapshot", e, today))
        try:
            summary["why_prompts"] = capture.reason_prompts(store, journal, today, summary["positions"], sent=sent)
        except Exception as e:
            summary["issues"].append(capture.problem("reason prompts", e, today))
    if filings_journal is not None:                         # 6B: filings today (never breaks the stop check either)
        try:
            from .delivery import filings_section
            summary["filings_lines"] = filings_section(store, filings_journal)
        except Exception as e:
            from . import capture
            summary["issues"].append(capture.problem("filings section", e, today))
    summary["message"] = telegram_message(summary, today, s)
    if journal is not None and sent:
        try:
            capture.log_message(journal, summary["message"], workflow="stop_check", kind="stop_check",
                                known=capture.known_symbols(store, journal=journal), dedupe_minutes=s.dedupe_minutes)
        except Exception as e:                              # the message is already built: add the note to it
            capture.save_failure(capture.failure_folder(store.path), "stop-check message",
                                 {"kind": "message", "text": summary["message"], "workflow": "stop_check",
                                  "msg_kind": "stop_check", "sent_at": ist_now().isoformat(timespec="seconds")}, e)
            note = capture.problem("stop-check message not logged", e, today)
            summary["issues"].append(note)
            summary["message"] += f"\n\n⚠️ {html.escape(note, quote=False)}"
    store.log_sync(True, {k: v for k, v in summary.items() if k not in ("message", "why_prompts", "filings_lines")})
    return summary


def telegram_message(summary: dict, today: date, s=None) -> str:
    """Daily: only what needs attention (sales, GTT changes, new buys, checks). Friday: plus the weekly review."""
    from .live import inr, review_text
    esc = lambda x: html.escape(str(x), quote=False)
    lines = [f"🛡 <b>Stop check</b> · {today.strftime('%-d %b %Y')}"]
    if summary.get("sell_today"):
        lines += ["", "🔴 <b>Sell today</b> (two weekly closes below the thesis stop)"]
        lines += [f"• <b>{esc(x['symbol'])}</b>: sell {x['qty']:g} · closed {inr(x['close'])} ≤ stop {inr(x['stop'])} ({x['week']})"
                  for x in summary["sell_today"]]
    todo = [p for p in summary["positions"] if p["action"] in ("change", "create", "delete")]
    if todo:
        lines += ["", "⚙️ <b>GTT changes</b>"]
        for p in todo:
            lines.append(f"• <b>{esc(p['symbol'])}</b>: {esc(p['advice'])}")
    if summary.get("new_buys"):
        lines += ["", "🆕 <b>New buys without a chart stop</b>"]
        for b in summary["new_buys"]:
            lines.append(f"• <b>{esc(b['symbol'])}</b> {b['qty']:g} @ {inr(b['price'])}: default stop {inr(b['stop'])} "
                         f"({esc(b['how'])}). Reply <code>/stop {esc(b['symbol'])} PRICE</code> to set yours")
    if summary.get("review") is not None and s is not None:
        lines += ["", review_text(summary["review"], s, today)]
    if summary.get("filings_lines"):
        lines += summary["filings_lines"]
    if summary.get("why_prompts"):
        lines += ["", "✍️ <b>Your reasons</b> (so a later review knows why)"] + summary["why_prompts"]
    h = summary.get("heat", {})
    if not todo and not summary.get("sell_today") and not summary.get("new_buys") and summary.get("review") is None:
        lines += ["", f"✅ All {len(summary['positions'])} GTTs correct. Nothing to do."]
    lines += ["", f"Heat {h.get('pct', 0):.2%} of capital (cap {h.get('cap', 0):.0%})"]
    if summary["issues"]:
        lines += ["", "⚠️ <b>Check</b>"] + [f"• {esc(i)}" for i in summary["issues"]]
    lines += ["", "<i>Thesis stops are checked weekly; GTTs sit 1R lower as disaster stops. Nothing was changed in your account.</i>"]
    return "\n".join(lines)
