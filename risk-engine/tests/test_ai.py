"""Stage 6C on a fake Gemini: priority queue, free-tier limits, waiting for tomorrow, analyses with quotes and pages,
promises, and how results reach Telegram. Offline."""
import base64
import json
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

import risk_engine.service as service
from risk_engine import ai, analyst, delivery, nse
from risk_engine.filings import FILING_COLS, RESULT_COLS
from risk_engine.journal import Journal
from risk_engine.live import handle_command
from risk_engine.models import Trade
from risk_engine.store import Store

from .pdfmaker import make_pdf

IST = ai.now_ist().tzinfo
WORDS = " ".join(["capacity", "utilisation", "improved", "across", "the", "new", "plant"] * 10)

RA = {"title": "ASIANPAINT Q2: strong growth", "summary_lines": ["Revenue +25% YoY", "Profit +40% YoY"], "headline": "Strong quarter",
      "revenue": "Up 25%.", "margins": "EBITDA 29%.", "profit": "Up 40%.", "one_offs": "None.", "trend": "Rising 4 quarters.",
      "watch": "Export orders.", "flags": [], "promise_updates": [{"id": 1, "status": "met", "evidence": "Margin 29% vs 25% promised"}]}
MV = {"title": "ASIANPAINT Q2 call: confident", "summary_lines": ["Export demand strong", "Capex on track"], "tone": "confident",
      "sections": {"past_explained": [{"point": "Margins dipped", "nature": "temporary", "quote": "one-off freight", "page": 3}],
                   "guidance": [{"point": "20% growth", "quote": "we expect 20% growth", "page": 5}]},
      "promises": [{"metric": "revenue growth", "target": "20%", "horizon": "FY27", "quote": "we expect 20% growth", "page": 5}]}
MVP = {"sections": {"guidance": [{"point": "x", "quote": "y", "page": 1}]}, "promises": [], "tone_notes": "calm"}


