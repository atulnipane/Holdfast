"""Stage 6B delivery: what filings, results and ownership changes look like in Telegram.

Decisions (docs/current/decision-register.md): holdings plus watchlist, watchlist marked 👀 (6B-3, 8b); every ownership
change shown, any promoter stake change flagged ⚠️ (6B-8); NSE problems shown (6B-12); command defaults /calendar 7
days, /filings 30 days, /results 4 quarters, overridable per query, with the period in the footer (R1, 6B-11).

One queue: a new filing, ownership change or result is announced once, in whichever message comes first (the 8:50 AM
Morning Brief or the 4:15 PM stop check), then marked as announced.
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

from .journal import Journal, ist_now

esc = lambda x: html.escape(str(x), quote=False)
CLS_ICON = {"results": "📊", "call": "🎙", "material": "📢", "ownership": "👥"}
MAX_LINES = 15                      # per section in the scheduled messages; the rest is counted, not dropped


def cr(v) -> str:
    return "–" if v is None else f"₹{v / 1e7:,.1f} Cr"


def pct(v) -> str:
    return "–" if v is None else f"{v:+.0%}"


def watchlist(journal: Journal) -> list[str]:
    """The last watchlist n8n sent (Stock Names rows marked `watch`)."""
    return journal.get_meta("watchlist", []) or []


class Marks(set):
    """The watchlist-only set (for the 👀 mark), which also knows the core stocks (🏛, v0.10.0)."""
    def __init__(self, watch=(), core=()):
        super().__init__(watch)
        self.core = set(core)


def universe(store, journal: Journal) -> tuple[list[str], Marks]:
    """(holdings + 🏛 core + watchlist symbols in that order, the marks). Core only with core_enabled (v0.10.0)."""
    from . import core as core_
    from .filings import holdings_symbols
    held = holdings_symbols(store)
    core = [s for s in core_.core_list(store, journal) if s not in held]
    watch = sorted(set(watchlist(journal)) - set(held) - set(core))
    return held + core + watch, Marks(watch, core)


def mark(sym: str, watch: set[str]) -> str:
    if sym in getattr(watch, "core", ()):
        return f"🏛 <b>{esc(sym)}</b>"
    return f"👀 <b>{esc(sym)}</b>" if sym in watch else f"<b>{esc(sym)}</b>"


def who(marks) -> str:
    """'holdings and 👀 watchlist', or with core stocks 'holdings, 🏛 core and 👀 watchlist' (for headings and footers)."""
    return "holdings, 🏛 core and 👀 watchlist" if getattr(marks, "core", None) else "holdings and 👀 watchlist"


def filing_text(f: dict) -> str:
    """The best one-line description available: AI summary, NSE's own summary, our summary, the category."""
    return (f.get("ai_summary") or f.get("nse_summary") or f.get("summary") or f.get("category") or "").strip()


def filing_line(f: dict, watch: set[str]) -> str:
    link = f' · <a href="{esc(f["pdf_url"])}">PDF</a>' if (f.get("pdf_url") or "").startswith("http") else ""
    return f"• {CLS_ICON.get(f['cls'], '📢')} {mark(f['symbol'], watch)}: {esc(filing_text(f)[:180])}{link}"


def ownership_line(o: dict, watch: set[str]) -> str:
    sym = mark(o["symbol"], watch)
    if o["kind"] == "shareholding":
        before, after = o.get("pct_before"), o.get("pct_after")
        if before is not None and after is not None and round(after - before, 4) != 0:
            return (f"• ⚠️ {sym}: promoter holding {before:.2f}% → {after:.2f}% "
                    f"({after - before:+.2f} points, quarter to {o.get('date_to') or '?'})")
        return f"• 👥 {sym}: promoter holding {after if after is not None else '?'}% (quarter to {o.get('date_to') or '?'}), unchanged"
    who = " ".join(x for x in (o.get("person"), f"({o['category']})" if o.get("category") else "") if x)
    what = o.get("action") or "change"
    qty = f" {o['quantity']:,.0f} shares" if o.get("quantity") else ""
    val = f" worth {cr(o['value'])}" if o.get("value") else ""
    after = f", holding now {o['pct_after']:.2f}%" if o.get("pct_after") is not None else ""
    warn = "⚠️ " if (o.get("flag") or "").startswith("promoter") else "👥 "
    return f"• {warn}{sym}: {esc(who)} {esc(what)}{qty}{val}{after}"


