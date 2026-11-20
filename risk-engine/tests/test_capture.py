"""Stage 6A capture: message log, article archive, daily snapshots, /why and reason prompts. Offline."""
import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import risk_engine.service as service
from risk_engine import capture, cli
from risk_engine.journal import Journal
from risk_engine.models import Trade
from risk_engine.store import Store
from risk_engine.sync import run_sync

from .test_sync import ASIANPAINT_ROWS, GTT_SPLIT, HDR, HOLD, TODAY, FakeKite, store_with

STOP_CHECK = ("🛡 <b>Stop check</b> · 13 Nov 2026\n\n⚙️ <b>GTT changes</b>\n• <b>ASIANPAINT</b>: raise trigger &amp; "
              "consolidate\n\n<i>Thesis stops are checked weekly.</i>")


def trade(symbol, side, qty, price, d, tid, isin=""):
    return Trade(symbol=symbol, isin=isin or f"INE{symbol[:3]}A01010", trade_date=d, side=side, qty=qty, price=price,
                 trade_id=tid, exec_time=datetime(d.year, d.month, d.day, 10, 0), seq=0)


def on(store, **flags):
    s = store.settings()
    s.capture_enabled = True
    for k, v in flags.items():
        setattr(s, k, v)
    store.save_settings(s)
    return store


# ---------- messages ----------

def test_clean_text_strips_telegram_html():
    assert capture.clean_text("🛡 <b>Stop check</b><br/>x &amp; y &lt;z&gt;") == "🛡 Stop check\nx & y <z>"


def test_log_message_classifies_tags_symbols_and_skips_blanks():
    j = Journal(":memory:")
    mid = capture.log_message(j, STOP_CHECK, known={"ASIANPAINT", "MOBIKWIK"})
    row = j.messages()[0]
    assert mid and row["kind"] == "stop_check" and row["workflow"] == "stop_check"
    assert json.loads(row["symbols"]) == ["ASIANPAINT"] and "<b>" not in row["text"] and "raise trigger & consolidate" in row["text"]
    assert capture.log_message(j, "   ") is None and capture.log_message(j, "<b></b>") is None


def test_the_same_send_logged_by_engine_and_n8n_is_stored_once():
    j = Journal(":memory:")
    assert capture.log_message(j, STOP_CHECK, workflow="stop_check")
    assert capture.log_message(j, STOP_CHECK) is None                           # n8n logs the same send moments later
    assert capture.log_message(j, STOP_CHECK.replace("raise", "lower")) is not None     # a different message is kept
    assert len(j.messages()) == 2


def test_imported_and_explicit_messages_are_not_dropped_by_the_two_minute_rule():
    j = Journal(":memory:")
    capture.log_message(j, STOP_CHECK)
    assert capture.log_message(j, STOP_CHECK, sent_at="2026-11-10T16:15:00", source="import", telegram_id="77")


def test_explicit_kind_and_symbols_win_and_watchlist_symbols_are_found_via_the_journal():
    j = Journal(":memory:")
    j.upsert("filings", [{"id": "F1", "symbol": "ICICIBANK", "isin": "", "exchange": "NSE", "category": "", "cls": "call",
                          "subject": "schedule", "summary": "", "nse_summary": None, "filed_at": "2026-11-10",
                          "pdf_url": "", "xbrl_url": "", "material": 0}])
    st = Store(":memory:")
    capture.log_message(j, "👀 Watchlist · 1 stock\nICICIBANK ₹800", known=capture.known_symbols(st, journal=j))
    capture.log_message(j, "hello ASIANPAINT", kind="note", symbols=["ASIANPAINT"], known=set())
    kinds = {m["kind"]: json.loads(m["symbols"]) for m in j.messages()}
    assert kinds["watchlist"] == ["ICICIBANK"] and kinds["note"] == ["ASIANPAINT"]


# ---------- articles ----------

