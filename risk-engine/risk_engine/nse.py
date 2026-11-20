"""NSE corporate filings: a polite read-only client, and parsers into journal rows.

Confirmed from your connection (Nov 2026 probes): the /api/ data endpoints answer without a browser session;
the home page and quote pages are blocked (not needed); BSE is blocked entirely. Endpoints are unofficial and may
change: every failure is reported, never fatal.
"""
from __future__ import annotations

import gzip
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime

BASE = "https://www.nseindia.com/api/"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9",
           "Accept-Encoding": "gzip, deflate", "Referer": "https://www.nseindia.com/"}


class NSEError(Exception):
    pass


class NSEClient:
    def __init__(self, pause: float = 1.5, timeout: int = 40, opener=None):
        self.pause, self.timeout, self._last = pause, timeout, 0.0
        self._open = opener or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout))

    def _get(self, url: str, accept: str | None = None) -> bytes:
        wait = self.pause - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={**HEADERS, **({"Accept": accept} if accept else {})})
        try:
            with self._open(req, timeout=self.timeout) as r:
                body = r.read()
                enc = (r.headers.get("Content-Encoding") or "").lower()
                body = gzip.decompress(body) if enc == "gzip" else zlib.decompress(body) if enc == "deflate" else body
        except urllib.error.HTTPError as e:
            raise NSEError(f"{url.split('?')[0].rsplit('/', 1)[-1]}: HTTP {e.code}") from None
        except Exception as e:
            raise NSEError(f"{url.split('?')[0].rsplit('/', 1)[-1]}: {e}") from None
        finally:
            self._last = time.time()
        if body[:200].lower().find(b"access denied") >= 0:
            raise NSEError(f"{url.split('?')[0].rsplit('/', 1)[-1]}: access denied")
        return body

    def api(self, path: str, **params):
        q = urllib.parse.urlencode({"index": "equities", **params})
        body = self._get(f"{BASE}{path}?{q}")
        try:
            return json.loads(body)
        except ValueError:
            raise NSEError(f"{path}: not JSON") from None

    def file(self, url: str) -> bytes:
        return self._get(url, accept="*/*")

    # one call per data set
    def announcements(self, symbol, from_date, to_date):
        return self.api("corporate-announcements", symbol=symbol, from_date=from_date, to_date=to_date)

    def board_meetings(self, symbol):
        return self.api("corporate-board-meetings", symbol=symbol)

    def event_calendar(self, symbol):
        return self.api("event-calendar", symbol=symbol)

    def financial_results(self, symbol):
        return self.api("corporates-financial-results", symbol=symbol, period="Quarterly")

    def integrated_results(self, symbol):
        """Results filed since 2025 (SEBI Integrated Filing): March 2025 onwards, with XBRL links."""
        return self.api("integrated-filing-results", symbol=symbol, type="Integrated Filing- Financials")

    def corporate_actions(self, symbol):
        return self.api("corporates-corporateActions", symbol=symbol)

    def insider_trades(self, symbol):
        return self.api("corporates-pit", symbol=symbol)          # works only without date parameters

    def sast(self, symbol):
        return self.api("corporate-sast-reg29", symbol=symbol)

    def shareholding(self, symbol):
        return self.api("corporate-share-holdings-master", symbol=symbol)


# ---------------- helpers ----------------

def ts(s: str | None) -> str | None:
    """'13-Nov-2026 17:10:26' / '13-Nov-2026' / '30-SEP-2026' / '05-Oct-2026 12:43' → ISO."""
    if not s or s in ("None", "-"):
        return None
    s = s.strip()
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s.title() if "%b" in fmt or "%B" in fmt else s, fmt)
            return d.isoformat(timespec="seconds") if "%H" in fmt else d.date().isoformat()
        except ValueError:
            continue
    return None


def num(v) -> float | None:
    if v in (None, "", "None", "-", "NA", "Nil"):
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def rows_of(d):
    return d if isinstance(d, list) else (d or {}).get("data", []) if isinstance(d, dict) else []


# ---------------- announcements → filings ----------------

