"""v0.8.1 test plan, case G4: the Mac commands that had no test, run against a scratch database.

Each command prints what the guide (Appendix B) and the runbooks say. Nothing here reaches Kite, NSE or Gemini.
"""
import json
from datetime import date
from pathlib import Path

import pytest

from risk_engine import ai, bhavcopy, cli, kite
from risk_engine.importer import parse_rows
from risk_engine.journal import Journal
from risk_engine.store import Store
from risk_engine.sync import run_sync

from .test_stage3 import weekly_history
from .test_sync import ASIANPAINT_ROWS, GTT_SPLIT, HDR, HOLD, FakeKite

THU = date(2026, 11, 12)


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "risk.db")
    st = Store(path)
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])
    st.add_prices(weekly_history(start=date(2025, 6, 2), weeks=75))
    run_sync(st, FakeKite(HOLD, [], GTT_SPLIT), THU, fetch_prices=False)
    return path


def run(capsys, *argv):
    cli.main(list(argv))
    return capsys.readouterr()


def test_g4_stop_and_stops(db, tmp_path, capsys):
    tid = Store(db).trades()[0].trade_id
    assert run(capsys, "--db", db, "stop", tid, "250").out.strip() == "Saved."
    assert Store(db).stops()[tid] == 250
    assert run(capsys, "--db", db, "stop", tid, "--clear").out.strip() == "Saved."
    assert tid not in Store(db).stops()
    f = tmp_path / "stops.csv"
    f.write_text(f"trade_id,stop\n{tid},240\n,100\nX9,abc\n", encoding="utf-8")
    assert run(capsys, "--db", db, "stops", str(f)).out.strip() == "Saved 1 stops."


def test_g4_price_prices_and_clear_inputs(db, tmp_path, capsys):
    assert run(capsys, "--db", db, "price", "asianpaint", "--price", "390", "--override", "-").out.strip() == "Saved."
    assert Store(db).inputs()["ASIANPAINT"]["price"] == 390
    f = tmp_path / "p.csv"
    f.write_text("symbol,price,high\nASIANPAINT,391,400\n,1,1\n", encoding="utf-8")
    assert run(capsys, "--db", db, "prices", str(f)).out.strip() == "Saved inputs for 1 stocks."
    out = run(capsys, "--db", db, "clear-inputs").out
    assert out.startswith("Cleared manual inputs for 1 stocks")


def test_g4_report_show_and_size(db, capsys):
    rep = run(capsys, "--db", db, "report").out
    assert "FINAL STOP" in rep and "ASIANPAINT" in rep and "Heat:" in rep
    show = run(capsys, "--db", db, "show", "ASIANPAINT").out
    assert show.startswith("ASIANPAINT (INE021A01018)") and "FINAL STOP" in show and "Highest tranche stop" in show
    with pytest.raises(SystemExit, match="No trades for NOPE"):
        cli.main(["--db", db, "show", "NOPE"])
    sz = run(capsys, "--db", db, "size", "--symbol", "ASIANPAINT", "--entry", "385", "--stop", "350", "--qty", "10").out
    assert "Max qty as a new position" in sz and "Max qty to add to the existing 119 shares" in sz and "After buying 10" in sz


def test_g4_token_and_sync(db, capsys, monkeypatch):
    assert run(capsys, "--db", db, "token", " tok123 ").out.strip() == "Saved today's token."
    monkeypatch.setenv("KITE_API_KEY", "k")
    monkeypatch.setattr(kite, "KiteClient", lambda key, token: FakeKite(HOLD, [], GTT_SPLIT))
    out = run(capsys, "--db", db, "sync", "--no-prices").out
    assert "'holdings': 1" in out and "ASIANPAINT" in out