def test_articles_are_queued_in_full_validated_and_deduplicated():
    j = Journal(":memory:")
    long_text = " ".join(f"w{i}" for i in range(900))
    rows = [{"symbol": "asianpaint", "url": "https://x/1", "title": "T", "site": "S", "text": long_text, "summary": "s", "model": "m",
             "ignored_field": 1},
            {"symbol": "ASIANPAINT", "url": "https://x/2", "summary": "two"},
            {"symbol": "ASIANPAINT", "text": "no url"}, {"url": "https://x/3"}]
    r = capture.add_articles(j, rows)
    assert r == {"received": 4, "added": 2, "duplicates": 0, "rejected": 2}
    got = {a["url"]: a for a in j.articles("ASIANPAINT")}
    assert len(got["https://x/1"]["text"].split()) == 900                          # nothing cut (decision 6A-7)
    assert {a["fetch_status"] for a in got.values()} == {"pending"}                 # both queued for a full download
    assert capture.add_articles(j, rows[:2])["duplicates"] == 2                      # same url+symbol: stored once


# ---------- daily snapshot ----------

def test_snapshot_rows_cover_open_positions_only_and_the_first_run_of_the_day_is_kept():
    summary = {"heat": {"pct": 0.031}, "positions": [
        {"symbol": "ASIANPAINT", "isin": "INE021A01018", "qty": 119, "avg": 279.9, "price": 384.6, "current_r": 1.4, "thesis": 356.6,
         "source": "engine", "gtt_triggers": [246.15, 280.25], "breakeven_status": "held", "risk_pct": 0.004},
        {"symbol": "GONE", "isin": "INE000G01010", "qty": 0, "gtt_triggers": []}]}
    rows = capture.snapshot_rows(summary, date(2026, 11, 13))
    assert len(rows) == 1 and rows[0]["thesis_source"] == "engine" and json.loads(rows[0]["gtt_triggers"]) == [246.15, 280.25]
    j = Journal(":memory:")
    after_cutoff = datetime(2026, 11, 13, 16, 20, tzinfo=capture.IST)               # pinned: a 4:20 PM (final) run
    assert capture.record_snapshots(j, summary, date(2026, 11, 13), "16:15", after_cutoff) == 1
    summary["positions"][0]["thesis"] = 360.0
    summary["positions"].append({"symbol": "NEW", "isin": "INE000N01010", "qty": 5, "gtt_triggers": []})
    later = datetime(2026, 11, 13, 18, 0, tzinfo=capture.IST)
    assert capture.record_snapshots(j, summary, date(2026, 11, 13), "16:15", later) == 0   # a later run that day is not kept
    s = j.snapshots(date="2026-11-13")
    assert len(s) == 1 and s[0]["thesis"] == 356.6 and s[0]["heat_pct"] == 0.031   # the first run, untouched (6A-9)
    assert capture.record_snapshots(j, summary, date(2026, 11, 16), "16:15", after_cutoff) == 2   # the next day starts fresh


# ---------- /why ----------

@pytest.fixture
def why_store():
    st = Store(":memory:")
    st.add_trades([trade("ASIANPAINT", "buy", 99, 273.5, date(2026, 3, 10), "T1"), trade("ASIANPAINT", "buy", 20, 311.4, date(2026, 7, 2), "T2"),
                   trade("ETERNAL-BE", "buy", 10, 50, date(2026, 9, 1), "T3")])
    return st


def test_why_is_off_until_capture_is_switched_on(why_store):
    j = Journal(":memory:")
    assert "switched off" in capture.cmd_why(why_store, j, ["ASIANPAINT", "reason"]) and j.decisions() == []


