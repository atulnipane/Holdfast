"""Stage 6B filings service: fetch, seed, report only what is new, survive failures. Offline, on real NSE samples."""
import copy
import json
from datetime import date
from pathlib import Path

import pytest

from risk_engine import nse
from risk_engine.filings import MAX_CONSECUTIVE_ERRORS, FilingsService, holdings_symbols, pick_quarters
from risk_engine.journal import Journal
from risk_engine.store import Store

from .helpers import trades

F = Path(__file__).parent / "fixtures" / "nse"
load = lambda name: json.loads((F / name).read_text())
XBRL = (F / "xbrl_results_ASIANPAINT.xml").read_text()


class FakeNSE:
    """Serves the saved ASIANPAINT responses for any symbol; records calls; can fail on chosen methods."""

    def __init__(self, fail=(), fail_all=False, bad=()):
        self.bad = set(bad)
        self.data = {
            "announcements": load("nse_ASIANPAINT_announcements.json"), "board_meetings": load("nse_ASIANPAINT_board_meetings.json"),
            "event_calendar": load("nse_ASIANPAINT_event_calendar.json"), "financial_results": load("nse_ASIANPAINT_financial_results.json"),
            "integrated_results": load("nse_ASIANPAINT_integrated_results.json"),
            "corporate_actions": load("nse_ASIANPAINT_corporate_actions.json"), "insider_trades": load("nse_ASIANPAINT_insider_pit.json"),
            "sast": load("nse_ASIANPAINT_sast_reg29.json"), "shareholding": load("nse_ASIANPAINT_shareholding.json"),
        }
        self.fail, self.fail_all, self.calls = set(fail), fail_all, []

    def _do(self, name, *args):
        self.calls.append((name, *args))
        if args and args[0] in self.bad:                       # a symbol NSE does not know
            raise nse.NSEError(f"{name}: HTTP 404")
        if self.fail_all or name in self.fail:
            raise nse.NSEError(f"{name}: access denied" if self.fail_all else f"{name}: HTTP 500")
        return copy.deepcopy(self.data[name])

    def announcements(self, symbol, frm, to): return self._do("announcements", symbol, frm, to)
    def board_meetings(self, symbol): return self._do("board_meetings", symbol)
    def event_calendar(self, symbol): return self._do("event_calendar", symbol)
    def financial_results(self, symbol): return self._do("financial_results", symbol)
    def integrated_results(self, symbol): return self._do("integrated_results", symbol)
    def corporate_actions(self, symbol): return self._do("corporate_actions", symbol)
    def insider_trades(self, symbol): return self._do("insider_trades", symbol)
    def sast(self, symbol): return self._do("sast", symbol)
    def shareholding(self, symbol): return self._do("shareholding", symbol)

    def file(self, url):
        self.calls.append(("file", url))
        if self.fail_all or "file" in self.fail:
            raise nse.NSEError("xbrl: HTTP 500")
        return XBRL.encode()

    def n(self, name): return sum(1 for c in self.calls if c[0] == name)


def svc(client=None, today=date(2026, 11, 17), **kw):
    j = Journal(":memory:")
    return FilingsService(j, client or FakeNSE(), today=today, **kw), j


# ---------- seeding: the first fetch is history, not news ----------

def test_first_fetch_is_seeded_silently():
    s, j = svc()
    out = s.fetch(["ASIANPAINT"], mode="saturday")
    assert out["seeded"] == ["ASIANPAINT"] and out["new_filings"] == [] and out["new_ownership"] == [] and out["new_results"] == []
    assert j.stats()["filings"] == 118
    assert j.filings(unnotified=True) == []                    # nothing waiting to be announced
    assert j.stats()["calendar"] > 0 and j.stats()["corporate_actions"] > 0 and j.stats()["ownership"] > 0
    assert [r["period_end"] for r in j.results("ASIANPAINT")] == ["2026-09-30", "2026-06-30"]
    assert out["errors"] == []


