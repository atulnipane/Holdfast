"""Stage 7 (v0.7): /day, /history and /alertstats. Read-only views over the ledger, prices.db and journal.db.

Honest about what was known when: stops "in force" come from the daily snapshot of that date when one exists
(captured from the day capture was switched on); for earlier dates the tranche stops are shown and labelled as such.
Nothing here changes stops, alerts or GTTs.
"""
from __future__ import annotations

import bisect
import html
import json
import re
from datetime import date, datetime, timedelta

from . import capture
from .ledger import build_ledgers
from .live import default_stop_factory, inr
from .rules import evaluate

esc = lambda x: html.escape(str(x), quote=False)
PRICE_LOOKBACK = 90              # days back to look for the last close (older than this: "no price on file")
MAX_CHARS = 3800                 # a Telegram message holds 4096; keep a margin
ALERT_KINDS = {"alert": "Intraday alerts", "multiday_alert": "Multi-day drop alerts"}
QUIET_KINDS = {"ack", "help", "usage", "you", "command", "login"}
cr = lambda v: "–" if v is None else f"₹{v / 1e7:,.1f} Cr"
pct = lambda v: "–" if v is None else f"{v:+.1%}"


def fit(lines: list[str], limit: int = MAX_CHARS, tail: str = "…") -> str:
    out, size = [], 0
    for i, ln in enumerate(lines):
        if size + len(ln) + 1 > limit:
            out.append(f"{tail} ({len(lines) - i} more lines; use fewer days or ask the API for everything)")
            break
        out.append(ln)
        size += len(ln) + 1
    return "\n".join(out)


def parse_date(text: str, today: date) -> date | None:
    t = (text or "").strip()
    if t.lower() == "today":
        return today
    if t.lower() == "yesterday":
        return today - timedelta(days=1)
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d-%b-%Y", "%d %B %Y"):
        try:
            return datetime.strptime(t.title() if "%b" in fmt or "%B" in fmt else t, fmt).date()
        except ValueError:
            continue
    return None


def isin_for(store, symbol: str, imap: dict | None = None) -> str:
    imap = imap if imap is not None else store.isin_map()
    if symbol in imap:
        return imap[symbol]
    base = capture._base(symbol)
    return next((v for k, v in imap.items() if capture._base(k) == base), "")


def _is_isin(key: str) -> bool:
    return bool(re.fullmatch(r"IN[A-Z0-9]{10}", key or ""))


def _close_on_or_before(store, isin: str, d: date) -> tuple[str, float] | None:
    if not isin:
        return None
    rows = [r for r in store.price_rows(isin, (d - timedelta(days=PRICE_LOOKBACK)).isoformat()) if r["date"] <= d.isoformat()]
    return (rows[-1]["date"], rows[-1]["close"]) if rows else None


# =====================================================================================
# /day
# =====================================================================================

