"""Stage 6B delivery: announced once, holdings + 👀 watchlist, every ownership change, NSE problems shown, command
defaults with the period in the footer. Offline."""
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

import risk_engine.service as service
from risk_engine import delivery
from risk_engine.filings import FILING_COLS, OWNERSHIP_COLS, RESULT_COLS
from risk_engine.journal import Journal
from risk_engine.live import handle_command
from risk_engine.models import Trade
from risk_engine.store import Store
from risk_engine.sync import run_sync

from .test_sync import ASIANPAINT_ROWS, GTT_SPLIT, HDR, HOLD, TODAY, FakeKite, store_with

D = date(2026, 11, 17)


def filing(fid, sym, cls, text, when="2026-11-16T18:00:00", pdf="https://nsearchives.nseindia.com/x.pdf"):
    return {**{c: None for c in FILING_COLS}, "id": fid, "symbol": sym, "cls": cls, "summary": text, "subject": cls,
            "filed_at": when, "pdf_url": pdf, "exchange": "NSE", "material": 1}


def owner(oid, sym, kind, **kw):
    return {**{c: None for c in OWNERSHIP_COLS}, "id": oid, "symbol": sym, "kind": kind, "filed_at": "2026-11-16T12:00:00",
            "flag": "", **kw}


def result(sym, end, rev, pat, eps, filed="2026-11-14T16:00:00"):
    return {**{c: None for c in RESULT_COLS}, "symbol": sym, "period_end": end, "basis": "consolidated", "revenue": rev,
            "net_profit": pat, "eps": eps, "ebitda": rev * 0.2, "filed_at": filed, "source": "xbrl"}


@pytest.fixture
def world():
    st = Store(":memory:")
    st.add_trades([Trade(symbol="ASIANPAINT", isin="INE021A01018", trade_date=date(2026, 6, 1), side="buy", qty=100, price=300.0,
                         trade_id="1", order_id="O1", exec_time=datetime(2026, 6, 1, 10), seq=0)])
    j = Journal(":memory:")
    j.set_meta("watchlist", ["HINDUNILVR", "ASIANPAINT"])                                   # ASIANPAINT is held: not marked 👀
    j.upsert("filings", [filing("F1", "ASIANPAINT", "material", "Export order worth ₹40 crore"),
                         filing("F2", "HINDUNILVR", "call", "Earnings call on 20 Nov"),
                         filing("F3", "ASIANPAINT", "routine", "Trading window closure"),
                         filing("F4", "OTHER", "material", "Not ours")], keep=())
    j.upsert("ownership", [owner("SHP:1", "ASIANPAINT", "shareholding", pct_before=42.10, pct_after=42.00, date_to="2026-09-30", flag="promoter_down"),
                           owner("SHP:2", "HINDUNILVR", "shareholding", pct_before=50.0, pct_after=50.0, date_to="2026-09-30"),
                           owner("PIT:1", "ASIANPAINT", "insider", person="A Director", category="Director", action="buy",
                                 quantity=500, value=150000, pct_after=0.05)])
    j.upsert("results", [result("ASIANPAINT", "2025-09-30", 1.5e9, 4.0e8, 0.30, "2025-11-10T16:00:00"),
                         result("ASIANPAINT", "2026-09-30", 1.88e9, 5.6e8, 0.42)])
    j.mark_results_notified([("ASIANPAINT", "2025-09-30", "consolidated")])               # last year's was announced long ago
    return st, j


# ---------- 4:15 PM section ----------

def test_filings_section_shows_new_items_once_for_holdings_and_watchlist(world):
    st, j = world
    lines = delivery.filings_section(st, j)
    text = "\n".join(lines)
    assert lines[1] == "📢 <b>Filings today</b> (holdings and 👀 watchlist)"
    assert "📊 <b>ASIANPAINT</b> results, quarter to 2026-09-30: revenue ₹188.0 Cr (+25% YoY), net profit ₹56.0 Cr (+40% YoY)" in text
    assert "📢 <b>ASIANPAINT</b>: Export order worth ₹40 crore" in text and 'href="https://nsearchives' in text
    assert "🎙 👀 <b>HINDUNILVR</b>: Earnings call on 20 Nov" in text                     # watchlist marked
    assert "⚠️ <b>ASIANPAINT</b>: promoter holding 42.10% → 42.00% (-0.10 points" in text      # any change, however small
    assert "👥 <b>ASIANPAINT</b>: A Director (Director) buy 500 shares worth ₹0.0 Cr, holding now 0.05%" in text
    assert "Trading window" not in text and "Not ours" not in text and "HINDUNILVR</b>: promoter" not in text
    assert delivery.filings_section(st, j) == []                                        # announced once
    assert j.unnotified("filings") == [f for f in j.unnotified("filings") if f["symbol"] == "OTHER"]   # routine marked too


