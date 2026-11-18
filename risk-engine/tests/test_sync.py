"""Phase 2: sync with a fake Kite client — no network, no real account."""
import io
import sqlite3
import zipfile
from datetime import date

import pytest

from risk_engine import bhavcopy
from risk_engine.importer import parse_rows
from risk_engine.store import Store
from risk_engine.sync import floor_tick, gtt_rows, recommend, run_sync

A = pytest.approx
HDR = ["Symbol", "ISIN", "Trade Date", "Exchange", "Segment", "Series", "Trade Type", "Auction", "Quantity", "Price",
       "Trade ID", "Order ID", "Order Execution Time"]
TODAY = date(2026, 11, 13)


class FakeKite:
    def __init__(self, holdings=None, trades=None, gtts=None):
        self._h, self._t, self._g = holdings or [], trades or [], gtts or []

    def holdings(self): return self._h
    def trades(self): return self._t
    def gtts(self): return self._g
    def positions(self): return {"net": []}


def store_with(rows):
    st = Store(":memory:")
    trades, _ = parse_rows([HDR] + rows)
    st.add_trades(trades)
    return st


ASIANPAINT_ROWS = [
    ["ASIANPAINT", "INE021A01018", "2026-03-10", "NSE", "EQ", "EQ", "buy", "FALSE", "99", "273.50", "1001", "5001", "2026-03-10T10:14:02"],
    ["ASIANPAINT", "INE021A01018", "2026-07-02", "NSE", "EQ", "EQ", "buy", "FALSE", "20", "311.40", "1005", "5005", "2026-07-02T12:31:09"],
]
HOLD = [{"tradingsymbol": "ASIANPAINT", "isin": "INE021A01018", "quantity": 119, "t1_quantity": 0, "last_price": 384.60,
         "close_price": 380.0, "average_price": 279.87}]
GTT_SPLIT = [
    {"id": 1, "type": "single", "status": "active", "condition": {"tradingsymbol": "ASIANPAINT", "trigger_values": [246.15], "last_price": 270},
     "orders": [{"transaction_type": "SELL", "quantity": 99, "price": 246.15}]},
    {"id": 2, "type": "single", "status": "active", "condition": {"tradingsymbol": "ASIANPAINT", "trigger_values": [280.25], "last_price": 311},
     "orders": [{"transaction_type": "SELL", "quantity": 20, "price": 280.25}]},
]


def test_sync_uses_live_price_and_gtt_as_previous_stop():
    st = store_with(ASIANPAINT_ROWS)
    out = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False)     # TODAY is a Friday: review day
    p = out["positions"][0]
    assert p["price"] == A(384.60)
    assert p["sources"] == {"price": "kite", "peak": "price", "previous_stop": "gtt"}
    assert p["thesis"] == A(356.61, abs=0.01)          # ladder: peak = this week's close (+3.74R) locks +2.74R
    assert p["action"] == "change"
    assert "Consolidate 2 GTTs into one" in p["advice"]
    # the GTT is now the disaster stop: thesis 356.61 − 1R (27.99) → ₹328.60, limit 2% lower
    assert p["gtt"] == {"trigger": A(328.60), "limit": A(322.00), "qty": 119, "thesis": A(356.61, abs=0.01)}
    assert "raise trigger ₹280.25 → ₹328.60" in p["advice"]
    assert out["issues"] == []
    assert "Weekly review" in out["message"] and "<b>ASIANPAINT</b>" in out["message"]
    assert st.thesis()["INE021A01018"] == A(356.61, abs=0.01)                      # remembered


def test_peak_from_price_history_tightens_ladder():
    st = store_with(ASIANPAINT_ROWS)
    st.add_prices([{"date": "2026-10-01", "isin": "INE021A01018", "symbol": "ASIANPAINT", "series": "EQ", "open": 400, "high": 405, "low": 395, "close": 402, "volume": 1000}])
    out = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False)
    assert out["positions"][0]["final"] == A(374.01, abs=0.01)   # same as the Excel sample with high 402
    assert out["positions"][0]["sources"]["peak"] == "nse weekly"