def day_data(store, journal, d: date) -> dict:
    s = store.settings()
    trades = [t for t in store.trades() if t.trade_date <= d]
    ledgers = build_ledgers(trades, s, store.stops(), default_stop_factory(store, s))
    imap = store.isin_map()
    snaps = {r["isin"]: r for r in journal.snapshots(date=d.isoformat())} if journal else {}
    snap_meta = next(iter(snaps.values()), None)
    positions, booked = [], 0.0
    for lg in sorted(ledgers.values(), key=lambda x: x.symbol):
        isin = lg.key if _is_isin(lg.key) else isin_for(store, lg.symbol, imap)
        px = _close_on_or_before(store, isin, d)
        v = evaluate(lg, s, price=px[1] if px else None)
        booked += v.booked or 0.0
        if not lg.held:
            continue
        snap = snaps.get(isin)
        stale = bool(px) and (d - date.fromisoformat(px[0])).days > 7
        positions.append({
            "symbol": lg.symbol, "isin": isin, "qty": v.qty, "avg": v.avg, "close": px[1] if px else None,
            "price_date": px[0] if px else None, "stale_price": stale or not px,
            "value": v.qty * px[1] if px else None, "cost": v.qty * v.avg,
            "pnl": (px[1] - v.avg) * v.qty if px else None, "pnl_pct": (px[1] / v.avg - 1) if px else None,
            "r": v.current_r, "tranche_stop": v.highest_tranche_stop,
            "stop": snap["thesis"] if snap else None, "stop_source": snap["thesis_source"] if snap else "tranche",
            "gtt": json.loads(snap["gtt_triggers"]) if snap and snap["gtt_triggers"] else None})
    priced = [p for p in positions if p["value"] is not None]
    held = {p["symbol"] for p in positions}
    out = {"date": d.isoformat(), "positions": positions, "booked_to_date": booked,
           "totals": {"count": len(positions), "cost": sum(p["cost"] for p in positions),
                      "value": sum(p["value"] for p in priced), "priced": len(priced),
                      "pnl": sum(p["pnl"] for p in priced)},
           "trades": [{"symbol": t.symbol, "side": t.side, "qty": t.qty, "price": t.price} for t in trades if t.trade_date == d],
           "snapshot": bool(snaps), "snapshot_final": bool(snap_meta and snap_meta.get("final", 1)),
           "snapshot_taken_at": snap_meta.get("taken_at") if snap_meta else None,
           "alerts": [], "messages": {}, "articles": [], "filings": [], "other_filings": 0}
    if journal:
        lo, hi = f"{d.isoformat()}T00:00:00", f"{d.isoformat()}T23:59:59"
        for m in journal.messages(since=lo, until=hi, limit=500):
            if m["kind"] in ALERT_KINDS:
                out["alerts"].append({"kind": m["kind"], "time": m["sent_at"][11:16], "text": m["text"]})
            elif m["kind"] not in QUIET_KINDS:
                out["messages"][m["kind"]] = out["messages"].get(m["kind"], 0) + 1
        out["articles"] = [dict(r) for r in journal.db.execute(
            "SELECT symbol, title, site FROM articles WHERE substr(COALESCE(published, fetched_at),1,10)=? "
            "ORDER BY symbol LIMIT 30", (d.isoformat(),))]
        for f in journal.db.execute("SELECT symbol, cls, subject, category, summary, nse_summary FROM filings "
                                    "WHERE substr(filed_at,1,10)=? AND cls<>'routine' ORDER BY filed_at", (d.isoformat(),)):
            (out["filings"] if f["symbol"] in held else out.setdefault("_other", [])).append(dict(f))
        out["other_filings"] = len(out.pop("_other", []))
    return out


