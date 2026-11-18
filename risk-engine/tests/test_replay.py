"""Replay lab: hand-checkable stories for both modes and every component."""
from datetime import date, datetime, timedelta

import pytest

from risk_engine import indicators as ind
from risk_engine.models import Settings, Trade
from risk_engine.replay import (BASELINE, DAILY, WEEKLY, actual_summary, parse_spec, replay, simulate, summarise)

A = pytest.approx
MON = date(2026, 1, 5)            # a Monday


def bday(i):
    """i-th business day from MON (weeks of five days)."""
    return (MON + timedelta(days=(i // 5) * 7 + i % 5)).isoformat()


def rows(closes, lows=None, opens=None, highs=None):
    return [{"date": bday(i), "close": c, "open": (opens or {}).get(i, c), "low": (lows or {}).get(i, c),
             "high": (highs or {}).get(i, c)} for i, c in enumerate(closes)]


def tr(i, side, qty, price, tid=None):
    when = datetime.fromisoformat(bday(i) + "T10:00:00")
    return Trade(symbol="X", isin="INX", trade_date=when.date(), side=side, qty=qty, price=price,
                 trade_id=tid or f"{side}{i}", exec_time=when, seq=i)


def sim(spec_text, trades, px, stops=None, tf="daily"):
    sp = parse_spec(spec_text, tf)
    start = min(t.trade_date for t in trades).isoformat()
    return simulate(sp, "INX", "X", sorted(trades, key=lambda t: t.sort_key), px, start, Settings(), stops or {})


# ---------------- indicators ----------------

def test_weekly_bars_handle_a_holiday_week():
    r = rows([100, 102, 101, 104, 99, 98, 97])
    del r[2]                                                    # Wednesday holiday in week 1
    w = ind.weekly_bars(r)
    assert len(w) == 2
    assert (w[0]["open"], w[0]["close"], w[0]["end"]) == (100, 99, bday(4))      # Friday closes the week
    assert w[1]["date"] == bday(5) and w[1]["close"] == 97


def test_atr_uses_true_range_including_gaps():
    bars = [{"high": 101, "low": 99, "close": 100}] * 15
    assert ind.atr(bars) == A(2)
    gap = bars[:14] + [{"high": 111, "low": 109, "close": 110}]     # gap up: true range 11, not 2
    assert ind.atr(gap) == A((13 * 2 + 11) / 14)
    assert ind.atr(bars[:10]) is None


def test_swing_low_breakout_base_gap_lowest():
    lows = [10, 9, 8, 9, 10, 11, 12]
    bars = [{"low": l, "high": l + 1, "close": l + 0.5} for l in lows]
    assert ind.swing_low(bars, 12, 26, 2) == A(7.92)
    assert ind.swing_low(bars, 7, 26, 2) is None                    # level above the buy: rejected
    closes = [{"close": c, "high": c, "low": c} for c in (95, 100, 98)]
    assert ind.breakout_level(closes, 104, 50, 0.05) == A(99)
    assert ind.breakout_level(closes, 110, 50, 0.05) is None        # too far above: not a breakout entry
    flat = [{"high": 105, "low": 100, "close": 102}] * 12
    assert ind.base_low(flat, 110, (12, 6), 0.12) == A(99)
    assert ind.base_low([{"high": 130, "low": 100, "close": 110}] * 12, 120, (12, 6), 0.12) is None
    g = [{"high": 100, "low": 95, "close": 98}, {"high": 108, "low": 103, "close": 106}]
    assert ind.gap_level(g, 110, 12) == A(99)
    assert ind.lowest_low(flat, 110, 20) == A(99)


# ---------------- specs ----------------

def test_parse_spec_and_errors():
    sp = parse_spec("tf=weekly,stop=atr:2,trail=atr:2.5,exit=close2+disaster")
    assert (sp.tf, sp.stop, sp.trail, sp.exit, sp.disaster, sp.fill) == ("weekly", ("atr", 2.0), ("atr", 2.5), "close2", True, "next_open")
    assert parse_spec("exit=disaster").disaster and parse_spec("exit=disaster").exit == "disaster"
    assert parse_spec(sp.describe()).describe() == sp.describe()
    for bad in ("stop=magic", "trail=spiral", "exit=never", "tf=hourly", "fill=lunch"):
        with pytest.raises(ValueError):
            parse_spec(bad)
    assert len(DAILY) == 19 and len(WEEKLY) == 20


# ---------------- daily mode ----------------

def test_daily_close_exit_sells_next_open_or_close():
    px = rows([100, 95, 89, 92], opens={3: 88})
    o = sim("stop=pct:10,exit=close", [tr(0, "buy", 10, 100)], px)
    assert o.events[-1].kind == "stop" and o.events[-1].date == bday(3) and o.events[-1].price == 88
    assert o.pnl == A(-120)
    o = sim("stop=pct:10,exit=close,fill=close", [tr(0, "buy", 10, 100)], px)
    assert o.events[-1].price == 89 and o.pnl == A(-110)


def test_daily_intraday_fills_at_stop_or_gap_open():
    o = sim("stop=pct:10,exit=intraday", [tr(0, "buy", 10, 100)], rows([100, 95, 91, 120], lows={2: 85}))
    assert o.events[-1].price == 90
    o = sim("stop=pct:10,exit=intraday", [tr(0, "buy", 10, 100)], rows([100, 95, 84], lows={2: 80}, opens={2: 85}))
    assert o.events[-1].price == 85


def test_stop_never_moves_down_after_adding_a_tranche():
    px = rows([100, 110, 120, 130, 140, 140, 129, 130], opens={7: 128})
    o = sim("stop=pct:10,exit=close", [tr(0, "buy", 10, 100), tr(5, "buy", 10, 140)], px)
    stops = [s for _, _, s, _ in o.daily if s is not None]
    assert all(b >= a - 1e-9 for a, b in zip(stops, stops[1:]))
    assert o.daily[5][2] == A(130)                                  # recalculated 126 → kept 130
    assert o.events[-1].kind == "stop" and o.events[-1].date == bday(7) and o.events[-1].price == 128


def test_after_stop_out_later_sells_ignored_next_buy_fresh():
    trades = [tr(0, "buy", 10, 100), tr(5, "sell", 10, 80), tr(6, "buy", 5, 90)]
    o = sim("stop=pct:10,exit=close,fill=close", trades, rows([100, 95, 89, 85, 82, 80, 90, 99]))
    assert [e.kind for e in o.events] == ["buy", "stop", "ignored-sell", "buy"]
    assert o.held_qty == 5 and o.pnl == A(-110 + 5 * 9)


def test_atr_initial_stop_and_fallback():
    hist = rows([100] * 25, lows={i: 99 for i in range(25)}, highs={i: 101 for i in range(25)})
    o = sim("stop=atr:2.5", [tr(20, "buy", 10, 100)], hist)
    assert o.initial[0][2] == A(95) and "ATR×2.5" in o.initial[0][3]
    o = sim("stop=atr:2.5", [tr(5, "buy", 10, 100)], hist)
    assert o.initial[0][2] == A(90) and "not enough history" in o.initial[0][3]


def test_chart_method_falls_back_and_says_so():
    hist = rows([100] * 25, lows={i: 99 for i in range(25)}, highs={i: 101 for i in range(25)})
    o = sim("stop=breakout", [tr(20, "buy", 10, 100)], hist)           # buy not above the 50-day high: no breakout
    assert "no breakout level → ATR×2.5" in o.initial[0][3] and o.initial[0][2] == A(95)


def test_own_chart_stop_always_wins():
    o = sim("stop=atr:2", [tr(0, "buy", 10, 100, "a")], rows([100, 99]), stops={"a": 93})
    assert o.initial[0][2] == 93 and o.initial[0][3] == "your chart stop"


def test_atr_trail_follows_the_peak():
    closes = [100] * 20 + list(range(101, 121)) + [113, 113]
    px = rows(closes, lows={i: c - 1 for i, c in enumerate(closes)}, highs={i: c + 1 for i, c in enumerate(closes)})
    o = sim("stop=pct:10,trail=atr:3,exit=close,fill=close", [tr(20, "buy", 10, 100)], px)
    stop_evt = [e for e in o.events if e.kind == "stop"][0]
    assert "₹114.00" in stop_evt.note and stop_evt.price == 113          # peak 120 − 3 × ATR 2


def test_whipsaw_is_flagged():
    o = sim("stop=pct:10,exit=close", [tr(0, "buy", 10, 100)], rows([100, 95, 89, 88, 92, 95]))
    e = o.events[-1]
    assert e.kind == "stop" and e.price == 88 and e.whipsaw and o.whipsaws == 1


# ---------------- weekly mode ----------------

WEEK1_DIP = [100, 92, 88, 91, 95]            # mid-week close below 90, Friday back above


def test_weekly_ignores_midweek_closes_and_sells_monday():
    px = rows(WEEK1_DIP + [94, 93, 91, 90, 89] + [92, 93], opens={10: 87})
    o = sim("stop=pct:10,exit=close", [tr(0, "buy", 10, 100)], px, tf="weekly")
    assert o.events[-1].kind == "stop" and o.events[-1].date == bday(10) and o.events[-1].price == 87
    assert o.pnl == A(-130)
    d = sim("stop=pct:10,exit=close", [tr(0, "buy", 10, 100)], px, tf="daily")
    assert d.events[1].date == bday(3)                                 # daily rule sold after Wednesday's 88


def test_weekly_two_layer_disaster_gtt_works_midweek():
    px = rows([100, 97, 85, 84, 86], lows={2: 79}, opens={2: 86})
    o = sim("stop=pct:10,exit=close+disaster", [tr(0, "buy", 10, 100)], px, tf="weekly")
    e = o.events[-1]
    assert e.kind == "disaster" and e.date == bday(2) and e.price == 80     # thesis 90 − 1R (10)
    px = rows([100, 97, 77], lows={2: 75}, opens={2: 78})
    assert sim("stop=pct:10,exit=close+disaster", [tr(0, "buy", 10, 100)], px, tf="weekly").events[-1].price == 78
    only = sim("stop=pct:10,exit=disaster", [tr(0, "buy", 10, 100)], rows(WEEK1_DIP + [89] * 5 + [90]), tf="weekly")
    assert only.stops == 0                                                # disaster-only ignores weekly closes


def test_two_weekly_closes_needed():
    one = rows(WEEK1_DIP[:4] + [89] + [93, 94, 95, 96, 97] + [96])
    assert sim("stop=pct:10,exit=close2", [tr(0, "buy", 10, 100)], one, tf="weekly").stops == 0
    two = rows(WEEK1_DIP[:4] + [89] + [93, 92, 90, 89, 88] + [87], opens={10: 86})
    o = sim("stop=pct:10,exit=close2", [tr(0, "buy", 10, 100)], two, tf="weekly")
    assert o.stops == 1 and o.events[-1].date == bday(10) and o.events[-1].price == 86


def test_weekly_atr_uses_completed_weeks_only():
    closes = [100] * 80
    px = rows(closes, lows={i: 95 for i in range(80)}, highs={i: 105 for i in range(80)})
    o = sim("stop=atr:2", [tr(77, "buy", 10, 100)], px, tf="weekly")
    assert o.initial[0][2] == A(80) and "week" in o.initial[0][3]        # weekly ATR 10 → 100 − 2 × 10


# ---------------- whole replay ----------------

def run(trades, px, mode="daily", variants=None, stops=None):
    return replay(trades, lambda isin, since: px, Settings(), stops or {}, mode=mode, variants=variants)


def test_replay_runs_both_default_sets_and_summarises():
    px = rows([100, 95, 89, 88, 92, 120, 125] + [126] * 30)
    for mode in ("daily", "weekly"):
        res, exc = run([tr(0, "buy", 10, 100)], px, mode)
        assert not exc and len(res[0].variants) == (19 if mode == "daily" else 20)
        sm = summarise(res, DAILY if mode == "daily" else WEEKLY, BASELINE[mode])
        assert [x["avg_r"] for x in sm] == sorted([x["avg_r"] for x in sm], reverse=True)
        assert actual_summary(res)["avg_r"] == A(2.6)                      # held: (126 − 100) × 10 / ₹100 risk


def test_exclusions():
    res, exc = run([tr(0, "buy", 10, 100)], rows([100, 101, 50, 51]))
    assert not res and "split/bonus" in exc[0].reason
    late = rows([100] * 10)[6:]
    res, exc = run([tr(0, "buy", 10, 100)], late)
    assert not res and "after the first buy" in exc[0].reason
    res, exc = run([tr(0, "buy", 10, 200)], rows([119, 121, 118]))
    assert not res and "check symbol/ISIN" in exc[0].reason


# ---------------- v0.5.1 ----------------

def test_disaster_only_label_and_distance_parameter():
    assert parse_spec("exit=disaster").describe().count("disaster") == 1
    sp = parse_spec("exit=close+disaster:0.5")
    assert sp.disaster and sp.disaster_r == 0.5 and "close+disaster:0.5" in sp.describe()
    assert parse_spec(sp.describe()).describe() == sp.describe()
    # thesis 90, 1R 10 → GTT at 85 with 0.5R (it would be 80 with 1R)
    px = rows([100, 97, 86, 90, 92], lows={2: 84}, opens={2: 87})
    o = sim("stop=pct:10,exit=close+disaster:0.5", [tr(0, "buy", 10, 100)], px, tf="weekly")
    assert o.events[-1].kind == "disaster" and o.events[-1].price == 85
    assert sim("stop=pct:10,exit=close+disaster", [tr(0, "buy", 10, 100)], px, tf="weekly").stops == 0


def test_chart_level_too_far_falls_back_to_atr():
    closes = [50] * 10 + [100] * 25          # an old low at 50, then the stock doubles
    px = rows(closes, lows={i: c - 1 for i, c in enumerate(closes)}, highs={i: c + 1 for i, c in enumerate(closes)})
    o = sim("stop=low:30", [tr(33, "buy", 10, 100)], px)
    stop, how = o.initial[0][2], o.initial[0][3]
    assert "too far" in how and stop == A(95)                        # 2.5 × daily ATR 2, not the old ₹48.51 low


def test_exit_by_tranche_sells_only_the_broken_tranche():
    # tranche 1 at 100 (stop 90), tranche 2 at 105 (stop 94.5); a close at 94 breaks only tranche 2
    trades = [tr(0, "buy", 10, 100), tr(2, "buy", 10, 105)]
    px = rows([100, 104, 105, 103, 94, 96, 99, 101])
    o = sim("stop=pct:10,exit=close,fill=close,exits=tranche", trades, px)
    stops = [e for e in o.events if e.kind == "stop"]
    assert len(stops) == 1 and stops[0].qty == 10 and stops[0].price == 94
    assert o.held_qty == 10 and o.pnl == A(10 * (94 - 105) + 10 * (101 - 100))
    whole = sim("stop=pct:10,exit=close,fill=close", trades, px)      # one stop for everything: all 20 sold
    assert whole.events[-1].qty == 20


def test_exit_by_tranche_each_tranche_trails_its_own_ladder():
    # tranche 1 at 100 runs to 140 (+4R on its own 1R of 10) → its stop rises to 130, independently of tranche 2
    trades = [tr(0, "buy", 10, 100), tr(4, "buy", 10, 140)]
    px = rows([100, 110, 120, 130, 140, 135, 129, 131])
    o = sim("stop=pct:10,exit=close,fill=close,exits=tranche", trades, px)
    stop_evt = [e for e in o.events if e.kind == "stop"][0]
    assert stop_evt.qty == 10 and stop_evt.price == 129 and "₹130.00" in stop_evt.note   # old tranche locked +3R
    assert o.held_qty == 10                                                               # the ₹140 tranche (stop 126) stays


def test_tranche_disaster_and_two_closes():
    trades = [tr(0, "buy", 10, 100)]
    px = rows(WEEK1_DIP[:4] + [89] + [93, 92, 90, 89, 88] + [87], opens={10: 86})
    o = sim("stop=pct:10,exit=close2,exits=tranche", trades, px, tf="weekly")
    assert o.stops == 1 and o.events[-1].price == 86
    px = rows([100, 97, 85, 84, 86], lows={2: 79}, opens={2: 86})
    o = sim("stop=pct:10,exit=close+disaster,exits=tranche", trades, px, tf="weekly")
    assert o.events[-1].kind == "disaster" and o.events[-1].price == 80
