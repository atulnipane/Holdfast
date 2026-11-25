"""v0.8.1.1 test plan (docs/versions/v0.8.1.1/tests/test-plan.md), cases K1-K8.

K1-K3 the /synth unknown-symbol fix (FX1), K4-K5 the hard time limit per Gemini request (FX3), K6 late syntheses
announced (FX4), K7-K8 settable model chains and the model probe (FX5).
"""
import json
import time
from datetime import date, datetime
from pathlib import Path

import pytest

import risk_engine.service as service
from risk_engine import ai, cli, delivery, gemini
from risk_engine.gemini import GeminiClient, GeminiError
from risk_engine.journal import Journal
from risk_engine.models import Settings, Trade
from risk_engine.store import Store

from .test_synthesis import api, env  # noqa: F401  (fixtures)

H = {"X-Engine-Key": "k"}


# ---------- K1-K3: /synth for an unknown symbol (FX1, P7) ----------

def test_k1_prepare_never_searches_news_for_an_unknown_symbol(api):
    c, h = api
    r = c.post("/synthesis/prepare", headers=h, json={"symbols": ["NOPEXYZ"], "end": "2026-11-14"}).json()
    assert r["ok"] is True                               # n8n would show any refusal here as "switched off"
    assert r["symbols"] == ["NOPEXYZ"]                   # kept, so that /synthesis/run refuses it
    assert "NOPEXYZ" not in r["search"] and r["unknown"] == ["NOPEXYZ"]


def test_k1_a_known_stock_with_few_articles_is_still_searched(api):
    c, h = api
    r = c.post("/synthesis/prepare", headers=h, json={"symbols": ["AAWATCH"], "end": "2026-11-14"}).json()
    assert r["unknown"] == [] and r["search"] == ["AAWATCH"]


def test_k2_the_live_order_prepare_then_archived_articles_then_run_still_refuses(api):
    c, h = api
    c.post("/synthesis/prepare", headers=h, json={"symbols": ["NOPEXYZ"], "end": "2026-11-14"})
    with service.journal() as j:                         # what n8n's news search did on 22 Nov
        j.add_articles([{"symbol": "NOPEXYZ", "url": "https://news.example/nope", "title": "Something",
                         "site": "news.example", "published": "2026-11-12", "text": "Unrelated text."}])
    r = c.post("/synthesis/run", headers=h, json={"symbols": ["NOPEXYZ"], "end": "2026-11-14"}).json()
    assert r["ok"] is False and r["reason"] == "unknown_symbol"
    assert r["message"].startswith("I don't know NOPEXYZ")
    with service.journal() as j:
        ai.ensure(j)
        assert j.db.execute("SELECT COUNT(*) FROM ai_jobs WHERE symbol='NOPEXYZ'").fetchone()[0] == 0


def _known_env():
    st, j = Store(":memory:"), Journal(":memory:")
    st.add_trades([Trade(symbol="TRADED", isin="INE0TR", trade_date=date(2026, 10, 1), side="buy", qty=1, price=10.0,
                         trade_id="1", exec_time=datetime(2026, 10, 1, 10), seq=0)])
    st.add_prices([{"date": "2026-11-12", "isin": "INE0PR", "symbol": "PRICED", "series": "EQ", "open": 1, "high": 1,
                    "low": 1, "close": 1, "volume": 1}])
    st.replace_live([{"isin": "INE0KI", "symbol": "KITEONLY", "price": 1.0, "close": 1.0, "kite_qty": 1, "kite_avg": 1.0,
                      "updated": "x"}])
    j.set_meta("watchlist", ["WATCHED"])
    j.upsert("filings", [{"id": "F1", "symbol": "FILED", "cls": "material", "subject": "x", "summary": "x",
                          "filed_at": "2026-11-11T10:00:00", "material": 1}], keep=())
    j.add_articles([{"symbol": "ARTICLEONLY", "url": "https://news.example/a", "title": "t", "site": "news.example",
                     "published": "2026-11-12", "text": "x"}])
    return st, j


@pytest.mark.parametrize("sym", ["TRADED", "traded", "TRADED-BE", "PRICED", "KITEONLY", "WATCHED", "FILED"])
def test_k3_known_stocks_are_never_refused(sym):
    st, j = _known_env()
    assert service._unknown(st, j, [sym]) == []


@pytest.mark.parametrize("sym", ["ARTICLEONLY", "NOPEXYZ"])
def test_k3_articles_alone_do_not_make_a_stock_known(sym):
    st, j = _known_env()
    assert service._unknown(st, j, [sym]) == [sym]


# ---------- K4-K5: a hard time limit per Gemini request (FX3) ----------

