"""v0.8.1 test plan, parts 4 and 5: time edges with pinned clocks (T1-T5) and failures (F1-F4, S1).

Every date and time here is fixed; nothing depends on today's date.
Guide references are to docs/current/Aerohero_Product_and_User_Guide_v4.md.
"""
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import risk_engine.service as service
from risk_engine import ai, bhavcopy, sector, synthesis
from risk_engine.card import card_data, cmd_card, month_bounds, parse_month
from risk_engine.journal import Journal
from risk_engine.kite import KiteError
from risk_engine.live import weekly_review, evaluate_positions
from risk_engine.models import Trade
from risk_engine.store import Store
from risk_engine.sync import run_sync

from .test_synthesis import END, Gem, TC, add_reason, env, run  # noqa: F401  (env is a fixture)
from .test_sync import FakeKite

IST = ZoneInfo("Asia/Kolkata")
plain = lambda s: re.sub(r"<[^>]+>", "", s)


# ---------- T1: weekends and holidays (guide 4, 13.5.5) ----------

def test_t1_price_and_index_downloads_never_ask_for_a_weekend():
    days = list(bhavcopy.trading_days(date(2026, 11, 6), date(2026, 11, 16)))          # Fri .. Mon
    assert all(d.weekday() < 5 for d in days)
    assert date(2026, 11, 7) not in days and date(2026, 11, 8) not in days
    assert days[0] == date(2026, 11, 6) and days[-1] == date(2026, 11, 16)


def test_t1_a_holiday_file_that_does_not_exist_is_skipped_quietly(monkeypatch):
    def dl(d, timeout=30):
        if d == date(2026, 11, 10):                                                    # pretend a holiday
            raise bhavcopy.BhavcopyMissing(f"{d}: HTTP 404")
        return [{"date": d.isoformat(), "isin": "INE1", "symbol": "X", "series": "EQ", "open": 1, "high": 1, "low": 1,
                 "close": 1, "volume": 1}]
    monkeypatch.setattr(bhavcopy, "download", dl)
    logs, saved = [], []
    bhavcopy.fetch_range(date(2026, 11, 9), date(2026, 11, 11), set(), pause=0, log=logs.append,
                         on_day=lambda d, rows: saved.append(d))
    assert saved == [date(2026, 11, 9), date(2026, 11, 11)]
    assert not any("2026-11-10" in x for x in logs)                                    # quiet: not an error


def test_t1_index_closes_skip_weekends_too(monkeypatch):
    st = Store(":memory:")
    asked = []
    sector.fetch_range(st, date(2026, 11, 6), date(2026, 11, 9), pause=0,
                       downloader=lambda d, timeout=30: asked.append(d) or [])
    assert asked == [date(2026, 11, 6), date(2026, 11, 9)]


@pytest.mark.xfail(strict=True, reason="Known problem P5 (guide 13.6): the stop check runs on NSE holidays; its own item")
def test_t1_p5_stop_check_skips_an_nse_holiday():
    from .test_stage3 import asianpaint
    st = asianpaint()
    out = run_sync(st, FakeKite([], [], []), date(2026, 11, 10), fetch_prices=False)
    assert out.get("skipped") == "holiday"


# ---------- T2: Indian midnight versus California midnight (guide 9.3, 13.5.5) ----------

@pytest.mark.parametrize("ist,day,reset", [
    (datetime(2026, 11, 21, 13, 29, tzinfo=IST), "2026-11-20", "21 Nov 13:30"),     # US winter: resets 1:30 PM IST
    (datetime(2026, 11, 21, 13, 30, tzinfo=IST), "2026-11-21", "22 Nov 13:30"),
    (datetime(2026, 11, 21, 0, 30, tzinfo=IST), "2026-11-20", "21 Nov 13:30"),       # after Indian midnight, still Google's 20th
    (datetime(2026, 7, 15, 12, 29, tzinfo=IST), "2026-07-14", "15 Jul 12:30"),       # US summer: resets 12:30 PM IST
    (datetime(2026, 7, 15, 12, 30, tzinfo=IST), "2026-07-15", "16 Jul 12:30"),
    (datetime(2026, 3, 8, 12, 0, tzinfo=IST), "2026-03-07", "8 Mar 13:30"),          # the US clock change day (8 Mar 2026)
    (datetime(2026, 3, 8, 14, 0, tzinfo=IST), "2026-03-08", "9 Mar 12:30"),
])
def test_t2_gemini_usage_counts_on_googles_day(ist, day, reset):
    assert ai.quota_day(ist) == day
    assert ai.quota_reset_ist(ist) == reset


