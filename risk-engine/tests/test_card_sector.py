"""v0.8: NSE index closes and sector lines; the monthly report card. Offline, pinned dates, made-up figures."""
import json
from datetime import date, datetime, timedelta

import pytest

from risk_engine import capture, card, cli, sector
from risk_engine.bhavcopy import trading_days
from risk_engine.journal import Journal
from risk_engine.live import handle_command
from risk_engine.models import Trade
from risk_engine.store import Store

ISIN = "INE000T01011"
CSV = ("Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,Change(%)\n"
       "Nifty 50,02-11-2026,1,1,1,24000.5,0,0\nNifty FMCG,02-11-2026,1,1,1,55000,0,0\nbad row,xx,1,1,1,oops,0,0\n")


def tr(side, qty, price, d, tid, sym="TESTCO", isin=ISIN):
    return Trade(symbol=sym, isin=isin, trade_date=d, side=side, qty=qty, price=price, trade_id=tid,
                 exec_time=datetime(d.year, d.month, d.day, 10), seq=0)


def prices(st, closes: dict, sym="TESTCO", isin=ISIN):
    for d, c in closes.items():
        st.add_price_day(d, [{"date": d, "isin": isin, "symbol": sym, "series": "EQ", "open": c, "high": c, "low": c, "close": c,
                              "volume": 100}])


def index_closes(st, name, closes: dict):
    for d, c in closes.items():
        sector.add_day(st, [{"date": d, "name": name, "close": c}])


def days_from(start: date, n: int) -> list[str]:
    out = []
    for d in trading_days(start, start + timedelta(days=n * 2)):
        out.append(d.isoformat())
        if len(out) == n:
            break
    return out


@pytest.fixture
def st():
    s = Store(":memory:")
    x = s.settings(); x.card_enabled = True; x.sector_enabled = True; x.capture_enabled = True; s.save_settings(x)
    return s


# ---------- index closes and sector lines ----------

def test_index_csv_is_parsed_and_bad_rows_skipped():
    rows = sector.parse(CSV)
    assert rows == [{"date": "2026-11-02", "name": "Nifty 50", "close": 24000.5}, {"date": "2026-11-02", "name": "Nifty FMCG", "close": 55000.0}]


def test_fetch_range_skips_stored_and_missing_days_and_reports_failures(st):
    calls, logs = [], []

    def fake(d):
        calls.append(d)
        if d == date(2026, 11, 3):
            raise sector.Missing("holiday")
        if d == date(2026, 11, 4):
            raise ConnectionResetError("reset")
        return [{"date": d.isoformat(), "name": "Nifty 50", "close": 100.0}]
    index_closes(st, "Nifty 50", {"2026-11-02": 99.0})
    n = sector.fetch_range(st, date(2026, 11, 2), date(2026, 11, 6), log=logs.append, downloader=fake, sleep=lambda s: None)
    assert n == 2 and date(2026, 11, 2) not in calls                                    # stored days are not fetched again
    assert any("failed (ConnectionResetError)" in l for l in logs)
    assert sector.days(st) == {"2026-11-02", "2026-11-05", "2026-11-06"}


def test_sector_names_resolve_case_insensitively_and_unknown_names_are_reported(st):
    index_closes(st, "Nifty FMCG", {"2026-11-02": 1.0})
    index_closes(st, "Nifty 50", {"2026-11-02": 1.0})
    j = Journal(":memory:")
    out = sector.set_map(st, j, {"testco": "nifty  fmcg", "OTHER": "Nifty Made Up", "BLANK": ""})
    assert out["mapped"] == {"TESTCO": "Nifty FMCG"} and out["unknown"] == {"OTHER": "Nifty Made Up"}
    assert sector.sector_of(j, "TESTCO-BE") == "Nifty FMCG" and sector.sector_of(j, "OTHER") is None