def test_why_attaches_a_reason_to_the_latest_buy_and_shows_it(why_store):
    on(why_store)
    j = Journal(":memory:")
    reply = capture.cmd_why(why_store, j, ["asianpaint", "breakout", "on", "volume"])
    d = j.decisions("ASIANPAINT")[0]
    assert reply == "✅ T2 · Bought <b>ASIANPAINT</b> 20 @ ₹311.40 on 2 Jul 2026: breakout on volume"     # the later of two orders
    assert d["trade_id"] == "T2" and d["order_ref"] == "T2" and d["kind"] == "buy" and d["text"] == "breakout on volume"
    shown = capture.cmd_why(why_store, j, ["ASIANPAINT"])
    assert "T2 · " in shown and "breakout on volume" in shown and "(buy)" in shown
    again = capture.cmd_why(why_store, j, ["ASIANPAINT", "another", "idea"])
    assert "T2 already has a reason: breakout on volume" in again and len(j.decisions("ASIANPAINT")) == 1   # no corrections
    assert capture.cmd_why(why_store, j, ["MOBIKWIK"]).startswith("No reason recorded")


def test_why_handles_sells_series_suffixes_unknown_stocks_and_empty_reasons(why_store):
    on(why_store)
    j = Journal(":memory:")
    why_store.add_trades([trade("ASIANPAINT", "sell", 50, 400.0, date(2026, 10, 1), "S1")])
    assert "Sold <b>ASIANPAINT</b> 50 @ ₹400.00" in capture.cmd_why(why_store, j, ["ASIANPAINT", "sold", "target", "hit"])
    assert j.decisions("ASIANPAINT")[0]["kind"] == "sell" and j.decisions("ASIANPAINT")[0]["trade_id"] == "S1"
    assert "Bought <b>ETERNAL-BE</b>" in capture.cmd_why(why_store, j, ["ETERNAL", "turnaround"])            # -BE ignored
    assert "no trades for MOBIKWIK" in capture.cmd_why(why_store, j, ["mobikwik", "x"])
    assert "No sell found for ETERNAL-BE" in capture.cmd_why(why_store, j, ["ETERNAL", "sell", "x"])      # falls back to a note
    assert j.decisions("ETERNAL-BE")[0]["kind"] == "note"
    assert "Usage" in capture.cmd_why(why_store, j, [])
    assert "Usage" not in capture.cmd_why(why_store, j, ["ASIANPAINT", "sell"])                                  # bare 'sell' shows reasons


def test_reasons_over_the_word_limit_are_refused_and_html_is_escaped(why_store):
    on(why_store)
    j = Journal(":memory:")
    reply = capture.cmd_why(why_store, j, ["ASIANPAINT"] + ["word"] * 101)
    assert "101 words; the limit is 100" in reply and j.decisions() == []          # refused, nothing stored (6A-G)
    assert "✅ T2" in capture.cmd_why(why_store, j, ["ASIANPAINT"] + ["word"] * 100)
    on(why_store, reason_max_words=5)                                              # the limit is a setting
    assert "the limit is 5" in capture.cmd_why(why_store, j, ["ETERNAL", "one", "two", "three", "four", "five", "six"])
    on(why_store, reason_max_words=100)
    reply = capture.cmd_why(why_store, Journal(":memory:"), ["ASIANPAINT", "<b>bold</b> & more"])
    assert "&lt;b&gt;" in reply and "<b>bold" not in reply


# ---------- reason prompts ----------

def test_prompts_ask_about_each_recent_order_by_reference_until_explained():
    st = on(Store(":memory:"))
    today = date(2026, 11, 17)
    st.add_trades([trade("ABC", "buy", 10, 100, date(2026, 11, 16), "A1"), trade("DEF", "sell", 5, 50, date(2026, 11, 17), "D1"),
                   trade("GHI", "buy", 2, 20, date(2026, 10, 1), "G1")])
    j = Journal(":memory:")
    lines = capture.reason_prompts(st, j, today, positions=[])
    assert lines == ["• T3 · Sold <b>DEF</b> 5 @ ₹50.00 on 17 Nov 2026: reply <code>/reason T3 your reason</code>",
                     "• T2 · Bought <b>ABC</b> 10 @ ₹100.00 on 16 Nov 2026: reply <code>/reason T2 your reason</code>"]   # newest first; old GHI (T1) not asked
    assert capture.cmd_reason(st, j, ["t2", "pullback", "to", "support"]).startswith("✅ T2 · Bought <b>ABC</b>")
    assert [ln[:7] for ln in capture.reason_prompts(st, j, today, positions=[])] == ["• T3 · "]