# ---------- T3: Friday review, Monday sale (guide 6.5, 13.5.5) ----------

def _held(price):
    from .test_stage3 import asianpaint
    st = asianpaint()
    st.replace_live([{"isin": "INE021A01018", "symbol": "ASIANPAINT", "price": price, "close": price, "kite_qty": 119,
                      "kite_avg": 279.87, "updated": "x"}])
    return st


def test_t3_two_friday_closes_below_mean_sell_and_it_repeats_after_a_monday_holiday():
    st = _held(100.0)                                                                  # far below any stop
    for fri in (date(2026, 11, 6), date(2026, 11, 13)):
        s, ev = evaluate_positions(st, fri, review=True)
        rows = weekly_review(st, ev, fri)
    assert rows[0]["below_count"] == 2 and rows[0]["sell"]
    from risk_engine.live import sell_today
    for day in (date(2026, 11, 16), date(2026, 11, 17)):                              # Monday (say a holiday), Tuesday
        s, ev = evaluate_positions(st, day)
        assert [x["symbol"] for x in sell_today(st, ev, s)] == ["ASIANPAINT"]


def test_t3_a_close_back_above_resets_the_count():
    st = _held(100.0)
    s, ev = evaluate_positions(st, date(2026, 11, 6), review=True)
    weekly_review(st, ev, date(2026, 11, 6))
    st.replace_live([{"isin": "INE021A01018", "symbol": "ASIANPAINT", "price": 1000.0, "close": 1000.0, "kite_qty": 119,
                      "kite_avg": 279.87, "updated": "x"}])
    s, ev = evaluate_positions(st, date(2026, 11, 13), review=True)
    assert weekly_review(st, ev, date(2026, 11, 13))[0]["below_count"] == 0


@pytest.mark.xfail(strict=True, reason="Known problem P4 (guide 13.6): a missed Friday lets non-consecutive weeks count; "
                                       "its own item")
def test_t3_p4_two_closes_in_weeks_that_are_not_consecutive_do_not_mean_sell():
    st = _held(100.0)
    s, ev = evaluate_positions(st, date(2026, 10, 30), review=True)
    weekly_review(st, ev, date(2026, 10, 30))
    # no review on 6 Nov (no login), then below again on 13 Nov
    s, ev = evaluate_positions(st, date(2026, 11, 13), review=True)
    assert weekly_review(st, ev, date(2026, 11, 13))[0]["below_count"] == 1


def test_t3_p13_sell_heading_follows_exit_closes():
    st = _held(100.0)
    s = st.settings(); s.exit_closes = 3; st.save_settings(s)
    for fri in (date(2026, 10, 30), date(2026, 11, 6), date(2026, 11, 13)):
        s, ev = evaluate_positions(st, fri, review=True)
        weekly_review(st, ev, fri)
    out = plain(run_sync(st, FakeKite([], [], []), date(2026, 11, 16), fetch_prices=False)["message"])
    assert "three weekly closes" in out or "3 weekly closes" in out


# ---------- T4: report-card months (guide 10.2, 13.5.5) ----------

@pytest.mark.parametrize("m,start,end", [("2026-11", date(2026, 11, 1), date(2026, 11, 30)),
                                          ("2026-12", date(2026, 12, 1), date(2026, 12, 31)),
                                          ("2026-02", date(2026, 2, 1), date(2026, 2, 28)),
                                          ("2028-02", date(2028, 2, 1), date(2028, 2, 29))])
def test_t4_month_bounds_including_february_and_leap_years(m, start, end):
    assert month_bounds(m) == (start, end)


@pytest.mark.parametrize("args,today,expect", [([], date(2026, 12, 5), "2026-11"), ([], date(2027, 1, 2), "2026-12"),
                                               (["this"], date(2026, 11, 30), "2026-11"), (["nov"], date(2026, 12, 5), "2026-11"),
                                               (["dec"], date(2026, 11, 5), "2025-12"), (["feb", "2028"], date(2028, 3, 1), "2028-02")])
