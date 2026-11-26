"""Stage 3: the 2.X rules live (weekly ATR stops, weekly peaks, thesis memory, weekly review, disaster GTT)
and the Telegram commands."""
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import risk_engine.service as svc
from risk_engine.importer import parse_rows
from risk_engine.live import (cmd_review, disaster_spec, evaluate_positions, gtt_advice, handle_command, weekly_peak)
from risk_engine.store import Store
from risk_engine.sync import run_sync

from .test_sync import ASIANPAINT_ROWS, GTT_SPLIT, HDR, HOLD, FakeKite

A = pytest.approx
FRI, MON, THU = date(2026, 11, 13), date(2026, 11, 16), date(2026, 11, 12)
plain = lambda s: re.sub(r"<[^>]+>", "", s)


def asianpaint(prices=None):
    st = Store(":memory:")
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])
    if prices:
        st.add_prices(prices)
    run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), THU, fetch_prices=False)      # live prices + GTTs, not a review day
    return st


def px(d, close, lo=None, hi=None):
    return {"date": d, "isin": "INE021A01018", "symbol": "ASIANPAINT", "series": "EQ", "open": close,
            "high": hi or close, "low": lo or close, "close": close, "volume": 1}


def weekly_history(start=date(2025, 6, 2), weeks=30, base=250.0, rng=20.0):
    rows, d = [], start
    for w in range(weeks):
        for i in range(5):
            rows.append(px((d + timedelta(days=i)).isoformat(), base, base - rng / 2, base + rng / 2))
        d += timedelta(days=7)
    return rows


# ---------- 2.X rules in the live engine ----------

def test_default_stop_is_weekly_atr_when_history_exists():
    st = asianpaint(weekly_history())                        # weekly range 20 every week → ATR 20 → stop = buy − 40
    _, ev = evaluate_positions(st, THU)
    t = ev[0]["ledger"].tranches
    assert t[0].stop == A(273.50 - 40) and "weekly ATR×2" in t[0].how


def test_weekly_peak_waits_for_the_weeks_close():
    rows = [px("2026-10-30", 380), px("2026-11-06", 390), px("2026-11-12", 420)]    # 12 Nov is in the current week
    st = asianpaint(rows)
    assert weekly_peak(st, "INE021A01018", "2026-03-10", THU)[0] == 390           # this week not complete yet
    st.replace_live([{"isin": "INE021A01018", "symbol": "ASIANPAINT", "price": 400.0, "close": 398.0, "kite_qty": 119,
                      "kite_avg": 279.87, "updated": "x"}])                         # today's price above the peak
    _, mid = evaluate_positions(st, THU)
    _, fri = evaluate_positions(st, FRI, review=True)
    avg, r1 = mid[0]["view"].avg, mid[0]["view"].r1
    assert mid[0]["view"].peak_r == A((390 - avg) / r1)                             # mid-week: completed weeks only
    assert fri[0]["view"].peak_r == A((400 - avg) / r1)                             # Friday: today's price joins


def test_thesis_memory_never_moves_down_and_stop_command_resets_it():
    st = asianpaint()
    st.set_thesis("INE021A01018", 370.0)
    _, ev = evaluate_positions(st, THU)
    assert ev[0]["view"].final == A(370) and ev[0]["sources"]["previous_stop"] == "engine"
    tid = max(ev[0]["ledger"].held, key=lambda x: x.trade.sort_key).trade.trade_id
    out = plain(handle_command(st, "/stop ASIANPAINT 300", THU))
    assert "set to ₹300.00" in out and st.stops()[tid] == 300
    assert st.thesis()["INE021A01018"] < 370                                      # recalculated after a chart stop


def test_weekly_review_two_closes_below_then_sell_monday():
    st = asianpaint()
    st.set_thesis("INE021A01018", 390.0)                                           # above the live price 384.60
    out1 = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), FRI, fetch_prices=False)
    r1 = out1["review"][0]
    assert r1["below_count"] == 1 and not r1["sell"] and "Below the stop this week" in out1["message"]
    out_mon = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), MON, fetch_prices=False)
    assert not out_mon["sell_today"]
    out2 = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), FRI + timedelta(days=7), fetch_prices=False)
    assert out2["review"][0]["below_count"] == 2 and out2["review"][0]["sell"]
    assert "Stop condition" in out2["message"] and "Sell on Monday" not in out2["message"]     # v0.10.1 W6
    mon = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), MON + timedelta(days=7), fetch_prices=False)
    assert mon["sell_today"][0]["symbol"] == "ASIANPAINT" and "Stop condition" in mon["message"]   # W1


def test_a_close_back_above_resets_the_count():
    st = asianpaint()
    st.set_thesis("INE021A01018", 390.0)
    run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), FRI, fetch_prices=False)
    st.set_thesis("INE021A01018", 380.0)                                           # price 384.60 now above
    out = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), FRI + timedelta(days=7), fetch_prices=False)
    assert out["review"][0]["below_count"] == 0


