"""v0.7.1: the journal lock (DF-3), automatic replay of failed writes (DF-4) and `sync` from the Mac (DF-1). Offline.

DF-3, found 20 Nov 2026: a skipped duplicate message left a write open, and the connection was only closed at Python's
next garbage collection, so journal.db stayed locked for hours and 26 writes failed."""
import gc
import sqlite3
import time
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import risk_engine.service as service
from risk_engine import capture, cli
from risk_engine.journal import Journal
from risk_engine.store import Store
from risk_engine.sync import run_sync

from .test_capture import on
from .test_sync import ASIANPAINT_ROWS, GTT_SPLIT, HDR, HOLD, TODAY, FakeKite, store_with


def can_write(path, wait=0.2) -> bool:
    """Can a second connection write to the journal right now?"""
    other = sqlite3.connect(path, timeout=wait)
    try:
        other.execute("INSERT INTO meta (key, value) VALUES (?, '1') ON CONFLICT(key) DO UPDATE SET value='1'",
                      (f"probe{time.monotonic_ns()}",))
        other.commit()
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        other.close()


# ---------- DF-3: the lock ----------

def test_a_skipped_duplicate_leaves_no_write_open(tmp_path):
    p = tmp_path / "journal.db"
    j = Journal(p)
    assert j.add_message("hello", sent_at="2026-11-20T11:00:00") is not None
    gc.disable()                                    # the bug hid behind garbage collection: keep it out of the way
    try:
        assert j.add_message("hello", sent_at="2026-11-20T11:00:00") is None        # the same message again: skipped
        assert not j.db.in_transaction
        assert can_write(p)                                                         # nobody is locked out
    finally:
        gc.enable()


def test_close_releases_the_journal_and_can_be_called_twice(tmp_path):
    with Journal(tmp_path / "journal.db") as j:
        j.add_message("x")
    with pytest.raises(sqlite3.ProgrammingError):
        j.db.execute("SELECT 1")
    j.close()


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "secret")
    monkeypatch.setattr(service, "KiteClient", lambda key, token: FakeKite(HOLD, [], GTT_SPLIT))
    st = service.store()
    from risk_engine.importer import parse_rows
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])
    on(st)
    return TestClient(service.app), {"X-Engine-Key": "secret"}


def spy_journals(monkeypatch) -> list:
    made = []
    real = service.Journal

    def make(*a, **k):
        j = real(*a, **k)
        made.append(j)
        return j
    monkeypatch.setattr(service, "Journal", make)
    return made


def closed(j) -> bool:
    try:
        j.db.execute("SELECT 1")
        return False
    except sqlite3.ProgrammingError:
        return True


def test_every_request_closes_the_journals_it_opened(api, monkeypatch):
    c, h = api
    made = spy_journals(monkeypatch)
    gc.disable()
    try:
        body = {"text": "⚠️ Kite alerts\nASIANPAINT −4%", "sent_at": "2026-11-20T11:15:03"}
        assert c.post("/journal/message", headers=h, json=body).json()["stored"]
        assert c.post("/journal/message", headers=h, json=body).json()["stored"] is False     # the resend: a duplicate
        c.post("/command", headers=h, json={"text": "/risk"})
        assert made and all(closed(j) for j in made)
        assert can_write(Path(service.DB_PATH).with_name("journal.db"))
    finally:
        gc.enable()


def test_background_jobs_close_their_journal(api, monkeypatch):
    from risk_engine import articles
    made = spy_journals(monkeypatch)
    monkeypatch.setattr(articles, "run", lambda j, settings, limit: {"processed": 0, "outcomes": {}, "still_queued": 0})
    assert service._start_article_downloads(service.store())
    for _ in range(200):                                       # the job runs in its own thread
        if service._articles_lock.acquire(blocking=False):
            service._articles_lock.release()
            break
        time.sleep(0.01)
    assert made and all(closed(j) for j in made)


def test_the_wait_for_a_lock_is_a_setting(api, monkeypatch, tmp_path, capsys):
    seen = []
    real = service.Journal
    monkeypatch.setattr(service, "Journal", lambda *a, **k: seen.append(k.get("timeout")) or real(*a, **k))
    service.journal().close()
    assert seen[-1] == 30                                                           # the default
    cli.main(["--db", service.DB_PATH, "settings", "--set", "journal_busy_seconds=12"])
    service.journal().close()
    assert seen[-1] == 12


# ---------- DF-4: failed writes come back at the stop check ----------

def save_message_failure(text="📊 Portfolio snapshot (made-up)"):
    folder = capture.failure_folder(service.DB_PATH)
    return capture.save_failure(folder, "journal message",
                                {"kind": "message", "text": text, "workflow": "telegram_commands",
                                 "sent_at": "2026-11-20T11:15:28"}, sqlite3.OperationalError("database is locked"))