class FakeGemini:
    """Answers like the OpenAI-compatible endpoint. `refuse` maps model -> HTTP status; `bad` makes replies invalid."""
    def __init__(self, refuse=None, bad=False):
        self.refuse, self.bad, self.calls = refuse or {}, bad, []

    def __call__(self, url, headers, body, timeout):
        b = json.loads(body)
        model, system = b["model"], b["messages"][0]["content"]
        self.calls.append((model, system[:12]))
        if model in self.refuse:
            st = self.refuse[model]
            return st, json.dumps({"error": {"status": "RESOURCE_EXHAUSTED" if st == 429 else "PERMISSION_DENIED"}}).encode()
        if self.bad:
            content = "not json"
        elif system.startswith(analyst.FS_SYSTEM[:30]):
            content = json.dumps({"summary": "Asian Paints won an export order worth ₹40 crore."})
        elif system.startswith(analyst.RA_SYSTEM[:30]):
            content = json.dumps(RA)
        elif system.startswith(analyst.RP_SYSTEM[:30]):
            content = json.dumps({"basis": "consolidated", "revenue": 1.9e9, "net_profit": 5.0e8, "eps": 0.4, "unit_in_document": "lakhs"})
        elif system.startswith(analyst.MVP_SYSTEM[:30]):
            content = json.dumps(MVP)
        else:
            content = json.dumps(MV)
        return 200, json.dumps({"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}).encode()


class FakePDFs:
    def __init__(self, files): self.files = files
    def file(self, url): return self.files[url]


def filing(fid, sym, cls, subject, when, pdf):
    return {**{c: None for c in FILING_COLS}, "id": fid, "symbol": sym, "cls": cls, "subject": subject, "summary": f"{subject} filed",
            "filed_at": when, "pdf_url": pdf, "exchange": "NSE", "material": 1}


def result(sym, end, rev, pat, source="xbrl"):
    return {**{c: None for c in RESULT_COLS}, "symbol": sym, "period_end": end, "basis": "consolidated", "revenue": rev,
            "net_profit": pat, "eps": 0.4, "ebitda": rev * 0.29, "filed_at": "2026-11-10T16:00:00", "source": source}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    st = Store(":memory:")
    s = st.settings(); s.analysis_enabled = True; st.save_settings(s)
    st.add_trades([Trade(symbol="ASIANPAINT", isin="INE021A01018", trade_date=date(2026, 6, 1), side="buy", qty=10, price=300.0,
                         trade_id="1", order_id="O1", exec_time=datetime(2026, 6, 1, 10), seq=0)])
    j = Journal(":memory:")
    ai.ensure(j)
    return st, j


def run(st, j, gem, sleeps=None):
    return ai.run(st, j, analyst.HANDLERS, transport=gem, sleep=(sleeps.append if sleeps is not None else (lambda s: None)))


# ---------- the queue and the free-tier limits ----------

def test_priority_order_and_unique_jobs(env):
    st, j = env
    j.upsert("filings", [filing("F1", "ASIANPAINT", "material", "material", "2026-11-16T10:00:00", "")], keep=())
    j.upsert("results", [result("ASIANPAINT", "2026-09-30", 1.88e9, 5.6e8)])
    assert ai.enqueue(j, "filing_summary", "ASIANPAINT", "F1") and not ai.enqueue(j, "filing_summary", "ASIANPAINT", "F1")
    ai.enqueue(j, "results_analysis", "ASIANPAINT", "2026-09-30")
    assert [q["kind"] for q in ai.queued(j)] == ["results_analysis", "filing_summary"]       # priority 1 before 2
    gem = FakeGemini()
    out = run(st, j, gem)
    assert out["done"] == 2 and [c[0] for c in gem.calls] == ["gemini-3.8-flash", "gemini-3.1-flash-lite"]   # Flash heavy, Lite one-liners


def test_daily_limit_then_wait_for_tomorrow_while_lite_work_continues(env, monkeypatch):
    st, j = env
    s = st.settings(); s.ai_flash_models = ["gemini-3.8-flash"]; s.ai_limits = {**s.ai_limits, "gemini-3.8-flash": [5, 1]}
    st.save_settings(s)
    j.upsert("results", [result("ASIANPAINT", "2026-06-30", 1.5e9, 4e8), result("ASIANPAINT", "2026-09-30", 1.88e9, 5.6e8)])
    j.upsert("filings", [filing("F1", "ASIANPAINT", "material", "material", "2026-11-16T10:00:00", "")], keep=())
    for p in ("2026-06-30", "2026-09-30"):
        ai.enqueue(j, "results_analysis", "ASIANPAINT", p)
    ai.enqueue(j, "filing_summary", "ASIANPAINT", "F1")
    out = run(st, j, FakeGemini())
    assert out["done"] == 2 and out["waiting"] == 1                                    # one Flash job waits; the Lite job ran
    assert [q["ref"] for q in ai.queued(j)] == ["2026-09-30"]
    assert ai.status(j, st.settings())["requests_left_today"]["gemini-3.8-flash"] == 0
    monkeypatch.setattr(ai, "now_ist", lambda: datetime(2099, 1, 1, 9, 0, tzinfo=IST))      # the next day
    assert run(st, j, FakeGemini())["done"] == 1 and ai.queued(j) == []                # resumed automatically


def test_a_refusing_or_exhausted_model_is_skipped_for_the_day(env):
    st, j = env
    j.upsert("results", [result("ASIANPAINT", "2026-09-30", 1.88e9, 5.6e8)])
    ai.enqueue(j, "results_analysis", "ASIANPAINT", "2026-09-30")
    gem = FakeGemini(refuse={"gemini-3.8-flash": 429, "gemini-3.6-flash": 404})
    assert run(st, j, gem)["done"] == 1
    # v0.7.2: a 429 without a quota type is retried once after 60 s; the second one marks the model used up
    assert [c[0] for c in gem.calls] == ["gemini-3.8-flash", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3-flash"]
    u = ai.status(j, st.settings())["usage_today"]
    assert u["gemini-3.8-flash"]["used_up"] and "429" in u["gemini-3.8-flash"]["note"] and u["gemini-3-flash"]["requests"] == 1
    assert u["gemini-3.8-flash"]["requests"] == 2                                     # every request counted


def test_calls_to_one_model_are_spaced_by_its_per_minute_limit(env):
    st, j = env
    j.upsert("filings", [filing(f"F{i}", "ASIANPAINT", "material", "material", "2026-11-16T10:00:00", "") for i in range(2)], keep=())
    for i in range(2):
        ai.enqueue(j, "filing_summary", "ASIANPAINT", f"F{i}")
    sleeps = []
    run(st, j, FakeGemini(), sleeps)
    assert len(sleeps) == 1 and 3.5 < sleeps[0] <= 4.0                                # 15 per minute on 3.1-flash-lite


def test_bad_answers_are_retried_then_failed_and_reported_once(env):
    st, j = env
    j.upsert("results", [result("ASIANPAINT", "2026-09-30", 1.88e9, 5.6e8)])
    ai.enqueue(j, "results_analysis", "ASIANPAINT", "2026-09-30")
    for _ in range(3):
        run(st, j, FakeGemini(bad=True))
    job = j.db.execute("SELECT * FROM ai_jobs").fetchone()
    assert job["status"] == "failed" and job["attempts"] == 3 and "valid JSON" in job["last_error"]
    lines = delivery.filings_section(st, j)
    assert any("AI: 1 analysis job failed after retries: ASIANPAINT results analysis" in l for l in lines)
    assert not any("AI:" in l for l in delivery.filings_section(st, j))              # reported once


# ---------- the analyses ----------

def test_filing_summary_reads_the_pdf_and_keeps_nse_summary(env, monkeypatch):
    st, j = env
    url = "https://nsearchives.nseindia.com/f1.pdf"
    j.upsert("filings", [{**filing("F1", "ASIANPAINT", "material", "material", "2026-11-16T10:00:00", url), "nse_summary": "NSE says order"}], keep=())
    monkeypatch.setattr(nse, "NSEClient", lambda *a, **k: FakePDFs({url: make_pdf([f"Order details {WORDS}"])}))
    ai.enqueue(j, "filing_summary", "ASIANPAINT", "F1")
    out = run(st, j, FakeGemini())
    f = j.db.execute("SELECT ai_summary, nse_summary FROM filings WHERE id='F1'").fetchone()
    assert out["done"] == 1 and f["ai_summary"] == "Asian Paints won an export order worth ₹40 crore." and f["nse_summary"] == "NSE says order"
    assert j.document(url)["readable"] == 1


def test_results_analysis_is_stored_in_full_and_checks_promises(env):
    st, j = env
    j.upsert("results", [result("ASIANPAINT", "2025-09-30", 1.5e9, 4e8), result("ASIANPAINT", "2026-09-30", 1.88e9, 5.6e8)])
    j.db.execute("INSERT INTO promises (symbol, quarter, metric, target, horizon, quote, page) VALUES ('ASIANPAINT','2026-06-30','margin','25%','FY27','q',2)")
    j.db.commit()
    ai.enqueue(j, "results_analysis", "ASIANPAINT", "2026-09-30")
    run(st, j, FakeGemini())
    a = j.analysis("A1")
    assert a["kind"] == "results" and a["period"] == "2026-09-30" and a["prompt_version"] == "ra-1" and a["model"] == "gemini-3.8-flash"
    assert "AI interpretation, not a recommendation" in a["body_md"] and "| 2025-09-30 |" in a["body_md"]
    p = j.db.execute("SELECT status, checked_by FROM promises").fetchone()
    assert (p["status"], p["checked_by"]) == ("met", "A1")
    assert analyst.delivery_record(j, "ASIANPAINT") == "Met 1 of the last 1 checked promises (AI reading)."


def test_results_from_pdf_readable_and_image_only(env, monkeypatch):
    st, j = env
    good, scan = "https://n/r1.pdf", "https://n/r2.pdf"
    j.upsert("filings", [filing("R1", "ASIANPAINT", "results", "results", "2026-11-10T16:00:00", good),
                         filing("R2", "MOBIKWIK", "results", "results", "2026-11-11T16:00:00", scan)], keep=())
    monkeypatch.setattr(nse, "NSEClient", lambda *a, **k: FakePDFs({good: make_pdf([f"Statement {WORDS}"]), scan: make_pdf(["", ""])}))
    j.set_meta("needs_pdf:ASIANPAINT", {"2026-09-30": "x"})
    ai.enqueue(j, "results_from_pdf", "ASIANPAINT", "2026-09-30", {"analyse": True})
    ai.enqueue(j, "results_from_pdf", "MOBIKWIK", "2026-09-30", {"analyse": True})
    run(st, j, FakeGemini())
    r = j.results("ASIANPAINT")[0]
    assert (r["revenue"], r["source"]) == (1.9e9, "pdf") and j.get_meta("needs_pdf:ASIANPAINT") == {}
    assert [q["kind"] for q in ai.queued(j)] == ["results_analysis"]                    # a new quarter is then analysed
    assert j.get_meta("needs_pdf_status:MOBIKWIK:2026-09-30") == "not analysable (image-only PDF)" and j.results("MOBIKWIK") == []


def test_mgmt_view_waits_for_the_transcript_then_records_quotes_and_promises(env, monkeypatch):
    st, j = env
    pres, tran = "https://n/p.pdf", "https://n/t.pdf"
    now = datetime.now().isoformat(timespec="seconds")
    j.upsert("filings", [filing("P", "ASIANPAINT", "call", "presentation", now, pres)], keep=())
    monkeypatch.setattr(nse, "NSEClient", lambda *a, **k: FakePDFs({pres: make_pdf([WORDS, WORDS]), tran: make_pdf([WORDS] * 3)}))
    q = analyst.quarter_before(date.today())
    analyst.enqueue_mgmt(j, "ASIANPAINT", q)
    out = run(st, j, FakeGemini())
    assert out.get("deferred") == 1 and ai.queued(j)[0]["attempts"] == 0              # waits for the transcript, no attempt used
    j.upsert("filings", [filing("T", "ASIANPAINT", "call", "transcript", now, tran)], keep=())
    out = run(st, j, FakeGemini())
    a = j.analysis("A1")
    assert out["done"] == 1 and a["kind"] == "mgmt" and "“one-off freight” (p. 3)" in a["body_md"] and "(temporary)" in a["body_md"]
    assert j.db.execute("SELECT metric, target, page FROM promises").fetchone()["target"] == "20%"
    assert json.loads(j.db.execute("SELECT result FROM ai_jobs").fetchone()["result"])["urls"] == [pres, tran]


def test_long_documents_are_read_in_parts_then_combined(env, monkeypatch):
    st, j = env
    s = st.settings(); s.ai_doc_chars = 1200; st.save_settings(s)
    tran = "https://n/t.pdf"
    j.upsert("filings", [filing("T", "ASIANPAINT", "call", "transcript", "2026-11-05T10:00:00", tran)], keep=())
    monkeypatch.setattr(nse, "NSEClient", lambda *a, **k: FakePDFs({tran: make_pdf([WORDS] * 4)}))
    analyst.enqueue_mgmt(j, "ASIANPAINT", "2026-09-30")
    gem = FakeGemini()
    out = run(st, j, gem)
    res = json.loads(j.db.execute("SELECT result FROM ai_jobs").fetchone()["result"])
    assert out["done"] == 1 and res["parts"] >= 2 and len(gem.calls) == res["parts"] + 1     # parts, then one combining call


def test_a_new_document_after_the_view_queues_it_again(env, monkeypatch):
    st, j = env
    tran, extra = "https://n/t.pdf", "https://n/p2.pdf"
    j.upsert("filings", [filing("T", "ASIANPAINT", "call", "transcript", "2026-11-05T10:00:00", tran)], keep=())
    monkeypatch.setattr(nse, "NSEClient", lambda *a, **k: FakePDFs({tran: make_pdf([WORDS]), extra: make_pdf([WORDS])}))
    analyst.enqueue_mgmt(j, "ASIANPAINT", "2026-09-30"); run(st, j, FakeGemini())
    assert analyst.enqueue_mgmt(j, "ASIANPAINT", "2026-09-30") == 0                         # nothing new: not again
    j.upsert("filings", [filing("P", "ASIANPAINT", "call", "presentation", "2026-11-06T10:00:00", extra)], keep=())
    assert analyst.enqueue_mgmt(j, "ASIANPAINT", "2026-09-30") == 1


def test_what_gets_queued_from_a_fetch_and_from_back_fill(env):
    st, j = env
    n = analyst.enqueue_from_fetch(j, {
        "new_results": [{"symbol": "ASIANPAINT", "period_end": "2026-09-30"}],
        "needs_pdf": [{"symbol": "MOBIKWIK", "period_end": "2026-09-30", "xbrl_url": "x"}],
        "new_filings": [{"symbol": "ASIANPAINT", "id": "F1", "cls": "material", "filed_at": "2026-11-16T10:00:00"},
                        {"symbol": "ASIANPAINT", "id": "F2", "cls": "call", "subject": "transcript", "filed_at": "2026-11-05T10:00:00"},
                        {"symbol": "ASIANPAINT", "id": "F3", "cls": "ownership", "filed_at": "2026-11-05T10:00:00"}]})
    assert n == 4 and [(q["kind"], q["priority"]) for q in ai.queued(j)] == [
        ("results_analysis", 1), ("results_from_pdf", 1), ("filing_summary", 2), ("mgmt_view", 3)]
    j2 = Journal(":memory:")
    analyst.enqueue_from_fetch(j2, {"needs_pdf": [{"symbol": "MOBIKWIK", "period_end": "2025-12-31"}]}, backfill=True)
    j2.upsert("filings", [filing(f"C{i}", "ASIANPAINT", "call", "transcript", d, f"https://n/{i}.pdf")
                          for i, d in enumerate(["2026-11-05T10:00:00", "2026-08-05T10:00:00", "2026-05-05T10:00:00",
                                                 "2026-02-05T10:00:00", "2025-11-05T10:00:00"])], keep=())
    assert analyst.enqueue_mgmt_backfill(j2, ["ASIANPAINT"]) == 4                            # the last 4 quarters only
    assert {(q["kind"], q["priority"]) for q in ai.queued(j2)} == {("results_from_pdf", 5), ("mgmt_view", 5)}


def test_quarter_of_a_call():
    assert analyst.quarter_before(date(2026, 11, 5)) == "2026-09-30" and analyst.quarter_before(date(2026, 2, 3)) == "2025-12-31"


# ---------- delivery and commands ----------

def test_new_analyses_reach_telegram_once_and_the_commands_work(env):
    st, j = env
    j.upsert("results", [result("ASIANPAINT", "2026-09-30", 1.88e9, 5.6e8)])
    j.mark_results_notified([("ASIANPAINT", "2026-09-30", "consolidated")])
    ai.enqueue(j, "results_analysis", "ASIANPAINT", "2026-09-30")
    run(st, j, FakeGemini())
    lines = delivery.filings_section(st, j)
    assert any("🧠 <b>ASIANPAINT</b> results analysis (quarter to 2026-09-30): Revenue +25% YoY · /full_A1" in l for l in lines)
    assert delivery.filings_section(st, j) == []
    assert "/full_A1" in handle_command(st, "/reports ASIANPAINT", journal=j) and "Latest 10" in handle_command(st, "/reports ASIANPAINT", journal=j)
    assert "No management view yet" in handle_command(st, "/mgmt ASIANPAINT", journal=j)
    assert "Latest 1 quarter" in handle_command(st, "/mgmt ASIANPAINT", journal=j)
    assert handle_command(st, "/full_A1", journal=j).startswith("📄 A1 · ASIANPAINT Q2: strong growth")
    assert "No analysis A9" in handle_command(st, "/full A9", journal=j)
    assert "No mgmt analysis for ASIANPAINT yet" in handle_command(st, "/full ASIANPAINT mgmt", journal=j)


def test_command_endpoint_attaches_the_full_file_and_ai_endpoints(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "secret")
    c, h = TestClient(service.app), {"X-Engine-Key": "secret"}
    assert c.post("/ai/run", headers=h).json()["reason"] == "disabled"
    j = service.journal()
    aid = j.add_analysis("mgmt", "ASIANPAINT", "Call view", "# Call view\nfull text", {}, "short", "m", "mv-1", period="2026-09-30")
    r = c.post("/command", headers=h, json={"text": f"/full_{aid}"}).json()
    assert r["message"].startswith(f"📄 {aid}") and r["document"]["filename"] == f"{aid}-ASIANPAINT-mgmt-2026-09-30.md"
    assert base64.b64decode(r["document"]["base64"]).decode() == "# Call view\nfull text"
    assert "document" not in c.post("/command", headers=h, json={"text": "/risk"}).json()
    s = c.get("/ai/status", headers=h).json()
    assert s["running"] is False and "gemini-3.8-flash" in s["requests_left_today"]