def test_todays_api_trade_is_captured_and_not_double_counted_by_console():
    st = store_with(ASIANPAINT_ROWS)
    api = [{"trade_id": "9001", "order_id": "7001", "exchange": "NSE", "tradingsymbol": "ASIANPAINT", "product": "CNC",
            "transaction_type": "BUY", "quantity": 10, "average_price": 390.0, "fill_timestamp": "2026-11-13 10:15:02"},
           {"trade_id": "9002", "order_id": "7002", "exchange": "NFO", "tradingsymbol": "NIFTY", "product": "NRML",
            "transaction_type": "BUY", "quantity": 75, "average_price": 24000, "fill_timestamp": "2026-11-13 10:16:00"}]
    out = run_sync(st, FakeKite(HOLD, api, []), TODAY, fetch_prices=False)
    assert out["steps"]["trades_new"] == 1                    # F&O ignored
    assert out["issues"] == []                                # traded today: reconciliation waits for tomorrow
    # later the same trade arrives in a Console export (different source, same ID) -> skipped
    later, _ = parse_rows([HDR, ["ASIANPAINT", "INE021A01018", "2026-11-13", "NSE", "EQ", "EQ", "buy", "FALSE", "10", "390",
                                 "9001", "7001", "2026-11-13T10:15:02"]])
    assert st.add_trades(later) == 0
    # and even with different IDs, same instrument/side/qty/price/minute across sources is one trade
    other, _ = parse_rows([HDR, ["ASIANPAINT", "INE021A01018", "2026-11-13", "NSE", "EQ", "EQ", "buy", "FALSE", "10", "390",
                                 "ABC", "DEF", "2026-11-13T10:15:40"]])
    assert st.add_trades(other) == 0
    assert sum(t.qty for t in st.trades() if t.side == "buy") == 129


def test_reconciliation_flags_mismatch_and_missing_history():
    st = store_with(ASIANPAINT_ROWS)
    hold = [dict(HOLD[0], quantity=120),
            {"tradingsymbol": "ITC", "isin": "INE000V01011", "quantity": 51, "t1_quantity": 0, "last_price": 113, "close_price": 112, "average_price": 132}]
    out = run_sync(st, FakeKite(hold, [], []), TODAY, fetch_prices=False)
    assert "ASIANPAINT: engine holds 119, Kite shows 120" in out["issues"]
    assert any(i.startswith("ITC: in Kite (51) but not in the tradebook") for i in out["issues"])
    assert out["positions"][0]["action"] == "create"


def test_gtt_classification():
    rows = gtt_rows([
        {"id": 5, "type": "single", "status": "active", "condition": {"tradingsymbol": "X", "trigger_values": [500]}, "orders": [{"transaction_type": "SELL", "quantity": 5}]},
        {"id": 6, "type": "two-leg", "status": "active", "condition": {"tradingsymbol": "X", "trigger_values": [800, 450]}, "orders": [{"transaction_type": "SELL", "quantity": 5}, {"transaction_type": "SELL", "quantity": 5}]},
        {"id": 7, "type": "single", "status": "active", "condition": {"tradingsymbol": "X", "trigger_values": [300]}, "orders": [{"transaction_type": "BUY", "quantity": 5}]},
    ], {"X": "INX"}, {"INX": 400.0}, "now")
    assert [(r["gtt_id"], r["stop_trigger"]) for r in rows] == [("5", None), ("6", 450.0)]   # 500 is a target; buy GTT ignored


def test_recommend_ok_and_tick_rounding():
    class V: qty, final = 10, 351.98
    assert floor_tick(351.98) == A(351.95)
    action, text = recommend(V, [{"stop_trigger": 351.95, "sell_qty": 10}])
    assert action == "ok"


def test_bhavcopy_parse_keeps_equity_series_only():
    csv_text = ("TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,"
                "FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric\n"
                "2026-11-12,2026-11-12,CM,NSE,STK,1,INE021A01018,ASIANPAINT,EQ,,,,,Asian Paints Ltd,380,390,378,384.6,384.5,379\n"
                "2026-11-12,2026-11-12,CM,NSE,STK,2,INE000Y01011,ETERNAL,BE,,,,,Eternal,720,730,715,726,726,722\n"
                "2026-11-12,2026-11-12,CM,NSE,STK,3,IN0020250012,GS2035,GS,,,,,Gilt,100,100,100,100,100,100\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("BhavCopy_NSE_CM_0_0_0_20261112_F_0000.csv", csv_text)
    rows = bhavcopy.parse(buf.getvalue())
    assert [(r["symbol"], r["close"]) for r in rows] == [("ASIANPAINT", 384.6), ("ETERNAL", 726.0)]


def test_phase1_database_is_migrated(tmp_path):
    p = tmp_path / "old.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE trades (id INTEGER PRIMARY KEY, symbol TEXT, isin TEXT, trade_date TEXT, side TEXT, qty REAL, "
                "price REAL, exchange TEXT, segment TEXT, series TEXT, trade_id TEXT, order_id TEXT, exec_time TEXT, seq INTEGER)")
    con.execute("INSERT INTO trades VALUES (1,'X','INX','2026-01-01','buy',10,100,'NSE','EQ','EQ','1','1','',1)")
    con.commit(); con.close()
    st = Store(p)
    assert len(st.trades()) == 1
    assert "source" in {r["name"] for r in st.db.execute("PRAGMA table_info(trades)")}