def test_the_stop_check_brings_back_failed_writes_and_says_so(api):
    c, h = api
    c.post("/session", headers=h, json={"access_token": "tok"})
    save_message_failure()
    r = c.post("/sync?prices=false", headers=h).json()
    assert r["ok"] and "🔁 Journal: 1 failed write brought back" in r["message"] and "still failing" not in r["message"]
    assert capture.read_failures(capture.failure_folder(service.DB_PATH)) == []
    with service.journal() as j:
        assert [m["text"] for m in j.messages() if m["sent_at"] == "2026-11-20T11:15:28"] == ["📊 Portfolio snapshot (made-up)"]
    again = c.post("/sync?prices=false", headers=h).json()
    assert "🔁 Journal" not in again["message"]                                      # nothing to do: no line


def test_writes_that_still_fail_are_counted_and_kept(api):
    c, h = api
    c.post("/session", headers=h, json={"access_token": "tok"})
    capture.save_failure(capture.failure_folder(service.DB_PATH), "odd", {"kind": "unknown"}, ValueError("x"))
    save_message_failure()
    r = c.post("/sync?prices=false", headers=h).json()
    assert "🔁 Journal: 1 failed write brought back; ⚠️ 1 still failing" in r["message"]
    left = capture.read_failures(capture.failure_folder(service.DB_PATH))
    assert len(left) == 1 and left[0]["attempts"] == 2


def test_a_broken_replay_never_stops_the_stop_check(api, monkeypatch):
    c, h = api
    c.post("/session", headers=h, json={"access_token": "tok"})

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(capture, "replay_failures", boom)
    r = c.post("/sync?prices=false", headers=h).json()
    assert r["ok"] and r["positions"][0]["symbol"] == "ASIANPAINT" and "(replaying failed journal writes): OSError" in r["message"]


def test_the_replay_stops_when_its_time_is_up(tmp_path):
    folder = tmp_path / "failed"
    for i in range(3):
        capture.save_failure(folder, "journal message", {"kind": "message", "text": f"m{i}"}, ValueError("x"))
    ticks = iter([0, 0, 1, 99, 99, 99])                 # start, first entry, second entry, then out of time
    out = capture.replay_failures(Store(":memory:"), Journal(":memory:"), folder, budget_seconds=10, clock=lambda: next(ticks))
    assert out == {"replayed": 2, "still_failing": 1}
    left = capture.read_failures(folder)
    assert [e["payload"]["text"] for e in left] == ["m2"] and left[0]["attempts"] == 1      # untouched, for next time


def test_writes_saved_during_a_replay_are_kept(tmp_path, monkeypatch):
    folder = tmp_path / "failed"
    capture.save_failure(folder, "journal message", {"kind": "message", "text": "old"}, ValueError("x"))
    real = capture.replay_one

    def replay_and_meanwhile_fail_another(store, journal, payload):
        capture.save_failure(folder, "journal message", {"kind": "message", "text": "new"}, ValueError("y"))
        real(store, journal, payload)
    monkeypatch.setattr(capture, "replay_one", replay_and_meanwhile_fail_another)
    assert capture.replay_failures(Store(":memory:"), Journal(":memory:"), folder) == {"replayed": 1, "still_failing": 0}
    assert [e["payload"]["text"] for e in capture.read_failures(folder)] == ["new"]


# ---------- DF-1: `sync` from the Mac ----------

def test_a_check_that_is_not_sent_neither_logs_the_message_nor_uses_up_the_note():
    st = on(store_with(ASIANPAINT_ROWS))
    j = Journal(":memory:")
    out = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False, journal=j, sent=False)
    assert "no recorded reason (ASIANPAINT)" in out["message"]                              # shown on the Mac
    assert j.messages(kind="stop_check") == [] and j.get_meta("why_backfill_sent") is None
    assert out["steps"]["snapshots"] == 1                                               # the snapshot is still kept
    sent = run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), TODAY, fetch_prices=False, journal=j)
    assert "no recorded reason (ASIANPAINT)" in sent["message"]                             # the real 4:15 PM message has it
    assert len(j.messages(kind="stop_check")) == 1 and j.get_meta("why_backfill_sent") == TODAY.isoformat()


def test_cli_sync_does_not_log_or_use_up_the_note(tmp_path, monkeypatch, capsys):
    db = str(tmp_path / "r.db")
    from risk_engine.importer import parse_rows
    st = Store(db)
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])
    on(st)
    st.set_session(date.today().isoformat(), "tok")
    monkeypatch.setenv("KITE_API_KEY", "k")
    import risk_engine.kite as kite
    monkeypatch.setattr(kite, "KiteClient", lambda key, token: FakeKite(HOLD, [], GTT_SPLIT))
    cli.main(["--db", db, "sync", "--no-prices"])
    j = Journal(Path(db).with_name("journal.db"))
    assert j.messages(kind="stop_check") == [] and j.get_meta("why_backfill_sent") is None