def test_prompts_are_capped_and_the_window_is_a_setting():
    st = on(Store(":memory:"))
    st.add_trades([trade(f"S{c}", "buy", 1, 10, date(2026, 11, 16), f"T{c}") for c in "ABCDEF"])
    assert len(capture.reason_prompts(st, Journal(":memory:"), date(2026, 11, 17), [])) == 4      # default prompt_max
    on(st, prompt_max=2)
    assert len(capture.reason_prompts(st, Journal(":memory:"), date(2026, 11, 17), [])) == 2
    on(st, prompt_days=0)                                                           # only today's orders
    assert capture.reason_prompts(st, Journal(":memory:"), date(2026, 11, 17), []) == []


def test_holdings_with_unexplained_orders_are_mentioned_once_and_only_when_shown():
    st = on(Store(":memory:"))
    st.add_trades([trade("ASIANPAINT", "buy", 10, 300, date(2026, 6, 1), "C1"), trade("HINDUNILVR", "buy", 5, 600, date(2026, 6, 2), "H1")])
    j = Journal(":memory:")
    pos = [{"symbol": "ASIANPAINT", "qty": 10}, {"symbol": "HINDUNILVR", "qty": 5}, {"symbol": "OLD", "qty": 0}]
    assert capture.reason_prompts(st, j, date(2026, 11, 17), positions=[]) == []
    assert j.get_meta("why_backfill_sent") is None                                    # nothing shown: the one-time flag is kept
    first = capture.reason_prompts(st, j, date(2026, 11, 17), pos)
    assert first == ["• 2 stocks you hold have orders with no recorded reason (ASIANPAINT, HINDUNILVR). When you have time: "
                     "<code>/noreason</code> (sent once)"]
    assert capture.reason_prompts(st, j, date(2026, 11, 18), pos) == []              # sent once
    j2 = Journal(":memory:")
    capture.cmd_why(st, j2, ["ASIANPAINT", "base", "breakout"])
    assert "1 stock you hold has orders with no recorded reason (HINDUNILVR)" in capture.reason_prompts(st, j2, date(2026, 11, 17), pos)[0]


# ---------- inside the real stop check ----------

def test_sync_with_capture_stores_snapshot_logs_message_and_adds_the_reasons_section():
    st = on(store_with(ASIANPAINT_ROWS))
    j = Journal(":memory:")
    out = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False, journal=j)
    snap = j.snapshots(date=TODAY.isoformat())
    assert len(snap) == 1 and snap[0]["symbol"] == "ASIANPAINT" and snap[0]["qty"] == 119 and snap[0]["thesis"] > 0
    assert json.loads(snap[0]["gtt_triggers"]) == [246.15, 280.25] and snap[0]["heat_pct"] == out["heat"]["pct"]
    assert out["steps"]["snapshots"] == 1
    assert "Your reasons" in out["message"] and "1 stock you hold has orders with no recorded reason (ASIANPAINT)" in out["message"]
    logged = j.messages(kind="stop_check")
    assert len(logged) == 1 and "<b>" not in logged[0]["text"] and json.loads(logged[0]["symbols"]) == ["ASIANPAINT"]
    again = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False, journal=j)
    assert "no recorded reason" not in again["message"]                                       # note sent once


def test_sync_without_a_journal_is_exactly_as_before():
    out = run_sync(store_with(ASIANPAINT_ROWS), FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False)
    assert "Your reasons" not in out["message"] and "snapshots" not in out["steps"]