def ok_body(text="pong"):
    return json.dumps({"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}).encode()


def test_k4_a_hanging_request_fails_within_the_limit_and_the_next_model_answers():
    def transport(url, headers, body, timeout):
        if json.loads(body)["model"] == "slow":
            time.sleep(3)                                # far longer than the limit
        return 200, ok_body()
    c = GeminiClient(api_key="k", models=("slow", "fast"), transport=transport, sleep=lambda s: None, deadline=0.3)
    t0 = time.monotonic()
    r = c.chat("s", "u")
    assert r.model == "fast"
    assert time.monotonic() - t0 < 2.5                   # two tries on "slow" at 0.3 s each, then "fast"


def test_k4_every_model_hanging_is_a_temporary_failure():
    def transport(url, headers, body, timeout):
        time.sleep(3)
        return 200, ok_body()
    c = GeminiClient(api_key="k", models=("a", "b"), transport=transport, sleep=lambda s: None, deadline=0.2)
    t0 = time.monotonic()
    with pytest.raises(GeminiError):
        c.chat("s", "u")
    assert time.monotonic() - t0 < 2.0
    assert set(c.temporary) == {"a", "b"} and not c.dead            # not "used up": tried again later


def test_k4_without_a_deadline_the_transport_is_called_directly():
    calls = []
    c = GeminiClient(api_key="k", models=("m",), transport=lambda *a: calls.append(a[3]) or (200, ok_body()),
                     sleep=lambda s: None)
    c.chat("s", "u")
    assert calls == [180]


def test_k5_the_limit_is_a_setting_used_by_the_ai_queue(env, monkeypatch, tmp_path, capsys):
    assert Settings().ai_request_seconds == 200
    seen = []
    real = ai.GeminiClient

    def spy(*a, **k):
        seen.append(k.get("deadline"))
        return real(*a, **k)
    monkeypatch.setattr(ai, "GeminiClient", spy)
    st, j = env
    s = st.settings(); s.ai_request_seconds = 45; st.save_settings(s)
    from .test_synthesis import run, Gem, END
    from risk_engine import synthesis
    synthesis.queue_weeks(j, ["TESTCO"], [END])
    run(st, j, Gem())
    assert seen and set(seen) == {45}
    db = str(tmp_path / "r.db")
    cli.main(["--db", db, "settings", "--set", "ai_request_seconds=120"])
    assert Store(db).settings().ai_request_seconds == 120
    capsys.readouterr()


# ---------- K6: late syntheses announced once (FX4) ----------

def test_k6_a_late_synthesis_is_announced_once_and_a_sent_one_never(env):
    st, j = env
    late = j.add_analysis("synthesis", "TESTCO", "TESTCO week", "# TESTCO week", {}, "Won an export order", "m", "sy-2",
                          period="2026-11-20")
    sent = j.add_analysis("synthesis", "TESTCO", "TESTCO earlier week", "# x", {}, "Earlier", "m", "sy-2",
                          period="2026-11-13")
    j.db.execute("UPDATE analyses SET notified_at='2026-11-14T10:00:00' WHERE id=?", (sent,))
    news = delivery.take_news(st, j)
    ids = [a["id"] for a in news["analyses"]]
    assert late in ids and sent not in ids
    line = delivery.analysis_line(next(a for a in news["analyses"] if a["id"] == late), news["watch"])
    assert "🧭" in line and "weekly synthesis (week to 2026-11-20)" in line and f"/full_{late}" in line
    delivery.mark_announced(j, news)
    assert late not in [a["id"] for a in delivery.take_news(st, j)["analyses"]]


# ---------- K7-K8: model chains and the probe (FX5) ----------

def test_k7_model_chains_are_settable_and_never_empty(tmp_path, capsys):
    db = str(tmp_path / "r.db")
    cli.main(["--db", db, "settings", "--set", "ai_flash_models=gemini-3.8-flash, gemini-3.6-flash"])
    assert Store(db).settings().ai_flash_models == ["gemini-3.8-flash", "gemini-3.6-flash"]
    with pytest.raises(SystemExit, match="ai_lite_models"):
        cli.main(["--db", db, "settings", "--set", "ai_lite_models= , "])
    assert Store(db).settings().ai_lite_models == Settings().ai_lite_models
    capsys.readouterr()


def test_k8_the_probe_reports_each_model_and_logs_every_request(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    db = str(tmp_path / "r.db")
    st = Store(db)
    s = st.settings(); s.ai_flash_models = ["good", "gone"]; s.ai_lite_models = ["busy", "good"]; st.save_settings(s)
    answers = {"good": (200, ok_body()), "gone": (404, b'{"error": {"status": "NOT_FOUND"}}'),
               "busy": (503, b'{"error": {"status": "UNAVAILABLE"}}')}
    monkeypatch.setattr(gemini, "default_transport", lambda url, headers, body, timeout: answers[json.loads(body)["model"]])
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    cli.main(["--db", db, "ai-probe"])
    out = capsys.readouterr().out
    lines = {l.split()[0]: l for l in out.splitlines() if l.startswith("  ")}
    assert list(lines) == ["good", "gone", "busy"]                      # each model once, chain order
    assert "answers" in lines["good"]
    assert "refused or used up" in lines["gone"] and "404" in lines["gone"]
    assert "temporary trouble" in lines["busy"]
    j = Journal(Path(db).with_name("journal.db"))
    kinds = [r[0] for r in j.db.execute("SELECT kind FROM ai_calls")]
    assert kinds and set(kinds) == {"probe"}
    assert j.db.execute("SELECT SUM(requests) FROM ai_usage").fetchone()[0] == len(kinds)
