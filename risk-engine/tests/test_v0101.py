"""v0.10.1 test plan (docs/versions/v0.10.1/tests/test-plan.md), cases T1-T9: the messages report stop conditions instead
of telling you to sell (W1-W8, decision DOC-2), the synthesis messages are logged (P17), the core-stock follow-ups F1-F3."""
import re
from argparse import Namespace
from datetime import date, timedelta

import pytest

import risk_engine.service as service
from risk_engine import card, cli, core
from risk_engine.journal import Journal
from risk_engine.live import handle_command, review_text
from risk_engine.store import Store
from risk_engine.sync import run_sync

from .test_card_sector import setup_month, st  # noqa: F401  (st is a fixture)
from .test_stage3 import FRI, GTT_SPLIT, HOLD, MON, THU, asianpaint
from .test_sync import FakeKite
from .test_synthesis import api, env  # noqa: F401  (fixtures)
from .test_v010 import CORE, cenv  # noqa: F401  (fixture)

plain = lambda s: re.sub(r"<[^>]+>", "", s)
SELL_WORDS = re.compile(r"\bsell\b|Sell today|Sell on Monday|sell signal", re.I)


def _two_weeks_below(st):
    st.set_thesis("INE021A01018", 390.0)                                     # above the live price 384.60
    run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), FRI, fetch_prices=False)
    fri2 = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), FRI + timedelta(days=7), fetch_prices=False)
    mon = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), MON + timedelta(days=7), fetch_prices=False)
    return fri2, mon


# ---------- T1-T2: the stop check (W1, W2) ----------

def test_t1_the_stop_check_reports_a_stop_condition_not_sell_today():
    st = asianpaint()
    _, mon = _two_weeks_below(st)
    msg = plain(mon["message"])
    assert mon["sell_today"][0]["symbol"] == "ASIANPAINT"                          # the rule is unchanged
    assert "🔴 Stop condition (two weekly closes below the thesis stop)" in msg
    assert "Sell today" not in msg


def test_t2_each_stop_condition_line_names_the_shares_not_sell():
    st = asianpaint()
    _, mon = _two_weeks_below(st)
    line = next(l for l in plain(mon["message"]).split("\n") if l.startswith("• ASIANPAINT:") and "closed" in l)
    qty = mon["sell_today"][0]["qty"]
    assert line.startswith(f"• ASIANPAINT: {qty:g} shares · closed ") and "≤ stop" in line
    assert not SELL_WORDS.search(line)


# ---------- T3: GTT advice and /stop (W4, W5) ----------

def test_t3_gtt_advice_and_stop_name_shares_not_sell():
    st = asianpaint()
    out = run_sync(st, FakeKite(HOLD, [], []), THU, fetch_prices=False)    # no GTT at all: "create"
    advice = [p["advice"] for p in out["positions"] if p["action"] == "create"]
    assert advice and advice[0].startswith("No GTT: set one GTT for ") and " shares, trigger ₹" in advice[0]
    assert not SELL_WORDS.search(advice[0])
    stop = plain(handle_command(st, "/stop ASIANPAINT 300", THU))
    gtt = next(l for l in stop.split("\n") if l.startswith("GTT (disaster stop):"))
    assert " shares, trigger ₹" in gtt and not SELL_WORDS.search(gtt)


# ---------- T4: the Friday review and /review (W6, W7) ----------

def test_t4_the_review_reports_stop_condition_and_watch_without_sell():
    s = asianpaint().settings()
    rows = [{"symbol": "AAA", "sell": True, "below_count": 2, "close": 90.0, "stop": 95.0, "r": -0.5},
            {"symbol": "BBB", "sell": False, "below_count": 1, "close": 90.0, "stop": 95.0, "r": -0.5},
            {"symbol": "CCC", "sell": False, "below_count": 0, "close": 110.0, "stop": 95.0, "r": 1.0}]
    text = plain(review_text(rows, s, date(2026, 11, 20)))
    assert "🔴 Stop condition (closed below the stop 2 weeks running)" in text
    assert "(watch: one more weekly close below is a stop condition)" in text
    assert not SELL_WORDS.search(text)


def test_t4_the_friday_stop_check_review_uses_the_new_wording_too():
    st = asianpaint()
    fri2, _ = _two_weeks_below(st)
    assert "Stop condition" in fri2["message"] and not SELL_WORDS.search(plain(fri2["message"]))


# ---------- T5: the report card (W8) ----------

def test_t5_the_card_says_stop_conditions_not_sell_signals(st):  # noqa: F811
    setup_month(st)
    d = card.card_data(st, Journal(":memory:"), "2026-11", date(2026, 12, 31))
    md = card.render_markdown(d)
    assert "## Discipline after stop conditions" in md and "Monday sales" not in md
    assert "TESTCO: stop condition 2026-11-13" in md and "sell signal" not in md.lower()
    assert "Discretionary sales (no stop condition, above the stop)" in md
    tg = plain(card.render_telegram(d, "A1"))
    assert "Stop conditions: 1 (" in tg and "Sell signals" not in tg
    assert d["discipline"][0]["signal"] == "2026-11-13"                      # data keys unchanged (answer 3 a)


