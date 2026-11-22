"""v0.8.1 test plan, part 1: the money rules under stress (cases M1-M8).

Generated cases (Hypothesis, derandomized so every run checks the same cases) on the rules
that decide money: stops, R, the ladder, sizing, heat, FIFO, the report card's R.
Guide references are to docs/current/Aerohero_Product_and_User_Guide_v4.md.
"""
import re
from datetime import date, datetime, timedelta

import pytest
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st

import risk_engine.live as live
from risk_engine.card import sale_events
from risk_engine.ledger import build_ledgers
from risk_engine.live import gtt_advice, handle_command
from risk_engine.models import Settings, Trade
from risk_engine.rules import evaluate, heat, size
from risk_engine.store import Store

from .helpers import trades

A = pytest.approx
THU = date(2026, 11, 12)
plain = lambda s: re.sub(r"<[^>]+>", "", s)
PROPS = hsettings(max_examples=300, derandomize=True, deadline=None,
                  suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture])

prices = st.floats(min_value=1.0, max_value=50_000.0, allow_nan=False, allow_infinity=False)
fracs = st.floats(min_value=0.01, max_value=0.9, allow_nan=False)        # stop distance as a share of the price
qtys = st.integers(min_value=1, max_value=5_000)


def buys(draw_list):
    """[(qty, price, stop_frac)] -> trades and their chart stops."""
    rows = [("X", "buy", q, p) for q, p, _ in draw_list]
    tr = trades(*rows)
    stops = {t.trade_id: p * (1 - f) for t, (_, p, f) in zip(tr, draw_list)}
    return tr, stops


tranche_lists = st.lists(st.tuples(qtys, prices, fracs), min_size=1, max_size=6)


# ---------- M1: R is positive, the default stop is below the buy (guide 6.1) ----------

@PROPS
@given(q=qtys, p=prices, f=fracs)
def test_m1_chart_stop_below_price_gives_positive_r(q, p, f):
    tr, stops = buys([(q, p, f)])
    lg = build_ledgers(tr, Settings(), stops)["X"]
    t = lg.tranches[0]
    assert t.r1 > 0
    assert t.r1 == A(p - stops[t.trade.trade_id])


@PROPS
@given(q=qtys, p=prices, d=st.floats(min_value=0.001, max_value=0.99))
def test_m1_default_percent_stop_is_always_below_the_buy(q, p, d):
    s = Settings(default_stop=d)
    lg = build_ledgers(trades(("X", "buy", q, p)), s)["X"]
    assert 0 < lg.tranches[0].stop < p
    assert lg.tranches[0].r1 > 0


class _NoPrices:
    def price_rows(self, isin, since):
        return []


@PROPS
@given(p=prices, a=st.one_of(st.just(0.0), st.floats(min_value=0.01, max_value=200_000.0)),
       k=st.floats(min_value=0.5, max_value=5.0))
def test_m1_default_atr_stop_is_positive_and_below_the_buy(monkeypatch, p, a, k):
    """Weekly ATR x k below the buy; when that would be at or below zero, the % fallback is used.
    ATR is 0 (no history) or at least ₹0.01: prices move in ₹0.05 ticks."""
    monkeypatch.setattr(live.ind, "atr", lambda bars: a)
    s = Settings(stop_method="atr", atr_k=k)
    f = live.default_stop_factory(_NoPrices(), s)
    t = Trade(symbol="X", isin="INE000X01011", trade_date=date(2026, 11, 2), side="buy", qty=1, price=p)
    stop, how = f(t)
    assert 0 < stop < p
    if a and p - k * a > 0:
        assert stop == A(p - k * a) and "ATR" in how
    else:
        assert stop == A(p * (1 - s.default_stop))


# ---------- M2: the final stop never moves down (guide 6.2) ----------

@PROPS
@given(tl=tranche_lists, start=prices, steps=st.lists(st.floats(min_value=0.0, max_value=0.2), min_size=1, max_size=12))
def test_m2_stop_never_moves_down_while_prices_rise_or_stay_flat(tl, start, steps):
    tr, stops = buys(tl)
    s = Settings()
    lg = build_ledgers(tr, s, stops)["X"]
    price, prev, peak = start, None, start
    for step in steps:
        price = price * (1 + step)
        peak = max(peak, price)
        v = evaluate(lg, s, price=price, high=peak, previous_stop=prev)
        if prev is not None:
            assert v.final >= prev - 1e-9
        prev = v.final