def render_day(data: dict, price_from: str | None = None) -> str:
    d = date.fromisoformat(data["date"])
    t = data["totals"]
    lines = [f"📅 <b>Portfolio on {d.strftime('%a %-d %b %Y')}</b>"]
    if not data["positions"]:
        lines.append("No holdings on that date (per your trade history).")
    else:
        priced_note = "" if t["priced"] == t["count"] else f" · {t['count'] - t['priced']} without a price"
        priced_cost = sum(p["cost"] for p in data["positions"] if p["value"] is not None)
        pnl_pct = t["pnl"] / priced_cost if priced_cost else None
        lines.append(f"{t['count']} holdings · value {inr(t['value'], 0)} · cost {inr(t['cost'], 0)} · "
                     f"unrealised {inr(t['pnl'], 0)} ({pct(pnl_pct)}){priced_note}")
        lines.append(f"Booked profit to date: {inr(data['booked_to_date'], 0)}")
        lines.append("")
        for p in sorted(data["positions"], key=lambda x: -(x["value"] or 0)):
            if p["close"] is None:
                lines.append(f"• <b>{esc(p['symbol'])}</b> {p['qty']:g} @ {inr(p['avg'])}: no price on file")
                continue
            stop = (f"stop {inr(p['stop'])} ({esc(p['stop_source'])})" if p["stop"] is not None
                    else f"tranche stop {inr(p['tranche_stop'])}")
            old = f" ⚠️ price of {p['price_date']}" if p["stale_price"] else ""
            r = "–" if p["r"] is None else f"{p['r']:+.1f}R"
            lines.append(f"• <b>{esc(p['symbol'])}</b> {p['qty']:g} @ {inr(p['avg'])} → {inr(p['close'])} · "
                         f"{inr(p['pnl'], 0)} ({pct(p['pnl_pct'])}) · {r} · {stop}{old}")
    if data["trades"]:
        lines += ["", "🔁 <b>Trades that day</b>"]
        lines += [f"• {'Bought' if x['side'] == 'buy' else 'Sold'} <b>{esc(x['symbol'])}</b> {x['qty']:g} @ {inr(x['price'])}"
                  for x in data["trades"]]
    if data["alerts"]:
        lines += ["", "🔔 <b>Alerts</b>"]
        for a in data["alerts"][:6]:
            body = [ln.strip() for ln in a["text"].split("\n")[1:4] if ln.strip()]
            lines.append(f"• {a['time']} {esc(' · '.join(body)[:160] or a['text'][:120])}")
    if data["filings"] or data["other_filings"]:
        lines += ["", "📢 <b>Filings</b>"]
        for f in data["filings"][:8]:
            lines.append(f"• <b>{esc(f['symbol'])}</b> [{f['cls']}] {esc((f['nse_summary'] or f['summary'] or f['category'])[:110])}")
        if data["other_filings"]:
            lines.append(f"• plus {data['other_filings']} on stocks you did not hold")
    if data["articles"]:
        lines += ["", "📰 <b>News</b>"]
        lines += [f"• <b>{esc(a['symbol'])}</b> {esc((a['title'] or '')[:100])} ({esc(a['site'] or '')})" for a in data["articles"][:6]]
    if data["messages"]:
        lines += ["", "💬 Messages sent: " + ", ".join(f"{k} {n}" for k, n in sorted(data["messages"].items()))]
    notes = []
    if data["snapshot"] and not data.get("snapshot_final", True):
        at = (data.get("snapshot_taken_at") or "")[11:16]
        notes.append(f"Stops are from a provisional snapshot taken at {at}: the 4:15 PM run did not happen that day.")
    if data["positions"] and not data["snapshot"]:
        notes.append("No daily snapshot exists for this date, so stops shown are the tranche stops (initial), not the live thesis stop.")
    if price_from and data["date"] < price_from:
        notes.append(f"Price history starts {price_from}; values before that are missing.")
    if notes:
        lines += ["", "<i>" + " ".join(notes) + "</i>"]
    return fit(lines)


def cmd_day(store, journal, args: list[str], today: date) -> str:
    if not args:
        return "Usage: <code>/day 2024-06-14</code> (also 14-06-2024, 14 Jun 2024, yesterday)"
    d = parse_date(" ".join(args), today)
    if d is None:
        return f"I could not read the date “{esc(' '.join(args))}”. Try <code>/day 2024-06-14</code>."
    if d > today:
        return "That date is in the future."
    start = store.price_stats().get("from")
    return render_day(day_data(store, journal, d), start)


# =====================================================================================
# /history
# =====================================================================================

HIST_KINDS = ("alert", "multiday_alert", "stop_check", "review", "stop_set")
CLS_ICON = {"results": "📊", "call": "🎙", "material": "📢", "ownership": "👥"}