ROUTINE = ("trading window", "certificate under sebi", "newspaper publication", "committee meeting",
           "compliance certificate", "loss of share certificate", "duplicate share", "reg. 74", "regulation 74",
           "monitoring agency", "closure of trading", "shareholders meeting", "book closure", "iepf",
           "business responsibility", "brsr", "e-mail address", "email address", "saksham niveshak",
           "investor education", "esg rating")
MATERIAL = ("acquisition", "order", "contract", "credit rating", "change in auditor", "resignation", "appointment",
            "change in management", "record date", "dividend", "bonus", "split", "sub-division", "buyback", "buy back",
            "fund rais", "preferential", "qip", "rights issue", "amalgamation", "merger", "demerger", "litigation",
            "insolvency", "default", "fraud", "news verification", "clarification", "capacity", "expansion",
            "commission", "plant", "approval", "launch", "press release", "allotment", "pledge", "encumbrance",
            "warrant", "divest", "joint venture", "agreement",
            # regulatory: critical for pharma and regulated businesses
            "usfda", "us fda", "fda", "inspection", "warning letter", "form 483", "observation", "establishment inspection",
            "recall", "import alert", "penalty", "show cause", "sebi order", "administrative warning", "tax demand",
            "search and seizure", "raid", "enforcement",
            # management
            "retirement", "cessation", "ceo", "cfo", "managing director", "chief", "key managerial")


def classify(category: str, text: str) -> tuple[str, str]:
    """(class, subtype). Classes: results, call, ownership, material, routine."""
    c, t = (category or "").lower(), (text or "").lower()
    both = c + " | " + t
    if "newspaper" in both:
        return "routine", "newspaper"
    if "trading window" in both or "closure of trading" in both or "certificate under sebi" in both:
        return "routine", "routine"          # these cite the Insider Trading Regulations but are notices, not trades
    if "transcript" in t:
        return "call", "transcript"
    if "investor presentation" in both:
        return "call", "presentation"
    if "analysts/institutional investor meet" in c or "con. call" in c:
        sub = "recording" if ("recording" in t or "audio" in t) else "schedule"
        return "call", sub
    if ("financial result" in both or "outcome of board meeting" in c) and "newspaper" not in both:
        if "financial result" in t or "results" in t:
            return "results", "results"
        return "material", "board_outcome"
    if ("sast" in both or "takeover regulations" in both or "substantial acquisition" in both
            or "insider trading" in both or "regulation 7(2)" in both or "reg 7(2)" in both):
        return "ownership", "disclosure"
    if "shareholding pattern" in both:
        return "ownership", "shareholding"
    if any(k in both for k in ("usfda", "us fda", "warning letter", "form 483", "import alert", "recall",
                               "administrative warning", "show cause", "penalty")):
        return "material", "regulatory"
    if any(k in both for k in ROUTINE):
        return "routine", "routine"
    if any(k in both for k in MATERIAL):
        return "material", "material"
    return "routine", "other"


def parse_announcements(data, symbol: str) -> list[dict]:
    out = []
    for r in rows_of(data):
        text = re.sub(r"\s+", " ", r.get("attchmntText") or "").strip()
        cls, sub = classify(r.get("desc", ""), text)
        out.append({
            "id": f"NSE:{r.get('seq_id') or r.get('dt')}:{r.get('symbol', symbol)}",
            "symbol": r.get("symbol") or symbol, "isin": r.get("sm_isin") or "", "exchange": "NSE",
            "category": r.get("desc") or "", "cls": cls if sub != "board_outcome" else "material",
            "subject": sub, "summary": text, "nse_summary": (r.get("voiceSummary") if r.get("voiceSummary") not in (None, "None") else None),
            "filed_at": ts(r.get("an_dt") or r.get("sort_date")), "pdf_url": r.get("attchmntFile") or "",
            "xbrl_url": "", "material": int(cls in ("results", "material", "call", "ownership") and sub not in ("schedule",)),
        })
    return out


# ---------------- calendar ----------------