def test_disaster_gtt_advice():
    st = asianpaint()
    s, ev = evaluate_positions(st, THU)
    v = ev[0]["view"]
    spec = disaster_spec(v, s)
    assert spec["trigger"] == A(round((v.final - v.r1) / 0.05 - 0.5) * 0.05, abs=0.05)
    assert gtt_advice(v, [], s)[0] == "create"
    at_thesis = [{"stop_trigger": v.final, "sell_qty": v.qty}]
    action, text = gtt_advice(v, at_thesis, s)
    assert action == "change" and "disaster level" in text                       # a GTT at the thesis level adds shake-outs
    exact = [{"stop_trigger": spec["trigger"], "sell_qty": v.qty}]
    assert gtt_advice(v, exact, s)[0] == "ok"


def test_new_buy_prompt_in_daily_message():
    st = Store(":memory:")
    rows = ASIANPAINT_ROWS + [["ASIANPAINT", "INE021A01018", "2026-11-11", "NSE", "EQ", "EQ", "buy", "FALSE", "10", "390", "1010", "5010", "2026-11-11T10:00:00"]]
    st.add_trades(parse_rows([HDR] + rows)[0])
    hold = [dict(HOLD[0], quantity=129)]
    out = run_sync(st, FakeKite(hold, [], GTT_SPLIT), THU, fetch_prices=False)
    assert out["new_buys"] and out["new_buys"][0]["price"] == 390
    assert "New buys without a chart stop" in out["message"] and "/stop ASIANPAINT PRICE" in out["message"]


# ---------- /size ----------

def test_size_within_limit():
    st = asianpaint()
    out = plain(handle_command(st, "/size ASIANPAINT 20000 340 5000", THU))
    assert "52 shares" in out and "✅" in out and "live price" in out              # 20000 / 384.60 → 52; risk 52 × 44.6


def test_size_over_limit_offers_a_and_b():
    st = Store(":memory:")
    st.add_prices([{"date": "2026-11-12", "isin": "INE030A01027", "symbol": "HINDUNILVR", "series": "EQ", "open": 985,
                    "high": 990, "low": 980, "close": 985, "volume": 1}])
    out = plain(handle_command(st, "/size HINDUNILVR 20000 843 2000", THU))
    assert "NSE close of 2026-11-12" in out
    assert "20 shares, risk ₹2,840: over your ₹2,000 limit" in out
    assert "A. Invest less (keeps your stop): 14 shares, ₹13,790, risk ₹1,988" in out
    assert "B. Tighter stop (keeps your amount): 20 shares, stop ₹885.00" in out


def test_size_percent_atr_price_override_and_checks():
    st = asianpaint(weekly_history())
    assert "stop ₹827.70 (14.0%" in plain(handle_command(st, "/size HINDUNILVR 20k 14% 2000 @962.45", THU))
    atr = plain(handle_command(st, "/size ASIANPAINT 20000 atr 5000", THU))
    assert "weekly ATR×2" in atr
    assert "must be below the buy price" in plain(handle_command(st, "/size ASIANPAINT 20000 400 2000", THU))
    assert "between 0% and 100%" in plain(handle_command(st, "/size ASIANPAINT 20000 120% 2000", THU))
    assert "Typo?" in plain(handle_command(st, "/size ASIANPAINT 20000 84 50000", THU))
    assert "No price for" in plain(handle_command(st, "/size NOPE 20000 84 2000", THU))
    assert "Usage" in plain(handle_command(st, "/size ASIANPAINT", THU))
    assert "already hold 119" in atr


# ---------- /stop, /risk, /review ----------

def test_stop_percent_and_clear():
    st = asianpaint()
    out = plain(handle_command(st, "/stop ASIANPAINT 10%", THU))
    assert "set to ₹280.25" in out and "GTT (disaster stop)" in out              # 10% below the latest buy at 311.40
    assert "cleared" in plain(handle_command(st, "/stop ASIANPAINT clear", THU))
    assert "don't hold" in plain(handle_command(st, "/stop NOPE 100", THU))
    assert "below that buy" in plain(handle_command(st, "/stop ASIANPAINT 999", THU))


def test_risk_and_review_preview():
    st = asianpaint()
    st.set_thesis("INE021A01018", 390.0)
    risk = plain(handle_command(st, "/risk", THU))
    assert "Risk" in risk and "heat" in risk
    rev = plain(cmd_review(st, THU))
    assert "Weekly review" in rev and "preview" in rev and "ASIANPAINT" in rev
    assert st.last_review("INE021A01018") is None                                  # a preview doesn't record


def test_command_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(svc, "ENGINE_KEY", "k")
    st = svc.store()
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])
    c = TestClient(svc.app)
    assert c.post("/command", json={"text": "/risk"}).status_code == 401
    r = c.post("/command", headers={"X-Engine-Key": "k"}, json={"text": "/size ASIANPAINT 20000 250 5000 @300"}).json()
    assert r["ok"] and "66 shares" in r["message"]
