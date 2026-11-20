"""Stage 7 (v0.7): /day, /history, /alertstats on a synthetic portfolio with hand-built prices. Offline."""
import json
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import risk_engine.service as service
from risk_engine import timeline
from risk_engine.journal import Journal
from risk_engine.live import handle_command
from risk_engine.models import Trade
from risk_engine.store import Store

A = pytest.approx
ISIN_A = "INE111A01011"
TODAY = date(2024, 6, 30)


def trade(symbol, side, qty, price, d, tid, isin):
    return Trade(symbol=symbol, isin=isin, trade_date=d, side=side, qty=qty, price=price, trade_id=tid,
                 exec_time=datetime(d.year, d.month, d.day, 10, 0), seq=0)


def weekdays(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def put_prices(st, isin, symbol, closes: dict):
    for dt, c in closes.items():
        st.add_price_day(dt, [{"date": dt, "isin": isin, "symbol": symbol, "series": "EQ", "open": c, "high": c + 1,
                               "low": c - 1, "close": c, "volume": 1000}])


@pytest.fixture
def pf():
    """AAA: bought 100 @ 100 (1 Feb 2024) and 50 @ 120 (4 Mar), sold 60 @ 130 (1 Apr). Prices rise 0.3 a trading day."""
    st = Store(":memory:")
    st.add_trades([trade("AAA", "buy", 100, 100.0, date(2024, 2, 1), "A1", ISIN_A), trade("AAA", "buy", 50, 120.0, date(2024, 3, 4), "A2", ISIN_A),
                   trade("AAA", "sell", 60, 130.0, date(2024, 4, 1), "A3", ISIN_A)])
    days = weekdays(date(2024, 1, 15), 120)
    px = {d.isoformat(): round(100 + 0.3 * i, 2) for i, d in enumerate(days)}
    put_prices(st, ISIN_A, "AAA", px)
    return st, Journal(":memory:"), px


# ---------- date parsing ----------

def test_parse_date_forms():
    p = lambda t: timeline.parse_date(t, TODAY)
    assert p("2024-06-14") == p("14-06-2024") == p("14/06/2024") == p("14 Jun 2024") == p("14 june 2024") == date(2024, 6, 14)
    assert p("yesterday") == date(2024, 6, 29) and p("today") == TODAY and p("soon") is None and p("") is None


# ---------- /day ----------

def test_day_reconstructs_holdings_value_pnl_and_r_as_of_the_date(pf):
    st, j, px = pf
    d = timeline.day_data(st, j, date(2024, 3, 5))
    (p,) = d["positions"]
    close = px["2024-03-05"]
    avg = (100 * 100 + 50 * 120) / 150
    r1 = (100 * 10 + 50 * 12) / 150                                              # 10% default stops on each buy (no weekly history yet)
    assert p["qty"] == 150 and p["avg"] == A(avg) and p["close"] == close and p["price_date"] == "2024-03-05"
    assert p["value"] == A(150 * close) and p["pnl"] == A((close - avg) * 150) and p["pnl_pct"] == A(close / avg - 1)
    assert p["r"] == A((close - avg) / r1) and p["stop_source"] == "tranche" and p["stop"] is None and p["tranche_stop"] == A(108.0)
    assert d["totals"]["value"] == A(150 * close) and d["booked_to_date"] == 0 and d["snapshot"] is False
    assert [x["qty"] for x in timeline.day_data(st, j, date(2024, 2, 15))["positions"]] == [100]                   # before the second buy
    after = timeline.day_data(st, j, date(2024, 4, 2))
    assert after["positions"][0]["qty"] == 90 and after["booked_to_date"] == A(60 * 30)                           # FIFO sale booked 1,800
    assert after["trades"] == [] and [t["side"] for t in timeline.day_data(st, j, date(2024, 4, 1))["trades"]] == ["sell"]


def test_day_prefers_the_snapshot_stop_and_says_when_it_does_not_have_one(pf):
    st, j, px = pf
    plain = timeline.render_day(timeline.day_data(st, j, date(2024, 3, 5)))
    assert "tranche stop ₹108.00" in plain and "No daily snapshot exists for this date" in plain
    j.add_snapshots([{"date": "2024-03-05", "isin": ISIN_A, "symbol": "AAA", "qty": 150, "avg": 106.67, "price": px["2024-03-05"],
                      "current_r": 1.0, "thesis": 111.5, "thesis_source": "engine", "gtt_triggers": json.dumps([98.0, 101.5]),
                      "breakeven_status": "no", "risk_pct": 0.004, "heat_pct": 0.02}])
    d = timeline.day_data(st, j, date(2024, 3, 5))
    out = timeline.render_day(d)
    assert d["positions"][0]["stop"] == 111.5 and d["positions"][0]["gtt"] == [98.0, 101.5] and d["snapshot"]
    assert "stop ₹111.50 (engine)" in out and "No daily snapshot" not in out


def test_day_on_a_weekend_uses_the_last_close_and_old_prices_are_flagged(pf):
    st, j, px = pf
    sat = timeline.day_data(st, j, date(2024, 3, 9))["positions"][0]
    assert sat["price_date"] == "2024-03-08" and sat["close"] == px["2024-03-08"] and sat["stale_price"] is False
    late = timeline.day_data(st, j, date(2024, 7, 20))["positions"][0]              # 3 weeks after the last stored close
    assert late["stale_price"] is True and late["price_date"] == max(px) and late["close"] == px[max(px)]
    assert f"⚠️ price of {max(px)}" in timeline.render_day(timeline.day_data(st, j, date(2024, 7, 20)))
    gone = timeline.day_data(st, j, date(2025, 3, 1))["positions"][0]               # far beyond any stored price
    assert gone["close"] is None and gone["value"] is None
    assert "no price on file" in timeline.render_day(timeline.day_data(st, j, date(2025, 3, 1)))


def test_day_shows_that_days_alerts_trades_filings_and_news(pf):
    st, j, _ = pf
    j.add_message("⚠️ Kite alerts\nAAA −4.2% intraday\nVolume 3x", "2024-03-05T11:20:00", "intraday_monitor", "alert", ["AAA"])
    j.add_message("📊 EOD report\nAAA…", "2024-03-05T16:00:00", "eod_report", "eod", ["AAA"])
    j.add_message("/risk", "2024-03-05T16:05:00", "you", "command", [])
    j.add_message("⚠️ Kite alerts\nAAA −1%", "2024-03-06T11:20:00", "intraday_monitor", "alert", ["AAA"])      # another day
    base = {"isin": "", "exchange": "NSE", "category": "Acquisition", "subject": "material", "nse_summary": None, "pdf_url": "",
            "xbrl_url": "", "material": 1}
    j.upsert("filings", [{**base, "id": "F1", "symbol": "AAA", "cls": "material", "summary": "Acquires a plant", "filed_at": "2024-03-05T09:10:00"},
                         {**base, "id": "F2", "symbol": "ZZZ", "cls": "material", "summary": "Other stock", "filed_at": "2024-03-05T10:00:00"},
                         {**base, "id": "F3", "symbol": "AAA", "cls": "routine", "summary": "Trading window", "filed_at": "2024-03-05T10:00:00"}])
    j.add_articles([{"symbol": "AAA", "url": "https://x/1", "title": "AAA expands", "site": "ET", "published": "2024-03-05T07:00:00"}])
    d = timeline.day_data(st, j, date(2024, 3, 5))
    assert [a["time"] for a in d["alerts"]] == ["11:20"] and d["messages"] == {"eod": 1}                           # commands are not "sent"
    assert [f["symbol"] for f in d["filings"]] == ["AAA"] and d["other_filings"] == 1                              # routine skipped
    out = timeline.render_day(d)
    assert "AAA −4.2% intraday · Volume 3x" in out and "Acquires a plant" in out and "plus 1 on stocks you did not hold" in out
    assert "AAA expands" in out and "Messages sent: eod 1" in out
    assert [t["symbol"] for t in timeline.day_data(st, j, date(2024, 3, 4))["trades"]] == ["AAA"]


def test_day_command_edge_cases(pf):
    st, j, _ = pf
    run = lambda *a: timeline.cmd_day(st, j, list(a), TODAY)
    assert "Usage" in run() and "could not read the date" in run("someday") and "future" in run("2025-01-01")
    assert "No holdings on that date" in run("2024-01-20")
    assert "Price history starts 2024-01-15" in run("2024-01-10")
    assert "Portfolio on Tue 5 Mar 2024" in run("5", "Mar", "2024")                                              # spaces in the date work


# ---------- /history ----------

@pytest.fixture
def hist(pf):
    st, j, px = pf
    st.db.execute("INSERT INTO weekly_review VALUES (?,?,?,?,?,?,?,?)", (ISIN_A, "2024-W13", "AAA", 112.0, 111.0, 0, 0, "2024-03-29")); st.db.commit()
    j.add_decision("AAA", "breakout on volume", kind="buy", isin=ISIN_A, trade_id="A2")
    j.db.execute("UPDATE decisions SET created_at='2024-03-04T18:00:00'"); j.db.commit()
    snap = lambda d, th, g: {"date": d, "isin": ISIN_A, "symbol": "AAA", "qty": 90, "avg": 100, "price": 110, "current_r": 1, "thesis": th,
                             "thesis_source": "engine", "gtt_triggers": json.dumps(g), "breakeven_status": "no", "risk_pct": 0, "heat_pct": 0}
    j.add_snapshots([snap("2024-05-01", 100.0, [90.0]), snap("2024-05-08", 104.0, [90.0]), snap("2024-05-15", 104.0, [95.0])])
    j.add_message("⚠️ Kite alerts\nAAA −4.2%", "2024-05-10T11:20:00", "intraday_monitor", "alert", ["AAA"])
    j.add_message("🛡 Stop check · 17 May\n• AAA: sell 90\n• other", "2024-05-17T16:15:00", "stop_check", "stop_check", ["AAA"])
    j.add_message("💼 Holdings digest\nAAA CCC", "2024-05-18T08:00:00", "stock_research", "digest_holdings", ["AAA"])          # not a history kind
    j.add_articles([{"symbol": "AAA", "url": "https://x/1", "title": "AAA wins order", "site": "BS", "published": "2024-05-12T07:00:00"}])
    base = {"isin": "", "exchange": "NSE", "category": "", "nse_summary": None, "pdf_url": "", "xbrl_url": "", "material": 1}
    j.upsert("filings", [{**base, "id": "F1", "symbol": "AAA", "cls": "material", "subject": "material", "summary": "Capacity expansion", "filed_at": "2024-05-14T10:00:00"},
                         {**base, "id": "F2", "symbol": "AAA", "cls": "routine", "subject": "routine", "summary": "Trading window closure", "filed_at": "2024-05-14T11:00:00"},
                         {**base, "id": "F3", "symbol": "AAA", "cls": "results", "subject": "results", "summary": "Results Q4", "filed_at": "2024-05-20T16:00:00"},
                         {**base, "id": "F4", "symbol": "AAA", "cls": "call", "subject": "transcript", "summary": "Transcript of call", "filed_at": "2024-05-25T10:00:00"}])
    j.upsert("results", [{"symbol": "AAA", "isin": ISIN_A, "period_end": "2024-03-31", "period_start": None, "basis": "consolidated", "audited": "A",
                          "revenue": 1.5e9, "other_income": 0, "total_income": 1.5e9, "expenses": 0, "material_cost": 0, "employee_cost": 0,
                          "finance_cost": 0, "depreciation": 0, "exceptional": 0, "pbt": 2e8, "tax": 5e7, "net_profit": 1.5e8, "eps": 3.2,
                          "ebitda": 3e8, "filed_at": "2024-05-20T16:00:00", "xbrl_url": "", "source": "xbrl"}])
    j.upsert("corporate_actions", [{"symbol": "AAA", "isin": ISIN_A, "ex_date": "2024-06-10", "record_date": "2024-06-11", "kind": "dividend",
                                    "subject": "Dividend - Rs 2 Per Share", "ratio_from": None, "ratio_to": None, "amount": 2.0},
                                   {"symbol": "AAA", "isin": ISIN_A, "ex_date": "2024-06-12", "record_date": None, "kind": "agm",
                                    "subject": "Annual General Meeting", "ratio_from": None, "ratio_to": None, "amount": None}])
    j.upsert("ownership", [{"id": "O1", "symbol": "AAA", "kind": "promoter", "person": "Promoter X", "category": "Promoter", "action": "sell",
                            "quantity": 1000, "value": None, "pct_before": None, "pct_after": 58.25, "date_from": None, "date_to": None,
                            "filed_at": "2024-05-30T12:00:00", "mode": "", "url": "", "flag": "promoter_sell"},
                           {"id": "O2", "symbol": "AAA", "kind": "insider", "person": "Y", "category": "Director", "action": "buy", "quantity": 5,
                            "value": None, "pct_before": None, "pct_after": None, "date_from": None, "date_to": None,
                            "filed_at": "2024-05-31T12:00:00", "mode": "", "url": "", "flag": ""}])
    return st, j


def test_history_merges_every_source_newest_first_and_skips_noise(hist):
    st, j = hist
    d = timeline.history_data(st, j, "aaa", days=120, today=TODAY)
    text = "\n".join(f"{e['icon']} {e['text']}" for e in d["events"])
    for expected in ("Bought 50 @ ₹120.00", "Sold 60 @ ₹130.00", "Your reason (buy): breakout on volume", "Weekly review 2024-W13: close ₹112.00 vs stop ₹111.00, above stop",
                     "Thesis stop ₹100.00 → ₹104.00 (engine)", "GTT trigger(s) ₹90.00 → ₹95.00", "alert: AAA −4.2%", "stop check: • AAA: sell 90",
                     "AAA wins order (BS)", "[material] Capacity expansion", "[call] Transcript of call",
                     "Results 2024-03-31: revenue ₹150.0 Cr, EBITDA ₹30.0 Cr, net profit ₹15.0 Cr, EPS 3.2", "Ex-date: Dividend - Rs 2 Per Share",
                     "promoter sell: Promoter X sell (holding now 58.25%)"):
        assert expected in text, expected
    for absent in ("Trading window", "Holdings digest", "Annual General Meeting", "Results Q4", "Y buy"):
        assert absent not in text, absent                       # routine, digests, AGMs, a duplicate results filing, unflagged insider buy
    whens = [e["when"] for e in d["events"]]
    assert whens == sorted(whens, reverse=True)
    assert text.count("Thesis stop") == 1                       # 104 → 104 is not a change


def test_history_period_limits_and_truncation(hist):
    st, j = hist
    recent = timeline.history_data(st, j, "AAA", days=40, today=TODAY)          # since 21 May
    texts = " ".join(e["text"] for e in recent["events"])
    assert "Capacity expansion" not in texts and "Transcript of call" in texts and "promoter sell" in texts
    full = timeline.history_data(st, j, "AAA", days=500, today=TODAY)
    out = timeline.render_history(full, limit_lines=5)
    assert "older events" in out and out.count("\n") <= 7
    assert "last 500 days" in timeline.render_history(full)


def test_history_matches_series_suffixes_and_reports_unknown_stocks(pf):
    st, j, _ = pf
    st.add_trades([trade("ETERNAL-BE", "buy", 10, 50.0, date(2024, 5, 1), "S1", "INE222B01011")])
    d = timeline.history_data(st, j, "ETERNAL", days=90, today=TODAY)
    assert [e["text"] for e in d["events"]] == ["Bought 10 @ ₹50.00"] and d["isin"] == "INE222B01011"
    out = timeline.render_history(timeline.history_data(st, j, "NOPE", 30, TODAY))
    assert "nothing in the last 30 days" in out and "no trades for this symbol" in out
    assert "Usage" in timeline.cmd_history(st, j, [], TODAY) and "must be a number" in timeline.cmd_history(st, j, ["AAA", "x"], TODAY)


def test_history_works_without_a_journal(pf):
    st, _, _ = pf
    d = timeline.history_data(st, None, "AAA", days=500, today=TODAY)
    assert [e["text"] for e in d["events"]] == ["Sold 60 @ ₹130.00", "Bought 50 @ ₹120.00", "Bought 100 @ ₹100.00"]


# ---------- /alertstats ----------

def alert_world():
    """Stocks with hand-built futures after their alerts; 40 trading days from 1 May 2024."""
    st = Store(":memory:")
    days = weekdays(date(2024, 5, 1), 40)
    iso = [d.isoformat() for d in days]
    series = {
        "CCC": [100 + i for i in range(40)],                                                      # keeps rising: alerts were noise
        "DDD": [100.0] * 40,                                                                      # flat, but you sold within 5 days
        "EEE": [100, 100, 100, 100, 99] + [97] * 3 + [95] * 32,                                   # fell a further 5%
        "FFF": [100, 100, 100, 100, 99, 98, 97, 96.5, 96, 96] + [96] * 30,                        # fell 3% within 5 days
        "GGG": [100.0] * 40,                                                                      # too recent to judge
    }
    for k, (sym, closes) in enumerate(series.items()):
        isin = f"INE{sym}0{k}A01011"[:12]
        put_prices(st, isin, sym, dict(zip(iso, closes)))
        st.set_isin(sym, isin)
    st.add_trades([trade("DDD", "buy", 10, 100.0, days[0], "D1", st.isin_map()["DDD"]),
                   trade("DDD", "sell", 10, 100.0, days[5], "D2", st.isin_map()["DDD"])])      # sold 2 days after the alert on days[3]
    j = Journal(":memory:")
    n = [0]

    def alert(kind, sym, day):
        n[0] += 1
        j.add_message(f"⚠️ Kite alerts\n{sym} drop #{n[0]}", f"{day.isoformat()}T11:20:00", "intraday_monitor", kind, [sym])
    return st, j, days, alert


def test_alert_stats_classifies_each_alert_and_summarises_per_type():
    st, j, days, alert = alert_world()
    for sym in ("CCC", "DDD", "EEE", "GGG"):
        alert("alert", sym, days[3] if sym != "GGG" else days[38])
    alert("alert", "HHH", days[3])                                                                # no price history for this one
    alert("multiday_alert", "FFF", days[3])
    d = timeline.alert_stats_data(st, j, days=90, today=days[-1] + timedelta(days=1))
    by = {(a["kind"], a["symbol"]): a for a in d["alerts"]}
    assert by[("alert", "CCC")]["verdict"] == "noise" and by[("alert", "CCC")]["base"] == 103
    assert by[("alert", "CCC")]["after"][1] == A(104 / 103 - 1) and by[("alert", "CCC")]["after"][5] == A(108 / 103 - 1) \
        and by[("alert", "CCC")]["after"][20] == A(123 / 103 - 1)
    assert by[("alert", "DDD")]["acted"] and by[("alert", "DDD")]["verdict"] == "useful"
    assert by[("alert", "EEE")]["verdict"] == "useful" and by[("alert", "EEE")]["after"][5] == A(95 / 100 - 1) and not by[("alert", "EEE")]["acted"]
    assert by[("alert", "GGG")]["verdict"] == "pending" and by[("multiday_alert", "FFF")]["verdict"] == "useful"
    k = d["kinds"]["alert"]
    assert (k["total"], k["pending"], k["assessed"], k["acted"], k["useful"], k["noise"]) == (4, 1, 3, 1, 2, 1)
    assert k["avg"][1] == A((104 / 103 - 1 + 0 + (99 / 100 - 1) + 0) / 4) and d["skipped_no_price"] == 1
    assert d["kinds"]["multiday_alert"]["useful"] == 1
    assert "too few to suggest" in k["suggestion"]
    out = timeline.render_alert_stats(d)
    assert "Intraday alerts" in out and "You acted on 1" in out and "1 mentions skipped" in out and "Useful = you sold" in out


def test_a_threshold_suggestion_appears_only_with_enough_noisy_alerts():
    st, j, days, alert = alert_world()
    for i in range(10):
        alert("alert", "CCC", days[2 + i])                                                         # each one followed by a rally
    d = timeline.alert_stats_data(st, j, days=90, today=days[-1] + timedelta(days=1))
    k = d["kinds"]["alert"]
    assert k["noise"] == 10 and k["assessed"] == 10 and "higher threshold" in k["suggestion"] and "100%" in k["suggestion"]
    st2, j2, days2, alert2 = alert_world()
    for i in range(10):
        alert2("alert", "EEE", days2[3])                                                           # useful ones: no suggestion to change
    assert "suggestion" not in timeline.alert_stats_data(st2, j2, 90, days2[-1] + timedelta(days=1))["kinds"]["alert"]


def test_alert_window_and_empty_log():
    st, j, days, alert = alert_world()
    alert("alert", "CCC", days[3])
    assert timeline.alert_stats_data(st, j, days=5, today=days[-1] + timedelta(days=60))["kinds"]["alert"]["total"] == 0     # too old
    out = timeline.render_alert_stats(timeline.alert_stats_data(st, Journal(":memory:"), 90, TODAY))
    assert "import-telegram" in out
    assert "No journal yet" in timeline.cmd_alertstats(st, None, [], TODAY) and "must be a number" in timeline.cmd_alertstats(st, j, ["x"], TODAY)


# ---------- through the command handler and the API ----------

def test_commands_run_through_handle_command(pf):
    st, j, _ = pf
    assert "Portfolio on Tue 5 Mar 2024" in handle_command(st, "/day 2024-03-05", date(2024, 6, 30), journal=j)
    assert "AAA: last 90 days" in handle_command(st, "/history aaa", date(2024, 4, 15), journal=j)
    assert "No alerts found" in handle_command(st, "/alertstats", date(2024, 6, 30), journal=j)
    assert "Unknown command" in handle_command(st, "/nonsense", journal=j)


class FixedDate(date):
    """The API reads today's date; pin it so the tests do not drift as the calendar moves."""
    @classmethod
    def today(cls):
        return TODAY


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "secret")
    monkeypatch.setattr(service, "date", FixedDate)
    st = service.store()
    st.add_trades([trade("AAA", "buy", 100, 100.0, date(2024, 2, 1), "A1", ISIN_A)])
    put_prices(st, ISIN_A, "AAA", {d.isoformat(): 100 + i for i, d in enumerate(weekdays(date(2024, 1, 15), 40))})
    return TestClient(service.app), {"X-Engine-Key": "secret"}, tmp_path