def test_t4_month_arguments(args, today, expect):
    assert parse_month(args, today) == (expect, None)


def _sales_store(days):
    st = Store(":memory:")
    tr = [Trade(symbol="X", isin="INE1", trade_date=date(2026, 1, 5), side="buy", qty=100, price=100.0, trade_id="B",
                exec_time=datetime(2026, 1, 5, 10), seq=0)]
    for i, d in enumerate(days, 1):
        tr.append(Trade(symbol="X", isin="INE1", trade_date=d, side="sell", qty=1, price=110.0, trade_id=f"S{i}",
                        exec_time=datetime(d.year, d.month, d.day, 15, 29), seq=i))
    st.add_trades(tr)
    return st


def test_t4_the_card_picks_exactly_that_months_sales():
    days = [date(2026, 1, 31), date(2026, 2, 1), date(2026, 2, 28), date(2026, 3, 1)]
    st = _sales_store(days)
    feb = card_data(st, None, "2026-02", date(2026, 3, 10))
    assert sorted(x["date"] for x in feb["sales"]) == [date(2026, 2, 1), date(2026, 2, 28)]
    jan = card_data(st, None, "2026-01", date(2026, 3, 10))
    assert [x["date"] for x in jan["sales"]] == [date(2026, 1, 31)]


def test_t4_future_month_and_month_without_sales():
    st = _sales_store([])
    s = st.settings(); s.card_enabled = True; st.save_settings(s)
    assert cmd_card(st, Journal(":memory:"), ["2027-01"], date(2026, 11, 22)) == "That month has not started yet."
    d = card_data(st, None, "2026-10", date(2026, 11, 22))
    assert d["sales"] == [] and d["total_r"] is None


# ---------- T5: the synthesis week (guide 10.4, 13.5.5) ----------

@pytest.mark.parametrize("today,end", [(date(2026, 11, 13), "2026-11-13"), (date(2026, 11, 14), "2026-11-13"),
                                        (date(2026, 11, 16), "2026-11-13"), (date(2026, 11, 19), "2026-11-13"),
                                        (date(2026, 11, 20), "2026-11-20"), (date(2027, 1, 2), "2027-01-01")])
def test_t5_the_week_ends_on_the_friday_on_or_before_the_run(today, end):
    assert synthesis.week_end(today).isoformat() == end
    assert date.fromisoformat(end).weekday() == 4


@pytest.mark.parametrize("weeks,n", [(0, 1), (1, 1), (3, 3), (8, 8), (9, 8), (50, 8)])
def test_t5_at_most_eight_weeks_in_order(weeks, n):
    ends = synthesis.week_ends(date(2026, 11, 21), weeks)
    assert len(ends) == n and ends[-1] == "2026-11-20" and ends == sorted(ends)


# ---------- F1, F4: Kite or the journal down during the stop check (guide 13.5.4) ----------

@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "r.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "k")
    st = service.store()
    st.set_session(date.today().isoformat(), "tok")
    return TestClient(service.app), {"X-Engine-Key": "k"}, st


def test_f1_kite_error_still_sends_a_message_saying_what_failed(svc, monkeypatch):
    c, h, st = svc

    class Down:
        def __init__(self, *a, **k): pass
        def holdings(self): raise KiteError("/portfolio/holdings: 403 Incorrect token")
        profile = trades = gtts = positions = holdings

    monkeypatch.setattr(service, "KiteClient", Down)
    r = c.post("/sync?prices=false", headers=h).json()
    assert r["ok"] is False and r["reason"] == "kite_error"
    assert r["message"] == "⚠️ Stop check failed: Kite said /portfolio/holdings: 403 Incorrect token. Try logging in again."


def test_f1_no_login_says_so(svc):
    c, h, st = svc
    st.db.execute("DELETE FROM session")
    st.db.commit()
    assert c.post("/sync", headers=h).json()["message"] == "⚠️ Stop check skipped: no Kite login today."


