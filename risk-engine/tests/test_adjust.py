"""Corporate-action adjustment: off by default; when on, prices, trades, stops and thesis move together."""
import json
from datetime import date, datetime
from pathlib import Path

import pytest

from risk_engine import adjust, nse
from risk_engine.journal import Journal
from risk_engine.ledger import build_ledgers
from risk_engine.models import Trade
from risk_engine.store import Store

ISIN, SYM = "INE111A01011", "ABC"
BONUS_1_1 = {"symbol": SYM, "isin": ISIN, "ex_date": "2024-03-04", "kind": "bonus", "ratio_from": 1.0, "ratio_to": 1.0}


def make_store(actions=None, on=True, closes=None, buy=(date(2024, 2, 20), 100, 200.0), stop=180.0):
    st = Store(":memory:")
    st.action_source = lambda: list(actions if actions is not None else [BONUS_1_1])
    if on:
        s = st.settings(); s.adjust_corporate_actions = True; st.save_settings(s)
    d, qty, price = buy
    st.add_trades([Trade(symbol=SYM, isin=ISIN, trade_date=d, side="buy", qty=qty, price=price, trade_id="T1",
                         exec_time=datetime(d.year, d.month, d.day, 10, 0), seq=0)])
    if stop is not None:
        st.set_stop("T1", stop)
    # a 1:1 bonus on 4 Mar halves the price: 240 on 1 Mar becomes ~120 on 4 Mar
    closes = closes or [("2024-02-26", 200.0), ("2024-02-28", 210.0), ("2024-03-01", 240.0),
                        ("2024-03-04", 112.0), ("2024-03-05", 108.0), ("2024-03-06", 109.0)]
    for dt, c in closes:
        st.add_price_day(dt, [{"date": dt, "isin": ISIN, "symbol": SYM, "series": "EQ", "open": c, "high": c + 2,
                               "low": c - 2, "close": c, "volume": 1000}])
    return st


# ---------- off by default ----------

def test_off_by_default_changes_nothing():
    st = make_store(on=False)
    t = st.trades()[0]
    assert (t.qty, t.price) == (100, 200.0) and st.stops() == {"T1": 180.0}
    assert [r["close"] for r in st.price_rows(ISIN, "2024-01-01")][:3] == [200.0, 210.0, 240.0]
    assert Store(":memory:").settings().adjust_corporate_actions is False            # the default


# ---------- on: everything moves together ----------

def test_on_adjusts_trade_stop_and_prices_together():
    st = make_store()
    t = st.trades()[0]
    assert (t.qty, t.price) == (200, 100.0)                                         # 100 @ ₹200 becomes 200 @ ₹100
    assert st.stops() == {"T1": 90.0}                                               # the ₹180 stop becomes ₹90
    closes = [r["close"] for r in st.price_rows(ISIN, "2024-01-01")]
    assert closes == [100.0, 105.0, 120.0, 112.0, 108.0, 109.0]                    # pre-ex halved, post-ex untouched
    assert st.price_rows(ISIN, "2024-01-01")[0]["high"] == 101.0                    # high/low scale too


def test_r_multiple_is_the_same_with_and_without_the_bonus():
    adjusted = make_store()
    s = adjusted.settings()
    lg = build_ledgers(adjusted.trades(), s, adjusted.stops())[ISIN]
    tr = lg.tranches[0]
    r_adjusted = (112.0 - tr.price) / tr.r1                                         # ₹112 after the bonus
    # the same stock without a bonus: price would have been ₹224 against a ₹200 buy and ₹180 stop
    plain = Trade(symbol=SYM, isin=ISIN, trade_date=date(2024, 2, 20), side="buy", qty=100, price=200.0, trade_id="T1",
                  exec_time=datetime(2024, 2, 20, 10, 0), seq=0)
    tr0 = build_ledgers([plain], s, {"T1": 180.0})[ISIN].tranches[0]
    assert r_adjusted == pytest.approx((224.0 - tr0.price) / tr0.r1) == pytest.approx(1.2)
    assert tr.held == 200 and tr.r1 * tr.held == pytest.approx(tr0.r1 * tr0.held)   # the rupee risk is unchanged


def test_without_adjustment_peak_history_is_lost_to_the_split_guard():
    off, on = make_store(on=False), make_store()
    peak_off, note_off = off.peak_since(ISIN, "2024-01-01")
    peak_on, note_on = on.peak_since(ISIN, "2024-01-01")
    assert peak_off == 112.0 and "Possible split/bonus" in note_off                 # old guard: peak restarted after the drop
    assert peak_on == 120.0 and note_on == ""                                       # adjusted: the real peak, no guess needed


def test_unexplained_drop_still_hits_the_guard_when_no_action_is_known():
    st = make_store(actions=[], closes=[("2024-02-26", 200.0), ("2024-02-28", 100.0), ("2024-03-01", 105.0)])
    peak, note = st.peak_since(ISIN, "2024-01-01")
    assert peak == 105.0 and "Possible split/bonus" in note                         # fallback preserved


