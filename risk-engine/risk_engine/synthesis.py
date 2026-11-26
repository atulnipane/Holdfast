"""v0.8: the thesis check and the weekly synthesis (spec section 7; answers V8-1…V8-7, V8-F3, 20 Nov 2026).

Thesis check (Gemini Flash, job 'thesis_check'): for a stock with recorded reasons, does the evidence of the period
(filings, results, management view, archived news, price against the Nifty 50 and its sector) support or contradict
them? All reasons go in, oldest first, the latest marked as the current thesis (V8-5). It runs weekly inside the
synthesis, after each new result or management view of a holding with reasons, and on request (V8-6).
'Contradicts' is shown with ⚠️ in the synthesis and also in the next stop check or brief (V8-7 a+b).

Weekly synthesis (Gemini Flash, job 'synthesis'): one block per holding and watchlist stock (V8-3) for the week
ending on a given day: what happened (results, filings, ownership, management, news, price), the thesis verdict for
holdings, and what to watch. The week's news is the archive first; n8n searches only stocks with too few archived
articles (V8-2). Stored as analyses with a /full link; sent as one message (split when long) (V8-4).
"""
from __future__ import annotations

import html
import json
from datetime import date, datetime, timedelta

from . import ai, sector
from .journal import Journal, ist_now

esc = lambda x: html.escape(str(x), quote=False)
DISCLAIMER = "_AI interpretation, not a recommendation._"
VERDICTS = {"supports": "✅", "mixed": "➖", "contradicts": "⚠️", "no_evidence": "▫️"}
MIN_ARTICLES = 2              # a week with fewer archived articles than this gets a fresh news search (V8-2)
MAX_MESSAGE = 3800            # Telegram allows 4096 characters; leave room
ARTICLE_CHARS = 1500


def week_end(today: date) -> date:
    """The Friday that ends the week to report: today if Friday, else the last Friday before today."""
    return today - timedelta(days=(today.weekday() - 4) % 7)


def week_ends(today: date, weeks: int) -> list[str]:
    last = week_end(today)
    return [(last - timedelta(days=7 * i)).isoformat() for i in reversed(range(max(1, min(weeks, 8))))]


def reasons(journal: Journal, symbol: str) -> list[dict]:
    base = symbol.upper().split("-")[0]
    rows = [r for r in journal.db.execute(
        "SELECT created_at, symbol, kind, text, order_ref FROM decisions WHERE kind IN ('buy','sell') "
        "AND (symbol=? OR symbol LIKE ?) ORDER BY created_at", (base, base + "-%"))]
    return [dict(r) for r in rows]


def _isin(store, symbol: str) -> str | None:
    return store.isin_map().get(symbol) or store.isin_map().get(symbol.upper().split("-")[0])


def first_buy_held(store, symbol: str) -> date | None:
    """The buy date of the oldest tranche still held (for 'since your buy')."""
    from .ledger import build_ledgers
    base = symbol.upper().split("-")[0]
    for lg in build_ledgers(store.trades(), store.settings(), store.stops()).values():
        if lg.symbol.upper().split("-")[0] == base and lg.held:
            return min(t.trade.trade_date for t in lg.held)
    return None


