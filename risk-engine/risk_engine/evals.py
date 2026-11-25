"""v0.9: code checks of the AI analyses (parts AE1–AE3; evals in ai-eval/ai-prompts-and-evals-explained.md §8.2).

Each check answers one eval for one analysis (or filing summary): pass, fail or n.a., with a detail saying why, so a
result can be checked by hand. No Gemini call. Results go to the table `ai_checks`, one row per target, eval and
checker version; running again replaces them. They run after every finished analysis when `ai_checks_enabled` is on
(decision V9-3), and from the Mac with `ai-eval` (V9-17). A failed check adds one warning line to the Telegram
summary and a section to the /full file (V9-4).

  AE1 quotes   EV-MV-01 quote found in the documents · 02 on the cited page · 03 every page is a whole number
  AE2 numbers  EV-RA-01 revenue · 02 net profit · 03 EPS · 04 EBITDA margin, each against NSE's stored figures of the
               quarter the amount names (V9-19)
  AE3 shape    EV-SY-01 3–5 lines of at most 20 words · 02 no results figures in a week without results
               EV-FS-01 one sentence of at most 30 words · EV-TC-01 verdict agrees with its evidence
               EV-TC-02 each evidence point's source kind has evidence in the period
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from .journal import Journal, ist_now

CHECKER = "checks-1"          # bump when a check's rule changes, so old and new results can be told apart
PASS, FAIL, NA = "pass", "fail", "na"

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_checks (
  id INTEGER PRIMARY KEY, target TEXT, kind TEXT, symbol TEXT, model TEXT, prompt_version TEXT, eval_id TEXT,
  verdict TEXT, summary TEXT, detail TEXT, checker TEXT, checked_at TEXT, UNIQUE (target, eval_id, checker)
);
CREATE INDEX IF NOT EXISTS ai_checks_target ON ai_checks (target);
"""

EVALS = {"mgmt": ["EV-MV-01", "EV-MV-02", "EV-MV-03"], "results": ["EV-RA-01", "EV-RA-02", "EV-RA-03", "EV-RA-04"],
         "synthesis": ["EV-SY-01", "EV-SY-02"], "thesis": ["EV-TC-01", "EV-TC-02"], "filing": ["EV-FS-01"]}


def ensure(journal: Journal):
    journal.db.executescript(SCHEMA)


def _r(verdict: str, summary: str = "", **detail) -> dict:
    return {"verdict": verdict, "summary": summary, "detail": detail}


# ======================================================================================
# AE1: quotes in management views
# ======================================================================================

def norm(text: str) -> str:
    """Letters and digits only, lower case: spaces, line breaks, hyphens and punctuation don't count (EV-MV-01)."""
    return "".join(ch for ch in (text or "").lower() if ch.isalnum())


def _fragments(quote: str) -> list[str]:
    """A quote with '…' or '...' is checked part by part; parts shorter than 3 characters are ignored."""
    return [f for f in (norm(p) for p in re.split(r"…|\.\.\.+", quote or "")) if len(f) >= 3]


def _on(page_norm: str, frags: list[str]) -> bool:
    return bool(frags) and all(f in page_norm for f in frags)


