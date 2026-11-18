"""Scenarios checked earlier in the calculator and the Excel sheet. The engine must match them."""
import pytest

from risk_engine.ledger import build_ledgers
from risk_engine.rules import evaluate, journal, ladder_lock, size

from .helpers import settings, trades

A = pytest.approx


def view(rows, price=None, high=None, prev=None, override=None, stops=None, **s):
    st = settings(**s)
    lg = list(build_ledgers(trades(*rows), st, stops or {}).values())[0]
    return lg, evaluate(lg, st, price, high, prev, override)


THREE = [("X", "buy", 50, 100), ("X", "buy", 100, 150), ("X", "buy", 20, 180)]


def test_three_tranches_ladder_wins():
    _, v = view(THREE, price=185)
    assert v.avg == A(138.8235, abs=1e-3)
    assert v.r1 == A(13.882, abs=1e-3)
    assert v.highest_tranche_stop == A(162)
    assert v.weighted_stop == A(124.94, abs=1e-2)
    assert v.final == A(171.12, abs=1e-2)
    assert v.source == "Profit-locking ladder"
    assert v.breakeven_held == A(139.03, abs=1e-2)


def test_highest_tranche_stop_wins_when_price_lower():
    _, v = view(THREE, price=170)
    assert v.final == A(162)
    assert v.source == "Highest tranche stop"


def test_fourth_tranche_previous_stop_never_moves_down():
    rows = THREE + [("X", "buy", 20, 200)]
    _, v = view(rows, price=200, prev=186.12)
    assert v.avg == A(145.263, abs=1e-3)
    assert v.highest_tranche_stop == A(180)
    assert v.ladder_stop == A(185.47, abs=1e-2)
    assert v.final == A(186.12)
    assert v.source == "Previous stop (never moves down)"


def test_sell_is_first_in_first_out():
    rows = THREE + [("X", "buy", 20, 200), ("X", "sell", 10, 195)]
    lg, v = view(rows, price=200, prev=186.12)
    assert [t.held for t in lg.tranches] == [40, 100, 20, 20]
    assert v.qty == 180
    assert v.avg == A(147.78, abs=1e-2)
    assert v.booked == A(950)
    assert v.breakeven_trade == A(142.71, abs=1e-2)
    assert v.final == A(186.12)


def test_sell_only_consumes_earlier_buys():
    lg, _ = view([("X", "buy", 10, 100), ("X", "sell", 5, 110), ("X", "buy", 10, 120)], price=125)
    assert [(t.sold, t.held) for t in lg.tranches] == [(5, 5), (0, 10)]


def test_oversold_is_flagged():
    _, v = view([("X", "buy", 10, 100), ("X", "sell", 15, 110)])
    assert any("exceed" in c for c in v.checks)


def test_excel_sample_asianpaint():
    _, v = view([("ASIANPAINT", "buy", 99, 273.50), ("ASIANPAINT", "buy", 20, 311.40)], price=384.60, high=402)
    assert v.avg == A(279.87, abs=1e-2)
    assert v.current_r == A(3.74, abs=1e-2)
    assert v.peak_r == A(4.36, abs=1e-2)
    assert v.final == A(374.01, abs=1e-2)
    assert v.source == "Profit-locking ladder"
    assert v.breakeven_held == A(280.29, abs=1e-2)


def test_excel_sample_demo1_partial_sell():
    lg, v = view([("D1", "buy", 50, 100, "a"), ("D1", "buy", 30, 120, "b"), ("D1", "sell", 60, 130, "c")],
                 price=125, stops={"a": 92})
    assert [(t.sold, t.held) for t in lg.tranches] == [(50, 0), (10, 20)]
    assert lg.tranches[0].realized_r == A(3.75)
    assert lg.tranches[1].realized_r == A(0.8333, abs=1e-3)
    assert v.final == A(108)
    assert v.booked == A(1600)
    assert v.breakeven_trade == A(40.06, abs=1e-2)
    assert v.breakeven_status == "Above trade breakeven (booked profit)"


def test_excel_sample_icici():
    _, v = view([("L", "buy", 3, 1961.95), ("L", "buy", 1, 2300)], price=2414.95)
    assert v.final == A(2070)
    assert v.source == "Highest tranche stop"


def test_journal_matches_excel():
    st = settings()
    rows = trades(("D1", "buy", 50, 100, "a"), ("D1", "buy", 30, 120, "b"), ("D1", "sell", 60, 130, "c"),
                  ("D2", "buy", 40, 200, "d"), ("D2", "sell", 40, 183, "e"))
    j = journal(list(build_ledgers(rows, st, {"a": 92, "d": 185}).values()))
    assert (j.closed, j.wins, j.losses) == (3, 2, 1)
    assert j.avg_loss == A(-1.1333, abs=1e-3)
    assert j.expectancy == A(1.15, abs=1e-2)


def test_override_wins():
    _, v = view(THREE, price=185, override=150)
    assert v.final == 150 and v.source == "Your override"


def test_ladder_lock_levels():
    s = settings()
    assert ladder_lock(0.5, s) == -1
    assert ladder_lock(1.2, s) == 0
    assert ladder_lock(2.5, s) == 1
    assert ladder_lock(4.36, s) == A(3.36)


def test_sizing_add_to_existing():
    r = size(settings(), entry=380, stop=340, qty=30, existing_qty=119, existing_avg=279.87)
    assert r.max_new_position == 125
    assert r.max_add == 303
    assert r.within_budget


def test_breakeven_below_flagged():
    _, v = view([("X", "buy", 10, 100)], price=101)
    assert v.final == A(90)
    assert v.breakeven_status.startswith("Below breakeven")
