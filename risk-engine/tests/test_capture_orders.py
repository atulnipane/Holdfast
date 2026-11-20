"""Decisions O-1 (reasons per order), O-2 (provisional / final snapshot), O-3 (import skips), B2 (failed writes saved
with their exact error and payload, replayable) and the journal-backup step. Offline."""
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import risk_engine.service as service
from risk_engine import capture, cli, timeline
from risk_engine.journal import Journal
from risk_engine.models import Trade
from risk_engine.store import Store
from risk_engine.sync import run_sync
from risk_engine.telegram_import import import_export

from .test_sync import ASIANPAINT_ROWS, GTT_SPLIT, HDR, HOLD, TODAY, FakeKite, store_with

IST = capture.IST
TODAY_ = date(2026, 11, 17)


def fill(symbol, side, qty, price, d, tid, oid, minute=0, isin=""):
    return Trade(symbol=symbol, isin=isin or f"INE{symbol[:3]}A01010", trade_date=d, side=side, qty=qty, price=price,
                 trade_id=tid, order_id=oid, exec_time=datetime(d.year, d.month, d.day, 10, minute), seq=0)


def on(store, **kw):
    s = store.settings(); s.capture_enabled = True
    for k, v in kw.items():
        setattr(s, k, v)
    store.save_settings(s)
    return store


@pytest.fixture
def book():
    """ASIANPAINT: one buy order of 100 filled in 3 rows; a later buy; a sale 5 days ago. MOBIKWIK: fully sold 60 days ago."""
    st = on(Store(":memory:"))
    st.add_trades([fill("ASIANPAINT", "buy", 40, 200.0, date(2026, 9, 1), "F1", "O100", 1),
                   fill("ASIANPAINT", "buy", 35, 201.0, date(2026, 9, 1), "F2", "O100", 2),
                   fill("ASIANPAINT", "buy", 25, 202.0, date(2026, 9, 1), "F3", "O100", 3),
                   fill("ASIANPAINT", "buy", 20, 260.0, date(2026, 10, 5), "F4", "O200"),
                   fill("ASIANPAINT", "sell", 30, 300.0, date(2026, 11, 12), "F5", "O300"),
                   fill("MOBIKWIK", "buy", 10, 500.0, date(2026, 8, 1), "K1", "O400"),
                   fill("MOBIKWIK", "sell", 10, 450.0, date(2026, 9, 18), "K2", "O500")])
    return st, Journal(":memory:")


# ---------- O-1: one reference and one reason per ORDER ----------

def test_fills_of_one_order_share_one_reference(book):
    st, j = book
    os_ = capture.with_refs(j, capture.orders(st.trades()))
    first = next(o for o in os_ if o["key"] == "order:O100")
    assert first["fills"] == 3 and first["qty"] == 100 and first["price"] == pytest.approx((40 * 200 + 35 * 201 + 25 * 202) / 100)
    assert [o["ref"] for o in os_] == ["T1", "T2", "T3", "T4", "T5"]                 # 7 fills, 5 orders, oldest first
    assert capture.describe(first) == "Bought <b>ASIANPAINT</b> 100 @ ₹200.85 on 1 Sep 2026 (3 fills)"


def test_references_are_stable_and_never_reused(book):
    st, j = book
    capture.with_refs(j, capture.orders(st.trades()))
    st.add_trades([fill("ASIANPAINT", "buy", 5, 310.0, date(2026, 11, 16), "F9", "O900")])
    os_ = capture.with_refs(j, capture.orders(st.trades()))
    refs = {o["key"]: o["ref"] for o in os_}
    assert refs["order:O400"] == "T1" and refs["order:O100"] == "T2" and refs["order:O900"] == "T6"   # oldest first; unchanged
    j2 = Journal(":memory:")                                                          # a different journal starts its own series
    assert capture.with_refs(j2, capture.orders(st.trades()))[0]["ref"] == "T1"