def test_a_capture_failure_never_breaks_the_stop_check(caplog):
    class Broken(Journal):
        def add_snapshots(self, rows, *a, **k):
            raise RuntimeError("disk full")
    import logging
    caplog.set_level(logging.ERROR, logger="risk_engine.capture")
    out = run_sync(on(store_with(ASIANPAINT_ROWS)), FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False, journal=Broken(":memory:"))
    assert out["ok"] and out["positions"][0]["symbol"] == "ASIANPAINT"                       # the stop check still ran
    note = "Capture problem on 13 Nov 2026 (snapshot): RuntimeError"
    assert any(i.startswith(note) for i in out["issues"])
    assert note in out["message"] and "Stop check" in out["message"]                    # shown in Telegram (6A-5)
    assert "capture problem on 13 Nov 2026" in caplog.text and "disk full" in caplog.text     # and in the engine log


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


def test_journal_endpoints_are_gated_by_the_switch_and_auth(api):
    c, h = api
    assert c.post("/journal/message", json={"text": "x"}).status_code == 401
    for path, body in (("/journal/message", {"text": "hi"}), ("/journal/articles", {"articles": []}),
                       ("/journal/decision", {"symbol": "ASIANPAINT", "text": "r"})):
        r = c.post(path, headers=h, json=body).json()
        assert r["ok"] is False and r["reason"] == "disabled"
    assert not (Path(service.DB_PATH).with_name("journal.db")).exists()               # nothing created while off


def test_message_article_decision_and_info_endpoints(api, monkeypatch):
    c, h = api
    on(service.store())
    r = c.post("/journal/message", headers=h, json={"text": "⚠️ Kite alerts\nASIANPAINT −4%", "workflow": "intraday_monitor"}).json()
    assert r["ok"] and r["id"] and r["stored"] is True
    assert c.post("/journal/message", headers=h, json={"text": "⚠️ Kite alerts\nASIANPAINT −4%"}).json()["stored"] is False
    import risk_engine.articles as arts
    arts_calls = []
    monkeypatch.setattr(arts, "default_opener", lambda url, timeout: (arts_calls.append(url) or (404, {}, b"", url)))
    a = c.post("/journal/articles", headers=h, json={"articles": [{"symbol": "ASIANPAINT", "url": "https://x/1", "text": "t"},
                                                                  {"symbol": "ASIANPAINT"}]}).json()
    assert (a["added"], a["rejected"]) == (1, 1) and a["download_started"] is True
    import time
    for _ in range(100):
        if not service._articles["running"] and service._articles["last"]:
            break
        time.sleep(0.05)
    assert arts_calls == ["https://x/1"] and service.journal().article_status_counts() == {"not_found": 1}
    d = c.post("/journal/decision", headers=h, json={"symbol": "ASIANPAINT", "text": "breakout"}).json()
    assert d["ok"] and d["trade_id"] == "1005"                                           # the later buy in the fixture
    assert c.post("/journal/decision", headers=h, json={"symbol": "ASIANPAINT", "text": "x", "side": "hold"}).status_code == 400
    assert c.post("/journal/decision", headers=h, json={"symbol": "NOPE", "text": "x"}).json()["ok"] is False
    info = c.get("/journal/info", headers=h).json()
    assert info["capture_enabled"] and info["stats"]["messages"] == 1 and info["stats"]["articles"] == 1
    kinds = {m["kind"]: m for m in service.journal().messages()}
    assert json.loads(kinds["alert"]["symbols"]) == ["ASIANPAINT"]


def test_command_endpoint_logs_its_own_replies_and_serves_why(api):
    c, h = api
    r = c.post("/command", headers=h, json={"text": "/why ASIANPAINT breakout"}).json()
    assert "switched off" in r["message"]
    on(service.store())
    r = c.post("/command", headers=h, json={"text": "/why ASIANPAINT breakout"}).json()
    assert r["message"].startswith("✅ T2 · Bought <b>ASIANPAINT</b>")
    assert c.post("/command", headers=h, json={"text": "/nonsense"}).json()["message"].startswith("Unknown command")
    logged = [m["text"] for m in service.journal().messages()]
    assert any(t.startswith("✅ T2 · Bought ASIANPAINT") for t in logged) and not any("Unknown command" in t for t in logged)
    assert [d["text"] for d in service.journal().decisions("ASIANPAINT")] == ["breakout"]