def parse_calendar(board_meetings, event_calendar, symbol: str) -> list[dict]:
    rows = {}
    for r in rows_of(event_calendar):
        d = ts(r.get("date"))
        if not d:
            continue
        purpose = r.get("purpose") or ""
        kind = "results" if "result" in purpose.lower() else "board_meeting"
        rows[(d, kind)] = {"symbol": symbol, "date": d, "kind": kind, "purpose": purpose,
                           "detail": (r.get("bm_desc") or "")[:400], "source": "nse_event_calendar"}
    for r in rows_of(board_meetings):
        d = ts(r.get("bm_date"))
        if not d:
            continue
        purpose, desc = r.get("bm_purpose") or "", r.get("bm_desc") or ""
        if purpose.lower() == "board meeting intimation":
            kind = "board_meeting"
        else:
            kind = "results" if "result" in (purpose + desc).lower() else "board_meeting"
        key = (d, kind)
        if key not in rows or rows[key]["source"] != "nse_event_calendar":
            rows[key] = {"symbol": symbol, "date": d, "kind": kind, "purpose": purpose, "detail": desc[:400],
                         "source": "nse_board_meetings"}
    # a results meeting makes the plain board-meeting entry on the same day redundant
    for (d, k) in list(rows):
        if k == "board_meeting" and (d, "results") in rows:
            del rows[(d, k)]
    return list(rows.values())


# ---------------- corporate actions ----------------

def parse_corporate_actions(data, symbol: str) -> list[dict]:
    out = []
    for r in rows_of(data):
        subj = re.sub(r"\s+", " ", (r.get("subject") or "")).strip()
        s = subj.lower()
        kind, rf, rt, amt = "other", None, None, None
        m = re.search(r"bonus\s*(\d+)\s*:\s*(\d+)", s)
        if m:
            kind, rf, rt = "bonus", float(m.group(1)), float(m.group(2))     # new : held
        elif "split" in s or "sub-division" in s:
            m = re.search(r"rs\.?\s*([\d.]+).*?(?:re|rs)\.?\s*([\d.]+)", s)
            kind = "split"
            if m:
                rf, rt = float(m.group(1)), float(m.group(2))                # old face value, new face value
        elif "dividend" in s:
            kind = "dividend"
            vals = [float(v) for v in re.findall(r"(?:rs|re)\.?\s*([\d.]+)", s)]
            amt = sum(vals) if vals else None
        elif "rights" in s:
            kind = "rights"
        elif "buy" in s and "back" in s:
            kind = "buyback"
        elif "annual general meeting" in s:
            kind = "agm"
        out.append({"symbol": r.get("symbol") or symbol, "isin": r.get("isin") or "", "ex_date": ts(r.get("exDate")),
                    "record_date": ts(r.get("recDate")), "kind": kind, "subject": subj, "ratio_from": rf,
                    "ratio_to": rt, "amount": amt})
    return [x for x in out if x["ex_date"]]


def share_multiplier(action: dict) -> float:
    """How many shares one share becomes on the ex-date (prices divide by this)."""
    if action["kind"] == "bonus" and action["ratio_from"] and action["ratio_to"]:
        return (action["ratio_from"] + action["ratio_to"]) / action["ratio_to"]
    if action["kind"] == "split" and action["ratio_from"] and action["ratio_to"]:
        return action["ratio_from"] / action["ratio_to"]
    return 1.0


# ---------------- ownership: insider, promoter (SAST), shareholding ----------------

def parse_insider(data, symbol: str) -> list[dict]:
    out = []
    for r in rows_of(data):
        side = (r.get("tdpTransactionType") or "").lower()
        qty, val = num(r.get("secAcq")), num(r.get("secVal"))
        cat = r.get("personCategory") or ""
        flag = "promoter_sell" if ("promoter" in cat.lower() and side == "sell") else ""
        out.append({"id": f"PIT:{r.get('did') or r.get('pid')}:{symbol}", "symbol": r.get("symbol") or symbol,
                    "kind": "insider", "person": r.get("acqName") or "", "category": cat, "action": side or "",
                    "quantity": qty, "value": val, "pct_before": num(r.get("befAcqSharesPer")),
                    "pct_after": num(r.get("afterAcqSharesPer")), "date_from": ts(r.get("acqfromDt")),
                    "date_to": ts(r.get("acqtoDt")), "filed_at": ts(r.get("date")) or ts(r.get("intimDt")),
                    "mode": r.get("acqMode") or "", "url": r.get("xbrl") or "", "flag": flag})
    return out