def year_ago(journal: Journal, r: dict) -> dict | None:
    try:
        end = date.fromisoformat(r["period_end"])
    except (TypeError, ValueError):
        return None
    target = end.replace(year=end.year - 1).isoformat()
    row = journal.db.execute("SELECT * FROM results WHERE symbol=? AND period_end=? ORDER BY basis='consolidated' DESC LIMIT 1",
                             (r["symbol"], target)).fetchone()
    return dict(row) if row else None


def change(now_v, then_v):
    if now_v is None or then_v in (None, 0):
        return None
    return (now_v - then_v) / abs(then_v)


def result_line(journal: Journal, r: dict, watch: set[str]) -> str:
    ya = year_ago(journal, r)
    rev, pat = r.get("revenue"), r.get("net_profit")
    rev_c = f" ({pct(change(rev, ya.get('revenue')))} YoY)" if ya else ""
    pat_c = f" ({pct(change(pat, ya.get('net_profit')))} YoY)" if ya else ""
    return (f"• 📊 {mark(r['symbol'], watch)} results, quarter to {r['period_end']}: revenue {cr(rev)}{rev_c}, "
            f"net profit {cr(pat)}{pat_c}, EPS {r['eps'] if r.get('eps') is not None else '–'} ({r['basis']})")


def nse_problems(journal: Journal) -> list[str]:
    """Problems from the last NSE fetch (decision 6B-12), so a silent gap is never mistaken for a quiet day."""
    last = journal.get_meta("filings:last_run") or {}
    errs = last.get("error_list") or []
    if not errs and not last.get("stopped_early"):
        return []
    at = (last.get("at") or "")[11:16]
    shown = "; ".join(f"{e['symbol']} {e['dataset']}: {e['error'][:60]}" for e in errs[:3])
    more = f" (+{len(errs) - 3} more)" if len(errs) > 3 else ""
    stop = " NSE stopped answering, so the fetch ended early." if last.get("stopped_early") else ""
    return [f"⚠️ NSE fetch at {at} had {len(errs)} problem{'s' if len(errs) != 1 else ''}: {esc(shown)}{more}.{stop}"]


def capped(lines: list[str], what: str) -> list[str]:
    if len(lines) <= MAX_LINES:
        return lines
    return lines[:MAX_LINES] + [f"• … and {len(lines) - MAX_LINES} more {what} (see /filings STOCK)"]


# ---------------- the queue: announce once ----------------

def unannounced_analyses(journal: Journal, syms: list[str]) -> list[dict]:
    if not syms:
        return []
    return [dict(r) for r in journal.db.execute(
        f"SELECT id, kind, symbol, period, title, summary_text FROM analyses WHERE notified_at IS NULL AND superseded_by IS NULL "
        f"AND kind IN ('results','mgmt','story','thesis','synthesis') AND symbol IN ({','.join('?' * len(syms))}) ORDER BY seq", syms)]


def analysis_line(a: dict, watch: set[str], journal: Journal | None = None) -> str:
    line = _analysis_line(a, watch)
    if journal is not None:                                           # v0.9: a failed code check adds one line (V9-4)
        from .evals import warning
        w = warning(journal, a["id"])
        if w:
            line += f"\n  {esc(w)}"
    return line