def test_later_fetch_reports_only_new_non_routine_items():
    c = FakeNSE()
    full = c.data["announcements"]
    rows = full["data"] if isinstance(full, dict) else full
    newest = sorted(rows, key=lambda r: r["an_dt"], reverse=True)
    kept_back = [r for r in newest if nse.classify(r.get("desc", ""), r.get("attchmntText", ""))[0] != "routine"][:2]
    routine_back = [r for r in newest if nse.classify(r.get("desc", ""), r.get("attchmntText", ""))[0] == "routine"][:1]
    held = {id(r) for r in kept_back + routine_back}
    trimmed = [r for r in rows if id(r) not in held]
    c.data["announcements"] = {"data": trimmed} if isinstance(full, dict) else trimmed
    pit = c.data["insider_trades"]
    pit_rows = pit["data"] if isinstance(pit, dict) else pit
    c.data["insider_trades"] = {"data": pit_rows[1:]} if isinstance(pit, dict) else pit_rows[1:]
    s, j = svc(c)
    s.fetch(["ASIANPAINT"], mode="saturday")                       # seed with a slightly older picture
    c.data["announcements"], c.data["insider_trades"] = full, pit      # NSE now has more
    out = s.fetch(["ASIANPAINT"], mode="evening")
    assert len(out["new_filings"]) == 2                       # the two non-routine items, not the routine one
    assert all(f["cls"] != "routine" for f in out["new_filings"])
    assert len(out["new_ownership"]) == 1
    assert len(j.filings(unnotified=True, limit=500)) == 3    # all three stored and awaiting notification
    again = s.fetch(["ASIANPAINT"], mode="evening")
    assert again["new_filings"] == [] and again["new_ownership"] == []        # nothing new the second time


def test_ai_summary_and_notified_survive_a_refetch():
    s, j = svc()
    s.fetch(["ASIANPAINT"], mode="saturday")
    fid = j.filings(limit=1)[0]["id"]
    j.db.execute("UPDATE filings SET ai_summary='kept' WHERE id=?", (fid,)); j.db.commit()
    s.fetch(["ASIANPAINT"], mode="saturday")
    row = j.db.execute("SELECT ai_summary, notified_at FROM filings WHERE id=?", (fid,)).fetchone()
    assert row["ai_summary"] == "kept" and row["notified_at"]


# ---------- failures never stop the run ----------

def test_one_failing_data_set_is_reported_and_the_rest_stored():
    s, j = svc(FakeNSE(fail={"insider_trades"}))
    out = s.fetch(["ASIANPAINT"], mode="saturday")
    assert [(e["symbol"], e["dataset"]) for e in out["errors"]] == [("ASIANPAINT", "insider")]
    assert j.stats()["filings"] == 118 and len(j.results("ASIANPAINT")) == 2
    assert j.ownership("ASIANPAINT")                                # sast and shareholding still stored


def test_run_stops_early_when_nse_keeps_refusing():
    c = FakeNSE(fail_all=True)
    s, j = svc(c)
    out = s.fetch([f"S{i}" for i in range(10)], mode="evening")
    assert out["stopped_early"] and out["symbols"] < 10
    assert len(out["errors"]) >= MAX_CONSECUTIVE_ERRORS and j.stats()["filings"] == 0


def test_xbrl_without_figures_is_queued_for_the_pdf_route_not_retried_and_not_an_error(tmp_path):
    c = FakeNSE()
    c.file = lambda url: (c.calls.append(("file", url)) or b"<xbrli:xbrl></xbrli:xbrl>")
    j = Journal(":memory:")
    s = FilingsService(j, c, today=date(2026, 11, 17), save_unparsed=tmp_path / "fx")
    out = s.fetch(["ASIANPAINT"], mode="saturday")
    assert j.results("ASIANPAINT") == [] and out["errors"] == []                       # not an error: the PDF route will handle it
    assert [n["period_end"] for n in out["needs_pdf"]] == ["2026-09-30", "2026-06-30"]
    assert set(j.get_meta("needs_pdf:ASIANPAINT")) == {"2026-09-30", "2026-06-30"}      # remembered for the PDF fallback
    assert sorted(p.name for p in (tmp_path / "fx").iterdir()) == ["xbrl_unparsed_ASIANPAINT_2026-06-30.xml",
                                                                    "xbrl_unparsed_ASIANPAINT_2026-09-30.xml"]
    n_files = c.n("file")
    again = s.fetch(["ASIANPAINT"], mode="saturday")
    assert c.n("file") == n_files and again["needs_pdf"] == []                    # never re-downloaded
    assert s.backfill(["ASIANPAINT"], 1)["done"] == ["ASIANPAINT"]                          # and it does not block back-fill