def history_data(store, journal, symbol: str, days: int = 90, today: date | None = None) -> dict:
    today = today or date.today()
    since = (today - timedelta(days=days)).isoformat()
    base = capture._base(symbol)
    ts = capture.trades_for(store, symbol)
    isin = next((t.isin for t in ts if t.isin), "") or isin_for(store, symbol)
    syms = {t.symbol for t in ts} | {symbol.upper(), base}
    ev: list[tuple[str, str, str]] = []

    for t in ts:
        if t.trade_date.isoformat() >= since:
            when = t.exec_time.isoformat(timespec="seconds") if t.exec_time else t.trade_date.isoformat()
            ev.append((when, "🟢" if t.side == "buy" else "🔴",
                       f"{'Bought' if t.side == 'buy' else 'Sold'} {t.qty:g} @ {inr(t.price)}"))
    if isin:
        for r in store.db.execute("SELECT week, close, stop, below, below_count, reviewed FROM weekly_review WHERE isin=?", (isin,)):
            if (r["reviewed"] or "") >= since:
                state = f"below stop ({r['below_count']} close{'s' if r['below_count'] != 1 else ''})" if r["below"] else "above stop"
                ev.append((r["reviewed"], "🗓", f"Weekly review {r['week']}: close {inr(r['close'])} vs stop {inr(r['stop'])}, {state}"))
    if journal:
        for d in journal.decisions():
            if capture._base(d["symbol"]) == base and d["created_at"] >= since:
                ev.append((d["created_at"], "✍️", f"Your reason ({d['kind']}): {d['text']}"))
        snaps = journal.snapshots(isin=isin) if isin else []
        for prev, cur in zip(snaps, snaps[1:]):
            if cur["date"] < since:
                continue
            if cur["thesis"] is not None and prev["thesis"] is not None and abs(cur["thesis"] - prev["thesis"]) > 0.005:
                ev.append((cur["date"], "🎯", f"Thesis stop {inr(prev['thesis'])} → {inr(cur['thesis'])} ({cur['thesis_source']})"))
            if (cur["gtt_triggers"] or "[]") != (prev["gtt_triggers"] or "[]"):
                ev.append((cur["date"], "⚙️", f"GTT trigger(s) {', '.join(inr(x) for x in json.loads(prev['gtt_triggers'] or '[]')) or 'none'} → "
                                              f"{', '.join(inr(x) for x in json.loads(cur['gtt_triggers'] or '[]')) or 'none'}"))
        seen_msgs: set[int] = set()
        for sym in syms:
            for m in journal.messages(symbol=sym, since=since, limit=500):
                if m["kind"] in HIST_KINDS and m["id"] not in seen_msgs:
                    seen_msgs.add(m["id"])
                    line = next((ln for ln in m["text"].split("\n") if base in ln), m["text"].split("\n")[0])
                    ev.append((m["sent_at"], "🔔" if "alert" in m["kind"] else "💬", f"{m['kind'].replace('_', ' ')}: {line.strip()[:140]}"))
        for sym in syms:
            for a in journal.articles(sym, since=since, limit=100):
                ev.append((a["published"] or a["fetched_at"] or since, "📰", f"{(a['title'] or a['url'])[:110]} ({a['site'] or '?'})"))
        results = [r for sym in syms for r in journal.results(sym, limit=8)]
        result_days = {(r["filed_at"] or "")[:10] for r in results}
        for r in results:
            if (r["filed_at"] or "") >= since:
                ev.append((r["filed_at"], "📊", f"Results {r['period_end']}: revenue {cr(r['revenue'])}, EBITDA {cr(r['ebitda'])}, "
                                                f"net profit {cr(r['net_profit'])}, EPS {r['eps'] if r['eps'] is not None else '–'} ({r['basis']})"))
        for sym in syms:
            for f in journal.filings(symbol=sym, since=since, limit=300):
                if f["cls"] == "routine" or (f["cls"] == "results" and (f["filed_at"] or "")[:10] in result_days):
                    continue
                ev.append((f["filed_at"], CLS_ICON.get(f["cls"], "📢"),
                           f"[{f['cls']}] {(f['nse_summary'] or f['summary'] or f['category'] or '')[:120]}"))
            for a in journal.corporate_actions(sym):
                if a["ex_date"] >= since and a["ex_date"] <= today.isoformat() and a["kind"] != "agm":
                    ev.append((a["ex_date"], "🧾", f"Ex-date: {a['subject'][:100]}"))
            for o in journal.ownership(sym, since=since):
                if o["flag"]:
                    after = f" (holding now {o['pct_after']:.2f}%)" if o["pct_after"] is not None else ""
                    ev.append((o["filed_at"], "⚠️", f"{o['flag'].replace('_', ' ')}: {o['person'] or ''} {o['action'] or ''}{after}".replace("  ", " ")))
    ev = sorted({(w or since, i, t) for w, i, t in ev}, key=lambda e: e[0], reverse=True)
    return {"symbol": symbol.upper(), "isin": isin, "days": days, "since": since, "events": [{"when": w, "icon": i, "text": t} for w, i, t in ev],
            "has_trades": bool(ts)}