def test_sync_endpoint_captures_when_on_and_not_when_off(api):
    c, h = api
    c.post("/session", headers=h, json={"access_token": "tok"})
    assert c.post("/sync?prices=false", headers=h).json()["ok"]
    assert not Path(service.DB_PATH).with_name("journal.db").exists()                   # off: no journal, as before
    on(service.store())
    r = c.post("/sync?prices=false", headers=h).json()
    assert r["ok"] and r["steps"]["snapshots"] == 1
    assert len(service.journal().snapshots(date=date.today().isoformat())) == 1


# ---------- command line ----------

def test_import_telegram_cli_is_idempotent_and_dry_run_stores_nothing(tmp_path, capsys):
    db = str(tmp_path / "r.db")
    f = str(Path(__file__).parent / "fixtures" / "telegram" / "messages.html")
    cli.main(["--db", db, "import-telegram", f, "--dry-run"])
    assert "DRY RUN" in capsys.readouterr().out and not (tmp_path / "journal.db").exists()
    cli.main(["--db", db, "import-telegram", f])
    assert "added 6, skipped 0" in capsys.readouterr().out
    cli.main(["--db", db, "import-telegram", f])
    assert "added 0, skipped 6" in capsys.readouterr().out
    cli.main(["--db", db, "journal-info"])
    out = capsys.readouterr().out
    assert "messages           6" in out and "capture switch     off" in out and "alert 1" in out


def test_dbbackup_can_copy_the_journal(tmp_path, capsys):
    db = str(tmp_path / "r.db")
    Journal(tmp_path / "journal.db").add_message("hello", kind="note")
    cli.main(["--db", db, "dbbackup", str(tmp_path / "risk.bak"), "--journal", str(tmp_path / "journal.bak")])
    assert "Backed up the journal" in capsys.readouterr().out
    assert sqlite3.connect(tmp_path / "journal.bak").execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1


def test_a_journal_that_cannot_be_opened_does_not_stop_the_stop_check(api, monkeypatch):
    c, h = api
    on(service.store())
    c.post("/session", headers=h, json={"access_token": "tok"})

    def broken():
        raise PermissionError("read-only volume")
    monkeypatch.setattr(service, "journal", broken)
    r = c.post("/sync?prices=false", headers=h).json()
    assert r["ok"] and r["positions"][0]["symbol"] == "ASIANPAINT"
    note = f"Capture problem on {date.today().strftime('%-d %b %Y')} (journal could not be opened): PermissionError"
    assert any(i.startswith(note) for i in r["issues"])
    assert note in r["message"] and "Stop check" in r["message"]



# ---------- 6A decisions: what is logged, links, typed commands ----------

def test_login_acknowledgement_help_and_usage_messages_are_not_logged():
    j = Journal(":memory:")
    for text in ("✅ Logged in to Kite. Token sent to the engine.", "📰 Fetching news for ASIANPAINT…", "🤖 Kite Monitor\n/portfolio …",
                 "Usage: /size STOCK AMOUNT STOP MAXRISK"):
        assert capture.log_message(j, text) is None, text
    assert capture.log_message(j, "⚠️ Kite alerts\nASIANPAINT −4%") is not None and len(j.messages()) == 1


def test_typed_commands_and_replies_are_logged_as_yours():
    j = Journal(":memory:")
    assert capture.log_message(j, "/news ASIANPAINT", from_user=True, known={"ASIANPAINT"})
    assert capture.log_message(j, "/help", from_user=True)                          # yours, so kept even though it is 'help'
    assert capture.log_message(j, "thanks", from_user=True)
    rows = {m["text"]: m for m in j.messages()}
    assert rows["/news ASIANPAINT"]["kind"] == "command" and rows["/news ASIANPAINT"]["workflow"] == "you"
    assert json.loads(rows["/news ASIANPAINT"]["symbols"]) == ["ASIANPAINT"] and rows["thanks"]["kind"] == "you"