def test_unexpected_xbrl_parse_failure_is_an_error():
    c = FakeNSE()
    s, j = svc(c)
    orig = nse.parse_results_xbrl
    nse.parse_results_xbrl = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        out = s.fetch(["ASIANPAINT"], mode="saturday")
    finally:
        nse.parse_results_xbrl = orig
    assert any("parse: RuntimeError" in e["error"] for e in out["errors"])


# ---------- results ----------

def test_one_xbrl_per_quarter_and_consolidated_preferred():
    listing = nse.merged_results_list(load("nse_ASIANPAINT_integrated_results.json"),
                                      load("nse_ASIANPAINT_financial_results.json"), "ASIANPAINT")
    q = pick_quarters(listing)
    assert len({x["period_end"] for x in q}) == len(q)                       # one entry per quarter
    both = {r["period_end"] for r in listing if r["basis"] == "consolidated"}
    assert all(x["basis"] == "consolidated" for x in q if x["period_end"] in both)   # consolidated wins when it exists
    only_standalone = [x for x in q if x["period_end"] not in both]
    assert only_standalone and all(x["basis"] == "standalone" for x in only_standalone)   # otherwise standalone is kept
    assert [x["basis"] for x in q[:4]] == ["consolidated"] * 4              # the quarters we actually back-fill
    c = FakeNSE()
    s, j = svc(c)
    s.fetch(["ASIANPAINT"], mode="saturday")
    assert c.n("file") == 2                                    # two quarters, one file each, not four


def test_evening_checks_results_only_when_due():
    c = FakeNSE()
    s, j = svc(c, today=date(2026, 11, 4))
    s.fetch(["ASIANPAINT"], mode="saturday")
    before = c.n("integrated_results")
    s.fetch(["ASIANPAINT"], mode="evening")                         # last results filing was 29 Oct: not due
    assert c.n("integrated_results") == before
    s2 = FilingsService(j, c, today=date(2026, 10, 30))       # a results filing 1 day old: due
    s2.fetch(["ASIANPAINT"], mode="evening")
    assert c.n("integrated_results") == before + 1


def test_a_stock_with_fewer_than_two_stored_quarters_is_always_due():
    c = FakeNSE()
    s, j = svc(c)
    assert s._results_due("ASIANPAINT") is True


# ---------- back-fill: latest 2 quarters first, older 2 later, restartable ----------

def test_backfill_rounds_of_four_quarters_then_complete():
    c = FakeNSE()
    s, j = svc(c)
    r1 = s.backfill(["ASIANPAINT"])                                                       # no round given: the next one due
    assert r1["round"] == 1 and r1["done"] == ["ASIANPAINT"]
    assert [r["period_end"] for r in j.results("ASIANPAINT")] == ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31"]
    r2 = s.backfill(["ASIANPAINT"])
    assert r2["round"] == 2 and len(j.results("ASIANPAINT", limit=20)) == 8               # stops at 8 quarters
    assert s.backfill(["ASIANPAINT"]) == {"round": None, "done": [], "skipped": [], "errors": [], "needs_pdf": [],
                                     "stopped_early": False, "complete": True}
    assert s.backfill(["ASIANPAINT"], 1)["skipped"] == ["ASIANPAINT"]