def render_history(data: dict, limit_lines: int = 45) -> str:
    sym = esc(data["symbol"])
    if not data["events"]:
        extra = "" if data["has_trades"] else " (I have no trades for this symbol either; check the symbol)"
        return f"🕘 <b>{sym}</b>: nothing in the last {data['days']} days{extra}."
    lines = [f"🕘 <b>{sym}: last {data['days']} days</b> · {len(data['events'])} events (newest first)"]
    for e in data["events"][:limit_lines]:
        lines.append(f"{e['when'][:10]} {e['icon']} {esc(e['text'])}")
    if len(data["events"]) > limit_lines:
        lines.append(f"… {len(data['events']) - limit_lines} older events (use a shorter period)")
    return fit(lines)


def cmd_history(store, journal, args: list[str], today: date) -> str:
    if not args:
        return "Usage: <code>/history ASIANPAINT</code> or <code>/history ASIANPAINT 30</code> (days, default 90)"
    days = 90
    if len(args) > 1:
        try:
            days = max(1, min(int(args[1]), 1000))
        except ValueError:
            return "Days must be a number, for example <code>/history ASIANPAINT 30</code>."
    return render_history(history_data(store, journal, args[0], days, today))


# =====================================================================================
# /alertstats
# =====================================================================================

HORIZONS = (1, 5, 20)
FALL_FURTHER = -0.02      # useful if the price fell a further 2% within 5 trading days
NOISE_RATIO = 0.60        # suggest a threshold review when this share of alerts were noise
MIN_FOR_SUGGESTION = 10