def test_compare_against_nifty_and_sector_and_the_line_says_when_no_sector_is_set(st):
    ds = days_from(date(2026, 11, 2), 6)
    prices(st, dict(zip(ds, [100, 101, 102, 103, 104, 110])))
    index_closes(st, "Nifty 50", dict(zip(ds, [200, 200, 200, 200, 200, 202])))
    index_closes(st, "Nifty FMCG", dict(zip(ds, [50, 50, 50, 50, 50, 49])))
    j = Journal(":memory:")
    c = sector.compare(st, j, "TESTCO", ISIN, ds[0], ds[-1])
    assert c["stock"] == pytest.approx(0.10) and c["nifty"] == pytest.approx(0.01) and c["sector"] is None
    assert sector.line(c) == "+10.0% · Nifty 50 +1.0% · sector index not set"
    sector.set_map(st, j, {"TESTCO": "Nifty FMCG"})
    assert sector.line(sector.compare(st, j, "TESTCO", ISIN, ds[0], ds[-1])) == "+10.0% · Nifty 50 +1.0% · Nifty FMCG -2.0%"


def test_after_n_trading_days_waits_until_the_data_exists():
    series = (["2026-11-02", "2026-11-03", "2026-11-04"], [100.0, 105.0, 90.0])
    assert sector.after(series, "2026-11-02", 1) == (pytest.approx(0.05), "2026-11-03")
    assert sector.after(series, "2026-11-02", 5) == (None, None)


def test_the_stop_check_downloads_index_closes_only_when_sector_is_on(st, monkeypatch):
    from risk_engine import sync
    from .test_sync import FakeKite, GTT_SPLIT, HOLD
    got = []
    monkeypatch.setattr(sync, "fetch_range", lambda *a, **k: [])
    monkeypatch.setattr(sector, "fetch_range", lambda store, start, end, log=None: got.append((start, end)) or 3)
    x = st.settings(); x.sector_enabled = False; st.save_settings(x)
    sync.run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), date(2026, 11, 13))
    assert got == []
    x.sector_enabled = True; st.save_settings(x)
    out = sync.run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), date(2026, 11, 13))
    assert len(got) == 1 and out["steps"]["index_days"] == 3

    def broken(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(sector, "fetch_range", broken)
    out = sync.run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), date(2026, 11, 13))
    assert out["ok"] and "Index closes not downloaded: OSError" in out["issues"]           # never breaks the stop check


def test_sector_indices_command_lists_names_and_the_mapping(tmp_path, capsys):
    db = str(tmp_path / "r.db")
    s = Store(db)
    index_closes(s, "Nifty 50", {"2026-11-02": 1.0})
    index_closes(s, "Nifty FMCG", {"2026-11-02": 1.0})
    sector.set_map(s, Journal(tmp_path / "journal.db"), {"TESTCO": "Nifty FMCG", "ODD": "Nifty Nothing"})
    cli.main(["--db", db, "sector-indices"])
    o = capsys.readouterr().out
    assert "TESTCO       Nifty FMCG" in o and "'Nifty Nothing' is not an NSE index name" in o and "  Nifty 50" in o


# ---------- the report card ----------

def test_month_arguments():
    t = date(2026, 12, 5)
    assert card.parse_month([], t) == ("2026-11", None) and card.parse_month(["this"], t) == ("2026-12", None)
    assert card.parse_month(["2026-10"], t) == ("2026-10", None) and card.parse_month(["nov"], t) == ("2026-11", None)
    assert card.parse_month(["dec", "2025"], t) == ("2025-12", None) and card.parse_month(["feb"], t) == ("2026-02", None)
    assert card.parse_month(["13x"], t)[1].startswith("Usage")
    assert card.month_bounds("2026-02") == (date(2026, 2, 1), date(2026, 2, 28))