def context(store, journal: Journal, symbol: str, start: str, end: str) -> dict:
    """Everything stored about one stock for the period, for the prompt and the rendering."""
    from .delivery import change, year_ago
    sym = symbol.upper()
    isin = _isin(store, sym)
    buy = first_buy_held(store, sym)
    cmp = {name: sector.compare(store, journal, sym, isin, a, b)
           for name, (a, b) in sector.periods(date.fromisoformat(end), buy).items()} if isin else {}
    filings = [dict(r) for r in journal.db.execute(
        "SELECT filed_at, cls, subject, summary, ai_summary FROM filings WHERE symbol=? AND filed_at BETWEEN ? AND ? "
        "AND cls <> 'routine' ORDER BY filed_at", (sym, start, end + "T23:59:59"))]
    results = []
    for r in journal.db.execute("SELECT * FROM results WHERE symbol=? AND filed_at BETWEEN ? AND ? ORDER BY basis='consolidated' DESC",
                                (sym, start, end + "T23:59:59")):
        r = dict(r)
        if any(x["period_end"] == r["period_end"] for x in results):
            continue
        ya = year_ago(journal, r)
        results.append({"period_end": r["period_end"], "basis": r["basis"], "revenue": r["revenue"], "net_profit": r["net_profit"],
                        "revenue_yoy": change(r.get("revenue"), ya.get("revenue")) if ya else None,
                        "profit_yoy": change(r.get("net_profit"), ya.get("net_profit")) if ya else None})
    analyses = [dict(r) for r in journal.db.execute(
        "SELECT id, kind, period, created_at, summary_text FROM analyses WHERE symbol=? AND kind IN ('results','mgmt') "
        "AND superseded_by IS NULL ORDER BY seq DESC LIMIT 4", (sym,))]
    arts = [a for a in journal.articles(sym, since=start, limit=40) if (a.get("published") or a.get("fetched_at") or "")[:10] <= end]
    snap = journal.db.execute("SELECT date, qty, avg, price, current_r, thesis FROM snapshots WHERE symbol=? AND date<=? "
                              "ORDER BY date DESC LIMIT 1", (sym, end)).fetchone()
    return {"symbol": sym, "start": start, "end": end, "held": buy is not None, "since_buy": buy.isoformat() if buy else None,
            "position": dict(snap) if snap and buy else None, "price": cmp, "filings": filings, "results": results,
            "ownership": [{k: o.get(k) for k in ("filed_at", "kind", "person", "action", "quantity", "pct_after", "flag")}
                          for o in journal.ownership(sym, since=start) if (o.get("filed_at") or "")[:10] <= end],
            "upcoming": [{k: c.get(k) for k in ("date", "kind", "purpose")}
                         for c in journal.calendar(end, (date.fromisoformat(end) + timedelta(days=14)).isoformat(), [sym])],
            "analyses": analyses,
            "articles": [{"published": a.get("published"), "site": a.get("site"), "title": a.get("title"),
                          "text": (a.get("text") or a.get("summary") or "")[:ARTICLE_CHARS]} for a in arts]}


def _prompt_context(ctx: dict) -> str:
    c = dict(ctx)
    c["price"] = {k: {"stock": v["stock"], "nifty_50": v["nifty"], "sector_index": v["sector_name"], "sector": v["sector"]}
                  for k, v in ctx["price"].items()}
    return json.dumps(c, ensure_ascii=False, default=str)


# ---------------- thesis check ----------------

TC_SYSTEM = ("You check a private investor's own reasons for holding an Indian listed stock against the evidence of a "
             "period: filings, results, management commentary, news articles and the price against the Nifty 50 and the "
             "stock's sector index. The reasons are given oldest first; the last one is the current thesis. Judge only "
             "from the evidence given; say 'no_evidence' when it neither supports nor contradicts. Reply with JSON only: "
             "{\"verdict\": \"supports|mixed|contradicts|no_evidence\", \"title\": str, \"summary\": \"at most 2 short "
             "sentences\", \"evidence\": [{\"point\": str, \"source\": \"filing|results|management|news|price\", "
             "\"effect\": \"supports|contradicts|neutral\"}], \"watch\": str}. No buy or sell advice.")


def _check_tc(d):
    if d.get("verdict") not in VERDICTS:
        raise ValueError("verdict must be supports, mixed, contradicts or no_evidence")
    for k in ("title", "summary", "watch"):
        if not isinstance(d.get(k), str):
            raise ValueError(f"{k} must be a string")
    if not isinstance(d.get("evidence"), list):
        raise ValueError("evidence must be a list")