def alert_stats_data(store, journal, days: int = 90, today: date | None = None) -> dict:
    today = today or date.today()
    since = (today - timedelta(days=days)).isoformat()
    imap = store.isin_map()
    sells: dict[str, list[str]] = {}
    for t in store.trades():
        if t.side == "sell":
            sells.setdefault(capture._base(t.symbol), []).append(t.trade_date.isoformat())
    series: dict[str, tuple[list[str], list[float]]] = {}
    rows, skipped = [], 0
    for kind in ALERT_KINDS:
        for m in journal.messages(kind=kind, since=since, limit=5000):
            for sym in json.loads(m["symbols"] or "[]"):
                isin = isin_for(store, sym, imap)
                if isin and isin not in series:
                    pr = store.price_rows(isin, (today - timedelta(days=days + 15)).isoformat())
                    series[isin] = ([r["date"] for r in pr], [r["close"] for r in pr])
                dates, closes = series.get(isin, ([], []))
                a_day = m["sent_at"][:10]
                i = bisect.bisect_right(dates, a_day) - 1
                if i < 0 or not closes[i]:
                    skipped += 1
                    continue
                base_px = closes[i]
                after = {h: (closes[i + h] / base_px - 1 if i + h < len(closes) else None) for h in HORIZONS}
                limit_day = dates[i + 5] if i + 5 < len(dates) else (date.fromisoformat(a_day) + timedelta(days=7)).isoformat()
                acted = any(a_day <= sd <= limit_day for sd in sells.get(capture._base(sym), []))
                if after[5] is None and not acted:
                    verdict = "pending"
                elif acted or (after[5] is not None and after[5] <= FALL_FURTHER):
                    verdict = "useful"
                elif after[5] is not None and after[5] >= 0:
                    verdict = "noise"
                else:
                    verdict = "neutral"
                rows.append({"kind": kind, "date": a_day, "symbol": sym, "base": base_px, "after": after, "acted": acted, "verdict": verdict})
    kinds = {}
    for k, label in ALERT_KINDS.items():
        rs = [r for r in rows if r["kind"] == k]
        done = [r for r in rs if r["verdict"] != "pending"]
        avg = {h: (sum(r["after"][h] for r in rs if r["after"][h] is not None) / n if (n := sum(1 for r in rs if r["after"][h] is not None)) else None)
               for h in HORIZONS}
        kinds[k] = {"label": label, "total": len(rs), "pending": len(rs) - len(done), "assessed": len(done),
                    "acted": sum(r["acted"] for r in done), "useful": sum(r["verdict"] == "useful" for r in done),
                    "noise": sum(r["verdict"] == "noise" for r in done), "avg": avg}
        n, noise = len(done), kinds[k]["noise"]
        if n >= MIN_FOR_SUGGESTION and noise / n >= NOISE_RATIO:
            kinds[k]["suggestion"] = (f"{noise / n:.0%} of {label.lower()} were followed by a recovery within 5 trading days and you acted on "
                                      f"{kinds[k]['acted']} of {n}: consider a higher threshold or a longer confirmation window.")
        elif n < MIN_FOR_SUGGESTION and rs:
            kinds[k]["suggestion"] = f"Only {n} assessed alert{'s' if n != 1 else ''}: too few to suggest a threshold change (need {MIN_FOR_SUGGESTION})."
    return {"days": days, "since": since, "kinds": kinds, "alerts": rows, "skipped_no_price": skipped}


def render_alert_stats(data: dict) -> str:
    total = sum(k["total"] for k in data["kinds"].values())
    if not total:
        return (f"🔔 No alerts found in the log for the last {data['days']} days. If your history is not in the journal yet, import it: "
                "<code>import-telegram FILE</code> (Telegram Desktop → export chat history).")
    lines = [f"🔔 <b>Alert effectiveness</b> · last {data['days']} days · {total} alert mentions"]
    for k in data["kinds"].values():
        if not k["total"]:
            continue
        a = k["avg"]
        lines += ["", f"<b>{esc(k['label'])}</b>: {k['total']} ({k['pending']} too recent to judge)",
                  f"• You acted on {k['acted']} · useful {k['useful']} · noise {k['noise']} (of {k['assessed']} assessed)",
                  f"• Average move after: 1 day {pct(a[1])} · 5 days {pct(a[5])} · 20 days {pct(a[20])}"]
        if k.get("suggestion"):
            lines.append(f"💡 {esc(k['suggestion'])}")
    if data["skipped_no_price"]:
        lines.append(f"\n{data['skipped_no_price']} mentions skipped (no price history for the stock).")
    lines += ["", "<i>Useful = you sold within 5 trading days, or the price fell a further 2%+. Noise = it recovered or held, and you did "
                  "not act. Prices are daily closes; an alert is measured from the close of its day.</i>"]
    return fit(lines)


def cmd_alertstats(store, journal, args: list[str], today: date) -> str:
    days = 90
    if args:
        try:
            days = max(5, min(int(args[0]), 1000))
        except ValueError:
            return "Days must be a number, for example <code>/alertstats 60</code>."
    if journal is None:
        return "No journal yet: nothing has been captured or imported."
    return render_alert_stats(alert_stats_data(store, journal, days, today))