def test_f4_journal_unavailable_the_stop_check_still_arrives(svc, monkeypatch):
    c, h, st = svc
    s = st.settings(); s.capture_enabled = True; st.save_settings(s)
    monkeypatch.setattr(service, "KiteClient", lambda *a, **k: FakeKite([], [], []))

    def broken():
        raise OSError("disk unavailable")
    monkeypatch.setattr(service, "journal", broken)
    r = c.post("/sync?prices=false", headers=h).json()
    assert r["ok"] is True and "Stop check" in r["message"]
    assert "Capture problem on" in r["message"] and "Stop check unaffected" in r["message"]


# ---------- F2: NSE down during the stop check (guide 8.4, 13.5.4) ----------

def test_f2_price_download_failure_does_not_stop_the_check(monkeypatch):
    from .test_stage3 import asianpaint
    st = asianpaint()

    def down(d, timeout=30):
        raise OSError("NSE unreachable")
    monkeypatch.setattr(bhavcopy, "download", down)
    out = run_sync(st, FakeKite([], [], []), date(2026, 11, 12), fetch_prices=True)
    assert "Stop check" in plain(out["message"])


def test_f2_p3_price_download_failure_is_listed_in_the_check(monkeypatch):
    from .test_stage3 import asianpaint
    st = asianpaint()
    monkeypatch.setattr(bhavcopy, "download", lambda d, timeout=30: (_ for _ in ()).throw(OSError("NSE unreachable")))
    out = run_sync(st, FakeKite([], [], []), date(2026, 11, 12), fetch_prices=True)
    assert any("NSE prices" in i for i in out["issues"]) and "NSE prices" in plain(out["message"])


# ---------- F3: Gemini down for every model (guide 9.3, 13.5.4) ----------

def test_f3_covered_by_the_v072_tests():
    """Temporary failures go back without using an attempt and are stopped for good after 10 returns:
    test_ai_v072.test_when_every_model_fails_temporarily_the_job_waits_then_is_cancelled_and_kept.
    A synthesis with a stock not ready still arrives: test_synthesis.test_a_stock_not_ready_is_listed_..."""
    from . import test_ai_v072, test_synthesis
    assert hasattr(test_ai_v072, "test_when_every_model_fails_temporarily_the_job_waits_then_is_cancelled_and_kept")
    assert hasattr(test_synthesis, "test_a_stock_not_ready_is_listed_and_long_digests_are_split")


class ThesisBroken(Gem):
    """The thesis check gets a reply that is not JSON; the synthesis itself works."""
    def __call__(self, url, headers, body, timeout):
        b = json.loads(body)
        if b["messages"][0]["content"].startswith(synthesis.TC_SYSTEM[:30]):
            return 200, json.dumps({"choices": [{"message": {"content": "not json"}, "finish_reason": "stop"}]}).encode()
        return super().__call__(url, headers, body, timeout)


@pytest.mark.xfail(strict=True, reason="Known problem P6 (guide 13.6): a thesis failure fails the synthesis; its own item")
def test_f3_p6_a_failed_thesis_check_does_not_stop_the_synthesis(env):
    st, j = env
    add_reason(st, j)
    synthesis.queue_weeks(j, ["TESTCO"], [END])
    run(st, j, ThesisBroken())
    assert j.analyses("TESTCO", kind="synthesis")


# ---------- S1: the sector mapping when no index data exists yet (guide 13.5.4) ----------

@pytest.mark.xfail(strict=True, reason="Known problem P8 (guide 13.6): its own item")
def test_s1_p8_sector_mapping_is_kept_when_no_index_data_exists_yet():
    st, j = Store(":memory:"), Journal(":memory:")
    first = {"ASIANPAINT": "Nifty Pharma"}
    sector.add_day(st, [{"date": "2026-11-12", "name": "Nifty Pharma", "close": 100.0}])
    sector.set_map(st, j, first)
    assert sector.sector_of(j, "ASIANPAINT") == "Nifty Pharma"
    with st.pdb:                                                   # e.g. a fresh prices.db before the backfill
        st.pdb.execute("DELETE FROM index_prices")
        st.pdb.execute("DELETE FROM index_days")
    sector.set_map(st, j, first)
    assert sector.sector_of(j, "ASIANPAINT") == "Nifty Pharma"
