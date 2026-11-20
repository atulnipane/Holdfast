"""v0.7.2: the AI call log, Gemini's limits read correctly, the model chain on temporary errors, one runner at a time,
and jobs stopped for good kept separately (decisions V2-1…V2-7). Offline, on a scripted fake Gemini."""
import json
from datetime import datetime

import pytest

from risk_engine import ai, analyst, cli, delivery
from risk_engine.journal import Journal
from risk_engine.store import Store

from .test_ai import RA, env, result  # noqa: F401  (env is a fixture)

IST = ai.now_ist().tzinfo
KEY = "test-key"


def ok(content=None, tokens=(1200, 300)):
    body = {"choices": [{"message": {"content": json.dumps(content or RA)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1], "total_tokens": sum(tokens)}}
    return 200, json.dumps(body).encode()


def err(status, label="", quota="", delay=""):
    details = []
    if quota:
        details.append({"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": quota}]})
    if delay:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay})
    return status, json.dumps([{"error": {"code": status, "status": label, "details": details,
                                          "message": f"echo {KEY}"}}]).encode()


PER_MINUTE = "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"
PER_DAY = "GenerateRequestsPerDayPerProjectPerModel-FreeTier"


class Script:
    """Per model, a list of answers played in order (the last one repeats). Records every request."""
    def __init__(self, **per_model):
        self.per_model = {k.replace("_", "-").replace("gemini-3-8", "gemini-3.8").replace("gemini-3-6", "gemini-3.6")
                          .replace("gemini-2-5", "gemini-2.5"): list(v) for k, v in per_model.items()}
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        model = json.loads(body)["model"]
        self.calls.append(model)
        answers = self.per_model.get(model) or [ok()]
        a = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(a, Exception):
            raise a
        return a


def queue_one(j):
    j.upsert("results", [result("ASIANPAINT", "2026-09-30", 1.88e9, 5.6e8)])
    ai.enqueue(j, "results_analysis", "ASIANPAINT", "2026-09-30")


def go(st, j, script, sleeps=None):
    return ai.run(st, j, analyst.HANDLERS, transport=script, sleep=(sleeps.append if sleeps is not None else (lambda s: None)))


def job(j):
    return dict(j.db.execute("SELECT * FROM ai_jobs").fetchone())


# ---------- V2-1: the call log ----------

def test_every_request_is_logged_with_prompt_reply_model_tokens_and_job(env):
    st, j = env
    queue_one(j)
    out = go(st, j, Script(gemini_3_8_flash=[err(503), ok()]))
    assert out["done"] == 1
    rows = ai.calls(j)
    assert [(r["model"], r["status"], r["outcome"]) for r in reversed(rows)] == [
        ("gemini-3.8-flash", 503, "temporary/503"), ("gemini-3.8-flash", 200, "ok")]
    full = ai.call(j, rows[0]["id"])
    assert full["job_id"] == job(j)["id"] and full["symbol"] == "ASIANPAINT" and full["kind"] == "results_analysis"
    assert full["prompt_version"] == analyst.PROMPT_VERSION["results_analysis"]
    assert full["tokens_in"] == 1200 and full["tokens_out"] == 300 and full["finish_reason"] == "stop"
    msgs = json.loads(full["prompt"])
    assert msgs[0]["role"] == "system" and msgs[0]["content"] == analyst.RA_SYSTEM and "ASIANPAINT" in msgs[1]["content"]
    assert json.loads(full["reply"])["usage"]["total_tokens"] == 1500                  # the raw response, in full
    failed = ai.call(j, rows[1]["id"])
    assert failed["reply"] == "" and failed["duration_ms"] is not None                 # error bodies are never kept
    blobs = j.db.execute("SELECT prompt_z, reply_z FROM ai_calls").fetchall()
    assert all(KEY.encode() not in (b or b"") for r in blobs for b in r)               # compressed, and no key anywhere
    assert full["prompt_chars"] > len(blobs[0]["prompt_z"])                            # stored compressed


