"""Stage 6: the journal store."""
import json
from pathlib import Path

import pytest

from risk_engine.journal import Journal


def j(tmp_path=None):
    return Journal(tmp_path / "journal.db") if tmp_path else Journal(":memory:")


def test_messages_dedupe_and_symbol_lookup():
    jr = j()
    assert jr.add_message("🛡 Stop check · ASIANPAINT raise", "2026-11-17T16:15:03", "stop_check", "stop_check", ["ASIANPAINT"]) == 1
    assert jr.add_message("🛡 Stop check · ASIANPAINT raise", "2026-11-17T16:15:40", "stop_check", "stop_check", ["ASIANPAINT"]) is None  # same minute
    assert jr.add_message("Alert HINDUNILVR −6%", "2026-11-17T11:30:00", telegram_id="991", symbols=["HINDUNILVR"], kind="alert") == 2
    assert jr.add_message("Alert HINDUNILVR −6% (resent)", telegram_id="991") is None                                      # same Telegram ID
    assert [m["kind"] for m in jr.messages(symbol="HINDUNILVR")] == ["alert"]
    assert len(jr.messages(since="2026-11-17T00:00:00")) == 2


def test_articles_unique_per_url_and_stock():
    jr = j()
    a = {"symbol": "ASIANPAINT", "url": "https://x/1", "title": "Q2", "published": "2026-11-12", "text": "body", "summary": "s"}
    assert jr.add_articles([a, a, {**a, "symbol": "HINDUNILVR"}]) == 2
    assert jr.articles("ASIANPAINT")[0]["title"] == "Q2"


def test_upsert_keeps_protected_columns():
    jr = j()
    row = {"id": "F1", "symbol": "ASIANPAINT", "subject": "Press Release", "filed_at": "2026-11-13 17:10", "ai_summary": None}
    jr.upsert("filings", [row])
    jr.db.execute("UPDATE filings SET ai_summary='summarised' WHERE id='F1'"); jr.db.commit()
    jr.upsert("filings", [{**row, "subject": "Press Release (revised)"}], keep=("ai_summary", "notified_at"))
    f = jr.filings("ASIANPAINT")[0]
    assert f["subject"] == "Press Release (revised)" and f["ai_summary"] == "summarised"
    assert jr.new_filing_ids(["F1", "F2"]) == {"F2"}
    jr.mark_notified(["F1"])
    assert jr.filings(unnotified=True) == []


def test_analysis_stored_in_full_with_file_and_short_ids(tmp_path):
    jr = j(tmp_path)
    body = "\n".join(f"Line {i}: detailed finding" for i in range(700))          # a long, full analysis
    a1 = jr.add_analysis("mgmt_view", "HINDUNILVR", "HINDUNILVR — management view", body, {"guidance": [1, 2]},
                         "6-line summary", model="gemini-3.8-flash", prompt_version="mgmt-v1", inputs=["doc:x"])
    a2 = jr.add_analysis("results", "HINDUNILVR", "HINDUNILVR Q2 results", "body", {}, "summary")
    assert (a1, a2) == ("A1", "A2")
    full = jr.analysis("a1")
    assert full["body_md"] == body and json.loads(full["inputs"]) == ["doc:x"]
    p = Path(full["file_path"])
    assert p.exists() and p.read_text().count("detailed finding") == 700 and p.parent.parent.parent.name == "reports"
    a3 = jr.add_analysis("mgmt_view", "HINDUNILVR", "re-run", "better", {}, "s", supersedes=a1)
    assert [x["id"] for x in jr.analyses("HINDUNILVR", kind="mgmt_view")] == [a3]          # superseded hidden
    assert len(jr.analyses("HINDUNILVR", current_only=False)) == 3


def test_snapshots_decisions_meta_stats_backup(tmp_path):
    jr = j(tmp_path)
    jr.add_snapshots([{"date": "2026-11-17", "isin": "INE021A01018", "symbol": "ASIANPAINT", "qty": 119, "avg": 279.87,
                       "price": 384.6, "current_r": 3.7, "thesis": 356.6, "thesis_source": "ladder",
                       "gtt_triggers": "[328.6]", "breakeven_status": "Above breakeven", "risk_pct": 0, "heat_pct": 0.004}])
    jr.add_decision("ASIANPAINT", "Breakout from 6-month base on export orders", trade_id="1005")
    assert jr.trades_with_reason() == {"1005"} and jr.decisions("ASIANPAINT")[0]["kind"] == "buy"
    jr.set_meta("backfill", {"ASIANPAINT": 2})
    assert jr.get_meta("backfill") == {"ASIANPAINT": 2}
    s = jr.stats()
    assert s["snapshots"] == 1 and s["decisions"] == 1
    jr.backup_to(str(tmp_path / "copy.db"))
    assert Journal(tmp_path / "copy.db").stats()["snapshots"] == 1