def _analysis_line(a: dict, watch: set[str]) -> str:
    first = (a.get("summary_text") or a.get("title") or "").split("\n")[0]
    if a["kind"] == "thesis":                                         # v0.8: ⚠️ when it contradicts your reasons (V8-7)
        icon = "⚠️" if "contradicts" in first.lower() else "🧠"
        first = first.split(" ", 1)[1] if first[:1] in "✅➖⚠▫" and " " in first else first     # the icon is shown once
        return f"• {icon} {mark(a['symbol'], watch)} thesis check ({a['period']}): {esc(first[:160])} · /full_{a['id']}"
    if a["kind"] == "synthesis":                                      # v0.8.1.1 (FX4): finished after n8n stopped waiting
        return f"• 🧭 {mark(a['symbol'], watch)} weekly synthesis (week to {a['period']}): {esc(first[:160])} · /full_{a['id']}"
    what = {"results": "results analysis", "mgmt": "management view", "story": "story check"}.get(a["kind"], a["kind"])
    return f"• 🧠 {mark(a['symbol'], watch)} {what} (quarter to {a['period']}): {esc(first[:160])} · /full_{a['id']}"


def ai_problems(journal: Journal) -> tuple[list[str], list[int]]:
    from . import ai
    failed = ai.failed_unreported(journal)
    if not failed:
        return [], []
    lines = []
    for status, words in (("failed", "failed after retries"),
                          ("cancelled", "cancelled after repeated temporary failures (Gemini unavailable)")):
        group = [j for j in failed if j["status"] == status]
        if not group:
            continue
        shown = "; ".join(f"{j['symbol']} {j['kind'].replace('_', ' ')}: {(j['last_error'] or '')[:60]}" for j in group[:3])
        more = f" (+{len(group) - 3} more)" if len(group) > 3 else ""
        lines.append(f"⚠️ AI: {len(group)} analysis job{'s' if len(group) != 1 else ''} {words}: {esc(shown)}{more}. "
                     f"Never run again; on the Mac: ai-cancelled")
    return lines, [j["id"] for j in failed]


def take_news(store, journal: Journal) -> dict:
    """Everything not yet announced for holdings and watchlist: filings (non-routine), ownership changes, results.
    The caller marks them announced with `mark_announced` once the message is built."""
    syms, watch = universe(store, journal)
    filings = [f for f in journal.unnotified("filings", syms) if f["cls"] != "routine"]
    routine = [f["id"] for f in journal.unnotified("filings", syms) if f["cls"] == "routine"]
    ownership = journal.unnotified("ownership", syms)
    results = journal.unnotified("results", syms)
    analyses = unannounced_analyses(journal, syms)
    ai_lines, ai_ids = ai_problems(journal)
    return {"filings": filings, "routine": routine, "ownership": ownership, "results": results, "watch": watch,
            "analyses": analyses, "ai_lines": ai_lines, "ai_ids": ai_ids}


def mark_announced(journal: Journal, news: dict):
    journal.mark_notified([f["id"] for f in news["filings"]] + news["routine"])
    journal.mark_ownership_notified([o["id"] for o in news["ownership"]])
    journal.mark_results_notified([(r["symbol"], r["period_end"], r["basis"]) for r in news["results"]])
    journal.db.executemany("UPDATE analyses SET notified_at=? WHERE id=?",
                           [(ist_now().isoformat(timespec="seconds"), a["id"]) for a in news.get("analyses", [])])
    journal.db.commit()
    if news.get("ai_ids"):
        from . import ai
        ai.mark_reported(journal, news["ai_ids"])


def news_lines(journal: Journal, news: dict) -> list[str]:
    w = news["watch"]
    lines = [result_line(journal, r, w) for r in news["results"]]
    with_numbers = {r["symbol"] for r in news["results"]}                 # their results announcement adds nothing
    lines += [filing_line(f, w) for f in news["filings"] if not (f["cls"] == "results" and f["symbol"] in with_numbers)]
    lines += [ownership_line(o, w) for o in news["ownership"] if o["kind"] != "shareholding" or o.get("flag")]
    lines += [analysis_line(a, w, journal) for a in news.get("analyses", [])]
    return lines


# ---------------- 4:15 PM: the filings section of the stop check ----------------

def filings_section(store, journal: Journal) -> list[str]:
    """Lines for the stop check (empty when there is nothing new and no NSE problem). Marks what it shows."""
    news = take_news(store, journal)
    lines = capped(news_lines(journal, news), "items")
    problems = nse_problems(journal) + news["ai_lines"]
    mark_announced(journal, news)
    if not lines and not problems:
        return []
    return ["", f"📢 <b>Filings today</b> ({who(news['watch'])})"] + (lines or ["• Nothing new."]) + problems