def test_ai_calls_and_ai_cancelled_commands(env, tmp_path, monkeypatch, capsys):
    db = str(tmp_path / "r.db")
    jpath = tmp_path / "journal.db"
    st, j = Store(db), Journal(jpath)
    s = st.settings(); s.analysis_enabled = True; st.save_settings(s)
    ai.ensure(j)
    queue_one(j)
    go(st, j, Script(gemini_3_8_flash=[ok()]))
    cli.main(["--db", db, "ai-calls"])
    o = capsys.readouterr().out
    assert "gemini-3.8-flash" in o and "ASIANPAINT" in o and "1 call(s) shown" in o
    cli.main(["--db", db, "ai-calls", "--show", "1"])
    o = capsys.readouterr().out
    assert "PROMPT (messages sent)" in o and "REPLY (raw response)" in o and "tokens in 1200 out 300" in o
    cli.main(["--db", db, "ai-cancelled"])
    assert "No jobs stopped for good." in capsys.readouterr().out
    cli.main(["--db", db, "ai-status"])
    assert "Google quota day" in capsys.readouterr().out


# ---------- V2-4: every request counted and paced ----------

def test_retries_are_counted_and_paced(env):
    st, j = env
    queue_one(j)
    sleeps = []
    go(st, j, Script(gemini_3_8_flash=[err(503), ok()]), sleeps)
    assert ai.status(j, st.settings())["usage_today"]["gemini-3.8-flash"]["requests"] == 2      # both requests
    assert sleeps[0] == 2 and 11.5 < sleeps[1] <= 12.0                    # the retry waits 2 s, then for the 5-a-minute pace


# ---------- V2-3 (decided 20 Nov): temporary errors move down the chain ----------

def test_a_503_tries_the_next_model_at_once_without_using_an_attempt(env):
    st, j = env
    queue_one(j)
    script = Script(gemini_3_8_flash=[err(503)])
    out = go(st, j, script)
    assert out["done"] == 1 and script.calls == ["gemini-3.8-flash", "gemini-3.8-flash", "gemini-3.6-flash"]
    u = ai.status(j, st.settings())["usage_today"]
    assert not u["gemini-3.8-flash"]["used_up"]                                         # still usable later today
    assert job(j)["attempts"] == 1 and job(j)["temp_failures"] == 0


def test_when_every_model_fails_temporarily_the_job_waits_then_is_cancelled_and_kept(env):
    st, j = env
    s = st.settings(); s.ai_flash_models = ["gemini-3.8-flash", "gemini-3.6-flash"]; st.save_settings(s)
    queue_one(j)
    down = Script(gemini_3_8_flash=[err(503)], gemini_3_6_flash=[ConnectionResetError("reset")])
    out = go(st, j, down)
    assert out["temporary"] == 1 and out["done"] == 0
    jb = job(j)
    assert jb["status"] == "queued" and jb["attempts"] == 0 and jb["temp_failures"] == 1           # no attempt used
    assert "gemini-3.8-flash=503" in jb["last_error"] and "gemini-3.6-flash=network" in jb["last_error"]   # the whole chain
    for _ in range(8):
        go(st, j, down)
    assert job(j)["temp_failures"] == 9 and job(j)["status"] == "queued"
    status = ai.status(j, st.settings())
    assert status["retrying"][0]["temp_failures"] == 9                                 # visible while it keeps coming back
    out = go(st, j, down)                                                               # the 10th
    assert out["cancelled"] == 1 and job(j)["status"] == "cancelled"
    kept = ai.cancelled(j)
    assert len(kept) == 1 and kept[0]["reason"] == "temporary_failures" and kept[0]["temp_failures"] == 10
    assert kept[0]["symbol"] == "ASIANPAINT" and kept[0]["ref"] == "2026-09-30" and kept[0]["payload"] is not None
    lines = delivery.filings_section(st, j)
    assert any("cancelled after repeated temporary failures" in l and "ai-cancelled" in l for l in lines)
    assert not any("AI:" in l for l in delivery.filings_section(st, j))                # reported once
    assert go(st, j, Script())["done"] == 0 and ai.queued(j) == []                      # never run again
    assert not ai.enqueue(j, "results_analysis", "ASIANPAINT", "2026-09-30")                # nor queued again


def test_bad_answers_three_times_are_kept_with_the_stopped_jobs(env):
    st, j = env
    queue_one(j)
    for _ in range(3):
        go(st, j, Script(gemini_3_8_flash=[(200, json.dumps({"choices": [{"message": {"content": "not json"},
                                                                          "finish_reason": "stop"}]}).encode())]))
    kept = ai.cancelled(j)
    assert job(j)["status"] == "failed" and kept[0]["reason"] == "bad_answers" and kept[0]["attempts"] == 3


# ---------- V2-2 (decided 20 Nov): a 429 is read for its quota type ----------