def test_round_two_waits_until_round_one_is_done_for_every_stock():
    c = FakeNSE(bad={"HINDUNILVR"})                                                     # one stock fails round 1
    s, j = svc(c)
    r = s.backfill(["ASIANPAINT", "HINDUNILVR"])
    assert r["round"] == 1 and r["done"] == ["ASIANPAINT"] and r["errors"]
    assert s.next_round(["ASIANPAINT", "HINDUNILVR"]) == 1                                  # not round 2 yet
    c.bad = set()
    assert s.backfill(["ASIANPAINT", "HINDUNILVR"])["done"] == ["HINDUNILVR"]               # round 1 resumes for the one left
    assert s.next_round(["ASIANPAINT", "HINDUNILVR"]) == 2


def test_backfill_keeps_the_order_given_holdings_first():
    c = FakeNSE()
    s, j = svc(c)
    s.backfill(["ZETA", "ALPHA", "zeta"])
    order = [x[1] for x in c.calls if x[0] == "announcements"]
    assert order == ["ZETA", "ALPHA"]                                                 # as given, de-duplicated, not sorted


def test_backfill_not_marked_done_after_errors_so_a_rerun_continues():
    c = FakeNSE(fail={"file"})
    s, j = svc(c)
    r = s.backfill(["ASIANPAINT"], 1)
    assert r["done"] == [] and r["errors"] and not s.backfill_state("ASIANPAINT")["round1"]
    c.fail = set()
    r = s.backfill(["ASIANPAINT"], 1)
    assert r["done"] == ["ASIANPAINT"] and len(j.results("ASIANPAINT")) == 4


def test_backfill_rejects_unknown_round_and_fetch_unknown_mode():
    s, _ = svc()
    with pytest.raises(ValueError):
        s.backfill(["ASIANPAINT"], 3)
    with pytest.raises(ValueError):
        s.fetch(["ASIANPAINT"], mode="noon")


def test_first_fetch_marks_ownership_and_results_as_already_announced():
    s, j = svc()
    s.fetch(["ASIANPAINT"], mode="saturday")
    assert j.unnotified("ownership") == [] and j.unnotified("results") == [] and j.unnotified("filings") == []


# ---------- request windows ----------

def test_announcement_window_by_mode():
    c = FakeNSE()
    s, j = svc(c, today=date(2026, 11, 17))
    s.fetch(["ASIANPAINT"], mode="saturday")                        # first fetch: 13-month window
    assert c.calls[0] == ("announcements", "ASIANPAINT", "13-10-2025", "17-11-2026")
    c.calls.clear()
    s.fetch(["ASIANPAINT"], mode="evening")
    assert c.calls[0] == ("announcements", "ASIANPAINT", "14-11-2026", "17-11-2026")
    c.calls.clear()
    s.fetch(["ASIANPAINT"], mode="morning")
    assert c.calls[0][2] == "13-11-2026"
    assert {x[0] for x in c.calls} == {"announcements", "board_meetings", "event_calendar", "corporate_actions"}


def test_symbols_are_cleaned_and_deduplicated():
    c = FakeNSE()
    s, _ = svc(c)
    out = s.fetch([" asianpaint", "ASIANPAINT", "", "Asianpaint "], mode="morning")
    assert out["symbols"] == 1


# ---------- holdings ----------

def test_holdings_symbols_from_ledger_and_kite():
    st = Store(":memory:")
    st.add_trades(trades(("AAA", "buy", 10, 100), ("BBB", "buy", 10, 50), ("BBB", "sell", 10, 60), ("CCC", "buy", 5, 20)))
    st.replace_live([{"isin": "INE000D01010", "symbol": "DDD", "price": 10.0, "close": 10.0, "kite_qty": 4,
                      "kite_avg": 9.0, "updated": "x"},
                     {"isin": "INE000E01010", "symbol": "EEE", "price": 10.0, "close": 10.0, "kite_qty": 0,
                      "kite_avg": 9.0, "updated": "x"}])
    assert holdings_symbols(st) == ["AAA", "CCC", "DDD"]       # BBB sold out, EEE no longer held


# ---------- HTTP endpoints and the switch ----------