def thesis_check(store, journal: Journal, caller, symbol: str, start: str, end: str, trigger: str) -> dict:
    rs = reasons(journal, symbol)
    if not rs:
        return {"skipped": "no recorded reason"}
    ctx = context(store, journal, symbol, start, end)
    user = (f"Stock: {symbol}\nPeriod: {start} to {end} (trigger: {trigger})\n\nThe investor's reasons, oldest first "
            f"(the last is the current thesis):\n{ai.data_block(json.dumps(rs, ensure_ascii=False))}\n\n"
            f"Evidence:\n{ai.data_block(_prompt_context(ctx))}")
    ctx_log = getattr(caller, "context", None)                          # P15: log the thesis prompt's own version,
    saved = dict(ctx_log) if isinstance(ctx_log, dict) else None        # also when it runs inside a synthesis job
    if saved is not None:
        from .analyst import PROMPT_VERSION                             # here: analyst imports this module
        ctx_log["prompt_version"] = PROMPT_VERSION["thesis_check"]
    try:
        data, model = caller.chat_json("flash", TC_SYSTEM, user, validate=_check_tc)
    finally:
        if saved is not None:
            ctx_log.clear(); ctx_log.update(saved)
    icon = VERDICTS[data["verdict"]]
    md = [f"# {data['title']}", "", f"**{symbol} · thesis check · {start} to {end} ({trigger})**", "", DISCLAIMER, "",
          f"## Verdict: {icon} {data['verdict'].replace('_', ' ')}", data["summary"], "", "## Your reasons (oldest first)"]
    md += [f"- {r['created_at'][:10]} {r.get('order_ref') or ''} ({r['kind']}): {r['text']}" for r in rs]
    md += ["", "## Evidence"] + [f"- [{e.get('source', '?')}, {e.get('effect', '?')}] {e.get('point', '')}" for e in data["evidence"]]
    md += ["", "## What to watch", data["watch"], "", f"_Model {model} · prompt {TC_VERSION}_"]
    aid = journal.add_analysis("thesis", symbol, data["title"], "\n".join(md), data,
                               f"{icon} Thesis {data['verdict'].replace('_', ' ')}: {data['summary']}", model, TC_VERSION,
                               inputs=[f"reasons:{len(rs)}", f"period:{start}..{end}"], period=end)
    return {"analysis": aid, "verdict": data["verdict"], "model": model}


def thesis_job(store, journal: Journal, caller, job, payload) -> dict:
    if not store.settings().thesis_enabled:
        return {"skipped": "thesis check is switched off"}
    end = payload.get("end") or ist_now().date().isoformat()
    start = payload.get("start") or (date.fromisoformat(end) - timedelta(days=7)).isoformat()
    return thesis_check(store, journal, caller, job["symbol"], start, end, payload.get("trigger", "manual"))


def queue_thesis(store, journal: Journal, symbol: str, trigger: str, priority: int | None = None) -> bool:
    """Queue a thesis check now (after a new result or management view, or on request), if it is on and the stock
    has reasons. The reference carries the minute, so a later request is a new job."""
    if not store.settings().thesis_enabled or not reasons(journal, symbol):
        return False
    now = ist_now()
    return ai.enqueue(journal, "thesis_check", symbol.upper(), f"{now:%Y-%m-%dT%H:%M}|{trigger}",
                      {"end": now.date().isoformat(), "trigger": trigger}, priority=priority)


# ---------------- weekly synthesis ----------------

SY_SYSTEM = ("You write a private investor's weekly review of one Indian listed stock from the stored evidence of the "
             "week: filings, results (with year-on-year change), ownership changes, management views, news articles, "
             "upcoming events and the price against the Nifty 50 and its sector index. Be factual and short; say plainly "
             "when nothing material happened. Reply with JSON only: {\"title\": str, \"lines\": [3 to 5 short lines, at "
             "most 20 words each, most important first], \"happened\": str, \"results\": str, \"management\": str, "
             "\"news\": str, \"price\": str, \"watch\": \"what to watch next, one line\"}. No buy or sell advice.")


def _check_sy(d):
    for k in ("title", "happened", "results", "management", "news", "price", "watch"):
        if not isinstance(d.get(k), str):
            raise ValueError(f"{k} must be a string")
    if not isinstance(d.get("lines"), list) or not d["lines"] or not all(isinstance(x, str) for x in d["lines"]):
        raise ValueError("lines must be a non-empty list of strings")


TC_SYSTEM, SY_SYSTEM = TC_SYSTEM + ai.DATA_RULE, SY_SYSTEM + ai.DATA_RULE   # v0.8.1: the data rule
TC_VERSION, SY_VERSION = "tc-2", "sy-2"                                # = analyst.PROMPT_VERSION (a test keeps them equal)


