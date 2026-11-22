"""Stage 0 fixes: per-day saving, full-universe prices.db, split-safe peaks, limit buffer, backups, migrations."""
import json
from datetime import date

import pytest

from risk_engine import bhavcopy
from risk_engine.importer import parse_rows
from risk_engine.models import Settings
from risk_engine.store import Store
from risk_engine.live import disaster_spec
from risk_engine.sync import evaluate_all

from .test_sync import ASIANPAINT_ROWS, HDR

A = pytest.approx


def row(d, isin, sym, close, series="EQ", volume=1000):
    return {"date": d, "isin": isin, "symbol": sym, "series": series, "open": close, "high": close, "low": close,
            "close": close, "volume": volume}


def asianpaint_store():
    st = Store(":memory:")
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])
    return st


def test_full_universe_with_volume_in_separate_prices_db(tmp_path):
    st = Store(tmp_path / "risk.db")
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])
    st.add_prices([row("2026-11-10", "INE021A01018", "ASIANPAINT", 380, volume=120000),
                   row("2026-11-10", "INEOTHER", "OTHER", 50, series="BE", volume=900)])
    assert (tmp_path / "prices.db").exists()
    assert st.price_stats()["stocks"] == 2                                   # every stock kept, not just yours
    assert st.pdb.execute("SELECT volume FROM prices WHERE symbol='OTHER'").fetchone()["volume"] == 900
    assert st.db.execute("SELECT name FROM sqlite_master WHERE name='prices'").fetchone() is None   # not in risk.db
    assert st.last_close("OTHER") == (50, "2026-11-10")


def test_peak_lookup_uses_isin_date_index():
    st = asianpaint_store()
    plan = " ".join(r["detail"] for r in st.pdb.execute(
        "EXPLAIN QUERY PLAN SELECT date, close FROM prices WHERE isin=? AND date>=? ORDER BY date", ("X", "2026-01-01")))
    assert "prices_isin_date" in plan


def test_v02_prices_are_moved_out_of_risk_db(tmp_path):
    import sqlite3
    p = tmp_path / "risk.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE prices (date TEXT, isin TEXT, symbol TEXT, open REAL, high REAL, low REAL, close REAL, PRIMARY KEY (date, isin))")
    con.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?)",
                    [("2026-01-0%d" % i, f"INE{j}", f"S{j}", 1, 1, 1, i) for i in range(1, 6) for j in range(3)])
    con.commit(); con.close()
    st = Store(p)
    assert st.price_stats()["rows"] == 15 and st.price_stats()["days"] == 5
    assert st.db.execute("SELECT name FROM sqlite_master WHERE name='prices'").fetchone() is None
    assert Store(p).price_stats()["rows"] == 15          # opening again doesn't duplicate or lose anything


def test_split_guard_ignores_pre_split_peak():
    st = asianpaint_store()
    st.add_prices([row("2026-04-01", "INE021A01018", "ASIANPAINT", 600), row("2026-04-02", "INE021A01018", "ASIANPAINT", 610),
                   row("2026-04-03", "INE021A01018", "ASIANPAINT", 305),       # 1:1 bonus → price halves
                   row("2026-05-01", "INE021A01018", "ASIANPAINT", 340)])
    peak, note = st.peak_since("INE021A01018", "2026-03-10")
    assert peak == 340 and "2026-04-03" in note
    st.replace_live([{"isin": "INE021A01018", "symbol": "ASIANPAINT", "price": 330, "close": 329, "kite_qty": 119, "kite_avg": 279.87, "updated": "x"}])
    _, ev = evaluate_all(st)
    assert any("split/bonus" in c for c in ev[0]["view"].checks)


def test_normal_dip_is_not_a_split():
    st = asianpaint_store()
    st.add_prices([row("2026-04-01", "INE021A01018", "ASIANPAINT", 400), row("2026-04-02", "INE021A01018", "ASIANPAINT", 330),
                   row("2026-04-03", "INE021A01018", "ASIANPAINT", 350)])
    assert st.peak_since("INE021A01018", "2026-03-10") == (400, "")


def test_disaster_gtt_limit_buffer_and_tick():   # v0.8.1 (U1): was the dead gtt_spec (GTT at the stop)
    class V: final, qty, r1 = 366.61, 119, 10.0
    assert disaster_spec(V, Settings()) == {"trigger": A(356.60), "limit": A(349.45), "qty": 119, "thesis": 366.61}
    assert disaster_spec(V, Settings(limit_buffer=0.05))["limit"] == A(338.75)