def parse_sast(data, symbol: str) -> list[dict]:
    out = []
    for r in rows_of(data):
        sale = (r.get("acqSaleType") or "").lower().startswith("sale") or bool(num(r.get("noOfShareSale")))
        dates = (r.get("acquirerDate") or "").split(" to ")
        promoter = (r.get("promoterType") or "").upper() == "Y"
        out.append({"id": f"SAST:{r.get('application_no')}:{symbol}", "symbol": r.get("symbol") or symbol,
                    "kind": "promoter" if promoter else "substantial", "person": r.get("acquirerName") or "",
                    "category": "Promoter" if promoter else "Acquirer", "action": "sell" if sale else "buy",
                    "quantity": num(r.get("noOfShareSale") if sale else r.get("noOfShareAcq")), "value": None,
                    "pct_before": None, "pct_after": num(r.get("totAftShare")),
                    "date_from": ts(dates[0]) if dates and dates[0] else None,
                    "date_to": ts(dates[-1]) if dates and dates[-1] else None,
                    "filed_at": ts(r.get("timestamp") or r.get("sysTime")), "mode": r.get("acquisitionMode") or "",
                    "url": r.get("attachement") or "", "flag": "promoter_sell" if (promoter and sale) else ""})
    return out


def parse_shareholding(data, symbol: str) -> list[dict]:
    """One ownership row per quarter (promoter %), flagged on ANY change from the previous quarter, up or down
    (decision 6B-8: even 80% to 79.9% matters)."""
    rows = [r for r in rows_of(data) if ts(r.get("date"))]
    rows.sort(key=lambda r: ts(r.get("date")))
    out, prev = [], None
    for r in rows:
        pct = num(r.get("pr_and_prgrp"))
        flag = ""
        if prev is not None and pct is not None and round(pct - prev, 4) != 0:
            flag = "promoter_up" if pct > prev else "promoter_down"
        out.append({"id": f"SHP:{r.get('recordId')}:{symbol}", "symbol": r.get("symbol") or symbol,
                    "kind": "shareholding", "person": "Promoter & promoter group", "category": "Promoter",
                    "action": "", "quantity": None, "value": None, "pct_before": prev, "pct_after": pct,
                    "date_from": ts(r.get("date")), "date_to": ts(r.get("date")),
                    "filed_at": ts(r.get("submissionDate") or r.get("broadcastDate")), "mode": "quarterly pattern",
                    "url": r.get("xbrl") or "", "flag": flag})
        prev = pct if pct is not None else prev
    return out


# ---------------- results: list and XBRL ----------------

def parse_results_list(data, symbol: str) -> list[dict]:
    """Quarterly results with their XBRL links, newest first (NSE's own order is not by date)."""
    out = []
    for r in rows_of(data):
        if (r.get("period") or "").lower() != "quarterly" or not str(r.get("xbrl", "")).startswith("http"):
            continue
        out.append({"symbol": r.get("symbol") or symbol, "period_end": ts(r.get("toDate")),
                    "period_start": ts(r.get("fromDate")),
                    "basis": "consolidated" if (r.get("consolidated") or "").lower() == "consolidated" else "standalone",
                    "audited": r.get("audited") or "", "filed_at": ts(r.get("broadCastDate") or r.get("filingDate")),
                    "xbrl_url": r["xbrl"]})
    return sorted(out, key=lambda x: (x["period_end"] or "", x["basis"]), reverse=True)


def parse_integrated_list(data, symbol: str) -> list[dict]:
    out = []
    for r in rows_of(data):
        if "financials" not in (r.get("type") or "").lower():
            continue
        url = r.get("xbrl") if str(r.get("xbrl", "")).startswith("http") else None
        if not url:
            continue
        out.append({"symbol": r.get("symbol") or symbol, "period_end": ts(r.get("qe_Date")), "period_start": None,
                    "basis": "consolidated" if (r.get("consolidated") or "").lower() == "consolidated" else "standalone",
                    "audited": r.get("audited") or "", "filed_at": ts(r.get("broadcast_Date")), "xbrl_url": url})
    return sorted(out, key=lambda x: (x["period_end"] or "", x["basis"]), reverse=True)