def synthesis_job(store, journal: Journal, caller, job, payload) -> dict:
    if not store.settings().synthesis_enabled:
        return {"skipped": "weekly synthesis is switched off"}
    sym, end = job["symbol"], job["ref"]
    start = (date.fromisoformat(end) - timedelta(days=6)).isoformat()
    ctx = context(store, journal, sym, start, end)
    from . import core as core_
    is_core = not ctx["held"] and core_.is_core(store, journal, sym)          # v0.10.0
    thesis = None
    if (ctx["held"] or is_core) and store.settings().thesis_enabled and reasons(journal, sym):
        thesis = thesis_check(store, journal, caller, sym, start, end, "weekly")
    role = "held" if ctx["held"] else ("core holding, held outside this system" if is_core else "watchlist")
    user = (f"Stock: {sym} ({role})\nWeek: {start} to {end}\n\n"
            f"Evidence:\n{ai.data_block(_prompt_context(ctx))}")
    if thesis and thesis.get("verdict"):
        user += f"\n\nThesis check this week: {thesis['verdict']}"
    data, model = caller.chat_json("flash", SY_SYSTEM, user, validate=_check_sy)
    md = [f"# {data['title']}", "", f"**{sym} · week {start} to {end}**", "", DISCLAIMER, ""]
    if ctx["price"]:
        md += ["## Price", *[f"- {k}: {sector.line(v)}" for k, v in ctx["price"].items()], ""]
    md += ["## What happened", data["happened"], "", "## Results", data["results"], "", "## Management", data["management"],
           "", "## News", data["news"], "", "## Price (AI reading)", data["price"], "", "## What to watch", data["watch"]]
    if thesis and thesis.get("analysis"):
        md += ["", f"## Thesis check: {thesis['verdict'].replace('_', ' ')} (/full_{thesis['analysis']})"]
    md += ["", f"## Sources: {len(ctx['articles'])} article(s), {len(ctx['filings'])} filing(s), {len(ctx['results'])} result(s)",
           *[f"- {a['published'] or ''} {a['site'] or ''}: {a['title'] or ''}" for a in ctx["articles"]],
           "", f"_Model {model} · prompt {SY_VERSION}_"]
    aid = journal.add_analysis("synthesis", sym, data["title"], "\n".join(md),
                               {**data, "thesis": thesis, "held": ctx["held"]}, "\n".join(data["lines"][:5]), model, SY_VERSION,
                               inputs=[f"week:{start}..{end}", f"articles:{len(ctx['articles'])}", f"filings:{len(ctx['filings'])}"],
                               period=end, supersedes=_current(journal, sym, end))
    if thesis and thesis.get("analysis") and thesis["verdict"] != "contradicts":     # shown in the synthesis itself
        journal.db.execute("UPDATE analyses SET notified_at=? WHERE id=?", (ist_now().isoformat(timespec="seconds"), thesis["analysis"]))
        journal.db.commit()
    return {"analysis": aid, "model": model, "thesis": thesis.get("verdict") if thesis else None}


def _current(journal: Journal, sym: str, end: str) -> str | None:
    r = journal.db.execute("SELECT id FROM analyses WHERE kind='synthesis' AND symbol=? AND period=? AND superseded_by IS NULL "
                           "ORDER BY seq DESC LIMIT 1", (sym, end)).fetchone()
    return r["id"] if r else None


def news_gaps(journal: Journal, symbols: list[str], ends: list[str]) -> list[str]:
    """Stocks with fewer than MIN_ARTICLES archived articles in any of the weeks: n8n searches the news for these."""
    out = []
    for sym in symbols:
        for end in ends:
            start = (date.fromisoformat(end) - timedelta(days=6)).isoformat()
            n = sum(1 for a in journal.articles(sym.upper(), since=start, limit=50) if (a.get("published") or a.get("fetched_at") or "")[:10] <= end)
            if n < MIN_ARTICLES:
                out.append(sym.upper())
                break
    return out


def queue_weeks(journal: Journal, symbols: list[str], ends: list[str], fresh: bool = False) -> int:
    """Queue a synthesis per stock per week (top priority: someone is waiting). `fresh` re-does a week already done."""
    ai.ensure(journal)
    n = 0
    for end in ends:
        for sym in symbols:
            sym = sym.upper()
            if fresh:
                journal.db.execute("DELETE FROM ai_jobs WHERE kind='synthesis' AND symbol=? AND ref=? AND status IN ('done','queued')",
                                   (sym, end))
            n += int(ai.enqueue(journal, "synthesis", sym, end, {}, priority=0))
    journal.db.commit()
    return n