# ---------------- 8:50 AM: the Morning Brief ----------------

def ex_dates(journal: Journal, syms: list[str], start: date, end: date) -> list[dict]:
    if not syms:
        return []
    return [dict(r) for r in journal.db.execute(
        f"SELECT * FROM corporate_actions WHERE ex_date BETWEEN ? AND ? AND symbol IN ({','.join('?' * len(syms))}) "
        "AND kind <> 'agm' ORDER BY ex_date, symbol", (start.isoformat(), end.isoformat(), *syms))]


def calendar_lines(journal: Journal, syms: list[str], watch: set[str], start: date, end: date, show_day: bool) -> list[str]:
    out = []
    for c in journal.calendar(start.isoformat(), end.isoformat(), syms):
        day = f"{date.fromisoformat(c['date']).strftime('%a %-d %b')}: " if show_day else ""
        what = {"results": "results", "board_meeting": "board meeting"}.get(c["kind"], c["kind"].replace("_", " "))
        detail = f" ({esc(c['purpose'][:60])})" if c.get("purpose") and c["kind"] != "results" else ""
        out.append(f"• 📅 {day}{mark(c['symbol'], watch)} {what}{detail}")
    for a in ex_dates(journal, syms, start, end):
        day = f"{date.fromisoformat(a['ex_date']).strftime('%a %-d %b')}: " if show_day else ""
        out.append(f"• 💰 {day}{mark(a['symbol'], watch)} ex-date: {esc(a['subject'][:70])}")
    return out


def morning_brief(store, journal: Journal, today: date) -> str:
    """The 8:50 AM message, every weekday, logged in to Kite or not. 'Nothing today' when empty, as a heartbeat."""
    syms, watch = universe(store, journal)
    today_l = calendar_lines(journal, syms, watch, today, today, show_day=False)
    week_l = calendar_lines(journal, syms, watch, today + timedelta(days=1), today + timedelta(days=7), show_day=True)
    news = take_news(store, journal)
    news_l = capped(news_lines(journal, news), "items")
    problems = nse_problems(journal) + news["ai_lines"]
    mark_announced(journal, news)
    lines = [f"🌅 <b>Morning Brief</b> · {today.strftime('%a %-d %b %Y')}"]
    if not (today_l or week_l or news_l or problems):
        lines.append("Nothing today.")
    if today_l:
        lines += ["", "<b>Today</b>"] + today_l
    if week_l:
        lines += ["", "<b>This week</b>"] + week_l
    if news_l:
        lines += ["", "<b>New filings</b>"] + news_l
    lines += [""] + problems if problems else []
    lines += ["", f"<i>{who(watch)[:1].upper() + who(watch)[1:]} ({len(syms)} stocks) · next 7 days · filings not announced before</i>"]
    return "\n".join(lines)


# ---------------- Saturday: the digest's filings opening ----------------

def weekly_filings(store, journal: Journal, today: date, days: int = 7) -> str:
    """This week's results, material announcements, ownership changes, and next week's calendar."""
    syms, watch = universe(store, journal)
    since = (today - timedelta(days=days)).isoformat()
    if not syms:
        return "📢 <b>This week's filings</b>\nNo stocks to report on yet."
    q = f"symbol IN ({','.join('?' * len(syms))})"
    results = [dict(r) for r in journal.db.execute(f"SELECT * FROM results WHERE {q} AND filed_at >= ? ORDER BY filed_at", (*syms, since))]
    material = [dict(r) for r in journal.db.execute(
        f"SELECT * FROM filings WHERE {q} AND filed_at >= ? AND cls IN ('material','call') ORDER BY filed_at", (*syms, since))]
    owner = [dict(r) for r in journal.db.execute(
        f"SELECT * FROM ownership WHERE {q} AND filed_at >= ? AND (kind <> 'shareholding' OR flag <> '') ORDER BY filed_at", (*syms, since))]
    nxt = calendar_lines(journal, syms, watch, today + timedelta(days=1), today + timedelta(days=7), show_day=True)
    lines = [f"📢 <b>This week's filings</b> · {len(syms)} stocks"]
    if results:
        lines += ["", "<b>Results</b>"] + capped([result_line(journal, r, watch) for r in results], "results")
    if material:
        lines += ["", "<b>Announcements</b>"] + capped([filing_line(f, watch) for f in material], "announcements")
    if owner:
        lines += ["", "<b>Ownership changes</b>"] + capped([ownership_line(o, watch) for o in owner], "changes")
    if nxt:
        lines += ["", "<b>Next week</b>"] + nxt
    if len(lines) == 1:
        lines.append("Nothing filed this week.")
    lines += ["", f"<i>Last {days} days and next 7 · {who(watch)}</i>"]
    return "\n".join(lines)


