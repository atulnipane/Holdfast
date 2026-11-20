"""v0.8: thesis check and weekly synthesis on a fake Gemini. Offline, pinned dates, made-up stocks and figures."""
import json
import re
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import risk_engine.service as service
from risk_engine import ai, analyst, capture, cli, delivery, sector, synthesis
from risk_engine.journal import Journal
from risk_engine.live import handle_command
from risk_engine.models import Trade
from risk_engine.store import Store

from .test_card_sector import days_from, index_closes, prices

HELD, WATCH = ("TESTCO", "INE000T01011"), ("AAWATCH", "INE000W01011")   # the watch stock sorts first alphabetically
END = "2026-11-13"
TC = {"verdict": "supports", "title": "TESTCO thesis holds", "summary": "Orders grew as expected.",
      "evidence": [{"point": "Order win", "source": "filing", "effect": "supports"}], "watch": "Margins next quarter"}
SY = {"title": "TESTCO week", "lines": ["Won an export order", "Price beat the Nifty"], "happened": "Order win.",
      "results": "None.", "management": "None.", "news": "Two articles.", "price": "Up.", "watch": "Plant start-up"}


class Gem:
    def __init__(self, verdict="supports"):
        self.verdict, self.systems, self.users = verdict, [], []

    def __call__(self, url, headers, body, timeout):
        b = json.loads(body)
        system, user = b["messages"][0]["content"], b["messages"][1]["content"]
        self.systems.append(system[:20]); self.users.append(user)
        content = {**TC, "verdict": self.verdict} if system.startswith(synthesis.TC_SYSTEM[:30]) else SY
        return 200, json.dumps({"choices": [{"message": {"content": json.dumps(content)}, "finish_reason": "stop"}]}).encode()


def setup(st, j):
    s = st.settings()
    s.analysis_enabled = s.synthesis_enabled = s.thesis_enabled = s.capture_enabled = s.sector_enabled = True
    s.ai_limits = {m: [600, 100] for m in s.ai_flash_models + s.ai_lite_models}        # no pacing waits in tests
    st.save_settings(s)
    sym, isin = HELD
    st.set_isin(sym, isin); st.set_isin(WATCH[0], WATCH[1])
    st.add_trades([Trade(symbol=sym, isin=isin, trade_date=date(2026, 10, 1), side="buy", qty=10, price=100.0, trade_id="B1",
                         order_id="O1", exec_time=datetime(2026, 10, 1, 10), seq=0)])
    ds = days_from(date(2026, 10, 1), 40)
    prices(st, {d: 100.0 + i for i, d in enumerate(ds)}, sym=sym, isin=isin)
    prices(st, {d: 50.0 for d in ds}, sym=WATCH[0], isin=WATCH[1])
    index_closes(st, "Nifty 50", {d: 1000.0 for d in ds})
    j.set_meta("watchlist", [WATCH[0]])
    j.add_articles([{"symbol": sym, "url": f"https://news.example/{i}", "title": f"Story {i}", "site": "news.example",
                     "published": "2026-11-10", "text": "Export order announced."} for i in range(2)])
    j.upsert("filings", [{"id": "F1", "symbol": sym, "cls": "material", "subject": "order", "summary": "Order win",
                          "filed_at": "2026-11-11T10:00:00", "material": 1}], keep=())


def add_reason(st, j, text="Export growth story"):
    capture.cmd_why(st, j, [HELD[0], *text.split()])


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    st, j = Store(":memory:"), Journal(":memory:")
    ai.ensure(j)
    setup(st, j)
    return st, j


def run(st, j, gem):
    return ai.run(st, j, analyst.HANDLERS, transport=gem, sleep=lambda s: None)


# ---------- the thesis check ----------

def test_thesis_check_reads_all_reasons_oldest_first_with_the_evidence(env):
    st, j = env
    j.db.executemany("INSERT INTO decisions (created_at, symbol, kind, text) VALUES (?, 'TESTCO', 'buy', ?)",
                     [("2026-10-01T10:00:00", "First reason"), ("2026-11-01T10:00:00", "Second reason")])
    gem = Gem()
    out = synthesis.thesis_check(st, j, ai.Caller(j, st.settings(), gem, lambda s: None), "TESTCO", "2026-11-07", END, "manual")
    assert out["verdict"] == "supports"
    user = gem.users[0]
    assert user.index("First reason") < user.index("Second reason") and "the last is the current thesis" in user
    assert "Export order announced." in user and '"nifty_50"' in user                   # news and the price comparison
    a = j.analysis(out["analysis"])
    assert a["kind"] == "thesis" and a["summary_text"].startswith("✅ Thesis supports")