@PROPS
@given(tl=tranche_lists, price=prices, prev=prices)
def test_m2_a_remembered_stop_is_never_lowered_at_any_price(tl, price, prev):
    tr, stops = buys(tl)
    s = Settings()
    v = evaluate(build_ledgers(tr, s, stops)["X"], s, price=price, previous_stop=prev)
    assert v.final >= prev - 1e-9
    assert v.final >= v.highest_tranche_stop - 1e-9


@PROPS
@given(tl=tranche_lists, price=prices)
def test_m2_ladder_stop_matches_its_r_level(tl, price):
    """R and the ladder are consistent with prices: the ladder stop sits exactly at its locked R."""
    tr, stops = buys(tl)
    s = Settings()
    v = evaluate(build_ledgers(tr, s, stops)["X"], s, price=price)
    assert v.current_r == A((price - v.avg) / v.r1)
    assert v.ladder_stop == A(v.avg + v.ladder_lock_r * v.r1)
    if v.peak_r is not None and v.peak_r >= 1:
        assert v.ladder_stop >= v.avg - 1e-6            # from +1R the ladder locks at least breakeven


# ---------- M3: sizing never exceeds the budget (guide 6.8) ----------

@PROPS
@given(cap=st.floats(min_value=10_000, max_value=1e8), rps=st.floats(min_value=0.001, max_value=0.05),
       entry=prices, f=fracs)
def test_m3_size_never_exceeds_the_per_stock_budget(cap, rps, entry, f):
    s = Settings(capital=cap, risk_per_stock=rps)
    stop = entry * (1 - f)
    r = size(s, entry, stop)
    assert r.max_new_position * r.r1 <= s.stock_budget + 1e-6
    assert (r.max_new_position + 1) * r.r1 > s.stock_budget - 1e-6       # and it is the largest that fits


def _px_store(price=985.0):
    stv = Store(":memory:")
    stv.add_prices([{"date": "2026-11-11", "isin": "INE000X01011", "symbol": "XSTK", "series": "EQ", "open": price,
                     "high": price, "low": price, "close": price, "volume": 1}])
    return stv