def setup_month(st, until="9999"):
    """Buy 10 @100 (stop 90) on 2 Nov; sell 4 @120 on 10 Nov (discretionary); a sell signal on Fri 13 Nov, sold
    6 @88 on Tue 17 Nov (one day late); price 80 afterwards: the stop sale saved money."""
    st.add_trades([tr("buy", 10, 100, date(2026, 11, 2), "B1"), tr("sell", 4, 120, date(2026, 11, 10), "S1"),
                   tr("sell", 6, 88, date(2026, 11, 17), "S2")])
    st.set_stop("B1", 90)
    ds = days_from(date(2026, 10, 26), 50)
    px = {d: 100.0 for d in ds if d <= until}
    for d in px:
        if d >= "2026-11-17":
            px[d] = 80.0
    prices(st, px)
    st.save_review({"isin": ISIN, "week": "2026-W46", "symbol": "TESTCO", "close": 89.0, "stop": 90.0, "below": 1,
                    "below_count": 2, "reviewed": "2026-11-13"})
    return ds


def test_sales_are_matched_to_their_buys_and_measured_in_r(st):
    setup_month(st)
    ev = card.sale_events(st)
    assert [(e["qty"], e["price"], round(e["r"], 2)) for e in ev] == [(4, 120, 2.0), (6, 88, -1.2)]   # risk 10 a share


def test_card_sections(st):
    ds = setup_month(st)
    j = Journal(":memory:")
    j.db.executemany("INSERT INTO snapshots (date, isin, symbol, qty, heat_pct) VALUES (?,?,?,?,?)",
                     [("2026-11-19", ISIN, "TESTCO", 0, 0.01), ("2026-11-20", ISIN, "TESTCO", 0, 0.07)])
    d = card.card_data(st, j, "2026-11", date(2026, 12, 31))
    kinds = {x["date"].isoformat(): x["kind"] for x in d["sales"]}
    assert kinds == {"2026-11-10": "discretionary", "2026-11-17": "rule"}
    stop_sale = d["sales"][1]
    assert stop_sale["saved"] == pytest.approx(6 * (88 - 80)) and stop_sale["note"] == "after 20 trading days"
    assert d["discipline"] == [{"symbol": "TESTCO", "signal": "2026-11-13", "close": 89.0, "stop": 90.0, "status": "late",
                                "detail": "sold 17 Nov (1 trading day late)"}]
    assert d["heat"]["days"] == 2 and d["heat"]["over_cap"] == 1 and d["heat"]["max"] == 0.07
    assert d["reasons"]["orders"] == 3 and d["reasons"]["with"] == 0
    md = card.render_markdown(d)
    assert "| 2026-11-17 | TESTCO | 6 |" in md and "saved" in md and "**late**" in md and "Discretionary sales" in md


def test_a_stop_sale_too_recent_is_measured_so_far(st):
    setup_month(st, until="2026-11-30")
    d = card.card_data(st, Journal(":memory:"), "2026-11", date(2026, 11, 30))
    s = [x for x in d["sales"] if x["kind"] == "rule"][0]
    assert s["note"].startswith("so far (") and s["saved"] == pytest.approx(48)


def test_on_time_and_open_signals(st):
    st.add_trades([tr("buy", 5, 100, date(2026, 11, 2), "B1"), tr("sell", 5, 85, date(2026, 11, 16), "S1"),
                   tr("buy", 5, 50, date(2026, 11, 2), "B2", sym="OTHER", isin="INE000O01011")])
    prices(st, {d: 90.0 for d in days_from(date(2026, 11, 2), 20)})
    prices(st, {d: 40.0 for d in days_from(date(2026, 11, 2), 20)}, sym="OTHER", isin="INE000O01011")
    for isin, sym in ((ISIN, "TESTCO"), ("INE000O01011", "OTHER")):
        st.save_review({"isin": isin, "week": "2026-W46", "symbol": sym, "close": 1.0, "stop": 2.0, "below": 1,
                        "below_count": 2, "reviewed": "2026-11-13"})
    d = card.card_data(st, None, "2026-11", date(2026, 12, 31))
    assert {x["symbol"]: x["status"] for x in d["discipline"]} == {"TESTCO": "on time", "OTHER": "open"}


