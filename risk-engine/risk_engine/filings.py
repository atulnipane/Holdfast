"""Stage 6B filings service: fetch NSE data for holdings and watchlist, parse, and store in journal.db.

Design rules
- One failing data set or stock never stops the rest: every failure is collected and reported.
- A stock's first fetch is *seeded*: stored but marked as already notified, so the 4:15 PM message
  never announces 13 months of old filings as new.
- Results: one XBRL file per quarter (consolidated preferred), latest 2 quarters first, older 2 later.
- If NSE answers "access denied" repeatedly the run stops early (politeness; reported in the summary).
- Nothing here talks to Kite or Gemini, and nothing here changes stops, alerts or GTTs.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from . import nse
from .journal import Journal, ist_now

NSE_DATE = "%d-%m-%Y"          # date format of NSE's from_date / to_date parameters (confirm on first live run)
MAX_CONSECUTIVE_ERRORS = 6     # stop the run if NSE keeps refusing
SYMBOL_ERRORS = ("HTTP 400", "HTTP 404")     # a stock NSE does not know (a US ticker, a typo): reported, never "blocking"

# data sets fetched per mode
MODES = {
    "morning":  ("announcements", "calendar", "actions"),
    "evening":  ("announcements", "results", "insider", "sast"),
    "saturday": ("announcements", "calendar", "actions", "results", "insider", "sast", "shareholding"),
    "backfill": ("announcements", "calendar", "actions", "results", "insider", "sast", "shareholding"),
}
WINDOW_DAYS = {"morning": 4, "evening": 3, "saturday": 9, "backfill": 400}

RESULT_COLS = ("symbol", "isin", "period_end", "period_start", "basis", "audited", "revenue", "other_income",
               "total_income", "expenses", "material_cost", "employee_cost", "finance_cost", "depreciation",
               "exceptional", "pbt", "tax", "net_profit", "eps", "ebitda", "filed_at", "xbrl_url", "source")
FILING_COLS = ("id", "symbol", "isin", "exchange", "category", "cls", "subject", "summary", "nse_summary",
               "filed_at", "pdf_url", "xbrl_url", "material")
OWNERSHIP_COLS = ("id", "symbol", "kind", "person", "category", "action", "quantity", "value", "pct_before",
                  "pct_after", "date_from", "date_to", "filed_at", "mode", "url", "flag")
CALENDAR_COLS = ("symbol", "date", "kind", "purpose", "detail", "source")
ACTION_COLS = ("symbol", "isin", "ex_date", "record_date", "kind", "subject", "ratio_from", "ratio_to", "amount")


def _fit(cols: tuple, row: dict) -> dict:
    """The row with exactly these columns (missing ones None), so batch inserts never see ragged keys."""
    return {c: row.get(c) for c in cols}


def holdings_symbols(store) -> list[str]:
    """Symbols you hold now: the ledger's open tranches plus Kite's last known holdings."""
    from .ledger import build_ledgers
    held = {lg.symbol for lg in build_ledgers(store.trades(), store.settings(), store.stops()).values() if lg.held}
    held |= {r["symbol"] for r in store.live().values() if (r.get("kite_qty") or 0) > 0 and r.get("symbol")}
    return sorted(held)


def pick_quarters(listing: list[dict]) -> list[dict]:
    """One entry per quarter (newest first): the consolidated filing if there is one, else the standalone."""
    by: dict[str, dict] = {}
    for r in listing:                                   # listing is newest first
        cur = by.get(r["period_end"])
        if cur is None or (cur["basis"] != "consolidated" and r["basis"] == "consolidated"):
            by[r["period_end"]] = r
    return [by[k] for k in sorted(by, reverse=True)]


class FilingsService:
    def __init__(self, journal: Journal, client: nse.NSEClient | None = None, today: date | None = None,
                 isin_map: dict[str, str] | None = None, log: Callable[[str], None] | None = None,
                 save_unparsed: str | Path | None = None):
        """`save_unparsed`: a folder where XBRL files with no recognisable figures are saved (public data), so the
        tag mapping can be fixed against real files."""
        self.save_unparsed = Path(save_unparsed) if save_unparsed else None
        self.j = journal
        self.client = client or nse.NSEClient()
        self.today = today or date.today()
        self.isin = isin_map or {}
        self.log = log or (lambda m: None)
        self._errors: list[dict] = []
        self._needs_pdf: list[dict] = []
        self._streak = 0

    # ---------- one guarded call ----------
    def _call(self, symbol: str, dataset: str, fn, *a):
        try:
            out = fn(*a)
            self._streak = 0
            return out
        except nse.NSEError as e:
            self._errors.append({"symbol": symbol, "dataset": dataset, "error": str(e)})
            if not any(code in str(e) for code in SYMBOL_ERRORS):     # only refusals and outages count towards stopping
                self._streak += 1
            self.log(f"{symbol} {dataset}: {e}")
        except Exception as e:                           # a parser surprise must not stop the run
            self._errors.append({"symbol": symbol, "dataset": dataset, "error": f"unexpected: {type(e).__name__}: {e}"})
            self._streak += 1
            self.log(f"{symbol} {dataset}: unexpected {type(e).__name__}: {e}")
        return None

    @property
    def _blocked(self) -> bool:
        return self._streak >= MAX_CONSECUTIVE_ERRORS

    # ---------- the run ----------
    def fetch(self, symbols: list[str], mode: str = "evening", datasets: tuple[str, ...] | None = None) -> dict:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        want = datasets or MODES[mode]
        self._errors, self._needs_pdf, self._streak = [], [], 0
        summary = {"mode": mode, "symbols": 0, "new_filings": [], "new_ownership": [], "new_results": [],
                   "seeded": [], "stored": {}, "errors": [], "needs_pdf": [], "stopped_early": False}
        stored = summary["stored"]
        for sym in sorted({s.strip().upper() for s in symbols if s and s.strip()}):
            if self._blocked:
                summary["stopped_early"] = True
                break
            summary["symbols"] += 1
            first = not self.j.get_meta(f"seeded:{sym}")
            if "announcements" in want:
                new, n_rows = self._announcements(sym, mode, first)
                summary["new_filings"] += new
                stored["filings"] = stored.get("filings", 0) + n_rows
            if "calendar" in want and not self._blocked:
                stored["calendar"] = stored.get("calendar", 0) + self._calendar(sym)
            if "actions" in want and not self._blocked:
                stored["corporate_actions"] = stored.get("corporate_actions", 0) + self._actions(sym)
            for ds in ("insider", "sast", "shareholding"):
                if ds in want and not self._blocked:
                    new = self._ownership(sym, ds)
                    stored["ownership"] = stored.get("ownership", 0) + len(new)
                    if not first:
                        summary["new_ownership"] += new
            if "results" in want and not self._blocked and (mode != "evening" or self._results_due(sym)):
                got = self._results(sym, upto=self.QUARTERS_PER_ROUND if mode == "backfill" else 2)
                if not first:                             # a first fetch is history, not news
                    summary["new_results"] += got
                stored["results"] = stored.get("results", 0) + len(got)
            if first and "announcements" in want:
                self.j.mark_symbol_seen(sym)                  # its ownership rows and results are history too
                self.j.set_meta(f"seeded:{sym}", ist_now().isoformat(timespec="seconds"))
                summary["seeded"].append(sym)
        summary["stopped_early"] = summary["stopped_early"] or self._blocked
        summary["errors"] = list(self._errors)
        summary["needs_pdf"] = list(self._needs_pdf)
        self.j.set_meta("filings:last_run", {"at": ist_now().isoformat(timespec="seconds"), "mode": mode,
                                              "symbols": summary["symbols"], "errors": len(self._errors),
                                              "error_list": self._errors[:50], "stopped_early": summary["stopped_early"]})
        return summary

    # ---------- data sets ----------
    def _announcements(self, sym: str, mode: str, first: bool) -> tuple[list[dict], int]:
        """(new non-routine filings to announce, rows stored)."""
        frm = (self.today - timedelta(days=WINDOW_DAYS["backfill" if first else mode])).strftime(NSE_DATE)
        raw = self._call(sym, "announcements", self.client.announcements, sym, frm, self.today.strftime(NSE_DATE))
        if raw is None:
            return [], 0
        rows = [_fit(FILING_COLS, r) for r in nse.parse_announcements(raw, sym)]
        for r in rows:
            r["isin"] = r["isin"] or self.isin.get(sym, "")
        new_ids = self.j.new_filing_ids([r["id"] for r in rows])
        self.j.upsert("filings", rows, keep=("ai_summary", "notified_at"))
        if first:                                         # seed silently: old filings are not news
            self.j.mark_notified([r["id"] for r in rows])
            return [], len(rows)
        return [r for r in rows if r["id"] in new_ids and r["cls"] != "routine"], len(rows)

    def _calendar(self, sym: str) -> int:
        bm = self._call(sym, "board_meetings", self.client.board_meetings, sym)
        ev = self._call(sym, "event_calendar", self.client.event_calendar, sym)
        if bm is None and ev is None:
            return 0
        rows = [_fit(CALENDAR_COLS, r) for r in nse.parse_calendar(bm or [], ev or [], sym)]
        self.j.upsert("calendar", rows)
        return len(rows)

    def _actions(self, sym: str) -> int:
        raw = self._call(sym, "corporate_actions", self.client.corporate_actions, sym)
        if raw is None:
            return 0
        rows = [_fit(ACTION_COLS, r) for r in nse.parse_corporate_actions(raw, sym)]
        for r in rows:
            r["isin"] = r["isin"] or self.isin.get(sym, "")
        self.j.upsert("corporate_actions", rows)
        return len(rows)

    def _ownership(self, sym: str, dataset: str) -> list[dict]:
        fetch, parse = {"insider": (self.client.insider_trades, nse.parse_insider),
                        "sast": (self.client.sast, nse.parse_sast),
                        "shareholding": (self.client.shareholding, nse.parse_shareholding)}[dataset]
        raw = self._call(sym, dataset, fetch, sym)
        if raw is None:
            return []
        rows = [_fit(OWNERSHIP_COLS, r) for r in parse(raw, sym)]
        rows = [r for r in rows if r["id"]]
        have = {x["id"] for x in self.j.db.execute(
            "SELECT id FROM ownership WHERE symbol=? AND id LIKE ?", (sym, {"insider": "PIT:", "sast": "SAST:",
                                                                         "shareholding": "SHP:"}[dataset] + "%"))}
        self.j.upsert("ownership", rows)
        return [r for r in rows if r["id"] not in have]

    # ---------- results (XBRL) ----------
    def _results_due(self, sym: str) -> bool:
        """The daily run checks results only when it matters: fewer than 2 quarters stored, or a results
        filing in the last few days. (Saturday and back-fill always check.)"""
        if len(self.j.results(sym, limit=3)) < 2:
            return True
        since = (self.today - timedelta(days=WINDOW_DAYS["evening"] + 1)).isoformat()
        return bool(self.j.filings(symbol=sym, since=since, cls="results", limit=1))

    def _results(self, sym: str, upto: int = 2, skip: int = 0) -> list[dict]:
        """Store the quarters [skip, skip+upto) of the newest-first quarter list that are not stored yet."""
        integ = self._call(sym, "integrated_results", self.client.integrated_results, sym)
        legacy = self._call(sym, "financial_results", self.client.financial_results, sym)
        if integ is None and legacy is None:
            return []
        quarters = pick_quarters(nse.merged_results_list(integ or [], legacy or [], sym))
        have = {r["period_end"] for r in self.j.results(sym, limit=100)}
        pending = self.j.get_meta(f"needs_pdf:{sym}", {})             # quarters whose XBRL had no usable figures
        got = []
        for q in quarters[skip:skip + upto]:
            if q["period_end"] in have or q["period_end"] in pending or self._blocked:
                continue
            xml = self._call(sym, "xbrl", self.client.file, q["xbrl_url"])
            if xml is None:
                continue
            meta = {"symbol": sym, "isin": self.isin.get(sym, ""), "period_end": q["period_end"],
                    "period_start": q["period_start"], "basis": q["basis"], "audited": q["audited"],
                    "filed_at": q["filed_at"], "xbrl_url": q["xbrl_url"]}
            try:
                row = nse.parse_results_xbrl(xml, meta)
            except Exception as e:
                row = None
                self._errors.append({"symbol": sym, "dataset": "xbrl", "error": f"parse: {type(e).__name__}: {e}"})
            if row is None:                               # integrated tag names unconfirmed: the PDF fallback takes over
                pending[q["period_end"]] = q["xbrl_url"]
                self.j.set_meta(f"needs_pdf:{sym}", pending)         # remembered: never re-downloaded, queued for the PDF route
                self._needs_pdf.append({"symbol": sym, "period_end": q["period_end"], "basis": q["basis"],
                                        "xbrl_url": q["xbrl_url"]})
                self._save_unparsed(sym, q["period_end"], xml)
                continue
            row = _fit(RESULT_COLS, row)
            self.j.upsert("results", [row])
            got.append(row)
        return got

    def _save_unparsed(self, sym: str, period_end: str, xml: bytes):
        if not self.save_unparsed:
            return
        try:
            self.save_unparsed.mkdir(parents=True, exist_ok=True)
            (self.save_unparsed / f"xbrl_unparsed_{sym}_{period_end}.xml").write_bytes(xml)
        except OSError:
            pass                                                     # a diagnostic copy is never worth failing a run

    # ---------- back-fill (decision 6B-4): round 1 = the latest 4 quarters for every stock, holdings first;
    #            round 2 = the 4 quarters before those, only after round 1 is done for every stock; then stop (8) ----------
    QUARTERS_PER_ROUND = 4

    def backfill_state(self, sym: str) -> dict:
        return self.j.get_meta(f"backfill:{sym}", {"round1": None, "round2": None})

    def next_round(self, symbols: list[str]) -> int | None:
        """1 while any stock still needs round 1, then 2 while any needs round 2, then None (done)."""
        for r in (1, 2):
            if any(not self.backfill_state(s).get(f"round{r}") for s in symbols):
                return r
        return None

    def backfill(self, symbols: list[str], round_: int | None = None) -> dict:
        """Back-fill in the given order (holdings first, then watchlist). `round_` None picks the next round due.
        A stock is marked done only when it finished without errors, so a re-run continues where it stopped."""
        order = list(dict.fromkeys(s.strip().upper() for s in symbols if s and s.strip()))
        round_ = round_ or self.next_round(order)
        out = {"round": round_, "done": [], "skipped": [], "errors": [], "needs_pdf": [], "stopped_early": False}
        if round_ is None:
            out["complete"] = True
            return out
        if round_ not in (1, 2):
            raise ValueError("round must be 1 or 2")
        for sym in order:
            st = self.backfill_state(sym)
            if st.get(f"round{round_}"):
                out["skipped"].append(sym)
                continue
            if round_ == 1:
                r = self.fetch([sym], mode="backfill")
                errs, stopped, pdf = r["errors"], r["stopped_early"], r["needs_pdf"]
            else:
                self._errors, self._needs_pdf, self._streak = [], [], 0
                self._results(sym, upto=self.QUARTERS_PER_ROUND, skip=self.QUARTERS_PER_ROUND)
                errs, stopped, pdf = list(self._errors), self._blocked, list(self._needs_pdf)
            out["errors"] += errs
            out["needs_pdf"] += pdf
            if not errs:
                st[f"round{round_}"] = ist_now().isoformat(timespec="seconds")
                self.j.set_meta(f"backfill:{sym}", st)
                out["done"].append(sym)
            if stopped:
                out["stopped_early"] = True
                break
        return out