def test_endpoints_switch_background_and_guard(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import risk_engine.service as service
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "secret")
    monkeypatch.setattr(nse, "NSEClient", lambda *a, **k: FakeNSE())
    c, h = TestClient(service.app), {"X-Engine-Key": "secret"}
    body = {"mode": "saturday", "watchlist": ["asianpaint"], "holdings": False, "wait": True}

    assert c.post("/filings/fetch", json=body).status_code == 401
    r = c.post("/filings/fetch", headers=h, json=body).json()
    assert r["ok"] is False and r["reason"] == "disabled"                       # switched off by default

    st = service.store(); s = st.settings(); s.filings_enabled = True; st.save_settings(s)
    r = c.post("/filings/fetch", headers=h, json=body).json()
    assert r["ok"] and r["seeded"] == ["ASIANPAINT"] and r["errors"] == []
    stat = c.get("/filings/status", headers=h).json()
    assert stat["running"] is False and stat["stored"]["filings"] == 118 and stat["last_run"]["mode"] == "saturday"

    assert c.post("/filings/fetch", headers=h, json={**body, "mode": "backfill"}).status_code == 400
    assert c.post("/filings/backfill?round=7", headers=h, json=body).status_code == 400
    assert c.post("/filings/fetch", headers=h, json={"watchlist": [], "holdings": False, "wait": True}).json()["reason"] == "no_symbols"

    service._filings["running"] = True                                          # a job is already running
    assert c.post("/filings/fetch", headers=h, json=body).json()["reason"] == "already_running"
    service._filings["running"] = False
    r = c.post("/filings/backfill?round=1", headers=h, json=body).json()
    assert r["ok"] and r["kind"] == "backfill" and r["done"] == ["ASIANPAINT"] and r["round"] == 1
    assert service.journal().get_meta("watchlist") == ["ASIANPAINT"]                     # the watchlist n8n sent is remembered


def test_cli_filings_fetch_prints_summary(tmp_path, monkeypatch, capsys):
    from risk_engine import cli
    monkeypatch.setattr(nse, "NSEClient", lambda *a, **k: FakeNSE())
    cli.main(["--db", str(tmp_path / "r.db"), "filings-fetch", "--symbols", "ASIANPAINT", "--no-holdings"])
    out = capsys.readouterr().out
    assert "seeded: ASIANPAINT" in out and "118 filings" in out and "ERROR" not in out
    assert (tmp_path / "journal.db").exists()


def test_unknown_symbols_such_as_us_tickers_do_not_stop_the_run():
    c = FakeNSE(bad={"AAPL", "TSLA"})
    s, j = svc(c)
    out = s.fetch(["AAPL", "ASIANPAINT", "TSLA", "HINDUNILVR"], mode="saturday")
    assert out["stopped_early"] is False and out["symbols"] == 4
    assert {e["symbol"] for e in out["errors"]} == {"AAPL", "TSLA"}              # reported once per failing data set
    assert j.stats()["filings"] == 118                                           # (the fake serves ASIANPAINT's rows for any symbol)
    assert len(j.results("ASIANPAINT")) == 2 and len(j.results("HINDUNILVR")) == 2   # the real stocks were fully fetched


def test_first_run_counts_stored_filings_not_just_new_ones():
    s, j = svc()
    out = s.fetch(["ASIANPAINT"], mode="saturday")
    assert out["new_filings"] == [] and out["stored"]["filings"] == 118          # seeded: stored, but nothing to announce



def test_cli_filings_status(tmp_path, monkeypatch, capsys):
    from risk_engine import cli
    monkeypatch.setattr(nse, "NSEClient", lambda *a, **k: FakeNSE())
    db = str(tmp_path / "r.db")
    cli.main(["--db", db, "filings-backfill", "--symbols", "ASIANPAINT", "--no-holdings", "--round", "1"])
    Journal(tmp_path / "journal.db").set_meta("watchlist", ["ASIANPAINT"])
    capsys.readouterr()
    cli.main(["--db", db, "filings-status"])
    out = capsys.readouterr().out
    assert "mode backfill, 1 stocks, 0 problem(s)" in out and "round 1 done for 1 of 1 stocks, round 2 for 0 of 1" in out
    assert "118 filings, 4 results" in out and "watchlist remembered: 1 stocks" in out