# ---------------- commands ----------------

def _number(args: list[str], default: int, lo: int, hi: int) -> tuple[int | None, str | None]:
    nums = [a for a in args if a.isdigit()]
    if not nums:
        return default, None
    n = int(nums[0])
    if not lo <= n <= hi:
        return None, f"Give a number from {lo} to {hi}."
    return n, None


def cmd_calendar(store, journal: Journal, args: list[str], today: date) -> str:
    days, err = _number(args, 7, 1, 90)
    if err:
        return err
    syms, watch = universe(store, journal)
    lines = calendar_lines(journal, syms, watch, today, today + timedelta(days=days), show_day=True)
    head = f"📅 <b>Calendar</b>"
    body = lines or ["Nothing scheduled."]
    return "\n".join([head] + body + ["", f"<i>Next {days} days (today to {(today + timedelta(days=days)).strftime('%-d %b')}) · "
                                             f"{who(watch)} · e.g. /calendar 15</i>"])


def cmd_filings(store, journal: Journal, args: list[str], today: date) -> str:
    sym = next((a.upper() for a in args if not a.isdigit()), None)
    if not sym:
        return "Usage: <code>/filings ASIANPAINT</code> or <code>/filings ASIANPAINT 60</code> (days, default 30)"
    days, err = _number(args, 30, 1, 400)
    if err:
        return err
    since = (today - timedelta(days=days)).isoformat()
    rows = [f for f in journal.filings(symbol=sym, since=since, limit=500) if f["cls"] != "routine"]
    lines = [f"📢 <b>{esc(sym)} filings</b> · {len(rows)}"]
    for f in rows[:30]:
        link = f' <a href="{esc(f["pdf_url"])}">PDF</a>' if (f.get("pdf_url") or "").startswith("http") else ""
        lines.append(f"{(f['filed_at'] or '')[:10]} {CLS_ICON.get(f['cls'], '📢')} {esc(filing_text(f)[:150])}{link}")
    if len(rows) > 30:
        lines.append(f"… {len(rows) - 30} older (use fewer days)")
    if not rows:
        lines.append("No filings in this period (routine ones are not shown).")
    return "\n".join(lines + ["", f"<i>Last {days} days (since {since}) · routine filings hidden · e.g. /filings {esc(sym)} 60</i>"])


def cmd_results(store, journal: Journal, args: list[str], today: date) -> str:
    sym = next((a.upper() for a in args if not a.isdigit()), None)
    if not sym:
        return "Usage: <code>/results ASIANPAINT</code> or <code>/results ASIANPAINT 8</code> (quarters, default 4)"
    n, err = _number(args, 4, 1, 12)
    if err:
        return err
    seen, rows = set(), []
    for r in journal.results(sym, limit=n * 2 + 4):           # one row per quarter, consolidated preferred
        if r["period_end"] in seen:
            continue
        seen.add(r["period_end"])
        rows.append(r)
    rows = rows[:n]
    lines = [f"📊 <b>{esc(sym)} results</b>"]
    for r in rows:
        ya = year_ago(journal, r)
        yoy = (f" · YoY revenue {pct(change(r['revenue'], ya['revenue']))}, profit {pct(change(r['net_profit'], ya['net_profit']))}"
               if ya else "")
        lines.append(f"{r['period_end']}: revenue {cr(r['revenue'])}, EBITDA {cr(r['ebitda'])}, net profit {cr(r['net_profit'])}, "
                     f"EPS {r['eps'] if r['eps'] is not None else '–'}{yoy} ({r['basis'][:4]}, {r['source']})")
    if not rows:
        lines.append("No results stored yet.")
    note = f"Last {n} quarters" + (f" (only {len(rows)} stored)" if 0 < len(rows) < n else "")
    return "\n".join(lines + ["", f"<i>{note} · consolidated where filed · e.g. /results {esc(sym)} 8</i>"])