def merged_results_list(integrated, legacy, symbol: str) -> list[dict]:
    """Integrated filings (2025 onwards) win over the legacy list for the same quarter and basis."""
    seen, out = set(), []
    for r in parse_integrated_list(integrated, symbol) + parse_results_list(legacy, symbol):
        k = (r["period_end"], r["basis"])
        if r["period_end"] and k not in seen:
            seen.add(k)
            out.append(r)
    return sorted(out, key=lambda x: (x["period_end"], x["basis"]), reverse=True)


XBRL_FIELDS = {
    "revenue": "RevenueFromOperations", "other_income": "OtherIncome", "total_income": "Income",
    "expenses": "Expenses", "material_cost": "CostOfMaterialsConsumed", "employee_cost": "EmployeeBenefitExpense",
    "finance_cost": "FinanceCosts", "depreciation": "DepreciationDepletionAndAmortisationExpense",
    "exceptional": "ExceptionalItemsBeforeTax", "pbt": "ProfitBeforeTax", "tax": "TaxExpense",
    "net_profit": "ProfitLossForPeriod", "eps": "BasicEarningsLossPerShareFromContinuingOperations",
}


def _quarter_context(x: str, period_end: str | None) -> str | None:
    """The context ID covering the quarter: ends on the period end and lasts about three months.
    Legacy files label it 'OneD'; integrated filings may label it differently, so dates decide."""
    best = None
    for cid, body in re.findall(r'<(?:xbrli:)?context\s+id="([^"]+)"[^>]*>(.*?)</(?:xbrli:)?context>', x, re.S):
        st = re.search(r"<(?:xbrli:)?startDate>([^<]+)<", body)
        en = re.search(r"<(?:xbrli:)?endDate>([^<]+)<", body)
        if not (st and en) or "segment" in body.lower() or "scenario" in body.lower():
            continue
        try:
            days = (datetime.fromisoformat(en.group(1).strip()[:10]) - datetime.fromisoformat(st.group(1).strip()[:10])).days
        except ValueError:
            continue
        if period_end and en.group(1).strip()[:10] != period_end:
            continue
        if 80 <= days <= 100 and (best is None or cid == "OneD"):
            best = cid
    return best


def parse_results_xbrl(xml: str | bytes, meta: dict) -> dict | None:
    """The quarter's figures from an NSE results XBRL file (legacy or integrated). Amounts in rupees; EBITDA derived."""
    x = xml.decode("utf-8", "ignore") if isinstance(xml, bytes) else xml
    ctx_id = _quarter_context(x, meta.get("period_end")) or _quarter_context(x, None) or "OneD"
    facts: dict[str, str] = {}
    for name, attrs, val in re.findall(r"<[\w-]+:([A-Za-z]+)\s+([^>]*)>([^<]*)</", x):
        ctx = re.search(r'contextRef="([^"]+)"', attrs)
        if ctx and ctx.group(1) == ctx_id and name not in facts:
            facts[name] = val.strip()
    if "RevenueFromOperations" not in facts and "Income" not in facts:
        return None
    row = {**{k: None for k in XBRL_FIELDS}, **meta}
    for k, tag in XBRL_FIELDS.items():
        row[k] = num(facts.get(tag))
    if row["eps"] is None:
        row["eps"] = num(facts.get("BasicEarningsLossPerShare"))
    if row["pbt"] is not None:
        row["ebitda"] = row["pbt"] + (row["finance_cost"] or 0) + (row["depreciation"] or 0) - (row["exceptional"] or 0) \
            - (row["other_income"] or 0)
    else:
        row["ebitda"] = None
    end, start = facts.get("DateOfEndOfReportingPeriod"), facts.get("DateOfStartOfReportingPeriod")
    row["period_end"] = row.get("period_end") or end
    row["period_start"] = row.get("period_start") or start
    nat = (facts.get("NatureOfReportStandaloneConsolidated") or "").lower()
    if nat:
        row["basis"] = "consolidated" if "consolidated" in nat else "standalone"
    row["audited"] = facts.get("WhetherResultsAreAuditedOrUnaudited") or row.get("audited")
    row["source"] = "xbrl"
    return row