def test_endpoints_work_without_a_journal_and_never_create_one(api):
    c, h, tmp = api
    assert c.get("/day?date=2024-03-05").status_code == 401
    r = c.get("/day?date=2024-02-20", headers=h).json()
    assert r["ok"] and r["data"]["positions"][0]["symbol"] == "AAA" and "Portfolio on Tue 20 Feb 2024" in r["message"]
    assert c.get("/day?date=nonsense", headers=h).status_code == 400 and c.get("/day?date=2099-01-01", headers=h).status_code == 400
    r = c.get("/history?symbol=AAA&days=900", headers=h).json()
    assert r["ok"] and r["data"]["events"][-1]["text"] == "Bought 100 @ ₹100.00"
    r = c.get("/alerts/effectiveness", headers=h).json()
    assert r["ok"] and r["data"] is None and "No journal yet" in r["message"]
    assert not (tmp / "journal.db").exists()


def test_endpoints_use_the_journal_when_it_exists(api):
    c, h, tmp = api
    j = Journal(tmp / "journal.db")
    j.add_message("⚠️ Kite alerts\nAAA −4%", "2024-02-20T11:20:00", "intraday_monitor", "alert", ["AAA"])
    r = c.get("/day?date=2024-02-20", headers=h).json()
    assert [a["kind"] for a in r["data"]["alerts"]] == ["alert"]
    r = c.get("/alerts/effectiveness?days=1000", headers=h).json()
    assert r["data"]["kinds"]["alert"]["total"] == 1 and "Alert effectiveness" in r["message"]
