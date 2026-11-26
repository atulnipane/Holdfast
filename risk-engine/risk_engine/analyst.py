"""Stage 6C: what the AI is asked to do, and how the answers are stored (spec 6.2–6.5, decisions in
docs/current/decision-register.md). Every analysis is produced in full (Markdown + JSON, stored once with its model, prompt
version and inputs) and labelled "AI interpretation, not a recommendation". Each handler takes
(store, journal, caller, job, payload) and returns a small result dict for the job record.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from . import ai
from .documents import DocumentService, split_pages
from .journal import Journal, ist_now

PROMPT_VERSION = {"filing_summary": "fs-2", "results_analysis": "ra-2", "results_from_pdf": "rp-2", "mgmt_view": "mv-2",
                  "mgmt_part": "mvp-2", "thesis_check": "tc-2", "synthesis": "sy-2"}   # v0.8.1: outside text marked as data
DISCLAIMER = "_AI interpretation, not a recommendation._"
STATUSES = {"met", "on_track", "missed", "dropped"}
SECTIONS = ["past_explained", "guidance", "capex", "balance_sheet", "demand", "risks", "analyst_pushback"]
SECTION_TITLES = {"past_explained": "How management explained the past quarter", "guidance": "Guidance",
                  "capex": "Capacity and capex", "balance_sheet": "Balance sheet and cash", "demand": "Demand",
                  "risks": "Risks they named", "analyst_pushback": "Where analysts pushed back"}


Deferred = ai.Deferred


def cr(v) -> str:
    return "–" if v is None else f"₹{v / 1e7:,.1f} Cr"


def quarter_before(d: date) -> str:
    """The most recent quarter end before a date: a call filed on 5 Nov 2026 is about the quarter to 30 Sep 2026."""
    ends = [date(d.year - 1, 12, 31), date(d.year, 3, 31), date(d.year, 6, 30), date(d.year, 9, 30), date(d.year, 12, 31)]
    return max(e for e in ends if e < d).isoformat()


def _need(keys):
    def check(d):
        missing = [k for k in keys if k not in d]
        if missing:
            raise ValueError("missing keys: " + ", ".join(missing))
    return check


# ======================================================================================
# Material-filing summary (Flash-Lite): the announcement and its PDF -> one sentence
# ======================================================================================

FS_SYSTEM = ("You summarise Indian stock-exchange filings for a private investor. Read the announcement and the document "
             "text. Reply with JSON only: {\"summary\": \"one factual sentence, at most 30 words: what happened, with "
             "the key number if there is one\"}. No advice, no opinion, no speculation.")


def filing_summary(store, journal: Journal, caller, job, payload) -> dict:
    f = journal.db.execute("SELECT * FROM filings WHERE id=?", (job["ref"],)).fetchone()
    if not f:
        return {"skipped": "filing not found"}
    f = dict(f)
    text = ""
    if (f.get("pdf_url") or "").startswith("http"):
        doc = journal.document(f["pdf_url"])
        if doc is None:
            DocumentService(journal).fetch_one(f["pdf_url"], f["symbol"], "filing", f["id"])
            doc = journal.document(f["pdf_url"])
        if doc and doc["readable"]:
            text = doc["text"][:15000]

    def check(d):
        s = d.get("summary")
        if not isinstance(s, str) or not s.strip():
            raise ValueError("summary must be a non-empty string")
        if len(s.split()) > 60:
            raise ValueError("summary must be one short sentence (at most 30 words)")
    user = (f"Company: {f['symbol']}\nFiled: {f['filed_at']}\nCategory: {f.get('category') or ''}\n\n"
            "The filing (subject, NSE's summary, then the document text, which may be empty if the PDF has no text):\n"
            + ai.data_block(f"Subject: {f.get('summary') or ''}\nNSE's summary: {f.get('nse_summary') or '(none)'}\n\n{text}"))
    data, model = caller.chat_json("lite", FS_SYSTEM, user, validate=check, max_tokens=300)
    journal.db.execute("UPDATE filings SET ai_summary=? WHERE id=?", (data["summary"].strip(), f["id"]))
    journal.db.commit()
    return {"model": model, "pdf_read": bool(text)}


def unsummarised(journal: Journal, symbol: str | None = None, since: str | None = None) -> list[dict]:
    """Material filings with no AI summary yet: the list for 'older ones on request' (decision 6B-11b)."""
    q, a = "SELECT id, symbol, filed_at, summary, category FROM filings WHERE cls='material' AND ai_summary IS NULL", []
    if symbol:
        q += " AND symbol=?"; a.append(symbol.upper())
    if since:
        q += " AND filed_at >= ?"; a.append(since)
    return [dict(r) for r in journal.db.execute(q + " ORDER BY filed_at DESC", a)]


# ======================================================================================
# Results analysis (Flash): the latest quarter against up to 8 quarters, plus open promises
# ======================================================================================

RA_SYSTEM = ("You analyse an Indian listed company's quarterly results for a private investor, from the figures given "
             "(rupees). Be factual and specific; compare with the same quarter last year and the trend. Reply with JSON "
             "only: {\"title\": str, \"summary_lines\": [up to 6 short lines], \"headline\": str, \"revenue\": str, "
             "\"margins\": str, \"profit\": str, \"one_offs\": str, \"trend\": str, \"watch\": str, \"flags\": [str], "
             "\"promise_updates\": [{\"id\": int, \"status\": \"met|on_track|missed|dropped\", \"evidence\": str}]}. "
             "Only update a promise when these figures show it. No buy or sell advice.")


def quarters(journal: Journal, symbol: str, upto: str | None = None, n: int = 8) -> list[dict]:
    seen, out = set(), []
    for r in journal.results(symbol, limit=40):
        if r["period_end"] in seen or (upto and r["period_end"] > upto):
            continue
        seen.add(r["period_end"])
        out.append(r)
    return out[:n]


def open_promises(journal: Journal, symbol: str) -> list[dict]:
    ai.ensure(journal)
    return [dict(r) for r in journal.db.execute(
        "SELECT id, quarter, metric, target, horizon, quote FROM promises WHERE symbol=? AND status IN ('open','on_track') "
        "ORDER BY quarter", (symbol,))]


def apply_promise_updates(journal: Journal, updates: list[dict], analysis_id: str) -> int:
    n = 0
    for u in updates or []:
        if u.get("status") in STATUSES and isinstance(u.get("id"), int):
            cur = journal.db.execute("UPDATE promises SET status=?, status_note=?, checked_by=?, updated_at=? WHERE id=?",
                                     (u["status"], str(u.get("evidence", ""))[:500], analysis_id,
                                      ist_now().isoformat(timespec="seconds"), u["id"]))
            n += cur.rowcount
    journal.db.commit()
    return n


def results_analysis(store, journal: Journal, caller, job, payload) -> dict:
    sym, period = job["symbol"], job["ref"]
    rows = quarters(journal, sym, upto=period)
    if not rows or rows[0]["period_end"] != period:
        return {"skipped": f"no stored results for {period}"}
    figures = [{k: r.get(k) for k in ("period_end", "basis", "revenue", "other_income", "ebitda", "finance_cost", "depreciation",
                                      "exceptional", "pbt", "tax", "net_profit", "eps", "source")} for r in rows]
    promises = open_promises(journal, sym)

    def check(d):
        _need(["title", "summary_lines", "headline", "revenue", "margins", "profit", "trend", "watch"])(d)
        if not isinstance(d["summary_lines"], list) or not d["summary_lines"]:
            raise ValueError("summary_lines must be a non-empty list")
    user = (f"Company: {sym}\nQuarter to analyse: {period}\nFigures, newest first (rupees):\n{ai.data_block(json.dumps(figures))}\n\n"
            f"Open promises from management (check them against these figures):\n{ai.data_block(json.dumps(promises))}")
    data, model = caller.chat_json("flash", RA_SYSTEM, user, validate=check)
    src = " (figures read from the PDF)" if rows[0].get("source") == "pdf" else ""
    md = [f"# {data['title']}", "", f"**{sym} · quarter to {period}{src}**", "", DISCLAIMER, "", "## Headline", data["headline"],
          "", "## Revenue", data["revenue"], "", "## Margins", data["margins"], "", "## Profit", data["profit"],
          "", "## One-offs", data.get("one_offs") or "None noted.", "", "## Trend", data["trend"], "", "## What to watch", data["watch"]]
    if data.get("flags"):
        md += ["", "## Flags"] + [f"- {x}" for x in data["flags"]]
    md += ["", "## Figures", "", "| Quarter | Revenue | EBITDA | Net profit | EPS | Source |", "|---|---|---|---|---|---|"]
    md += [f"| {r['period_end']} | {cr(r['revenue'])} | {cr(r.get('ebitda'))} | {cr(r['net_profit'])} | {r.get('eps', '–')} | {r.get('source')} |" for r in rows]
    if data.get("promise_updates"):
        md += ["", "## Promises checked (AI reading)"] + [f"- #{u.get('id')}: {u.get('status')} — {u.get('evidence', '')}" for u in data["promise_updates"]]
    md += ["", f"_Model {model} · prompt {PROMPT_VERSION['results_analysis']}_"]
    summary = "\n".join(data["summary_lines"][:6])
    aid = journal.add_analysis("results", sym, data["title"], "\n".join(md), data, summary, model,
                               PROMPT_VERSION["results_analysis"], inputs=[f"results:{r['period_end']}:{r['basis']}" for r in rows],
                               period=period)
    updated = apply_promise_updates(journal, data.get("promise_updates"), aid)
    _thesis_after(store, journal, sym, "new result")
    return {"analysis": aid, "model": model, "promises_updated": updated}


def _thesis_after(store, journal: Journal, symbol: str, trigger: str):
    """V8-6: a new result or management view of a holding (or, v0.10.0, a core stock) with reasons queues its
    thesis check at once."""
    from . import core as core_
    from .filings import holdings_symbols
    from .synthesis import queue_thesis
    try:
        if symbol in holdings_symbols(store) or core_.is_core(store, journal, symbol):
            queue_thesis(store, journal, symbol, trigger)
    except Exception:                       # never fails the analysis that triggered it
        pass


# ======================================================================================
# Results read from the PDF (Flash) when the XBRL had no usable figures; labelled "from PDF"
# ======================================================================================

RP_SYSTEM = ("You read an Indian company's quarterly financial results statement. Extract the figures for the quarter "
             "that ended on the date given, converting every amount to rupees (statements often use lakhs or crores). "
             "Reply with JSON only: {\"basis\": \"consolidated|standalone\", \"revenue\": number, \"other_income\": number|null, "
             "\"total_income\": number|null, \"expenses\": number|null, \"finance_cost\": number|null, \"depreciation\": "
             "number|null, \"exceptional\": number|null, \"pbt\": number|null, \"tax\": number|null, \"net_profit\": number|null, "
             "\"eps\": number|null, \"unit_in_document\": str}. Prefer consolidated figures when both are given.")


def results_from_pdf(store, journal: Journal, caller, job, payload) -> dict:
    from .filings import RESULT_COLS, _fit
    sym, period = job["symbol"], job["ref"]
    end = date.fromisoformat(period)
    f = journal.db.execute("SELECT * FROM filings WHERE symbol=? AND cls='results' AND filed_at BETWEEN ? AND ? AND pdf_url LIKE 'http%' "
                           "ORDER BY filed_at LIMIT 1", (sym, end.isoformat(), (end + timedelta(days=75)).isoformat())).fetchone()
    pending = journal.get_meta(f"needs_pdf:{sym}", {})
    if not f:
        return {"not_analysable": "no results PDF found for this quarter"}
    doc = journal.document(f["pdf_url"])
    if doc is None:
        DocumentService(journal).fetch_one(f["pdf_url"], sym, "results_pdf", f["id"])
        doc = journal.document(f["pdf_url"])
    if not doc or not doc["readable"]:
        journal.set_meta(f"needs_pdf_status:{sym}:{period}", "not analysable (image-only PDF)")
        return {"not_analysable": "image-only PDF"}

    def check(d):
        _need(["basis", "revenue"])(d)
        if not isinstance(d["revenue"], (int, float)) or d["revenue"] <= 0:
            raise ValueError("revenue must be a positive number in rupees")
    data, model = caller.chat_json("flash", RP_SYSTEM, f"Company: {sym}\nQuarter ended: {period}\n\n{ai.data_block(doc['text'][:60000])}",
                                   validate=check)
    row = _fit(RESULT_COLS, {**{k: data.get(k) for k in RESULT_COLS}, "symbol": sym, "period_end": period,
                             "basis": data.get("basis") if data.get("basis") in ("consolidated", "standalone") else "consolidated",
                             "filed_at": f["filed_at"], "xbrl_url": payload.get("xbrl_url", ""), "source": "pdf"})
    journal.upsert("results", [row])
    pending.pop(period, None)
    journal.set_meta(f"needs_pdf:{sym}", pending)
    if payload.get("analyse", True):
        ai.enqueue(journal, "results_analysis", sym, period)
    return {"model": model, "stored": True}


# ======================================================================================
# Management view (Flash): transcript + presentation of one quarter, combined; promises recorded
# ======================================================================================

MV_RULES = ("Every point must carry a short exact quote and its page number from the [page N] markers. Separate what "
            "management said from your reading of it. For the past quarter, say whether each explanation sounds "
            "temporary or structural. Record each forward-looking commitment (metric, target, horizon) as a promise.")
MV_SYSTEM = ("You read an Indian listed company's earnings-call transcript and investor presentation for a private "
             "investor. " + MV_RULES + " Reply with JSON only: {\"title\": str, \"summary_lines\": [up to 7 short lines], "
             "\"tone\": str, \"sections\": {\"past_explained\": [{\"point\": str, \"nature\": \"temporary|structural|unclear\", "
             "\"quote\": str, \"page\": int}], \"guidance\": [...], \"capex\": [...], \"balance_sheet\": [...], \"demand\": [...], "
             "\"risks\": [...], \"analyst_pushback\": [...]}, \"promises\": [{\"metric\": str, \"target\": str, \"horizon\": str, "
             "\"quote\": str, \"page\": int}]}. Sections other than past_explained use {\"point\", \"quote\", \"page\"}.")
MVP_SYSTEM = ("You read one part of an earnings-call transcript or presentation. " + MV_RULES + " Reply with JSON only: "
              "{\"sections\": {same section names as lists of {\"point\", \"quote\", \"page\"} (past_explained also has "
              "\"nature\")}, \"promises\": [{\"metric\", \"target\", \"horizon\", \"quote\", \"page\"}], \"tone_notes\": str}")


FS_SYSTEM, RA_SYSTEM, RP_SYSTEM, MV_SYSTEM, MVP_SYSTEM = (x + ai.DATA_RULE for x in (     # v0.8.1: the data rule
    FS_SYSTEM, RA_SYSTEM, RP_SYSTEM, MV_SYSTEM, MVP_SYSTEM))


def call_documents(journal: Journal, symbol: str, quarter: str) -> list[dict]:
    """Transcript and presentation filings of the stock filed after the quarter ended and before the next one did."""
    end = date.fromisoformat(quarter)
    rows = journal.db.execute(
        "SELECT * FROM filings WHERE symbol=? AND cls='call' AND subject IN ('transcript','presentation') AND pdf_url LIKE 'http%' "
        "AND filed_at > ? AND filed_at <= ? ORDER BY filed_at", (symbol, end.isoformat(), (end + timedelta(days=95)).isoformat()))
    return [dict(r) for r in rows]


def _check_mv(d):
    _need(["title", "summary_lines", "sections", "promises"])(d)
    if not isinstance(d["sections"], dict):
        raise ValueError("sections must be an object")
    for name, items in d["sections"].items():
        for it in items or []:
            if not isinstance(it, dict) or not it.get("quote"):
                raise ValueError(f"every point in {name} needs a quote")


def mgmt_view(store, journal: Journal, caller, job, payload) -> dict:
    sym, quarter = job["symbol"], job["ref"]
    filings = call_documents(journal, sym, quarter)
    kinds = {f["subject"] for f in filings}
    newest = max((f["filed_at"] for f in filings), default=None)
    wait_days = store.settings().ai_mgmt_wait_days
    if "transcript" not in kinds and newest and (ist_now() - datetime.fromisoformat(newest[:19])).days < wait_days:
        raise Deferred(f"waiting up to {wait_days} days for the transcript")
    texts, used, unreadable = [], [], []
    for f in filings:
        doc = journal.document(f["pdf_url"])
        if doc is None:
            DocumentService(journal).fetch_one(f["pdf_url"], sym, f["subject"], f["id"])
            doc = journal.document(f["pdf_url"])
        if not doc or not doc["readable"]:
            unreadable.append(f["pdf_url"]); continue
        used.append(f["pdf_url"])
        texts += [f"[{f['subject']} page {i}]\n{p}" for i, p in enumerate(split_pages(doc["text"]), 1)]
    if not texts:
        return {"not_analysable": "no readable transcript or presentation", "unreadable": unreadable}
    limit = store.settings().ai_doc_chars
    parts, cur = [], []
    for t in texts:                                               # whole pages per part, never split mid-page
        if cur and sum(len(x) for x in cur) + len(t) > limit:
            parts.append(cur); cur = []
        cur.append(t)
    parts.append(cur)
    head = f"Company: {sym}\nQuarter: to {quarter}\n\n"
    if len(parts) == 1:
        data, model = caller.chat_json("flash", MV_SYSTEM, head + ai.data_block("\n\n".join(parts[0])), validate=_check_mv)
    else:                                                         # long documents: each part, then one combined view
        partials = []
        for i, p in enumerate(parts, 1):
            d, model = caller.chat_json("flash", MVP_SYSTEM, head + f"Part {i} of {len(parts)}\n\n" + ai.data_block("\n\n".join(p)),
                                        validate=_need(["sections", "promises"]))
            partials.append(d)
        data, model = caller.chat_json("flash", MV_SYSTEM, head + "Combine these partial readings into one management "
                                       "view. Keep the quotes and pages exactly.\n\n" + ai.data_block(json.dumps(partials)),
                                       validate=_check_mv)
    md = [f"# {data['title']}", "", f"**{sym} · quarter to {quarter}** · tone: {data.get('tone', '–')}", "", DISCLAIMER, ""]
    for key in SECTIONS:
        items = (data["sections"] or {}).get(key) or []
        if items:
            md += [f"## {SECTION_TITLES[key]}"]
            for it in items:
                nature = f" ({it['nature']})" if it.get("nature") else ""
                md.append(f"- {it.get('point', '')}{nature}: “{it['quote']}” (p. {it.get('page', '?')})")
            md.append("")
    if data["promises"]:
        md += ["## Promises recorded"] + [f"- {p.get('metric')}: {p.get('target')} by {p.get('horizon')}: “{p.get('quote')}” "
                                          f"(p. {p.get('page', '?')})" for p in data["promises"]] + [""]
    md += [f"_Sources: {len(used)} document(s){'; not readable: ' + str(len(unreadable)) if unreadable else ''} · "
           f"model {model} · prompt {PROMPT_VERSION['mgmt_view']}_"]
    summary = "\n".join(data["summary_lines"][:7])
    aid = journal.add_analysis("mgmt", sym, data["title"], "\n".join(md), data, summary, model, PROMPT_VERSION["mgmt_view"],
                               inputs=used, period=quarter)
    ai.ensure(journal)
    for p in data["promises"]:
        journal.db.execute("INSERT OR IGNORE INTO promises (symbol, quarter, metric, target, horizon, quote, page, analysis_id, "
                           "updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (sym, quarter, p.get("metric"), p.get("target"),
                           p.get("horizon"), p.get("quote"), p.get("page"), aid, ist_now().isoformat(timespec="seconds")))
    journal.db.commit()
    _thesis_after(store, journal, sym, "new management view")
    return {"analysis": aid, "model": model, "parts": len(parts), "urls": used, "promises": len(data["promises"])}


def story_check(store, journal: Journal, caller, job, payload) -> dict:
    """Built switched off: its triggers are not decided yet (Q18). Never queued while `story_check_enabled` is off."""
    if not store.settings().story_check_enabled:
        return {"skipped": "story check is off until its triggers are decided (Q18)"}
    return {"skipped": "story check triggers not configured"}


from .synthesis import synthesis_job, thesis_job  # noqa: E402  (v0.8; imports analyst lazily, no cycle)

HANDLERS = {"filing_summary": filing_summary, "results_analysis": results_analysis, "results_from_pdf": results_from_pdf,
            "mgmt_view": mgmt_view, "story_check": story_check, "thesis_check": thesis_job, "synthesis": synthesis_job}


# ======================================================================================
# What gets queued, and when
# ======================================================================================

def enqueue_from_fetch(journal: Journal, summary: dict, backfill: bool = False) -> int:
    """After a filings fetch: new results, quarters needing the PDF, new material filings, new calls. Back-filled
    quarters read from a PDF are back-fill work (priority 5) and are not analysed (analysis is for new results)."""
    n = 0
    for r in summary.get("new_results", []):
        n += ai.enqueue(journal, "results_analysis", r["symbol"], r["period_end"])
    for q in summary.get("needs_pdf", []):
        n += ai.enqueue(journal, "results_from_pdf", q["symbol"], q["period_end"],
                        {"xbrl_url": q.get("xbrl_url", ""), "analyse": not backfill}, priority=5 if backfill else None)
    for f in summary.get("new_filings", []):
        if f["cls"] == "material":
            n += ai.enqueue(journal, "filing_summary", f["symbol"], f["id"])
        elif f["cls"] == "call" and f.get("subject") in ("transcript", "presentation"):
            n += enqueue_mgmt(journal, f["symbol"], quarter_before(date.fromisoformat(f["filed_at"][:10])))
    return n


def enqueue_mgmt(journal: Journal, symbol: str, quarter: str, backfill: bool = False, priority: int | None = None) -> int:
    """Queue a management view for a quarter; if one was done but a document arrived since, queue it again."""
    ai.ensure(journal)
    row = journal.db.execute("SELECT id, status, result FROM ai_jobs WHERE kind='mgmt_view' AND symbol=? AND ref=?",
                             (symbol, quarter)).fetchone()
    if row is None:
        return int(ai.enqueue(journal, "mgmt_view", symbol, quarter, {"backfill": backfill}, priority=priority))
    if row["status"] == "done":
        used = set(json.loads(row["result"] or "{}").get("urls", []))
        if any(f["pdf_url"] not in used for f in call_documents(journal, symbol, quarter)):
            journal.db.execute("UPDATE ai_jobs SET status='queued', attempts=0 WHERE id=?", (row["id"],))
            journal.db.commit()
            return 1
    return 0


def enqueue_mgmt_backfill(journal: Journal, symbols: list[str], quarters_back: int = 4, core: list[str] | None = None) -> int:
    """Decision Q16: management views for the last 4 quarters of each stock (priority 5, holdings first as given).
    v0.10.0 (answers 6, 7): a core stock's back-fill gets priority 6, after every other back-fill. `core` is the
    caller's core.core_list (switch on, Zerodha holdings excluded)."""
    core = set(core or [])
    n = 0
    for sym in symbols:
        qs = sorted({quarter_before(date.fromisoformat(r["filed_at"][:10])) for r in journal.db.execute(
            "SELECT filed_at FROM filings WHERE symbol=? AND cls='call' AND subject IN ('transcript','presentation')", (sym,))},
            reverse=True)[:quarters_back]
        for q in qs:
            n += enqueue_mgmt(journal, sym, q, backfill=True, priority=6 if sym.upper() in core else None)
    return n


def delivery_record(journal: Journal, symbol: str) -> str:
    ai.ensure(journal)
    rows = journal.db.execute("SELECT status FROM promises WHERE symbol=? AND status IN ('met','missed','dropped') "
                              "ORDER BY updated_at DESC LIMIT 8", (symbol,)).fetchall()
    if not rows:
        return "No promises checked yet."
    met = sum(r["status"] == "met" for r in rows)
    return f"Met {met} of the last {len(rows)} checked promises (AI reading)."