def test_nse_problems_are_shown_even_on_a_quiet_day(world):
    st, j = world
    delivery.filings_section(st, j)                                                     # clear the queue
    j.set_meta("filings:last_run", {"at": "2026-11-17T16:00:05", "error_list": [
        {"symbol": "ASIANPAINT", "dataset": "announcements", "error": "announcements: access denied"}], "stopped_early": True})
    lines = delivery.filings_section(st, j)
    assert "• Nothing new." in lines and "⚠️ NSE fetch at 16:00 had 1 problem: ASIANPAINT announcements: announcements: access denied." in lines[-1]
    assert "NSE stopped answering" in lines[-1]


def test_long_lists_are_capped_and_counted(world):
    st, j = world
    j.upsert("filings", [filing(f"M{i}", "ASIANPAINT", "material", f"Item {i}") for i in range(25)], keep=())
    lines = delivery.filings_section(st, j)
    assert any(l.startswith("• … and ") and "more items" in l for l in lines) and len(lines) <= 2 + delivery.MAX_LINES + 1


# ---------- Morning Brief ----------

def test_morning_brief_sections_and_heartbeat(world):
    st, j = world
    j.upsert("calendar", [{"symbol": "ASIANPAINT", "date": "2026-11-17", "kind": "board_meeting", "purpose": "Fund raising", "detail": "", "source": "nse"},
                          {"symbol": "HINDUNILVR", "date": "2026-11-19", "kind": "results", "purpose": "Financial Results", "detail": "", "source": "nse"}])
    j.upsert("corporate_actions", [{"symbol": "ASIANPAINT", "isin": "", "ex_date": "2026-11-20", "record_date": None, "kind": "dividend",
                                    "subject": "Dividend - Rs 1 Per Share", "ratio_from": None, "ratio_to": None, "amount": 1.0}])
    b = delivery.morning_brief(st, j, D)
    assert b.startswith("🌅 <b>Morning Brief</b> · Tue 17 Nov 2026")
    assert "<b>Today</b>\n• 📅 <b>ASIANPAINT</b> board meeting (Fund raising)" in b
    assert "• 📅 Thu 19 Nov: 👀 <b>HINDUNILVR</b> results" in b and "• 💰 Fri 20 Nov: <b>ASIANPAINT</b> ex-date: Dividend - Rs 1 Per Share" in b
    assert "<b>New filings</b>" in b and "Export order" in b
    assert "Holdings and 👀 watchlist (2 stocks) · next 7 days" in b
    assert delivery.filings_section(st, j) == []                                        # the brief announced them: not repeated at 4:15
    empty = delivery.morning_brief(st, Journal(":memory:"), D)
    assert "Nothing today." in empty                                                    # heartbeat


# ---------- Saturday opening ----------

def test_weekly_filings_opening(world):
    st, j = world
    j.upsert("calendar", [{"symbol": "ASIANPAINT", "date": "2026-11-20", "kind": "results", "purpose": "", "detail": "", "source": "nse"}])
    w = delivery.weekly_filings(st, j, D)
    assert w.startswith("📢 <b>This week's filings</b> · 2 stocks")
    assert "<b>Results</b>" in w and "<b>Announcements</b>" in w and "Earnings call" in w and "<b>Ownership changes</b>" in w
    assert "<b>Next week</b>\n• 📅 Fri 20 Nov: <b>ASIANPAINT</b> results" in w and "Last 7 days and next 7" in w
    assert "Nothing filed this week." in delivery.weekly_filings(st, j, date(2027, 6, 1))


# ---------- commands: defaults, overrides, the period in the footer ----------