# ---------- when it applies ----------

def test_future_ex_date_is_not_applied():
    st = make_store(actions=[{**BONUS_1_1, "ex_date": "2099-01-01"}])
    assert (st.trades()[0].qty, st.trades()[0].price) == (100, 200.0) and st.stops() == {"T1": 180.0}


def test_trade_on_the_ex_date_is_already_ex_and_not_adjusted():
    st = make_store(buy=(date(2024, 3, 4), 100, 110.0), stop=100.0)
    t = st.trades()[0]
    assert (t.qty, t.price) == (100, 110.0) and st.stops() == {"T1": 100.0}


def test_trades_after_the_action_are_untouched():
    st = make_store(buy=(date(2024, 3, 5), 50, 108.0), stop=99.0)
    assert (st.trades()[0].qty, st.trades()[0].price) == (50, 108.0)


def test_actions_match_by_symbol_when_isin_is_missing():
    st = make_store(actions=[{**BONUS_1_1, "isin": ""}])
    assert st.trades()[0].qty == 200


def test_other_stocks_are_not_touched():
    st = make_store(actions=[{**BONUS_1_1, "isin": "INE999Z01019", "symbol": "ZZZ"}])
    assert st.trades()[0].qty == 100


def test_dividends_and_rights_do_not_adjust():
    st = make_store(actions=[{**BONUS_1_1, "kind": "dividend"}, {**BONUS_1_1, "kind": "rights"}])
    assert st.trades()[0].qty == 100


# ---------- thesis stop: in the basis of the day it was written ----------

def test_thesis_stop_adjusted_only_if_written_before_the_ex_date():
    st = make_store()
    st.set_isin(SYM, ISIN)
    st.set_thesis(ISIN, 190.0)
    st.db.execute("UPDATE thesis_stop SET updated='2024-03-01T16:15:00'"); st.db.commit()
    assert st.thesis() == {ISIN: 95.0}
    st.db.execute("UPDATE thesis_stop SET stop=105.0, updated='2024-03-10T16:15:00'"); st.db.commit()
    assert st.thesis() == {ISIN: 105.0}                                             # written after: already in today's basis


# ---------- real ASIANPAINT history: several actions compound ----------

def test_actions_compound_across_two_bonuses_and_a_split():
    raw = json.loads((Path(__file__).parent / "fixtures" / "nse" / "nse_DEMOCO_corporate_actions.json").read_text())
    acts = adjust.effective(nse.parse_corporate_actions(raw, "DEMOCO"), "2026-11-17")
    assert sorted(a["multiplier"] for a in acts if a["ex_date"] == "2024-05-15") == [2.0, 10.0]
    assert adjust.factor(acts, "2024-03-01") == 100.0        # bonus 1:1 × split 10→1 × bonus 4:1
    assert adjust.factor(acts, "2025-01-01") == 5.0          # only the February 2026 bonus is still ahead
    assert adjust.factor(acts, "2026-02-11") == 5.0
    assert adjust.factor(acts, "2026-02-12") == 1.0          # on the ex-date: already ex
    assert adjust.factor(acts, "2018-01-01") == pytest.approx(100.0 * 1.2)     # the 2018 bonus 1:5 counts for older dates
    assert adjust.effective(nse.parse_corporate_actions(raw, "DEMOCO"), "2025-01-01")[-1]["ex_date"] == "2024-05-15"


# ---------- reading journal.db written by the filings service ----------

def test_reads_actions_from_journal_db_next_to_risk_db(tmp_path):
    j = Journal(tmp_path / "journal.db")
    j.upsert("corporate_actions", [{"symbol": SYM, "isin": ISIN, "ex_date": "2024-03-04", "record_date": None,
                                    "kind": "bonus", "subject": "Bonus 1:1", "ratio_from": 1.0, "ratio_to": 1.0,
                                    "amount": None}])
    st = Store(tmp_path / "risk.db")
    s = st.settings(); s.adjust_corporate_actions = True; st.save_settings(s)
    st.add_trades([Trade(symbol=SYM, isin=ISIN, trade_date=date(2024, 2, 20), side="buy", qty=100, price=200.0,
                         trade_id="T1", exec_time=datetime(2024, 2, 20, 10, 0), seq=0)])
    assert st.trades()[0].qty == 200                                                 # journal was open elsewhere: read-only access works


def test_no_journal_yet_is_harmless(tmp_path):
    st = Store(tmp_path / "risk.db")
    s = st.settings(); s.adjust_corporate_actions = True; st.save_settings(s)
    st.add_trades([Trade(symbol=SYM, isin=ISIN, trade_date=date(2024, 2, 20), side="buy", qty=100, price=200.0,
                         trade_id="T1", exec_time=datetime(2024, 2, 20, 10, 0), seq=0)])
    assert st.trades()[0].qty == 100 and not (tmp_path / "journal.db").exists()     # never created just by reading