def test_noreason_scope_grouping_and_footer(book):
    st, j = book
    out = capture.cmd_noreason(st, j, [], TODAY_)
    assert "Orders without a reason</b> · 3" in out
    assert "  T5 · Sold 30 @ ₹300.00 on 12 Nov 2026" in out and "  T2 · Bought 100 @ ₹200.85 on 1 Sep 2026 (3 fills)" in out
    assert out.index("T5 ·") < out.index("T4 ·") < out.index("T2 ·")              # newest first within a stock
    assert "MOBIKWIK" not in out                                                         # fully sold 60 days ago: out of scope
    assert "Scope: orders in stocks you hold + sales in the last 30 days." in out and "Page 1 of 1" in out
    on(st, noreason_sold_days=90)
    assert "<b>MOBIKWIK</b>" in capture.cmd_noreason(st, j, [], TODAY_)                 # the window is a setting
    assert "ASIANPAINT only" in capture.cmd_noreason(st, j, ["asianpaint"], TODAY_)


def test_reason_by_reference_once_only_then_the_order_drops_off_the_list(book):
    st, j = book
    capture.cmd_noreason(st, j, [], TODAY_)                                           # references assigned
    assert "I don't know T99" in capture.cmd_reason(st, j, ["T99", "x"])
    assert "the limit is 100" in capture.cmd_reason(st, j, ["T2"] + ["w"] * 101)
    assert capture.cmd_reason(st, j, ["t2", "base", "breakout", "on", "results"]).startswith(
        "✅ T2 · Bought <b>ASIANPAINT</b> 100 @ ₹200.85 on 1 Sep 2026 (3 fills): base breakout on results")
    d = j.decisions("ASIANPAINT")[0]
    assert d["order_ref"] == "T2" and d["trade_id"] == "F1" and d["kind"] == "buy"
    assert "T2 already has a reason" in capture.cmd_reason(st, j, ["T2", "changed", "my", "mind"])     # no corrections
    assert "T2 ·" not in capture.cmd_noreason(st, j, [], TODAY_) and "· 2" in capture.cmd_noreason(st, j, [], TODAY_)
    assert "Usage" in capture.cmd_reason(st, j, [])


def test_noreason_pages_when_the_list_is_long():
    st = on(Store(":memory:"))
    st.add_trades([fill("ASIANPAINT", "buy", 1, 100.0 + i, date(2026, 6, 1) + timedelta(days=i), f"F{i}", f"O{i}") for i in range(80)])
    j = Journal(":memory:")
    p1 = capture.cmd_noreason(st, j, [], TODAY_, page_chars=1200)
    assert "Page 1 of" in p1 and "<code>/noreason 2</code> for more" in p1
    last = int(p1.split("Page 1 of ")[1].split(" ")[0].split("<")[0])
    assert f"Page {last} of {last}" in capture.cmd_noreason(st, j, [str(last)], TODAY_, page_chars=1200)
    assert f"Page {last} of {last}" in capture.cmd_noreason(st, j, ["999"], TODAY_, page_chars=1200)          # clipped to the last page


def test_reason_commands_are_off_with_capture_off_and_routed(book):
    st, j = book
    off = Store(":memory:")
    assert "switched off" in capture.cmd_noreason(off, j, [], TODAY_) and "switched off" in capture.cmd_reason(off, j, ["T1", "x"])
    from risk_engine.live import handle_command
    assert "Orders without a reason" in handle_command(st, "/noreason", TODAY_, journal=j)
    assert handle_command(st, "/reason T2 averaging up", TODAY_, journal=j).startswith("✅ T2")


# ---------- O-2: provisional before 4:15 PM, final from 4:15 PM ----------

SUMMARY = {"heat": {"pct": 0.02}, "positions": [{"symbol": "ASIANPAINT", "isin": "INE021A01018", "qty": 10, "avg": 1, "price": 2,
                                                 "current_r": 1, "thesis": 1.5, "source": "engine", "gtt_triggers": []}]}


def snap(j, hh, mm, thesis, cutoff="16:15"):
    s = json.loads(json.dumps(SUMMARY)); s["positions"][0]["thesis"] = thesis
    return capture.record_snapshots(j, s, TODAY_, cutoff, datetime(2026, 11, 17, hh, mm, tzinfo=IST))


def test_your_example_3_55_then_4_15_then_5_pm():
    j = Journal(":memory:")
    assert snap(j, 15, 40, 100) == 1 and snap(j, 15, 55, 101) == 1                    # provisional; the later one replaces it
    row = j.snapshots(date="2026-11-17")[0]
    assert (row["thesis"], row["final"], row["taken_at"][11:16]) == (101, 0, "15:55")
    assert snap(j, 16, 15, 102) == 1                                                   # the 4:15 PM run replaces it and is final
    assert snap(j, 17, 0, 103) == 0                                                    # later runs never overwrite the final one
    row = j.snapshots(date="2026-11-17")[0]
    assert (row["thesis"], row["final"], row["taken_at"][11:16]) == (102, 1, "16:15")