def test_backfill_saves_each_day_as_it_arrives(monkeypatch):
    st = asianpaint_store()
    calls = []

    def fake_download(d):
        if d == date(2026, 11, 11):
            raise RuntimeError("network down")
        return [row(d.isoformat(), "INE021A01018", "ASIANPAINT", 380)]
    monkeypatch.setattr(bhavcopy, "download", fake_download)
    monkeypatch.setattr(bhavcopy.time, "sleep", lambda *_: None)
    bhavcopy.fetch_range(date(2026, 11, 9), date(2026, 11, 12), set(), log=calls.append,
                         on_day=lambda d, rows: st.add_price_day(d.isoformat(), rows))
    assert st.price_dates() == {"2026-11-09", "2026-11-10", "2026-11-12"}     # the failed day is simply retried next time
    assert any("failed" in c for c in calls)


def test_dbbackup_account_data_and_optionally_prices(tmp_path):
    (tmp_path / "live").mkdir()
    st = Store(tmp_path / "live" / "risk.db")
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])
    st.add_prices([row("2026-11-10", "INE021A01018", "ASIANPAINT", 380)])
    (tmp_path / "bk").mkdir()
    st.backup_to(str(tmp_path / "bk" / "risk.db"))
    assert not (tmp_path / "bk" / "prices.db").exists() or Store(tmp_path / "bk" / "risk.db").price_stats()["rows"] == 0
    assert len(Store(tmp_path / "bk" / "risk.db").trades()) == 2
    st.backup_to(str(tmp_path / "bk2.db"), str(tmp_path / "bk2-prices.db"))
    assert Store(tmp_path / "bk2.db", tmp_path / "bk2-prices.db").price_stats()["rows"] == 1


def test_old_settings_without_limit_buffer_still_load():
    st = Store(":memory:")
    st.db.execute("INSERT INTO settings VALUES (1, ?)", (json.dumps({"capital": 700000, "unknown_future_key": 1}),))
    s = st.settings()
    assert s.capital == 700000 and s.limit_buffer == 0.02


def test_only_configured_series_are_stored():
    st = asianpaint_store()
    kept, dropped = st.add_price_day("2026-11-10", [row("2026-11-10", "A", "A", 1, "EQ"), row("2026-11-10", "B", "B", 1, "BE"),
                                                    row("2026-11-10", "C", "C", 1, "BZ"), row("2026-11-10", "D", "D", 1, "SM"),
                                                    row("2026-11-10", "E", "E", 1, "IV"), row("2026-11-10", "F", "F", 1, "RR")])
    assert (kept, dropped) == (3, 3)
    assert st.price_stats()["by_series"] == {"EQ": 1, "BE": 1, "BZ": 1}


def test_series_setting_can_be_changed():
    st = asianpaint_store()
    s = st.settings(); s.price_series = ["EQ"]; st.save_settings(s)
    assert st.add_price_day("2026-11-10", [row("2026-11-10", "A", "A", 1, "EQ"), row("2026-11-10", "B", "B", 1, "BE")]) == (1, 1)


def _v02_day(st, d):
    """A day as v0.2 stored it: every series, no series or volume recorded."""
    st.pdb.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?,?,?)",
                       [(d, "INE021A01018", "ASIANPAINT", None, 1, 1, 1, 380, None), (d, "INESME", "SMECO", None, 1, 1, 1, 50, None)])
    st.pdb.execute("INSERT OR IGNORE INTO price_days VALUES (?)", (d,))
    st.pdb.commit()


def test_refill_replaces_old_days_with_complete_filtered_rows(monkeypatch):
    st = asianpaint_store()
    for d in ("2026-11-09", "2026-11-10"):
        _v02_day(st, d)
    st.add_price_day("2026-11-11", [row("2026-11-11", "INE021A01018", "ASIANPAINT", 385)])     # already complete
    assert st.days_needing_refill() == ["2026-11-09", "2026-11-10"]

    def fake_download(d):
        if d == date(2026, 11, 10):
            raise RuntimeError("network down")
        return [row(d.isoformat(), "INE021A01018", "ASIANPAINT", 381, "EQ", 5000), row(d.isoformat(), "INESME", "SMECO", 51, "SM", 10)]
    monkeypatch.setattr(bhavcopy, "download", fake_download)
    monkeypatch.setattr(bhavcopy.time, "sleep", lambda *_: None)
    log = []
    bhavcopy.fetch_days([date.fromisoformat(d) for d in st.days_needing_refill()], log=log.append,
                        on_day=lambda d, rows: st.add_price_day(d.isoformat(), rows, replace=True))
    day9 = st.pdb.execute("SELECT symbol, series, volume, close FROM prices WHERE date='2026-11-09'").fetchall()
    assert [tuple(r) for r in day9] == [("ASIANPAINT", "EQ", 5000, 381)]                     # SME row gone, volume filled
    assert st.days_needing_refill() == ["2026-11-10"]                                    # failed day kept, retried next run
    assert st.pdb.execute("SELECT COUNT(*) c FROM prices WHERE date='2026-11-10'").fetchone()["c"] == 2
    assert any("kept the existing rows" in x for x in log)