def test_no_reason_no_thesis_check(env):
    st, j = env
    assert synthesis.thesis_check(st, j, None, "TESTCO", "2026-11-07", END, "manual") == {"skipped": "no recorded reason"}
    assert not synthesis.queue_thesis(st, j, "TESTCO", "manual")


def test_a_new_result_queues_the_thesis_check_of_a_holding_with_reasons(env):
    st, j = env
    add_reason(st, j)
    from .test_ai import FakeGemini, result
    j.upsert("results", [result("TESTCO", "2026-09-30", 1.88e9, 5.6e8)])
    ai.enqueue(j, "results_analysis", "TESTCO", "2026-09-30")
    ai.run(st, j, analyst.HANDLERS, transport=FakeGemini(), sleep=lambda s: None, limit=1)
    assert [q["kind"] for q in ai.queued(j)] == ["thesis_check"] and ai.queued(j)[0]["ref"].endswith("|new result")


def test_thesis_command_and_its_switch(env, monkeypatch):
    st, j = env
    assert "No reason recorded" in handle_command(st, "/thesis TESTCO", journal=j)
    add_reason(st, j)
    assert handle_command(st, "/thesis TESTCO", journal=j).startswith("🔎 Thesis check for <b>TESTCO</b> started")
    assert ai.queued(j)[0]["priority"] == 0
    s = st.settings(); s.thesis_enabled = False; st.save_settings(s)
    assert "switched off" in handle_command(st, "/thesis TESTCO", journal=j)


def test_a_contradicting_thesis_also_reaches_the_next_stop_check(env):
    st, j = env
    add_reason(st, j)
    synthesis.queue_weeks(j, ["TESTCO"], [END])
    run(st, j, Gem(verdict="contradicts"))
    lines = delivery.filings_section(st, j)
    assert any(l.startswith("• ⚠️ <b>TESTCO</b> thesis check (2026-11-13): Thesis contradicts") for l in lines)   # V8-7 b
    assert not any("thesis check" in l for l in delivery.filings_section(st, j))       # once


def test_a_supporting_weekly_thesis_is_shown_only_in_the_synthesis(env):
    st, j = env
    add_reason(st, j)
    synthesis.queue_weeks(j, ["TESTCO"], [END])
    run(st, j, Gem())
    assert not any("thesis check" in l for l in delivery.filings_section(st, j))


# ---------- the weekly synthesis ----------

def test_week_ends():
    assert synthesis.week_end(date(2026, 11, 14)) == date(2026, 11, 13) and synthesis.week_end(date(2026, 11, 13)) == date(2026, 11, 13)
    assert synthesis.week_ends(date(2026, 11, 21), 3) == ["2026-11-06", "2026-11-13", "2026-11-20"]


def test_news_gaps_need_two_archived_articles_a_week(env):
    st, j = env
    assert synthesis.news_gaps(j, ["TESTCO", "AAWATCH"], [END]) == ["AAWATCH"]
    j.add_articles([{"symbol": "AAWATCH", "url": "https://news.example/w1", "published": "2026-11-12", "text": "x"}])
    assert synthesis.news_gaps(j, ["AAWATCH"], [END]) == ["AAWATCH"]                    # one article is still too few
    assert synthesis.news_gaps(j, ["TESTCO"], ["2026-11-06", END]) == ["TESTCO"]        # nothing the week before


def test_synthesis_for_a_holding_and_a_watchlist_stock_and_the_digest(env):
    st, j = env
    add_reason(st, j)
    synthesis.queue_weeks(j, ["TESTCO", "AAWATCH"], [END])
    gem = Gem()
    out = run(st, j, gem)
    assert out["done"] == 2 and len(gem.users) == 3                                     # thesis + 2 syntheses
    d = synthesis.digest(st, j, ["AAWATCH", "TESTCO"], [END])
    msg = d["messages"][0]
    assert msg.startswith("🧭 <b>Weekly synthesis</b> · 7 Nov – 13 Nov 2026")
    assert msg.index("<b>TESTCO</b>") < msg.index("👀 <b>AAWATCH</b>")                    # holdings first
    assert "✅ Thesis: supports" in msg and "• Won an export order" in msg and "Week: " in msg and "Nifty 50" in msg
    assert "sector index not set" in msg
    assert d["ready"] == 2 and d["pending"] == []
    a = j.analyses("TESTCO", kind="synthesis")[0]
    assert j.analysis(a["id"])["notified_at"]                                           # not repeated in the brief