def test_when_4_15_did_not_happen_the_5_pm_run_replaces_the_3_55_one():
    j = Journal(":memory:")
    snap(j, 15, 55, 101)
    assert snap(j, 17, 0, 103) == 1 and snap(j, 18, 0, 104) == 0
    row = j.snapshots(date="2026-11-17")[0]
    assert (row["thesis"], row["final"], row["taken_at"][11:16]) == (103, 1, "17:00")


def test_a_day_with_only_a_provisional_snapshot_is_labelled_in_day_and_journal_info(tmp_path, capsys):
    j = Journal(tmp_path / "journal.db")
    snap(j, 15, 55, 101)
    st = Store(tmp_path / "risk.db")
    st.add_trades([fill("ASIANPAINT", "buy", 10, 1.0, date(2026, 11, 2), "C1", "O1", isin="INE021A01018")])
    d = timeline.day_data(st, j, TODAY_)
    assert d["snapshot"] and d["snapshot_final"] is False
    assert "provisional snapshot taken at 15:55: the 4:15 PM run did not happen that day" in timeline.render_day(d)
    cli.main(["--db", str(tmp_path / "risk.db"), "journal-info"])
    assert "1 provisional (no run after the cutoff)" in capsys.readouterr().out


def test_cutoff_is_indian_time_and_a_setting(tmp_path, monkeypatch):
    j = Journal(":memory:")
    utc_1046 = datetime(2026, 11, 17, 10, 46, tzinfo=capture.timezone.utc)            # = 16:16 in India
    assert capture.record_snapshots(j, SUMMARY, TODAY_, "16:15", utc_1046) == 1 and j.snapshots()[0]["final"] == 1
    assert snap(Journal(":memory:"), 16, 0, 1, cutoff="15:45") == 1
    st = on(store_with(ASIANPAINT_ROWS), snapshot_cutoff="16:30")
    monkeypatch.setattr(capture, "now_ist", lambda: datetime(2026, 11, 13, 16, 20, tzinfo=IST))
    j2 = Journal(":memory:")
    run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False, journal=j2)
    assert j2.snapshots()[0]["final"] == 0                                             # 4:20 PM is before a 4:30 PM cutoff
    db = str(tmp_path / "r.db")
    cli.main(["--db", db, "settings", "--set", "snapshot_cutoff=16:05"])
    assert Store(db).settings().snapshot_cutoff == "16:05"
    with pytest.raises(SystemExit, match="like 16:15"):
        cli.main(["--db", db, "settings", "--set", "snapshot_cutoff=4pm"])


# ---------- B2: failed writes keep their exact error and payload, and can be replayed ----------

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "secret")
    st = on(service.store())
    from risk_engine.importer import parse_rows
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])
    return TestClient(service.app), {"X-Engine-Key": "secret"}, tmp_path


def test_a_failed_journal_write_is_saved_and_replayed(api, monkeypatch, capsys):
    c, h, tmp = api
    real = capture.log_message

    def locked(*a, **k):
        raise capture.json.JSONDecodeError("database is locked", "", 0) if False else RuntimeError("database is locked")
    monkeypatch.setattr(capture, "log_message", locked)
    r = c.post("/journal/message", headers=h, json={"text": "⚠️ Kite alerts\nASIANPAINT −4%", "workflow": "intraday_monitor"}).json()
    assert r["ok"] is False and r["saved_for_replay"] is True and r["error"] == "RuntimeError: database is locked"
    saved = capture.read_failures(tmp / "failed")
    assert len(saved) == 1 and saved[0]["id"] == r["failure_id"] and saved[0]["what"] == "journal message"
    assert saved[0]["payload"]["text"] == "⚠️ Kite alerts\nASIANPAINT −4%" and "database is locked" in saved[0]["traceback"]
    db = str(tmp / "t.db")
    cli.main(["--db", db, "journal-replay", "--list"])
    assert f"{r['failure_id']}" in capsys.readouterr().out
    cli.main(["--db", db, "journal-replay", "--show", r["failure_id"]])
    shown = capsys.readouterr().out
    assert "PAYLOAD:" in shown and "Kite alerts" in shown and "TRACEBACK:" in shown
    cli.main(["--db", db, "journal-replay"])                                           # still failing: kept, attempts counted
    assert "still failing 1" in capsys.readouterr().out and capture.read_failures(tmp / "failed")[0]["attempts"] == 2
    monkeypatch.setattr(capture, "log_message", real)
    cli.main(["--db", db, "journal-replay"])                                           # the cause is fixed: replayed and removed
    assert "replayed 1, still failing 0" in capsys.readouterr().out and capture.read_failures(tmp / "failed") == []
    assert service.journal().messages()[0]["kind"] == "alert"