def test_g4_sync_without_a_token_or_key(tmp_path, monkeypatch):
    path = str(tmp_path / "empty.db")
    with pytest.raises(SystemExit, match="No token for today"):
        cli.main(["--db", path, "sync"])
    Store(path).set_session(date.today().isoformat(), "t")
    monkeypatch.delenv("KITE_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="Set KITE_API_KEY"):
        cli.main(["--db", path, "sync"])


def test_g4_backfill_modes_and_prices_info(db, capsys, monkeypatch):
    def fake_range(start, end, have, on_day=None, **k):
        on_day(date(2026, 11, 11), [{"date": "2026-11-11", "isin": "INE021A01018", "symbol": "ASIANPAINT", "series": "EQ",
                                     "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}])
    monkeypatch.setattr(bhavcopy, "fetch_range", fake_range)
    monkeypatch.setattr(bhavcopy, "fetch_days", lambda days, on_day=None, **k: None)
    out = run(capsys, "--db", db, "backfill", "--since", "2026-11-11").out
    assert "2026-11-11: kept 1" in out and out.strip().endswith("rows kept, 0 dropped.")
    assert run(capsys, "--db", db, "backfill", "--refill").out.startswith("Refilling")
    with pytest.raises(SystemExit, match="Give --since"):
        cli.main(["--db", db, "backfill"])
    info = run(capsys, "--db", db, "prices-info").out
    assert info.startswith("prices.db:") and "keeping series: EQ, BE, BZ" in info


def test_g4_dbbackup_with_prices_and_journal(db, tmp_path, capsys):
    Journal(Path(db).with_name("journal.db")).close()
    out = run(capsys, "--db", db, "dbbackup", str(tmp_path / "b.db"), "--prices", str(tmp_path / "p.db"),
              "--journal", str(tmp_path / "j.db")).out
    assert "Backed up account data" in out and "and prices to" in out and "Backed up the journal" in out
    assert len(Store(str(tmp_path / "b.db")).trades()) == len(Store(db).trades())


def test_g4_replay_summary_by_stock_and_one_symbol(db, capsys):
    out = run(capsys, "--db", db, "replay").out
    assert out.startswith("Mode: weekly.") and "Beats baseline" in out
    assert "Variant" in run(capsys, "--db", db, "replay", "--by-stock").out
    one = run(capsys, "--db", db, "replay", "--symbol", "ASIANPAINT", "--stops", "--all-events", "--mode", "daily").out
    assert "ASIANPAINT (INE021A01018)" in one and "initial stop for buy" in one


def test_g4_replay_with_nothing_to_replay(tmp_path):
    with pytest.raises(SystemExit, match="Nothing to replay"):
        cli.main(["--db", str(tmp_path / "e.db"), "replay"])


def test_g4_command_runs_a_telegram_command(db, capsys):
    out = run(capsys, "--db", db, "command", "/risk").out
    assert "Risk" in out and "<b>" not in out


def test_g4_snapshot_saves_sanitised_responses(db, tmp_path, capsys, monkeypatch):
    Store(db).set_session(date.today().isoformat(), "t")
    trades = [{"trade_id": "REAL-1", "order_id": "REAL-2", "tradingsymbol": "ASIANPAINT"}]
    monkeypatch.setattr(kite, "KiteClient", lambda key, token: FakeKite(HOLD, trades, GTT_SPLIT))
    out = run(capsys, "--db", db, "snapshot", "--out", str(tmp_path / "fx")).out
    assert "Saved sanitized" in out
    saved = json.loads((tmp_path / "fx" / "trades.json").read_text())
    assert saved[0]["trade_id"] == "TRADE_ID_1" and "REAL" not in json.dumps(saved)


def test_g4_ai_commands_on_the_mac(db, capsys, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    j = Journal(Path(db).with_name("journal.db"))
    ai.ensure(j)
    j.upsert("filings", [{"id": "F1", "symbol": "ASIANPAINT", "cls": "material", "subject": "order", "summary": "Order win",
                          "filed_at": "2026-11-11T10:00:00", "material": 1, "category": "order"}], keep=())
    j.close()
    out = run(capsys, "--db", db, "filings-unsummarised").out
    assert "F1" in out and "1 material filing(s) without an AI summary" in out
    assert run(capsys, "--db", db, "filings-summarise", "F1", "NOPE").out.splitlines() == \
        ["  unknown filing NOPE", "1 summary job(s) queued. Run them now with: ai-run"]
    assert "job(s) queued" in run(capsys, "--db", db, "analyse", "asianpaint", "--kind", "results", "--period", "2026-09-30").out
    st = run(capsys, "--db", db, "ai-status").out
    assert st.startswith("AI status · Google quota day")
    r = run(capsys, "--db", db, "ai-run", "--limit", "1").out
    assert r.startswith("ai-run:")


def test_g4_p16_card_on_the_mac_follows_its_switch(db, capsys):
    with pytest.raises(SystemExit, match="The report card is switched off"):
        cli.main(["--db", db, "card", "this"])
    st = Store(db)
    s = st.settings(); s.card_enabled = True; st.save_settings(s)
    with pytest.raises(SystemExit, match="That month has not started yet"):
        cli.main(["--db", db, "card", "2099-01"])
    assert "Report card" in run(capsys, "--db", db, "card", "this").out