# ---------------- 6C commands: /mgmt, /reports, /full ----------------

def cmd_mgmt(store, journal: Journal, args: list[str], today: date) -> str:
    """/mgmt STOCK [n]: the latest management view(s) and the delivery record (decision Q22: latest quarter)."""
    from .analyst import delivery_record
    sym = next((a.upper() for a in args if not a.isdigit()), None)
    if not sym:
        return "Usage: <code>/mgmt ASIANPAINT</code> or <code>/mgmt ASIANPAINT 2</code> (quarters, default 1)"
    n, err = _number(args, 1, 1, 8)
    if err:
        return err
    rows = journal.analyses(symbol=sym, kind="mgmt", limit=n)
    lines = [f"🎙 <b>{esc(sym)}: management view</b>"]
    for a in rows:
        lines += ["", f"<b>Quarter to {a['period']}</b> · {esc(a['title'])}", esc(a["summary_text"] or ""), f"Full: /full_{a['id']}"]
    if not rows:
        lines.append("No management view yet (it is made when a transcript or presentation is filed).")
    lines += ["", esc(delivery_record(journal, sym))]
    return "\n".join(lines + ["", f"<i>Latest {n} quarter{'s' if n != 1 else ''} · AI interpretation, not a recommendation · "
                                   f"e.g. /mgmt {esc(sym)} 2</i>"])


def cmd_reports(store, journal: Journal, args: list[str], today: date) -> str:
    """/reports STOCK [n]: the latest analyses with their /full links (decision Q22: latest 10)."""
    sym = next((a.upper() for a in args if not a.isdigit()), None)
    if not sym:
        return "Usage: <code>/reports ASIANPAINT</code> or <code>/reports ASIANPAINT 20</code> (default 10)"
    n, err = _number(args, 10, 1, 50)
    if err:
        return err
    rows = journal.analyses(symbol=sym, limit=n)
    what = {"results": "results", "mgmt": "management", "story": "story check"}
    lines = [f"🗂 <b>{esc(sym)}: analyses</b>"]
    lines += [f"• {a['created_at'][:10]} · {what.get(a['kind'], a['kind'])} · quarter to {a['period']} · /full_{a['id']}" for a in rows]
    if not rows:
        lines.append("None yet.")
    return "\n".join(lines + ["", f"<i>Latest {n} · e.g. /reports {esc(sym)} 20</i>"])


def full_target(journal: Journal, cmd: str, args: list[str]) -> tuple[dict | None, str]:
    """/full_A12, /full A12, /full STOCK [results|mgmt|story] -> (analysis or None, message)."""
    ref = cmd[len("/full_"):] if cmd.startswith("/full_") else (args[0] if args else "")
    if not ref:
        return None, "Usage: <code>/full_A12</code> or <code>/full ASIANPAINT mgmt</code>"
    if ref.upper().startswith("A") and ref[1:].isdigit():
        a = journal.analysis(ref)
        return (a, "") if a else (None, f"No analysis {esc(ref.upper())}.")
    kind = {"results": "results", "mgmt": "mgmt", "story": "story"}.get((args[1] if len(args) > 1 else "mgmt").lower())
    if not kind:
        return None, "Choose results, mgmt or story, e.g. <code>/full ASIANPAINT results</code>"
    rows = journal.analyses(symbol=ref.upper(), kind=kind, limit=1)
    return (journal.analysis(rows[0]["id"]), "") if rows else (None, f"No {kind} analysis for {esc(ref.upper())} yet.")