def test_results_reactions_against_nifty_and_sector(st):
    st.set_isin("TESTCO", ISIN)
    st.add_trades([tr("buy", 10, 100, date(2026, 10, 1), "B1")])
    ds = days_from(date(2026, 11, 2), 10)
    prices(st, dict(zip(ds, [100, 110, 110, 110, 110, 120, 120, 120, 120, 120])))
    index_closes(st, "Nifty 50", dict(zip(ds, [100, 101, 101, 101, 101, 102, 102, 102, 102, 102])))
    index_closes(st, "Nifty FMCG", dict(zip(ds, [100, 99, 99, 99, 99, 98, 98, 98, 98, 98])))
    j = Journal(":memory:")
    sector.set_map(st, j, {"TESTCO": "Nifty FMCG"})
    base = {"symbol": "TESTCO", "isin": ISIN, "basis": "consolidated", "eps": 1.0, "source": "xbrl"}
    j.upsert("results", [{**base, "period_end": "2026-09-30", "revenue": 120.0, "net_profit": 12.0, "filed_at": "2026-11-02T18:00:00"},
                         {**base, "period_end": "2025-09-30", "revenue": 100.0, "net_profit": 10.0, "filed_at": "2025-11-02T18:00:00"}])
    r = card.reactions(st, j, date(2026, 11, 1), date(2026, 11, 30), {"TESTCO"})[0]
    assert r["rev_yoy"] == pytest.approx(0.2) and r["stock_1"] == pytest.approx(0.10) and r["stock_5"] == pytest.approx(0.20)
    assert r["nifty_5"] == pytest.approx(0.02) and r["sector_5"] == pytest.approx(-0.02) and r["sector_name"] == "Nifty FMCG"


def test_card_is_stored_once_per_month_and_the_command_respects_its_switch(st):
    setup_month(st)
    j = Journal(":memory:")
    text, aid = card.make_card(st, j, "2026-11", date(2026, 12, 5))
    assert text.startswith("📋 <b>Report card</b> · November 2026") and f"/full_{aid}" in text
    text2, aid2 = card.make_card(st, j, "2026-11", date(2026, 12, 6))
    assert j.analysis(aid)["superseded_by"] == aid2 and j.analysis(aid2)["notified_at"]      # replaced, never re-announced
    assert handle_command(st, "/card 2026-11", today=date(2026, 12, 6), journal=j).startswith("📋")
    assert "has not started" in handle_command(st, "/card 2027-01", today=date(2026, 12, 6), journal=j)
    x = st.settings(); x.card_enabled = False; st.save_settings(x)
    assert "switched off" in handle_command(st, "/card", today=date(2026, 12, 6), journal=j)


def test_card_command_on_the_mac(tmp_path, capsys):
    db = str(tmp_path / "r.db")
    s = Store(db)
    setup_month(s)
    st = s.settings(); st.card_enabled = True; s.save_settings(st)       # v0.8.1 (P16): eng card follows the switch
    cli.main(["--db", db, "card", "2026-11"])
    o = capsys.readouterr().out
    assert o.startswith("# Report card · November 2026") and "## Results in R" in o


def test_filings_fetch_passes_the_sector_column(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import risk_engine.service as service
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "k")
    s = service.store()
    x = s.settings(); x.sector_enabled = True; s.save_settings(x)
    index_closes(s, "Nifty FMCG", {"2026-11-02": 1.0})
    c = TestClient(service.app)
    c.post("/filings/fetch", headers={"X-Engine-Key": "k"}, json={"mode": "evening", "sectors": {"TESTCO": "nifty fmcg"}})
    with service.journal() as j:
        assert j.get_meta(sector.SECTOR_MAP) == {"TESTCO": "Nifty FMCG"}