def _page(v) -> int | None:
    """A whole-number page (an int, or digits only); None for anything else (EV-MV-03)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if v >= 1 else None
    if isinstance(v, str) and v.strip().isdigit():
        n = int(v.strip())
        return n if n >= 1 else None
    return None


def mv_items(data: dict) -> list[dict]:
    out = []
    for name, items in (data.get("sections") or {}).items():
        for i, it in enumerate(items or []):
            if isinstance(it, dict):
                out.append({"where": f"{name}[{i + 1}]", "quote": it.get("quote") or "", "page": it.get("page")})
    for i, p in enumerate(data.get("promises") or []):
        if isinstance(p, dict):
            out.append({"where": f"promise[{i + 1}]", "quote": p.get("quote") or "", "page": p.get("page")})
    return out


def check_mv(journal: Journal, a: dict, data: dict) -> dict:
    from .documents import split_pages
    items = mv_items(data)
    if not items:
        return {e: _r(NA, "no points") for e in EVALS["mgmt"]}
    try:
        urls = [u for u in json.loads(a.get("inputs") or "[]") if str(u).startswith("http")]
    except ValueError:
        urls = []
    docs = []
    for u in urls:
        d = journal.document(u)
        if d and d.get("readable") and d.get("text"):
            docs.append((d.get("kind") or "document", [norm(p) for p in split_pages(d["text"])]))
    out = {}
    bad_pages = [it["where"] for it in items if _page(it["page"]) is None]
    out["EV-MV-03"] = (_r(FAIL, f"{len(bad_pages)} of {len(items)} points without a whole-number page", missing=bad_pages)
                       if bad_pages else _r(PASS, f"all {len(items)} points have a page"))
    if not docs:
        why = "the documents it read are not stored" if urls else "no documents listed in its inputs"
        out["EV-MV-01"] = out["EV-MV-02"] = _r(NA, why)
        return out
    found, notfound, wrongpage, rows = [], [], [], []
    for it in items:
        frags = _fragments(it["quote"])
        where = [(kind, i) for kind, pages in docs for i, p in enumerate(pages, 1) if _on(p, frags)]
        page = _page(it["page"])
        row = {"item": it["where"], "page": it["page"], "found_on": [f"{k} p.{i}" for k, i in where][:5]}
        if not where:
            notfound.append(it["where"]); row["result"] = "not found"
        else:
            found.append(it["where"])
            on_cited = page is not None and any(i == page for _, i in where)
            if not on_cited:
                wrongpage.append(it["where"])
            row["result"] = "on cited page" if on_cited else "on another page"
        rows.append(row)
    n = len(items)
    out["EV-MV-01"] = (_r(FAIL, f"{len(notfound)} of {n} quotes not found in the documents", items=rows)
                       if notfound else _r(PASS, f"all {n} quotes found", items=rows))
    if not found:
        out["EV-MV-02"] = _r(NA, "no quote was found", items=rows)
    else:
        out["EV-MV-02"] = (_r(FAIL, f"{len(wrongpage)} of {len(found)} quotes not on the cited page", items=rows)
                           if wrongpage else _r(PASS, f"all {len(found)} found quotes on their cited page", items=rows))
    return out


# ======================================================================================
# AE2: numbers in results analyses, against NSE's stored figures
# ======================================================================================

UNITS = {"lakh crore": 1e12, "lakh crores": 1e12, "crore": 1e7, "crores": 1e7, "cr": 1e7, "cr.": 1e7, "lakh": 1e5,
         "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "million": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9}
_NUM = r"(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_UNIT = r"(lakh\s+crores?|crores?|cr\.?|lakhs?|lacs?|million|mn|billion|bn)(?![a-z])"
AMOUNT = re.compile(r"(?:(?:₹|rs\.?|inr)\s*" + _NUM + r"(?:\s*" + _UNIT + r")?|" + _NUM + r"\s*" + _UNIT + r")", re.I)
QUARTER = re.compile(r"\b(Q[1-4])\s*(?:FY)\s*'?(\d{2}(?:\d{2})?)\b", re.I)
MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
MONTH_Q = re.compile(r"\b(mar|jun|sep|dec)[a-z]*\.?\s+(?:\d{1,2},?\s+)?(\d{4})\b|\b\d{1,2}\s+(mar|jun|sep|dec)[a-z]*\.?\s+(\d{4})\b", re.I)


def _labels(text: str) -> list[tuple[int, int, str, str]]:
    """Quarters named in a text: 'Q2 FY27', 'Sep 2026', 'Sep 30, 2026', '30 Sep 2026' -> (start, end, quarter end, label)."""
    out = [(m.start(), m.end(), quarter_end(m.group(1), m.group(2)), m.group(0)) for m in QUARTER.finditer(text)]
    for m in MONTH_Q.finditer(text):
        mon, yr = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        mm = MONTHS[mon[:3].lower()]
        out.append((m.start(), m.end(), date(int(yr), mm, {3: 31, 6: 30, 9: 30, 12: 31}[mm]).isoformat(), m.group(0)))
    return sorted(out)
METRIC = re.compile(r"(profit before tax|\bpbt\b|other income|total income|revenue from operations|income from operations|"
                    r"revenue|sales|top[- ]line|turnover|ebitda|operating profit|net profit|profit after tax|\bpat\b|"
                    r"net income|bottom[- ]line|\beps\b|earnings per share|expenses|costs?\b|profit)", re.I)
METRIC_OF = {"profit before tax": "pbt", "pbt": "pbt", "other income": "other_income", "total income": "total_income",
             "revenue from operations": "revenue", "income from operations": "revenue", "revenue": "revenue",
             "sales": "revenue", "top-line": "revenue", "top line": "revenue", "turnover": "revenue", "ebitda": "ebitda",
             "operating profit": "ebitda", "net profit": "net_profit", "profit after tax": "net_profit", "pat": "net_profit",
             "net income": "net_profit", "bottom-line": "net_profit", "bottom line": "net_profit", "eps": "eps",
             "earnings per share": "eps", "expenses": "expenses", "cost": "expenses", "costs": "expenses", "profit": "net_profit"}
YEAR_AGO = re.compile(r"year[- ]ago|last year|a year earlier|previous year|same quarter (?:of )?(?:the )?(?:last|previous) year|\byoy\b|y-o-y", re.I)
QOQ = re.compile(r"\bqoq\b|q-o-q|sequential|previous quarter|last quarter|preceding quarter", re.I)
COMPARE = re.compile(r"(?:from|compared (?:to|with)|versus|vs\.?|against|over)\s*~?\s*$", re.I)


def quarter_end(q: str, fy: str) -> str:
    """Indian financial years: FY27 runs April 2026 to March 2027, so Q1 FY27 ends 30 Jun 2026."""
    y = int(fy) % 100 + 2000
    return {"Q1": f"{y - 1}-06-30", "Q2": f"{y - 1}-09-30", "Q3": f"{y - 1}-12-31", "Q4": f"{y}-03-31"}[q.upper()]


def _shift(period: str, months: int) -> str:
    d = date.fromisoformat(period)
    m = d.month + months
    y, m = d.year + (m - 1) // 12, (m - 1) % 12 + 1
    ends = {3: 31, 6: 30, 9: 30, 12: 31}
    return date(y, m, ends[m]).isoformat()


def _sentence(text: str, pos: int) -> tuple[int, int]:
    starts = [m.end() for m in re.finditer(r"[.;!?](?=\s+[A-Z(₹])|\n", text[:pos])]
    s = starts[-1] if starts else 0
    m = re.search(r"[.;!?](?=\s+[A-Z(₹])|\n", text[pos:])
    return s, (pos + m.start()) if m else len(text)


def _amounts(text: str) -> list[dict]:
    """Every rupee amount: value in rupees, decimals shown, position; '(₹872.66 Cr)' right after an amount is kept as
    the same figure in another unit."""
    out = []
    for m in AMOUNT.finditer(text or ""):
        num = m.group(1) or m.group(3)
        unit = (m.group(2) or m.group(4) or "").lower()
        unit = re.sub(r"\s+", " ", unit).rstrip(".")
        mult = UNITS.get(unit, UNITS.get(unit.rstrip("s"), 1.0)) if unit else 1.0
        if re.match(r"\s*%", text[m.end():m.end() + 2]):
            continue
        dec = len(num.split(".")[1]) if "." in num else 0
        same = bool(out) and re.fullmatch(r"\s*\(\s*", text[out[-1]["end"]:m.start()] or "x") is not None
        out.append({"text": m.group(0).strip().rstrip("."), "value": float(num.replace(",", "")), "mult": mult, "unit": unit or "rupees",
                    "dec": dec, "start": m.start(), "end": m.end(), "same_as_previous": same})
    return out


def _period_for(text: str, amt: dict, nxt: int, analysed: str) -> tuple[str, str]:
    """Which quarter an amount is about: a quarter named right after it, then a year-ago or previous-quarter cue
    ('from ₹X' in a sentence saying YoY or QoQ), then the nearest quarter named before it in the sentence, else the
    analysed quarter (decision V9-19)."""
    s, e = _sentence(text, amt["start"])
    after = text[amt["end"]:min(nxt, amt["end"] + 40, e)]
    after = re.sub(r"^\s*\([^)]*\)", lambda m: " " * len(m.group(0)), after)      # "₹87.27 Cr (EPS ₹3.38) in Q1 FY27"
    lab = _labels(after)
    if lab and not re.search(r"\d", after[:lab[0][0]]):
        return lab[0][2], f"named after it ({lab[0][3]})"
    before = text[s:amt["start"]]
    sent = text[s:e]
    if COMPARE.search(before[-30:]):
        if YEAR_AGO.search(sent):
            return _shift(analysed, -12), "a year-ago comparison"
        if QOQ.search(sent):
            return _shift(analysed, -3), "a previous-quarter comparison"
    named = _labels(before)
    if named:
        return named[-1][2], f"named before it ({named[-1][3]})"
    return analysed, "none named: the analysed quarter"


def _metric(text: str, amt: dict, default: str) -> str:
    s, _ = _sentence(text, amt["start"])
    found = list(METRIC.finditer(text[s:amt["start"]]))
    return METRIC_OF.get(found[-1].group(1).lower(), default) if found else default


def _stored(rows: dict, period: str, field: str):
    r = rows.get(period)
    return None if r is None else r.get(field)


def _close(stated: float, dec: int, stored_in_unit: float) -> bool:
    return abs(stated - stored_in_unit) <= 0.5 * 10 ** -dec + 1e-9


def _check_amounts(text: str, field: str, metric: str, rows: dict, analysed: str, label: str) -> dict:
    items = []
    amts = _amounts(text)
    for i, a in enumerate(amts):
        if a["same_as_previous"] and items and items[-1].get("_index") == i - 1:
            prev = items[-1]
            period, how = prev["quarter"], prev["quarter_from"]
        else:
            nxt = amts[i + 1]["start"] if i + 1 < len(amts) else len(text)
            j = i + 1
            while j < len(amts) and amts[j]["same_as_previous"]:
                nxt = amts[j + 1]["start"] if j + 1 < len(amts) else len(text)
                j += 1
            a2 = dict(a, end=amts[j - 1]["end"]) if j - 1 > i else a
            period, how = _period_for(text, a2, nxt, analysed)
        if _metric(text, a, metric) != metric:
            continue
        stored = _stored(rows, period, metric)
        s0, _ = _sentence(text, a["start"])
        loss = bool(re.search(r"loss(?:es)?\b[^.;₹\d]{0,25}$", text[s0:a["start"]], re.I))
        value = -a["value"] if loss else a["value"]
        row = {"_index": i, "amount": ("loss " if loss else "") + a["text"], "quarter": period, "quarter_from": how}
        if stored is None:
            row.update(result="fail", why="no stored figure for that quarter")
        else:
            shown = stored / a["mult"]
            row.update(stored=round(shown, a["dec"] + 2), unit=a["unit"],
                       result="match" if _close(value, a["dec"], shown) else "differs")
            if row["result"] == "differs" and not how.startswith("none named"):
                other = [p for p, r in rows.items() if r.get(metric) is not None and _close(value, a["dec"], r[metric] / a["mult"])]
                if other:
                    row["why"] = f"equals the stored figure of {other[0]}: the quarter named looks wrong"
            if row["result"] == "differs" and how.startswith("none named"):
                # V9-21 (Review): no quarter named, and it is another stored quarter's figure (e.g. "a range of ₹X to
                # ₹Y over four quarters"): true, so not a failure; the detail says which quarter it matched
                other = [p for p, r in rows.items() if r.get(metric) is not None and _close(value, a["dec"], r[metric] / a["mult"])]
                if other:
                    row.update(result="match", why=f"no quarter named; equals the stored figure of {other[0]}")
        items.append(row)
    for r in items:
        r.pop("_index", None)
    if not items:
        return _r(NA, f"no {label} amount stated")
    bad = [r for r in items if r["result"] != "match"]
    return (_r(FAIL, f"{len(bad)} of {len(items)} {label} figures differ from NSE's", field=field, items=items) if bad
            else _r(PASS, f"all {len(items)} {label} figures match NSE's", field=field, items=items))


EPS_NUM = re.compile(r"(?:₹|rs\.?|inr)?\s*(-?\d+(?:\.\d+)?)(?!\s*(?:%|crore|cr\b|lakh|million|mn\b|billion|bn\b|x\b))", re.I)


def _check_eps(texts: dict, rows: dict, analysed: str) -> dict:
    items = []
    for field, text in texts.items():
        for m in re.finditer(r"\beps\b|earnings per share", text or "", re.I):
            s, e = _sentence(text, m.start())
            seg = text[m.end():e]
            n = EPS_NUM.search(seg)
            if not n or re.match(r"\s*(?:%|bps)", seg[n.end():n.end() + 4]):
                continue
            num = n.group(1)
            pos = m.end() + n.start(1)
            fake = {"start": pos, "end": m.end() + n.end(1)}
            prev = [x for x in _amounts(text[s:m.start()]) if re.fullmatch(r"\s*\(\s*", text[s + x["end"]:m.start()])]
            if prev:                                        # "₹348.67 crore (EPS ₹3.38)": the EPS of that amount's quarter
                x = prev[-1]
                period, how = _period_for(text, {"start": s + x["start"], "end": s + x["end"]}, e, analysed)
            else:
                period, how = _period_for(text, fake, e, analysed)
            stored = _stored(rows, period, "eps")
            dec = len(num.split(".")[1]) if "." in num else 0
            row = {"field": field, "eps": num, "quarter": period, "quarter_from": how}
            if stored is None:
                row.update(result="fail", why="no stored EPS for that quarter")
            else:
                row.update(stored=stored, result="match" if _close(float(num), dec, stored) else "differs")
            items.append(row)
    if not items:
        return _r(NA, "no EPS stated")
    bad = [r for r in items if r["result"] != "match"]
    return (_r(FAIL, f"{len(bad)} of {len(items)} EPS figures differ from NSE's", items=items) if bad
            else _r(PASS, f"all {len(items)} EPS figures match NSE's", items=items))


PCT = re.compile(r"(-?\d+(?:\.\d+)?)\s*%")


def _check_margin(text: str, rows: dict, analysed: str) -> dict:
    a = rows.get(analysed) or {}
    if a.get("ebitda") is None or not a.get("revenue"):
        return _r(NA, "no EBITDA stored for the analysed quarter")
    items = []
    for m in re.finditer(r"ebitda margins?", text or "", re.I):
        s, e = _sentence(text, m.start())
        pcts = list(PCT.finditer(text[m.end():e]))
        for k, p in enumerate(pcts):
            start, end = m.end() + p.start(), m.end() + p.end()
            nxt = m.end() + pcts[k + 1].start() if k + 1 < len(pcts) else e
            before, after = text[max(s, start - 12):start], text[end:end + 12]
            if re.search(r"\bby\s*~?\s*$|\bof\s*~?\s*$", before, re.I) or \
                    re.match(r"\s*(?:yoy|qoq|y-o-y|q-o-q|growth|points|pp\b|bps)", after, re.I):
                continue
            period, how = _period_for(text, {"start": start, "end": end}, nxt, analysed)
            r = rows.get(period) or {}
            if r.get("ebitda") is None or not r.get("revenue"):
                continue
            stored = 100 * r["ebitda"] / r["revenue"]
            stated = float(p.group(1))
            dec = len(p.group(1).split(".")[1]) if "." in p.group(1) else 0
            items.append({"margin": p.group(0), "quarter": period, "quarter_from": how, "computed": round(stored, 2),
                          "result": "match" if abs(stated - stored) <= 0.1 + 0.5 * 10 ** -dec else "differs"})
        if items:
            break
    if not items:
        return _r(NA, "no EBITDA margin stated")
    bad = [r for r in items if r["result"] != "match"]
    return (_r(FAIL, f"{len(bad)} of {len(items)} EBITDA margins differ from NSE's figures", items=items) if bad
            else _r(PASS, f"all {len(items)} EBITDA margins match NSE's figures", items=items))


def results_rows(journal: Journal, a: dict) -> dict:
    """Stored figures per quarter end: the basis the analysis read for each quarter (its inputs), else consolidated."""
    basis = {}
    try:
        for ref in json.loads(a.get("inputs") or "[]"):
            parts = str(ref).split(":")
            if len(parts) == 3 and parts[0] == "results":
                basis[parts[1]] = parts[2]
    except ValueError:
        pass
    rows = {}
    for r in journal.db.execute("SELECT * FROM results WHERE symbol=? ORDER BY basis='consolidated' DESC", (a["symbol"],)):
        r = dict(r)
        want = basis.get(r["period_end"])
        if r["period_end"] not in rows or (want and r["basis"] == want):
            rows[r["period_end"]] = r
    return rows


def check_ra(journal: Journal, a: dict, data: dict) -> dict:
    rows = results_rows(journal, a)
    analysed = a.get("period") or ""
    if analysed not in rows:
        return {e: _r(NA, f"no stored results for {analysed}") for e in EVALS["results"]}
    texts = {k: data.get(k) for k in ("headline", "revenue", "margins", "profit", "one_offs", "trend") if isinstance(data.get(k), str)}
    texts["summary_lines"] = "\n".join(x for x in data.get("summary_lines") or [] if isinstance(x, str))
    return {"EV-RA-01": _check_amounts(data.get("revenue") or "", "revenue", "revenue", rows, analysed, "revenue"),
            "EV-RA-02": _check_amounts(data.get("profit") or "", "profit", "net_profit", rows, analysed, "net profit"),
            "EV-RA-03": _check_eps(texts, rows, analysed),
            "EV-RA-04": _check_margin(data.get("margins") or "", rows, analysed)}


# ======================================================================================
# AE3: structure and grounding
# ======================================================================================

FIGURE = re.compile(r"(?:₹|\brs\.?)\s*[\d,]+(?:\.\d+)?(?:\s*(?:crores?|cr\b|lakhs?|million|billion))?|"
                    r"\d[\d,]*(?:\.\d+)?\s*(?:crores?|cr\b|lakhs?|million|billion|%)", re.I)
SENTENCE_BREAK = re.compile(r"[.!?][\"”’)]?\s+(?=[A-Z0-9₹\"“])")


def _week(a: dict) -> tuple[str, str]:
    try:
        for ref in json.loads(a.get("inputs") or "[]"):
            if str(ref).startswith("week:") and ".." in str(ref):
                s, e = str(ref)[5:].split("..")
                return s, e
    except ValueError:
        pass
    end = a.get("period") or ""
    return ((date.fromisoformat(end) - timedelta(days=6)).isoformat() if end else ""), end


def check_sy(journal: Journal, a: dict, data: dict) -> dict:
    lines = [x for x in data.get("lines") or [] if isinstance(x, str)]
    long = [i + 1 for i, x in enumerate(lines) if len(x.split()) > 20]
    ok = 3 <= len(lines) <= 5 and not long
    words = [len(x.split()) for x in lines]
    sy1 = (_r(PASS, f"{len(lines)} lines, longest {max(words, default=0)} words", words=words) if ok else
           _r(FAIL, f"{len(lines)} lines" + (f"; line(s) {long} over 20 words" if long else " (needs 3 to 5)"), words=words))
    start, end = _week(a)
    n = journal.db.execute("SELECT COUNT(*) FROM results WHERE symbol=? AND filed_at BETWEEN ? AND ?",
                           (a["symbol"], start, end + "T23:59:59")).fetchone()[0] if start and end else 0
    text = data.get("results") or ""
    figs = [m.group(0) for m in FIGURE.finditer(text)]
    if n:
        sy2 = _r(PASS, f"the week has {n} result(s)", week=f"{start}..{end}")
    elif figs:
        sy2 = _r(FAIL, "results figures given in a week without results", week=f"{start}..{end}", figures=figs[:6], text=text[:300])
    else:
        sy2 = _r(PASS, "no results this week, and no figures given", week=f"{start}..{end}")
    return {"EV-SY-01": sy1, "EV-SY-02": sy2}


def check_fs(summary: str) -> dict:
    s = (summary or "").strip()
    words, breaks = len(s.split()), len(SENTENCE_BREAK.findall(s))
    if not s:
        return {"EV-FS-01": _r(FAIL, "empty summary")}
    if words <= 30 and breaks == 0:
        return {"EV-FS-01": _r(PASS, f"one sentence, {words} words")}
    why = []
    if words > 30:
        why.append(f"{words} words")
    if breaks:
        why.append(f"{breaks + 1} sentences")
    return {"EV-FS-01": _r(FAIL, "summary " + " and ".join(why) + " (needs one sentence of at most 30)", words=words)}


def tc_verdict_ok(verdict: str, effects: list[str]) -> bool:
    sup, con = "supports" in effects, "contradicts" in effects
    return {"contradicts": con, "supports": sup and not con, "mixed": sup and con,
            "no_evidence": not sup and not con}.get(verdict, False)


def check_tc(store, journal: Journal, a: dict, data: dict) -> dict:
    ev = [e for e in data.get("evidence") or [] if isinstance(e, dict)]
    effects = [str(e.get("effect", "")).lower() for e in ev]
    verdict = str(data.get("verdict", ""))
    tc1 = (_r(PASS, f"verdict {verdict} agrees with the evidence effects", effects=effects) if tc_verdict_ok(verdict, effects)
           else _r(FAIL, f"verdict {verdict} does not agree with the evidence effects {effects}", effects=effects))
    if not ev:
        return {"EV-TC-01": tc1, "EV-TC-02": _r(NA, "no evidence points")}
    start = end = None
    try:
        for ref in json.loads(a.get("inputs") or "[]"):
            if str(ref).startswith("period:") and ".." in str(ref):
                start, end = str(ref)[7:].split("..")
    except ValueError:
        pass
    if not (start and end) or store is None:
        return {"EV-TC-01": tc1, "EV-TC-02": _r(NA, "period or account data not available")}
    from .synthesis import context
    ctx = context(store, journal, a["symbol"], start, end)
    have = {"filing": bool(ctx["filings"]), "results": bool(ctx["results"]),
            "management": any(x.get("kind") == "mgmt" for x in ctx["analyses"]), "news": bool(ctx["articles"]),
            "price": bool(ctx["price"])}
    bad = [{"point": str(e.get("point", ""))[:80], "source": e.get("source")} for e in ev
           if not have.get(str(e.get("source", "")).lower(), False)]
    tc2 = (_r(FAIL, f"{len(bad)} of {len(ev)} points cite a source with no evidence in the period", points=bad, have=have)
           if bad else _r(PASS, f"all {len(ev)} points cite a source present in the period", have=have))
    return {"EV-TC-01": tc1, "EV-TC-02": tc2}


# ======================================================================================
# Running, storing, reporting
# ======================================================================================

def _store(journal: Journal, target: str, kind: str, symbol: str, model: str, version: str, results: dict) -> dict:
    ensure(journal)
    stamp = ist_now().isoformat(timespec="seconds")
    journal.db.execute("DELETE FROM ai_checks WHERE target=? AND checker=?", (target, CHECKER))
    journal.db.executemany(
        "INSERT INTO ai_checks (target, kind, symbol, model, prompt_version, eval_id, verdict, summary, detail, checker, "
        "checked_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(target, kind, symbol, model, version, e, r["verdict"], r["summary"], json.dumps(r["detail"], ensure_ascii=False, default=str),
          CHECKER, stamp) for e, r in sorted(results.items())])
    journal.db.commit()
    return {"checked": len(results), "failed": sum(r["verdict"] == FAIL for r in results.values())}


def check_analysis(store, journal: Journal, aid: str) -> dict | None:
    """Run the checks of one analysis and store them. None for kinds without checks (report card, story)."""
    a = journal.analysis(aid)
    if not a or a["kind"] not in EVALS or a["kind"] == "filing":
        return None
    try:
        data = json.loads(a.get("data_json") or "{}")
    except ValueError:
        data = {}
    if a["kind"] == "mgmt":
        res = check_mv(journal, a, data)
    elif a["kind"] == "results":
        res = check_ra(journal, a, data)
    elif a["kind"] == "synthesis":
        res = check_sy(journal, a, data)
    else:
        res = check_tc(store, journal, a, data)
    return _store(journal, a["id"], a["kind"], a["symbol"], a.get("model") or "", a.get("prompt_version") or "", res)


def check_filing(journal: Journal, filing_id: str) -> dict | None:
    f = journal.db.execute("SELECT id, symbol, ai_summary FROM filings WHERE id=?", (filing_id,)).fetchone()
    if not f or not f["ai_summary"]:
        return None
    m = journal.db.execute("SELECT model FROM ai_calls WHERE kind='filing_summary' AND ref=? AND outcome='ok' ORDER BY id DESC LIMIT 1",
                           (filing_id,)).fetchone() if _has(journal, "ai_calls") else None
    from .analyst import PROMPT_VERSION
    return _store(journal, f"filing:{f['id']}", "filing", f["symbol"], m["model"] if m else "", PROMPT_VERSION["filing_summary"],
                  check_fs(f["ai_summary"]))


def _has(journal: Journal, table: str) -> bool:
    return journal.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def after_job(store, journal: Journal, job: dict, result: dict) -> dict | None:
    """Called by the AI queue after a job finished (only when ai_checks_enabled is on). Never raises."""
    try:
        out = {"checked": 0, "failed": 0}
        targets = []
        if job.get("kind") == "filing_summary" and result and not result.get("skipped"):
            r = check_filing(journal, job["ref"])
            targets.append(r)
        aid = (result or {}).get("analysis")
        if aid:
            targets.append(check_analysis(store, journal, aid))
            a = journal.analysis(aid)
            if a and a["kind"] == "synthesis":                       # the thesis check made inside the synthesis
                th = (json.loads(a.get("data_json") or "{}").get("thesis") or {}).get("analysis")
                if th:
                    targets.append(check_analysis(store, journal, th))
        for t in targets:
            if t:
                out["checked"] += t["checked"]; out["failed"] += t["failed"]
        return out if out["checked"] else None
    except Exception as e:                                           # a check never fails the analysis
        return {"error": f"{type(e).__name__}: {str(e)[:150]}"}


def results_for(journal: Journal, target: str) -> list[dict]:
    if not _has(journal, "ai_checks"):
        return []
    return [dict(r) for r in journal.db.execute(
        "SELECT * FROM ai_checks WHERE target=? AND checker=? ORDER BY eval_id", (target, CHECKER))]


def warning(journal: Journal, target: str) -> str | None:
    """One line for Telegram when a check failed (V9-4), e.g. '⚠️ Check: 1 of 9 quotes not on the cited page'."""
    bad = [r["summary"] for r in results_for(journal, target) if r["verdict"] == FAIL]
    return ("⚠️ Check: " + "; ".join(bad)) if bad else None


def report_md(journal: Journal, target: str) -> str:
    rows = results_for(journal, target)
    if not rows:
        return ""
    mark = {PASS: "✅ pass", FAIL: "❌ fail", NA: "– n.a."}
    out = ["", "## Automatic checks", "", f"_Code checks of this analysis ({rows[0]['checker']}, {rows[0]['checked_at']}); "
           "evals in ai-eval/ai-prompts-and-evals-explained.md §8.2._", "", "| Eval | Result | What it found |", "|---|---|---|"]
    out += [f"| {r['eval_id']} | {mark.get(r['verdict'], r['verdict'])} | {r['summary']} |" for r in rows]
    fails = [r for r in rows if r["verdict"] == FAIL]
    for r in fails:
        d = json.loads(r["detail"] or "{}")
        items = [i for i in d.get("items", []) if i.get("result") not in ("match", "on cited page")]
        if items:
            out += ["", f"**{r['eval_id']}**"] + [f"- {json.dumps(i, ensure_ascii=False, default=str)}" for i in items[:15]]
    return "\n".join(out)


def run_all(store, journal: Journal, everything: bool = False, aid: str | None = None) -> dict:
    """`ai-eval`: check analyses and filing summaries not yet checked by this checker (all of them with
    `everything`, or one analysis)."""
    ensure(journal)
    done = {r[0] for r in journal.db.execute("SELECT DISTINCT target FROM ai_checks WHERE checker=?", (CHECKER,))}
    out = {"analyses": 0, "filings": 0, "failed_evals": 0}
    if aid:
        ids = [aid.upper()]
    else:
        ids = [r[0] for r in journal.db.execute("SELECT id FROM analyses WHERE kind IN ('mgmt','results','synthesis','thesis') ORDER BY seq")]
    for i in ids:
        if everything or aid or i not in done:
            r = check_analysis(store, journal, i)
            if r:
                out["analyses"] += 1; out["failed_evals"] += r["failed"]
    if not aid:
        for (fid,) in journal.db.execute("SELECT id FROM filings WHERE COALESCE(ai_summary,'') <> ''").fetchall():
            if everything or f"filing:{fid}" not in done:
                r = check_filing(journal, fid)
                if r:
                    out["filings"] += 1; out["failed_evals"] += r["failed"]
    return out


def summary(journal: Journal, exclude: tuple[str, ...] = ()) -> list[dict]:
    """Counts per eval, model and prompt version (this checker's results)."""
    ensure(journal)
    q = ("SELECT eval_id, model, prompt_version, SUM(verdict='pass') p, SUM(verdict='fail') f, SUM(verdict='na') n "
         "FROM ai_checks WHERE checker=?")
    a: list = [CHECKER]
    if exclude:
        q += f" AND symbol NOT IN ({','.join('?' * len(exclude))})"; a += list(exclude)
    return [dict(r) for r in journal.db.execute(q + " GROUP BY eval_id, model, prompt_version ORDER BY eval_id, model, prompt_version", a)]