@hsettings(max_examples=150, derandomize=True, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(amount=st.integers(min_value=1_000, max_value=5_000_000), f=st.floats(min_value=0.02, max_value=0.45),
       maxrisk=st.integers(min_value=100, max_value=200_000))
def test_m3_size_command_never_suggests_more_risk_than_your_limit(amount, f, maxrisk):
    stv = _px_store()
    stop = round(985.0 * (1 - f), 1)
    out = plain(handle_command(stv, f"/size XSTK {amount} {stop} {maxrisk}", THU))
    m = re.search(r"✅ .*?→ (\d+) shares .*?risk ₹([\d,]+)", out)
    a = re.search(r"A\. Invest less \(keeps your stop\): (\d+) shares, ₹[\d,]+, risk ₹([\d,]+)", out)
    shown = m or a
    if shown:
        assert float(shown.group(2).replace(",", "")) <= maxrisk + 1   # rupees are rounded in the message
    else:
        assert "Even 1 share risks" in out or "less than one share" in out


# ---------- M4: heat is the sum of its parts, never negative (guide 6.7) ----------

@PROPS
@given(positions=st.lists(st.tuples(tranche_lists, prices), min_size=1, max_size=5))
def test_m4_heat_is_the_sum_of_each_loss_at_its_stop(positions):
    s = Settings()
    views = []
    for i, (tl, price) in enumerate(positions):
        rows = [(f"S{i}", "buy", q, p) for q, p, _ in tl]
        tr = trades(*rows)
        stops = {t.trade_id: p * (1 - f) for t, (_, p, f) in zip(tr, tl)}
        views.append(evaluate(build_ledgers(tr, s, stops)[f"S{i}"], s, price=price))
    total, pct = heat(views, s)
    parts = [max(0.0, (v.avg - v.final) * v.qty) for v in views]
    assert total == A(sum(parts))
    assert total >= 0 and pct >= 0
    assert pct == A(total / s.capital)


# ---------- M5: FIFO never sells more than was bought (guide 6.4, 13.5.1) ----------

@PROPS
@given(ops=st.lists(st.tuples(st.sampled_from(["buy", "sell"]), qtys, prices), min_size=1, max_size=15))
def test_m5_fifo_never_sells_more_than_bought_and_counts_the_excess(ops):
    tr = trades(*[("X", side, q, p) for side, q, p in ops])
    lg = build_ledgers(tr, Settings())["X"]
    bought = sum(q for side, q, _ in ops if side == "buy")
    sold = sum(q for side, q, _ in ops if side == "sell")
    assert all(t.held >= -1e-9 and t.sold <= t.trade.qty + 1e-9 for t in lg.tranches)
    assert sum(t.sold for t in lg.tranches) + lg.oversold == A(sold)
    assert sum(t.held for t in lg.tranches) == A(bought - sum(t.sold for t in lg.tranches))
    if lg.oversold > 0:
        v = evaluate(lg, Settings(), price=100.0)
        assert any("Sells exceed earlier buys" in c for c in v.checks)


def test_m5_fifo_order_oldest_first():
    tr = trades(("X", "buy", 10, 100), ("X", "buy", 10, 110), ("X", "sell", 15, 120))
    t1, t2 = build_ledgers(tr, Settings())["X"].tranches
    assert (t1.held, t1.sold, t2.held, t2.sold) == (0, 10, 5, 5)


def test_m5_a_sale_before_any_buy_is_counted_not_matched():
    tr = trades(("X", "sell", 5, 100), ("X", "buy", 10, 90))
    lg = build_ledgers(tr, Settings())["X"]
    assert lg.oversold == 5 and lg.tranches[0].held == 10


@pytest.mark.xfail(strict=True, reason="Known problem P2 (guide 13.6): an oversold sale never reaches the "
                                       "Telegram stop check; its own item, decision pending")
def test_m5_p2_oversell_is_reported_in_the_stop_check():
    from .test_sync import FakeKite
    from risk_engine.sync import run_sync
    stv = Store(":memory:")
    stv.add_trades(trades(("X", "buy", 10, 100), ("X", "sell", 15, 110), ("X", "buy", 10, 105)))
    res = run_sync(stv, FakeKite([], [], []), THU, fetch_prices=False)
    assert "Sells exceed earlier buys" in plain(res["message"])


# ---------- M6: the report card's R equals the ledger's (guide 10.2) ----------

@PROPS
@given(tl=tranche_lists, sell_frac=st.floats(min_value=0.05, max_value=1.0), sell_price=prices)
def test_m6_card_r_equals_ledger_realized_r(tl, sell_frac, sell_price):
    tr, stops = buys(tl)
    total = sum(q for q, _, _ in tl)
    sell_qty = max(1, int(total * sell_frac))
    last = tr[-1].exec_time + timedelta(days=1)
    sale = Trade(symbol="X", isin="", trade_date=last.date(), side="sell", qty=sell_qty, price=sell_price,
                 trade_id="S1", exec_time=last, seq=len(tr))
    stv = Store(":memory:")
    stv.add_trades(tr + [sale])
    for tid, stop in stops.items():
        stv.set_stop(tid, stop)
    s = stv.settings()
    lg = build_ledgers(stv.trades(), s, stv.stops())["X"]
    ledger_pnl = sum(t.realized for t in lg.tranches)
    ledger_risk = sum(t.sold * t.r1 for t in lg.tranches)
    ev = sale_events(stv)
    assert len(ev) == 1
    assert ev[0]["qty"] == A(sell_qty)
    assert ev[0]["pnl"] == A(ledger_pnl, rel=1e-9, abs=1e-6)
    assert ev[0]["r"] == A(ledger_pnl / ledger_risk, rel=1e-9, abs=1e-9)


# ---------- M7: the rules' safety warnings (guide 6.2, 6.8; test plan T1) ----------

def test_m7_tranche_stop_at_or_above_buy_price_is_flagged():
    tr = trades(("X", "buy", 10, 100))
    for stop in (100.0, 105.0):
        v = evaluate(build_ledgers(tr, Settings(), {tr[0].trade_id: stop})["X"], Settings(), price=110)
        assert "A tranche's stop is at or above its buy price" in v.checks


def test_m7_over_the_per_stock_budget_is_flagged():
    s = Settings(capital=100_000, risk_per_stock=0.01)          # budget ₹1,000
    tr = trades(("X", "buy", 100, 100))
    v = evaluate(build_ledgers(tr, s, {tr[0].trade_id: 50.0})["X"], s, price=100, previous_stop=None)
    # the risk-budget floor lifts the stop so the loss fits the budget: no warning
    assert v.source == "Risk-budget floor" and v.final == A(90.0)
    assert "Over the per-stock risk budget" not in v.checks
    v2 = evaluate(build_ledgers(tr, s, {tr[0].trade_id: 50.0})["X"], s, price=100, override=60.0)
    assert "Over the per-stock risk budget" in v2.checks       # your override wins, and is flagged


@PROPS
@given(tl=tranche_lists, price=prices, cap=st.floats(min_value=50_000, max_value=1e7))
def test_m7_budget_floor_keeps_loss_within_budget(tl, price, cap):
    s = Settings(capital=cap)
    tr, stops = buys(tl)
    v = evaluate(build_ledgers(tr, s, stops)["X"], s, price=price)
    assert v.loss_vs_cost <= s.stock_budget + 1e-6
    assert "Over the per-stock risk budget" not in v.checks


def test_m7_size_refuses_a_stop_not_below_the_buy_price():
    for stop in (100.0, 120.0):
        with pytest.raises(ValueError, match="must be below the planned buy price"):
            size(Settings(), 100.0, stop)


def test_m7_final_stop_at_or_above_price_is_flagged():
    tr = trades(("X", "buy", 10, 100))
    v = evaluate(build_ledgers(tr, Settings(), {tr[0].trade_id: 90.0})["X"], Settings(), price=95, previous_stop=96)
    assert "Final stop is at or above the current price" in v.checks


# ---------- M8: /risk lines, leftover GTTs, /size and /stop replies (guide 6.8, 4.3, 13.5.1; plan T2) ----------

def test_m8_risk_shows_weekly_closes_below_the_stop():
    from .test_stage3 import asianpaint
    stv = asianpaint()
    isin = stv.trades()[0].isin
    stv.save_review({"isin": isin, "symbol": "ASIANPAINT", "week": "2026-W46", "close": 250.0, "stop": 260.0,
                     "below": 1, "below_count": 1, "reviewed": "2026-11-13"})
    out = plain(handle_command(stv, "/risk", THU))
    assert "Weekly closes below the stop" in out and "ASIANPAINT: 1 of 2 (week 2026-W46)" in out


def test_m8_closed_position_asks_to_delete_leftover_gtts():
    tr = trades(("X", "buy", 10, 100), ("X", "sell", 10, 120))
    v = evaluate(build_ledgers(tr, Settings())["X"], Settings(), price=120)
    kind, text = gtt_advice(v, [{"stop_trigger": 90.0}, {"stop_trigger": 80.0}], Settings())
    assert kind == "delete" and text == "Position closed: delete 2 leftover GTT(s)"
    assert gtt_advice(v, [], Settings()) == ("none", "")


@pytest.mark.parametrize("cmd,expect", [
    ("/size XSTK 0 900 2000", "less than one share"),
    ("/size XSTK -5000 900 2000", "less than one share"),
    ("/size XSTK abc 900 2000", "Couldn't read the amount or max risk"),
    ("/size XSTK 20000 900 xyz", "Couldn't read the amount or max risk"),
    ("/size XSTK 20000 990 2000", "must be below the buy price"),
    ("/size XSTK 20000 100% 2000", "between 0% and 100%"),
    ("/size XSTK 20000 0% 2000", "between 0% and 100%"),
    ("/size XSTK 20000 atr 2000", "Not enough NSE history"),
    ("/size XSTK 20000 400 50000", "Typo?"),
    ("/size XSTK", "Usage"),
    ("/size NOPE 20000 900 2000", "No price for"),
])
def test_m8_size_replies_explain_the_problem(cmd, expect):
    assert expect in plain(handle_command(_px_store(), cmd, THU))


@pytest.mark.parametrize("cmd", ["/size XSTK 20000 abc 2000", "/size XSTK 20000 x% 2000", "/size XSTK 20000 900 2000 @abc",
                                 "/size XSTK 20000 nan 2000", "/size XSTK 20000 inf 2000", "/size XSTK nan 900 2000"])
def test_m8_p1_size_with_a_value_that_is_not_a_number_gets_a_clear_reply(cmd):
    out = plain(handle_command(_px_store(), cmd, THU))
    assert "Couldn't read" in out


@pytest.mark.parametrize("cmd,expect", [("/size XSTK 20000 -50 2000", "The stop must be above zero"),
                                        ("/size XSTK 20000 900 0", "Max risk must be more than zero"),
                                        ("/size XSTK 20000 900 -100", "Max risk must be more than zero")])
def test_m8_p9_size_refuses_a_negative_stop_or_no_max_risk(cmd, expect):
    assert expect in plain(handle_command(_px_store(), cmd, THU))


def test_m8_stop_replies():
    from .test_stage3 import asianpaint
    stv = asianpaint()
    assert "Usage" in plain(handle_command(stv, "/stop ASIANPAINT abc", THU))
    for bad in ("0", "-5", "900", "120%"):
        assert "must be below that buy's price" in plain(handle_command(stv, f"/stop ASIANPAINT {bad}", THU))
    assert "You don't hold" in plain(handle_command(stv, "/stop NOPE 100", THU))