def test_a_stock_not_ready_is_listed_and_long_digests_are_split(env):
    st, j = env
    synthesis.queue_weeks(j, ["TESTCO"], [END])
    run(st, j, Gem())
    d = synthesis.digest(st, j, ["TESTCO", "AAWATCH"], [END])
    assert "⏳ Not ready yet: AAWATCH" in d["messages"][0] and d["pending"] == ["AAWATCH"]
    parts = synthesis.split(["x" * 2000, "y" * 2000, "z" * 100])
    assert [len(p) for p in parts] == [2000, 2102]


def test_a_holding_without_reasons_says_so(env):
    st, j = env
    synthesis.queue_weeks(j, ["TESTCO"], [END])
    run(st, j, Gem())
    assert "▫️ Thesis: no reason recorded (/noreason)" in synthesis.digest(st, j, ["TESTCO"], [END])["messages"][0]


def test_switched_off_jobs_do_nothing(env):
    st, j = env
    s = st.settings(); s.synthesis_enabled = False; st.save_settings(s)
    synthesis.queue_weeks(j, ["TESTCO"], [END])
    gem = Gem()
    run(st, j, gem)
    assert gem.users == [] and j.analyses("TESTCO", kind="synthesis") == []


def test_fresh_redoes_a_week(env):
    st, j = env
    synthesis.queue_weeks(j, ["TESTCO"], [END])
    run(st, j, Gem())
    assert synthesis.queue_weeks(j, ["TESTCO"], [END]) == 0 and synthesis.queue_weeks(j, ["TESTCO"], [END], fresh=True) == 1
    run(st, j, Gem())
    current = j.analyses("TESTCO", kind="synthesis")
    assert len(current) == 1                                                            # the older one is replaced


# ---------- endpoints and the Mac ----------

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "k")
    st = service.store()
    with service.journal() as j:
        setup(st, j)
    gem = Gem()
    monkeypatch.setattr(ai, "GeminiClient", lambda *a, **k: __import__("risk_engine.gemini", fromlist=["x"]).GeminiClient(
        *a, **{**k, "transport": gem}))
    return TestClient(service.app), {"X-Engine-Key": "k"}


def test_prepare_and_run_endpoints(api):
    c, h = api
    stocks = [{"symbol": "TESTCO", "status": "held"}, {"symbol": "AAWATCH", "status": "watch"}, {"symbol": "OLDCO", "status": "sold"}]
    p = c.post("/synthesis/prepare", headers=h, json={"stocks": stocks, "end": "2026-11-14"}).json()
    assert p["ends"] == [END] and p["symbols"] == ["AAWATCH", "TESTCO"] and p["search"] == ["AAWATCH"]
    r = c.post("/synthesis/run", headers=h, json={"stocks": stocks, "end": "2026-11-14"}).json()
    assert r["ok"] and r["ready"] == 2 and r["messages"][0].startswith("🧭")
    one = c.post("/synthesis/run", headers=h, json={"symbols": ["testco"], "weeks": 2, "end": "2026-11-14"}).json()
    assert one["ready"] == 2 and len(one["messages"]) == 2                             # /synth TESTCO 2: two weeks


def test_endpoints_are_off_until_switched_on(api):
    c, h = api
    with service.journal():
        st = service.store(); s = st.settings(); s.synthesis_enabled = False; st.save_settings(s)
    assert c.post("/synthesis/run", headers=h, json={"symbols": ["TESTCO"]}).json()["reason"] == "disabled"


def test_thesis_command_starts_the_ai_queue(api, monkeypatch):
    c, h = api
    started = []
    monkeypatch.setattr(service, "_start_ai", lambda st: started.append(1) or True)
    with service.journal() as j:
        add_reason(service.store(), j)
    r = c.post("/command", headers=h, json={"text": "/thesis TESTCO"}).json()
    assert r["message"].startswith("🔎") and started == [1]


def test_mac_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    db = str(tmp_path / "r.db")
    st, j = Store(db), Journal(tmp_path / "journal.db")
    setup(st, j)
    add_reason(st, j)
    gem = Gem()
    monkeypatch.setattr(ai, "GeminiClient", lambda *a, **k: __import__("risk_engine.gemini", fromlist=["x"]).GeminiClient(
        *a, **{**k, "transport": gem}))
    cli.main(["--db", db, "synth", "TESTCO", "--end", "2026-11-14"])
    o = capsys.readouterr().out
    assert "Weekly synthesis · 7 Nov – 13 Nov 2026" in o and "<b>" not in o
    cli.main(["--db", db, "thesis", "TESTCO"])
    assert "Thesis supports" in capsys.readouterr().out
