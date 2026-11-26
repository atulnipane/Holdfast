"""v0.8 monthly report card (`/card [month]`, and the first Saturday of each month: decision C6).

Sections (spec section 7 and answers V8-10…V8-12, 20 Nov 2026):
- Results in R: every sale in the month, matched first-in, first-out against its buys and their stops.
- Stops that saved or cost money: each sale on the stop rule, against the price 20 trading days later.
- Discipline after stop conditions (v0.10.1 wording, was "Discipline on Monday sales"): each stop condition reported on a
  Friday (2 weekly closes below the thesis stop) — sold on the next trading day (on time), later (late) or not (open).
  Sales without a stop condition or a stop are listed as discretionary. Informational: a record of your own decisions.
- Heat: from the daily snapshots in the month.
- Alert effectiveness: the month's alerts (the /alertstats rules).
- Trades with and without a reason.
- How holdings reacted to their results: 1 and 5 trading days after each result, next to the Nifty 50 and the
  sector index (when set), with the result's year-on-year change.
The card is stored as an analysis (kind 'card', symbol 'PORTFOLIO'), so `/full_A…` sends the whole card as a file.
No AI is involved.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

from . import capture, sector
from .live import default_stop_factory, inr

esc = lambda x: html.escape(str(x), quote=False)
SAVED_DAYS = 20                 # V8-10: the stop sale is judged 20 trading days later (the /alertstats window)
STOP_TOLERANCE = 0.005          # a sale at or below the stop (+0.5%) counts as a stop sale
SIGNAL_WINDOW = 14              # a sale within 14 days of a sell signal counts as a sale on the rule
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
pct = sector.pct


def month_bounds(m: str) -> tuple[date, date]:
    y, mo = (int(x) for x in m.split("-"))
    start = date(y, mo, 1)
    end = (date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1))
    return start, end


def parse_month(args: list[str], today: date) -> tuple[str | None, str | None]:
    """(YYYY-MM, error). No argument: last month. 'this': this month so far. '2026-11', 'nov', 'nov 2026'."""
    if not args:
        first = today.replace(day=1) - timedelta(days=1)
        return f"{first.year}-{first.month:02d}", None
    a = args[0].lower()
    if a in ("this", "now", "current"):
        return f"{today.year}-{today.month:02d}", None
    try:
        if len(a) == 7 and a[4] == "-":
            month_bounds(a)
            return a, None
        mo = MONTHS[a[:3]]
        y = int(args[1]) if len(args) > 1 else (today.year if mo <= today.month else today.year - 1)
        return f"{y}-{mo:02d}", None
    except (KeyError, ValueError, IndexError):
        return None, "Usage: <code>/card</code> (last month), <code>/card this</code>, <code>/card 2026-11</code> or <code>/card nov</code>"


# ---------------- sales, matched first-in, first-out (the ledger's own rule) ----------------

def sale_events(store) -> list[dict]:
    s = store.settings()
    own, default = store.stops(), default_stop_factory(store, s)
    lots: dict[str, list[dict]] = {}
    out = []
    for t in sorted(store.trades(), key=lambda x: x.sort_key):
        if t.side == "buy":
            stop = own.get(t.trade_id) if t.trade_id else None
            if stop is None:
                stop = default(t)[0]
            lots.setdefault(t.key, []).append({"price": t.price, "stop": stop, "left": t.qty, "date": t.trade_date})
            continue
        left, cost, risk, matched, stops = t.qty, 0.0, 0.0, 0.0, []
        for lot in lots.get(t.key, []):
            if left <= 1e-9:
                break
            take = min(lot["left"], left)
            if take <= 0:
                continue
            lot["left"] -= take
            left -= take
            matched += take
            cost += take * lot["price"]
            risk += take * max(lot["price"] - lot["stop"], 0)
            stops.append(lot["stop"])
        if matched <= 0:
            continue
        pnl = matched * t.price - cost
        out.append({"date": t.trade_date, "symbol": t.symbol, "isin": t.isin, "key": t.key, "qty": matched, "price": t.price,
                    "avg_buy": cost / matched, "pnl": pnl, "risk": risk, "r": (pnl / risk) if risk > 0 else None,
                    "stop": max(stops) if stops else None})
    return out


def _signals(store, isin: str) -> list[dict]:
    s = store.settings()
    return [dict(r) for r in store.db.execute(
        "SELECT * FROM weekly_review WHERE isin=? AND below_count>=? ORDER BY reviewed", (isin, s.exit_closes))]


def classify(store, sale: dict) -> str:
    """'rule' (sold within 14 days after a Friday sell signal), 'stop' (at or below the stop), or 'discretionary'."""
    for sig in _signals(store, sale["isin"]):
        rd = date.fromisoformat(sig["reviewed"])
        if rd <= sale["date"] <= rd + timedelta(days=SIGNAL_WINDOW):
            return "rule"
    if sale["stop"] and sale["price"] <= sale["stop"] * (1 + STOP_TOLERANCE):
        return "stop"
    return "discretionary"


def saved_or_cost(store, sale: dict) -> dict:
    """Positive `saved`: the price fell after the stop sale (money saved); negative: it recovered (money cost)."""
    series = sector.stock_series(store, sale["isin"], (sale["date"] - timedelta(days=5)).isoformat())
    later, day = sector.after(series, sale["date"].isoformat(), SAVED_DAYS)
    note = f"after {SAVED_DAYS} trading days"
    if later is None:                                   # not 20 trading days yet: the move so far
        ds, cs = series
        last = sector.close_on(series, "9999-12-31")
        base = sector.close_on(series, sale["date"].isoformat())
        n = sum(1 for d in ds if d > sale["date"].isoformat())
        if not last or not base or n == 0:
            return {"saved": None, "saved_r": None, "note": "no price after the sale yet"}
        later_px, note = last[1], f"so far ({n} of {SAVED_DAYS} trading days)"
    else:
        base = sector.close_on(series, sale["date"].isoformat())
        later_px = base[1] * (1 + later)
    saved = (sale["price"] - later_px) * sale["qty"]
    return {"saved": saved, "saved_r": (saved / sale["risk"]) if sale["risk"] else None, "later": later_px, "note": note}


def discipline(store, start: date, end: date, sales: list[dict]) -> list[dict]:
    """Each sell signal reviewed in the month: on time (sold the next trading day), late, or open."""
    s = store.settings()
    out = []
    for r in store.db.execute("SELECT * FROM weekly_review WHERE below_count>=? AND reviewed BETWEEN ? AND ? ORDER BY reviewed",
                              (s.exit_closes, start.isoformat(), end.isoformat())):
        r = dict(r)
        rd = date.fromisoformat(r["reviewed"])
        ds, _ = sector.stock_series(store, r["isin"], r["reviewed"])
        nxt = next((d for d in ds if d > r["reviewed"]), None) or (rd + timedelta(days=3 if rd.weekday() == 4 else 1)).isoformat()
        sold = next((x for x in sales if x["isin"] == r["isin"] and x["date"] > rd), None)
        if sold and sold["date"].isoformat() <= nxt:
            status, detail = "on time", f"sold {sold['date'].strftime('%-d %b')}"
        elif sold:
            late = sum(1 for d in ds if nxt < d <= sold["date"].isoformat())
            status, detail = "late", f"sold {sold['date'].strftime('%-d %b')} ({late} trading day{'s' if late != 1 else ''} late)"
        else:
            status, detail = "open", "not sold yet"
        out.append({"symbol": r["symbol"], "signal": r["reviewed"], "close": r["close"], "stop": r["stop"],
                    "status": status, "detail": detail})
    return out


def heat_stats(journal, start: date, end: date, cap: float) -> dict | None:
    if journal is None:
        return None
    rows = journal.db.execute("SELECT date, MAX(heat_pct) h FROM snapshots WHERE date BETWEEN ? AND ? GROUP BY date ORDER BY date",
                              (start.isoformat(), end.isoformat())).fetchall()
    hs = [r["h"] for r in rows if r["h"] is not None]
    if not hs:
        return None
    return {"days": len(hs), "first": rows[0]["date"], "min": min(hs), "max": max(hs), "avg": sum(hs) / len(hs),
            "over_cap": sum(1 for h in hs if h > cap)}


def alert_summary(store, journal, start: date, end: date) -> dict | None:
    if journal is None:
        return None
    from .timeline import ALERT_KINDS, alert_stats_data
    data = alert_stats_data(store, journal, (end - start).days + 1, end)
    rows = [r for r in data["alerts"] if start.isoformat() <= r["date"] <= end.isoformat()]
    if not rows:
        return {"total": 0}
    by = lambda v: sum(1 for r in rows if r["verdict"] == v)
    return {"total": len(rows), "acted": sum(r["acted"] for r in rows), "useful": by("useful"), "noise": by("noise"),
            "pending": by("pending"), "kinds": {ALERT_KINDS[k]: sum(1 for r in rows if r["kind"] == k) for k in ALERT_KINDS}}


def reasons(store, journal, start: date, end: date) -> dict | None:
    if journal is None:
        return None
    os_ = capture.with_refs(journal, capture.orders(store.trades()))
    done = capture.explained_refs(journal, os_)
    month = [o for o in os_ if start <= o["first_date"] <= end]
    return {"orders": len(month), "with": sum(1 for o in month if o["ref"] in done),
            "without": [o for o in month if o["ref"] not in done]}


def reactions(store, journal, start: date, end: date, symbols: set[str]) -> list[dict]:
    """Results filed in the month: the stock 1 and 5 trading days later, next to the Nifty 50 and its sector index."""
    if journal is None:
        return []
    from .delivery import change, year_ago
    imap = store.isin_map()
    out, seen = [], set()
    for r in journal.db.execute("SELECT * FROM results WHERE filed_at BETWEEN ? AND ? ORDER BY filed_at, basis='consolidated' DESC",
                                (start.isoformat(), end.isoformat() + "T23:59:59")):
        r = dict(r)
        if r["symbol"] not in symbols or (r["symbol"], r["period_end"]) in seen:
            continue
        seen.add((r["symbol"], r["period_end"]))
        isin = r.get("isin") or imap.get(r["symbol"])
        day = r["filed_at"][:10]
        since = (date.fromisoformat(day) - timedelta(days=10)).isoformat()
        stock = sector.stock_series(store, isin, since) if isin else ([], [])
        nifty = sector.index_series(store, sector.NIFTY50, since)
        sec_name = sector.sector_of(journal, r["symbol"])
        sec = sector.index_series(store, sec_name, since) if sec_name else ([], [])
        ya = year_ago(journal, r)
        out.append({"symbol": r["symbol"], "period_end": r["period_end"], "filed": day, "sector_name": sec_name,
                    "rev_yoy": change(r.get("revenue"), ya.get("revenue")) if ya else None,
                    "pat_yoy": change(r.get("net_profit"), ya.get("net_profit")) if ya else None,
                    **{f"{k}_{n}": sector.after(series, day, n)[0] for k, series in (("stock", stock), ("nifty", nifty), ("sector", sec))
                       for n in (1, 5)}})
    return out


def card_data(store, journal, month: str, today: date) -> dict:
    start, end = month_bounds(month)
    s = store.settings()
    sales_all = sale_events(store)
    sales = [x for x in sales_all if start <= x["date"] <= end]
    for x in sales:
        x["kind"] = classify(store, x)
        if x["kind"] in ("rule", "stop"):
            x.update(saved_or_cost(store, x))
    rs = [x["r"] for x in sales if x["r"] is not None]
    wins = [r for r in rs if r > 0]
    from .delivery import universe
    syms = set(universe(store, journal)[0]) if journal is not None else set()
    syms |= {capture._base(x["symbol"]) for x in sales}
    return {"month": month, "start": start, "end": min(end, today), "partial": end > today, "sales": sales,
            "total_r": sum(rs) if rs else None, "pnl": sum(x["pnl"] for x in sales), "wins": len(wins), "losses": len(rs) - len(wins),
            "avg_win": (sum(wins) / len(wins)) if wins else None,
            "avg_loss": (sum(r for r in rs if r <= 0) / (len(rs) - len(wins))) if len(rs) > len(wins) else None,
            "discipline": discipline(store, start, end, sales_all),
            "heat": heat_stats(journal, start, end, s.heat_cap), "cap": s.heat_cap,
            "alerts": alert_summary(store, journal, start, end), "reasons": reasons(store, journal, start, end),
            "reactions": reactions(store, journal, start, end, syms)}


# ---------------- rendering: key numbers for Telegram, the full card as Markdown ----------------

def _r(v) -> str:
    return "–" if v is None else f"{v:+.2f}R"


def render_markdown(d: dict) -> str:
    title = f"Report card · {date.fromisoformat(d['month'] + '-01').strftime('%B %Y')}" + (" (so far)" if d["partial"] else "")
    md = [f"# {title}", "", "## Results in R"]
    if d["sales"]:
        md += [f"{len(d['sales'])} sale(s): total {_r(d['total_r'])}, {inr(d['pnl'])}; {d['wins']} won, {d['losses']} lost; "
               f"average win {_r(d['avg_win'])}, average loss {_r(d['avg_loss'])}.", "",
               "| Date | Stock | Qty | Sold at | Avg buy | ₹ | R | Kind |", "|---|---|---|---|---|---|---|---|"]
        md += [f"| {x['date']} | {x['symbol']} | {x['qty']:g} | {inr(x['price'])} | {inr(x['avg_buy'])} | {inr(x['pnl'])} | "
               f"{_r(x['r'])} | {x['kind']} |" for x in d["sales"]]
    else:
        md.append("No sales this month.")
    md += ["", "## Stops that saved or cost money", f"_Each sale on the stop rule, against the price {SAVED_DAYS} trading days later._", ""]
    stops = [x for x in d["sales"] if x["kind"] in ("rule", "stop")]
    md += [f"- {x['symbol']} sold {x['date']} at {inr(x['price'])}: "
           + ("no price after the sale yet" if x.get("saved") is None else
              f"{'saved' if x['saved'] >= 0 else 'cost'} {inr(abs(x['saved']))} ({_r(x['saved_r'])}), {x['note']}")
           for x in stops] or ["No stop sales this month."]
    md += ["", "## Discipline after stop conditions", "_Each stop condition reported on a Friday (closes below the thesis stop): sold the next trading day?_", ""]
    md += [f"- {x['symbol']}: stop condition {x['signal']} (close {inr(x['close'])} vs stop {inr(x['stop'])}): **{x['status']}**, {x['detail']}"
           for x in d["discipline"]] or ["No stop conditions this month (weekly reviews are recorded from 16 Nov 2026)."]
    disc = [x for x in d["sales"] if x["kind"] == "discretionary"]
    if disc:
        md += ["", "Discretionary sales (no stop condition, above the stop): " + ", ".join(f"{x['symbol']} {x['date']}" for x in disc)]
    md += ["", "## Heat"]
    h = d["heat"]
    md.append("No snapshots this month (daily snapshots start 19 Nov 2026)." if not h else
              f"{h['days']} day(s) from {h['first']}: average {h['avg']:.2%}, lowest {h['min']:.2%}, highest {h['max']:.2%} of capital "
              f"(cap {d['cap']:.0%}); {h['over_cap']} day(s) over the cap.")
    md += ["", "## Alert effectiveness"]
    a = d["alerts"]
    md.append("No journal." if a is None else "No alerts this month." if not a["total"] else
              f"{a['total']} alert mentions ({', '.join(f'{k}: {v}' for k, v in a['kinds'].items() if v)}); you acted on {a['acted']}; "
              f"useful {a['useful']}, noise {a['noise']}, too recent to judge {a['pending']}.")
    md += ["", "## Reasons"]
    rz = d["reasons"]
    if rz:
        md.append(f"{rz['orders']} order(s) this month, {rz['with']} with a reason." + (
            " Without: " + ", ".join(f"{o['ref']} {o['symbol']}" for o in rz["without"]) + " (reply /reason REF your reason)" if rz["without"] else ""))
    md += ["", "## How holdings reacted to their results", "_Price change 1 and 5 trading days after the result, next to the "
           "Nifty 50 and the stock's sector index (from the Stock Names sheet)._", ""]
    if d["reactions"]:
        md += ["| Stock | Quarter | Filed | Revenue YoY | Profit YoY | Stock 1d / 5d | Nifty 50 1d / 5d | Sector 1d / 5d |",
               "|---|---|---|---|---|---|---|---|"]
        md += [f"| {x['symbol']} | {x['period_end']} | {x['filed']} | {pct(x['rev_yoy'])} | {pct(x['pat_yoy'])} | "
               f"{pct(x['stock_1'])} / {pct(x['stock_5'])} | {pct(x['nifty_1'])} / {pct(x['nifty_5'])} | "
               + (f"{esc(x['sector_name'])}: {pct(x['sector_1'])} / {pct(x['sector_5'])}" if x["sector_name"] else "not set") + " |"
               for x in d["reactions"]]
    else:
        md.append("No results filed this month for holdings or the watchlist.")
    md += ["", "_Prices are daily closes, not adjusted for dividends. A result filed during market hours is measured from that "
           "day's close. '–' means the data is not there yet._"]
    return "\n".join(md)


def render_telegram(d: dict, analysis_id: str | None) -> str:
    title = date.fromisoformat(d["month"] + "-01").strftime("%B %Y") + (" (so far)" if d["partial"] else "")
    lines = [f"📋 <b>Report card</b> · {title}"]
    lines.append(f"• Sales: {len(d['sales'])}" + (f", total {_r(d['total_r'])} ({inr(d['pnl'])}), {d['wins']} won / {d['losses']} lost"
                                                   if d["sales"] else ""))
    stops = [x for x in d["sales"] if x["kind"] in ("rule", "stop") and x.get("saved") is not None]
    if stops:
        net = sum(x["saved"] for x in stops)
        lines.append(f"• Stop sales: {len(stops)}, net {'saved' if net >= 0 else 'cost'} {inr(abs(net))}")
    if d["discipline"]:
        c = {k: sum(1 for x in d["discipline"] if x["status"] == k) for k in ("on time", "late", "open")}
        lines.append(f"• Stop conditions: {len(d['discipline'])} ({c['on time']} on time, {c['late']} late, {c['open']} open)")
    if d["heat"]:
        lines.append(f"• Heat: average {d['heat']['avg']:.2%}, highest {d['heat']['max']:.2%} (cap {d['cap']:.0%})")
    a = d["alerts"]
    if a and a["total"]:
        lines.append(f"• Alerts: {a['total']}, acted on {a['acted']}, useful {a['useful']}, noise {a['noise']}")
    if d["reasons"]:
        lines.append(f"• Orders with a reason: {d['reasons']['with']} of {d['reasons']['orders']}")
    if d["reactions"]:
        lines.append("• Results reactions (5 days, stock vs Nifty 50): " + "; ".join(
            f"{esc(x['symbol'])} {pct(x['stock_5'])} vs {pct(x['nifty_5'])}" for x in d["reactions"][:6]))
    if analysis_id:
        lines.append(f"\nFull card: /full_{analysis_id}")
    return "\n".join(lines)


def make_card(store, journal, month: str, today: date) -> tuple[str, str | None]:
    """Build the card; store it (replacing an earlier card for the same month). Returns (Telegram text, analysis ID)."""
    d = card_data(store, journal, month, today)
    md = render_markdown(d)
    aid = None
    if journal is not None:
        old = journal.db.execute("SELECT id FROM analyses WHERE kind='card' AND period=? AND superseded_by IS NULL "
                                 "ORDER BY seq DESC LIMIT 1", (month,)).fetchone()
        title = f"Report card {month}" + (" (so far)" if d["partial"] else "")
        aid = journal.add_analysis("card", "PORTFOLIO", title, md, {"month": month, "partial": d["partial"]},
                                   render_telegram(d, None), model="", prompt_version="card-1", period=month,
                                   supersedes=old["id"] if old else None)
        journal.db.execute("UPDATE analyses SET notified_at=? WHERE id=?", (today.isoformat(), aid))   # sent with the card itself
        journal.db.commit()
    return render_telegram(d, aid), aid


def cmd_card(store, journal, args: list[str], today: date) -> str:
    if not store.settings().card_enabled:
        return "The report card is switched off. Turn on from the Mac: <code>settings --card-enabled on</code>"
    month, err = parse_month(args, today)
    if err:
        return err
    if month > f"{today.year}-{today.month:02d}":
        return "That month has not started yet."
    return make_card(store, journal, month, today)[0]