def test_links_keep_heading_and_address_and_the_original_html():
    j = Journal(":memory:")
    sent = ('📢 <b>ASIANPAINT</b>: order win <a href="https://nsearchives.nseindia.com/x.pdf">PDF</a> · '
            '<a href="https://example.com/a?b=1&amp;c=2">https://example.com/a?b=1&amp;c=2</a>')
    capture.log_message(j, sent)
    m = j.messages()[0]
    assert m["text"] == "📢 ASIANPAINT: order win PDF (https://nsearchives.nseindia.com/x.pdf) · https://example.com/a?b=1&c=2"
    assert m["html"] == sent                                                        # can be made clickable again (6A-3)
    capture.log_message(j, "plain, no links")
    assert j.messages(limit=1)[0]["html"] is None
    assert capture.log_message(j, sent) is None                                     # duplicates still recognised with links


def test_the_duplicate_window_is_a_setting():
    from risk_engine.journal import ist_now
    three_min_ago = (ist_now() - timedelta(minutes=3)).isoformat(timespec="seconds")
    j = Journal(":memory:")
    j.add_message("same text", three_min_ago)                                       # an earlier send, 3 minutes ago
    assert capture.log_message(j, "same text", dedupe_minutes=2) is not None        # outside a 2-minute window: a new send
    j2 = Journal(":memory:")
    j2.add_message("same text", three_min_ago)
    assert capture.log_message(j2, "same text", dedupe_minutes=5) is None           # inside a 5-minute window: a duplicate


def test_a_reply_whose_logging_fails_still_goes_out_with_a_note(api, monkeypatch):
    c, h = api
    on(service.store())

    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(capture, "log_message", boom)
    r = c.post("/command", headers=h, json={"text": "/why ASIANPAINT breakout"}).json()
    assert r["message"].startswith("✅ T2") and "Capture problem on" in r["message"] and "(reply not logged): OperationalError" in r["message"]
    saved = capture.read_failures(Path(service.DB_PATH).with_name("failed"))
    assert saved[0]["what"] == "command reply" and saved[0]["payload"]["text"].startswith("✅ T2")      # kept for replay (B2)


def test_typed_commands_arrive_through_the_message_endpoint(api):
    c, h = api
    on(service.store())
    r = c.post("/journal/message", headers=h, json={"text": "/risk", "from_user": True}).json()
    assert r["stored"] and service.journal().messages()[0]["kind"] == "command"


def test_settings_set_changes_numbers_from_the_mac(tmp_path, capsys):
    db = str(tmp_path / "r.db")
    cli.main(["--db", db, "settings", "--set", "prompt_days=5", "--set", "article_pause=0.5"])
    s = Store(db).settings()
    assert s.prompt_days == 5 and s.article_pause == 0.5
    with pytest.raises(SystemExit, match="unknown name"):
        cli.main(["--db", db, "settings", "--set", "capital=1"])                    # only the listed numbers
    with pytest.raises(SystemExit, match="not a int"):
        cli.main(["--db", db, "settings", "--set", "prompt_days=five"])



def test_journal_times_are_indian_whatever_the_container_clock():
    from datetime import timezone
    from risk_engine.journal import ist_now
    utc = datetime.now(timezone.utc).replace(tzinfo=None)
    assert abs((ist_now() - utc).total_seconds() - 5.5 * 3600) < 5                 # always UTC + 5:30
    j = Journal(":memory:")
    capture.log_message(j, "⚠️ Kite alerts\nASIANPAINT −4%")
    assert abs((datetime.fromisoformat(j.messages()[0]["sent_at"]) - ist_now()).total_seconds()) < 5