def test_t5_a_month_without_stop_conditions_says_so(st):  # noqa: F811
    d = card.card_data(st, Journal(":memory:"), "2026-11", date(2026, 12, 31))
    assert "No stop conditions this month" in card.render_markdown(d)


# ---------- T6: the synthesis messages are logged (P17) ----------

def _logged(workflow):
    with service.journal() as j:
        return [r[0] for r in j.db.execute("SELECT text FROM messages WHERE workflow=?", (workflow,))]


def test_t6_p17_synthesis_messages_are_logged_when_capture_is_on(api):  # noqa: F811
    c, h = api
    stocks = [{"symbol": "TESTCO", "status": "held"}, {"symbol": "AAWATCH", "status": "watch"}]
    r = c.post("/synthesis/run", headers=h, json={"stocks": stocks, "end": "2026-11-14"}).json()
    assert r["ok"] and r["messages"]
    assert len(_logged("weekly_synthesis")) == len(r["messages"])
    assert all(t.startswith("🧭") for t in _logged("weekly_synthesis"))


def test_t6_p17_nothing_is_logged_with_capture_off(api):  # noqa: F811
    c, h = api
    st = service.store(); s = st.settings(); s.capture_enabled = False; st.save_settings(s)
    r = c.post("/synthesis/run", headers=h, json={"symbols": ["TESTCO"], "end": "2026-11-14"}).json()
    assert r["ok"] and r["messages"] and _logged("weekly_synthesis") == []


def test_t6_p17_a_logging_failure_never_stops_the_synthesis(api, monkeypatch):  # noqa: F811
    c, h = api
    from risk_engine import capture
    monkeypatch.setattr(capture, "log_message", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk full")))
    r = c.post("/synthesis/run", headers=h, json={"symbols": ["TESTCO"], "end": "2026-11-14"}).json()
    assert r["ok"] and r["messages"]


# ---------- T7-T8: the Mac commands and core stocks (F1, F2) ----------

def _mac_world(tmp_path, core_on=True):
    db = str(tmp_path / "risk.db")
    st = Store(db)                                                           # no holdings
    s = st.settings(); s.core_enabled = core_on; st.save_settings(s)
    j = Journal(str(tmp_path / "journal.db"))
    core.remember(j, ["CORECO"])
    j.set_meta("watchlist", ["AAWATCH"])
    j.set_meta("backfill:CORECO", {"round1": True})
    return db, j


def test_t7_f1_filings_status_counts_core_stocks(tmp_path, capsys):
    db, _ = _mac_world(tmp_path)
    cli.cmd_filings_status(Namespace(db=db))
    out = capsys.readouterr().out
    assert "🏛 core: round 1 done for 1 of 1, round 2 for 0 of 1" in out


def test_t7_f1_no_core_line_when_core_is_off(tmp_path, capsys):
    db, _ = _mac_world(tmp_path, core_on=False)
    cli.cmd_filings_status(Namespace(db=db))
    assert "🏛 core" not in capsys.readouterr().out


class _Svc:
    seen = []

    def __init__(self, *a, **k):
        pass

    def fetch(self, symbols, mode=None):
        _Svc.seen.append(list(symbols)); return {}

    def backfill(self, symbols, round_=None):
        _Svc.seen.append(list(symbols)); return {}


@pytest.mark.parametrize("cmd", ["filings-fetch", "filings-backfill"])
def test_t8_f2_mac_fetch_covers_core_and_watchlist_after_holdings(tmp_path, monkeypatch, cmd):
    db, _ = _mac_world(tmp_path)
    import risk_engine.filings as filings
    monkeypatch.setattr(filings, "FilingsService", _Svc)
    monkeypatch.setattr(filings, "holdings_symbols", lambda st: ["HOLDCO"])
    _Svc.seen.clear()
    cli.cmd_filings(Namespace(db=db, cmd=cmd, no_holdings=False, symbols="EXTRA,coreco", mode="saturday", round=None))
    assert _Svc.seen == [["HOLDCO", "CORECO", "AAWATCH", "EXTRA"]]


def test_t8_f2_no_holdings_still_means_only_the_symbols_given(tmp_path, monkeypatch):
    db, _ = _mac_world(tmp_path)
    import risk_engine.filings as filings
    monkeypatch.setattr(filings, "FilingsService", _Svc)
    _Svc.seen.clear()
    cli.cmd_filings(Namespace(db=db, cmd="filings-fetch", no_holdings=True, symbols="EXTRA", mode="saturday", round=None))
    assert _Svc.seen == [["EXTRA"]]


# ---------- T9: /thesis for a core stock without a reason (F3) ----------

def test_t9_f3_thesis_points_a_core_stock_to_why(cenv):  # noqa: F811
    st, j = cenv
    s = st.settings(); s.thesis_enabled = True; st.save_settings(s)
    out = plain(handle_command(st, f"/thesis {CORE}", date(2026, 11, 20), journal=j))
    assert f"/why {CORE} your reason" in out and "/noreason" not in out


def test_t9_f3_a_satellite_stock_keeps_the_order_hint(cenv):  # noqa: F811
    st, j = cenv
    s = st.settings(); s.thesis_enabled = True; st.save_settings(s)
    out = plain(handle_command(st, "/thesis TESTCO", date(2026, 11, 20), journal=j))
    assert "/noreason" in out and "/reason T12 why" in out