def test_articles_and_decisions_are_saved_the_same_way(api, monkeypatch):
    c, h, tmp = api
    monkeypatch.setattr(capture, "add_articles", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    monkeypatch.setattr(capture, "add_reason", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    assert c.post("/journal/articles", headers=h, json={"articles": [{"symbol": "ASIANPAINT", "url": "https://e/1"}]}).json()["saved_for_replay"]
    assert c.post("/journal/decision", headers=h, json={"symbol": "ASIANPAINT", "text": "breakout"}).json()["saved_for_replay"]
    kinds = [e["payload"]["kind"] for e in capture.read_failures(tmp / "failed")]
    assert kinds == ["articles", "decision"]


def test_a_stop_check_whose_snapshot_fails_saves_it_for_replay(tmp_path):
    st = on(Store(tmp_path / "risk.db"))
    from risk_engine.importer import parse_rows
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])

    class Broken(Journal):
        def add_snapshots(self, rows, *a, **k):
            raise RuntimeError("disk full")
    out = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False, journal=Broken(":memory:"))
    assert out["ok"] and any("(snapshot): RuntimeError" in i for i in out["issues"])
    saved = capture.read_failures(tmp_path / "failed")
    assert saved[0]["what"] == "snapshot" and saved[0]["payload"]["rows"][0]["symbol"] == "ASIANPAINT"
    j = Journal(tmp_path / "journal.db")
    assert capture.replay_failures(st, j, tmp_path / "failed") == {"replayed": 1, "still_failing": 0}
    assert j.snapshots()[0]["symbol"] == "ASIANPAINT"


def test_journal_backup_command(tmp_path, capsys):
    Journal(tmp_path / "journal.db").add_message("hello", kind="note")
    cli.main(["--db", str(tmp_path / "risk.db"), "journal-backup", str(tmp_path / "copy.db")])
    assert "Backed up the journal" in capsys.readouterr().out
    assert Journal(tmp_path / "copy.db").messages()[0]["text"] == "hello"


# ---------- O-3: the import skips what live logging skips ----------

def test_import_skips_login_acknowledgement_help_and_usage(tmp_path, capsys):
    data = {"messages": [
        {"id": 1, "type": "message", "date": "2026-11-10T08:00:00", "from": "Bot", "text": "🔑 Kite login link for today"},
        {"id": 2, "type": "message", "date": "2026-11-10T08:01:00", "from": "Bot", "text": "📰 Fetching news for ASIANPAINT…"},
        {"id": 3, "type": "message", "date": "2026-11-10T09:00:00", "from": "Bot", "text": "⚠️ Kite alerts\nASIANPAINT −4%"},
        {"id": 4, "type": "message", "date": "2026-11-10T09:01:00", "from": "Me", "text": "/help"},
        {"id": 5, "type": "message", "date": "2026-11-10T09:02:00", "from": "Bot", "text": "🤖 Kite Monitor\n/portfolio …"}]}
    (tmp_path / "result.json").write_text(json.dumps(data))
    j = Journal(":memory:")
    r = import_export(j, tmp_path / "result.json", {"ASIANPAINT"})
    assert r["added"] == 2 and r["skipped_kinds"] == {"login": 1, "ack": 1, "help": 1}
    assert sorted(m["kind"] for m in j.messages()) == ["alert", "command"]            # your own /help is still yours
    cli.main(["--db", str(tmp_path / "r.db"), "import-telegram", str(tmp_path / "result.json"), "--dry-run"])
    assert "skipped (not logged live either): ack 1, help 1, login 1" in capsys.readouterr().out