def digest(store, journal: Journal, symbols: list[str], ends: list[str]) -> dict:
    """The messages for the given weeks: holdings first, then 🏛 core (v0.10.0), then the watchlist; stocks not
    ready are listed."""
    from . import core as core_
    from .filings import holdings_symbols
    held = set(holdings_symbols(store))
    core = set(core_.core_list(store, journal))
    order = sorted({s.upper() for s in symbols}, key=lambda s: (0 if s in held else 1 if s in core else 2, s))
    messages, ready, pending = [], [], []
    for end in ends:
        start = (date.fromisoformat(end) - timedelta(days=6)).isoformat()
        title = f"🧭 <b>Weekly synthesis</b> · {date.fromisoformat(start).strftime('%-d %b')} – {date.fromisoformat(end).strftime('%-d %b %Y')}"
        blocks, waiting = [], []
        for sym in order:
            a = journal.db.execute("SELECT * FROM analyses WHERE kind='synthesis' AND symbol=? AND period=? AND superseded_by IS NULL "
                                   "ORDER BY seq DESC LIMIT 1", (sym, end)).fetchone()
            if not a:
                waiting.append(sym)
                continue
            a = dict(a)
            ready.append(a["id"])
            blocks.append(block(store, journal, a, sym in held, start, end, core=sym in core))
        if waiting:
            pending += waiting
            blocks.append(f"⏳ Not ready yet: {esc(', '.join(waiting))} (Gemini busy or out of today's quota; they come with "
                          f"<code>/synth STOCK</code> or next week)")
        blocks.append("<i>AI interpretation, not a recommendation. Price: week, stock vs Nifty 50 and its sector index.</i>")
        messages += split([title] + blocks)
    if ready:
        journal.db.executemany("UPDATE analyses SET notified_at=? WHERE id=?",
                               [(ist_now().isoformat(timespec="seconds"), i) for i in ready])
        journal.db.commit()
    return {"messages": messages, "ready": len(ready), "pending": pending}


def block(store, journal: Journal, a: dict, held: bool, start: str, end: str, core: bool = False) -> str:
    data = json.loads(a["data_json"] or "{}")
    sym = a["symbol"]
    isin = _isin(store, sym)
    head = f"<b>{esc(sym)}</b>" if held else (f"🏛 <b>{esc(sym)}</b>" if core else f"👀 <b>{esc(sym)}</b>")
    if held:
        snap = journal.db.execute("SELECT current_r FROM snapshots WHERE symbol=? AND date<=? ORDER BY date DESC LIMIT 1", (sym, end)).fetchone()
        if snap and snap["current_r"] is not None:
            head += f" ({snap['current_r']:+.2f}R)"
    lines = [head]
    if isin:
        lines.append("Week: " + esc(sector.line(sector.compare(store, journal, sym, isin, (date.fromisoformat(end) - timedelta(days=7)).isoformat(), end))))
    lines += [f"• {esc(x)}" for x in (a["summary_text"] or "").split("\n") if x.strip()]
    th = data.get("thesis") or {}
    if th.get("verdict"):
        lines.append(f"{VERDICTS[th['verdict']]} Thesis: {th['verdict'].replace('_', ' ')} · /full_{th['analysis']}")
    elif held:
        lines.append("▫️ Thesis: no reason recorded (/noreason)")
    elif core:
        lines.append("▫️ Thesis: no reason recorded (/why STOCK your reason)")
    if data.get("watch"):
        lines.append(f"👁 {esc(data['watch'])}")
    from .evals import warning                                        # v0.9: a failed code check adds one line (V9-4)
    for target in (a["id"], th.get("analysis")):
        w = warning(journal, target) if target else None
        if w:
            lines.append(esc(w))
    lines.append(f"/full_{a['id']}")
    return "\n".join(lines)


def split(parts: list[str]) -> list[str]:
    """Join blocks into messages under Telegram's limit, never splitting a block."""
    out, cur = [], ""
    for p in parts:
        if cur and len(cur) + 2 + len(p) > MAX_MESSAGE:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        out.append(cur)
    return out