def test_calendar_command(world):
    st, j = world
    j.upsert("calendar", [{"symbol": "ASIANPAINT", "date": "2026-11-30", "kind": "results", "purpose": "", "detail": "", "source": "nse"}])
    assert "Nothing scheduled." in delivery.cmd_calendar(st, j, [], D) and "Next 7 days (today to 24 Nov)" in delivery.cmd_calendar(st, j, [], D)
    c15 = delivery.cmd_calendar(st, j, ["15"], D)
    assert "Mon 30 Nov: <b>ASIANPAINT</b> results" in c15 and "Next 15 days (today to 2 Dec)" in c15
    assert "from 1 to 90" in delivery.cmd_calendar(st, j, ["500"], D)


def test_filings_command(world):
    st, j = world
    out = delivery.cmd_filings(st, j, ["asianpaint"], D)
    assert out.startswith("📢 <b>ASIANPAINT filings</b> · 1") and "Export order" in out and "Trading window" not in out
    assert "Last 30 days (since 2026-10-18) · routine filings hidden" in out
    assert "Last 60 days" in delivery.cmd_filings(st, j, ["ASIANPAINT", "60"], D)
    assert "Usage" in delivery.cmd_filings(st, j, [], D)


def test_results_command(world):
    st, j = world
    out = delivery.cmd_results(st, j, ["ASIANPAINT"], D)
    assert "2026-09-30: revenue ₹188.0 Cr" in out and "YoY revenue +25%, profit +40%" in out
    assert "Last 4 quarters (only 2 stored)" in out
    assert "Last 8 quarters" in delivery.cmd_results(st, j, ["ASIANPAINT", "8"], D)
    assert "Usage" in delivery.cmd_results(st, j, [], D) and "No results stored yet." in delivery.cmd_results(st, j, ["NONE"], D)


def test_commands_route_through_handle_command(world, tmp_path):
    st, j = world
    assert "📅 <b>Calendar</b>" in handle_command(st, "/calendar", D, journal=j)
    assert "ASIANPAINT filings" in handle_command(st, "/filings ASIANPAINT", D, journal=j)
    assert "ASIANPAINT results" in handle_command(st, "/results ASIANPAINT 2", D, journal=j)
    assert "No filings stored yet" in handle_command(Store(tmp_path / "r.db"), "/calendar", D)    # no journal: never created
    assert not (tmp_path / "journal.db").exists()


# ---------- inside the stop check ----------

def test_stop_check_includes_the_section_and_survives_its_failure(monkeypatch):
    st = store_with(ASIANPAINT_ROWS)
    j = Journal(":memory:")
    j.upsert("filings", [filing("F1", "ASIANPAINT", "material", "Export order")], keep=())
    out = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False, filings_journal=j)
    assert "📢 <b>Filings today</b>" in out["message"] and "Export order" in out["message"]
    assert "Filings today" not in run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False, filings_journal=j)["message"]
    monkeypatch.setattr(delivery, "filings_section", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    out = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False, filings_journal=j)
    assert out["ok"] and any("(filings section): RuntimeError" in i for i in out["issues"])


# ---------- endpoints ----------

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "secret")
    monkeypatch.setattr(service, "KiteClient", lambda key, token: FakeKite(HOLD, [], GTT_SPLIT))
    st = service.store()
    from risk_engine.importer import parse_rows
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])
    return TestClient(service.app), {"X-Engine-Key": "secret"}


def test_brief_and_digest_endpoints_and_the_sync_section(api):
    c, h = api
    assert c.post("/brief", headers=h, json={}).json()["reason"] == "disabled"
    st = service.store(); s = st.settings(); s.filings_enabled = True; st.save_settings(s)
    r = c.post("/brief", headers=h, json={"watchlist": ["hindunilvr"]}).json()
    assert r["ok"] and "Morning Brief" in r["message"] and "Nothing today." in r["message"]
    assert service.journal().get_meta("watchlist") == ["HINDUNILVR"]
    assert c.get("/digest/filings", headers=h).json()["message"].startswith("📢 <b>This week's filings</b>")
    service.journal().upsert("filings", [filing("F9", "ASIANPAINT", "material", "Plant expansion")], keep=())
    c.post("/session", headers=h, json={"access_token": "tok"})
    out = c.post("/sync?prices=false", headers=h).json()
    assert out["ok"] and "Plant expansion" in out["message"]