def test_a_per_minute_429_waits_and_retries_the_same_model(env):
    st, j = env
    queue_one(j)
    sleeps = []
    script = Script(gemini_3_8_flash=[err(429, "RESOURCE_EXHAUSTED", PER_MINUTE, "7s"), ok()])
    assert go(st, j, script, sleeps)["done"] == 1
    assert script.calls == ["gemini-3.8-flash", "gemini-3.8-flash"] and 7 in sleeps
    u = ai.status(j, st.settings())["usage_today"]["gemini-3.8-flash"]
    assert not u["used_up"]                                                             # a busy minute is not the day
    assert ai.calls(j)[1]["quota"] == PER_MINUTE


def test_two_per_minute_429s_move_on_without_losing_the_model_for_the_day(env):
    st, j = env
    queue_one(j)
    script = Script(gemini_3_8_flash=[err(429, "RESOURCE_EXHAUSTED", PER_MINUTE, "90s")])
    sleeps = []
    assert go(st, j, script, sleeps)["done"] == 1
    assert script.calls == ["gemini-3.8-flash", "gemini-3.8-flash", "gemini-3.6-flash"] and 60 in sleeps   # waits at most 60 s
    assert not ai.status(j, st.settings())["usage_today"]["gemini-3.8-flash"]["used_up"]


def test_a_per_day_429_marks_the_model_used_up_without_waiting(env):
    st, j = env
    queue_one(j)
    script = Script(gemini_3_8_flash=[err(429, "RESOURCE_EXHAUSTED", PER_DAY, "30s")])
    sleeps = []
    assert go(st, j, script, sleeps)["done"] == 1
    assert script.calls == ["gemini-3.8-flash", "gemini-3.6-flash"] and 30 not in sleeps and 60 not in sleeps
    u = ai.status(j, st.settings())["usage_today"]["gemini-3.8-flash"]
    assert u["used_up"] and "day" in u["note"]


# ---------- V2-6: Google's quota day ----------

def test_the_quota_day_is_googles_pacific_day():
    morning_india = datetime(2026, 11, 21, 10, 0, tzinfo=IST)            # 20 Nov, 20:30 in California
    afternoon_india = datetime(2026, 11, 21, 14, 0, tzinfo=IST)          # 21 Nov, 00:30 in California
    assert ai.quota_day(morning_india) == "2026-11-20" and ai.quota_day(afternoon_india) == "2026-11-21"
    assert ai.quota_reset_ist(morning_india) == "21 Nov 13:30"            # US winter time
    assert ai.quota_reset_ist(datetime(2026, 7, 1, 10, 0, tzinfo=IST)) == "1 Jul 12:30"     # US summer time


# ---------- V2-3: one runner at a time, each job claimed ----------

def test_a_second_runner_stops_at_once(tmp_path, env):
    st, _ = env
    j = Journal(tmp_path / "journal.db")
    ai.ensure(j)
    queue_one(j)
    held = ai._QueueLock(j)
    assert held.acquire()
    try:
        out = go(st, j, Script())
        assert out["already_running"] and out["done"] == 0 and job(j)["status"] == "queued"
    finally:
        held.release()
    assert go(st, j, Script())["done"] == 1


def test_a_job_taken_by_another_runner_is_not_run_twice_and_a_crashed_claim_is_released(env, monkeypatch):
    st, j = env
    queue_one(j)
    j.upsert("results", [result("ASIANPAINT", "2026-06-30", 1.5e9, 4e8)])
    ai.enqueue(j, "results_analysis", "ASIANPAINT", "2026-06-30")
    real = ai.queued
    first = job(j)["id"]

    def taken_meanwhile(journal):
        rows = real(journal)
        journal.db.execute("UPDATE ai_jobs SET status='done' WHERE id=?", (first,))     # another runner finished it
        return rows
    monkeypatch.setattr(ai, "queued", taken_meanwhile)
    script = Script()
    out = go(st, j, script)
    assert out["done"] == 1 and len(script.calls) == 1                                  # only the other job ran
    monkeypatch.setattr(ai, "queued", real)
    j.db.execute("UPDATE ai_jobs SET status='running' WHERE id=?", (first,))           # as if a run had crashed mid-job
    j.db.commit()
    go(st, j, Script())
    assert j.db.execute("SELECT status FROM ai_jobs WHERE id=?", (first,)).fetchone()[0] == "done"
