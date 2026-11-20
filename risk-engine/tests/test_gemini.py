"""Gemini client: model fallback, validated JSON with one retry, and the key-handling rules (spec 6.5). Offline."""
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from risk_engine.gemini import (BASE_URL, MODELS, GeminiClient, GeminiError, default_transport, extract_json,
                                require_keys)

KEY = "AIzaSy-SECRET-KEY-1234567890"


def ok(text, finish="stop"):
    return 200, json.dumps({"choices": [{"message": {"content": text}, "finish_reason": finish}]}).encode()


def err(status, label=""):
    return status, json.dumps({"error": {"code": status, "status": label, "message": f"details echo {KEY} here"}}).encode()


class Script:
    """Transport that plays back (status, body) answers in order and records every request."""
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, url, headers, body, timeout):
        self.calls.append({"url": url, "headers": headers, "body": json.loads(body), "timeout": timeout})
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    @property
    def models(self):
        return [c["body"]["model"] for c in self.calls]


def client(*answers, **kw):
    t = Script(*answers)
    sleeps = []
    return GeminiClient(KEY, transport=t, sleep=sleeps.append, **kw), t, sleeps


# ---------- request shape ----------

def test_request_shape_and_first_model_used():
    c, t, _ = client(ok("hello"))
    r = c.chat("be brief", "say hi", max_tokens=500)
    assert (r.text, r.model, r.truncated) == ("hello", MODELS[0], False)
    q = t.calls[0]
    assert q["url"] == BASE_URL and q["headers"]["Authorization"] == f"Bearer {KEY}"
    assert q["body"]["messages"] == [{"role": "system", "content": "be brief"}, {"role": "user", "content": "say hi"}]
    assert q["body"]["max_tokens"] == 500 and "response_format" not in q["body"]
    assert KEY not in json.dumps(q["body"])                                          # the key is only ever in the header


def test_json_mode_asks_for_a_json_object():
    c, t, _ = client(ok("{}"))
    c.chat_json("s", "u")
    assert t.calls[0]["body"]["response_format"] == {"type": "json_object"}


# ---------- fallback down the chain ----------

def test_skips_models_on_403_404_and_quota_and_remembers():
    # v0.7.2: a 429 without a quota type is waited for (60 s) and retried once; the second 429 counts as the daily quota
    c, t, sleeps = client(err(403, "PERMISSION_DENIED"), err(404, "NOT_FOUND"), err(429, "RESOURCE_EXHAUSTED"),
                          err(429, "RESOURCE_EXHAUSTED"), ok("fine"))
    r = c.chat("s", "u")
    assert r.model == MODELS[3] and t.models == [MODELS[0], MODELS[1], MODELS[2], MODELS[2], MODELS[3]] and sleeps == [60]
    assert set(c.dead) == set(MODELS[:3])
    t.answers = [ok("again")]                                                         # the next call goes straight to the survivor
    assert c.chat("s", "u").model == MODELS[3] and t.models[-1] == MODELS[3] and len(t.calls) == 6


def test_quota_label_counts_even_with_another_status():
    c, t, _ = client(err(400, "RESOURCE_EXHAUSTED"), err(400, "RESOURCE_EXHAUSTED"), ok("x"))
    assert c.chat("s", "u").model == MODELS[1] and MODELS[0] in c.dead


def test_temporary_failure_retries_once_then_moves_on():
    c, t, sleeps = client(err(503, "UNAVAILABLE"), ok("recovered"))
    assert c.chat("s", "u").model == MODELS[0] and t.models == [MODELS[0], MODELS[0]] and sleeps == [2]
    c, t, sleeps = client(err(500), err(500), ok("next model"))
    assert c.chat("s", "u").model == MODELS[1] and not c.dead                       # a flaky model is not blacklisted
    c, t, _ = client(TimeoutError("slow"), ConnectionResetError("reset"), ok("third"))
    assert c.chat("s", "u").model == MODELS[1]                                       # network errors behave the same way


def test_a_400_moves_to_the_next_model_without_blacklisting():
    c, t, _ = client(err(400, "INVALID_ARGUMENT"), ok("x"))
    assert c.chat("s", "u").model == MODELS[1] and not c.dead


def test_all_models_failing_raises_a_safe_error():
    c, t, _ = client(err(403), err(404), err(429), err(429), err(403, "PERMISSION_DENIED"))
    with pytest.raises(GeminiError) as e:
        c.chat("s", "u")
    assert e.value.code == "all_models_failed" and "gemini-3.8-flash=403" in str(e.value)
    assert KEY not in str(e.value) and "echo" not in str(e.value)                    # response bodies never reach errors


def test_unreadable_success_response_is_an_error():
    c, t, _ = client((200, b"<html>not json</html>"))
    with pytest.raises(GeminiError):
        c.chat("s", "u")


def test_truncated_reply_is_flagged():
    c, _, _ = client(ok("cut of", finish="length"))
    assert c.chat("s", "u").truncated is True


# ---------- validated JSON ----------

def test_json_with_fences_and_chatter_is_parsed():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Here you go: {"a": {"b": [1, 2]}} done') == {"a": {"b": [1, 2]}}
    with pytest.raises(ValueError):
        extract_json("no json at all")


def test_invalid_json_gets_one_retry_that_explains_the_problem():
    c, t, _ = client(ok("not json"), ok('{"verdict": "temporary"}'))
    data, model = c.chat_json("s", "u", validate=require_keys("verdict"))
    assert data == {"verdict": "temporary"} and model == MODELS[0] and len(t.calls) == 2
    retry = t.calls[1]["body"]["messages"]
    assert retry[2] == {"role": "assistant", "content": "not json"} and "not valid" in retry[3]["content"]


def test_validation_failure_retries_then_raises_without_returning_partial_data():
    c, t, _ = client(ok('{"x": 1}'), ok('{"y": 2}'))
    with pytest.raises(GeminiError) as e:
        c.chat_json("s", "u", validate=require_keys("verdict", "guidance"))
    assert e.value.code == "invalid_json" and len(t.calls) == 2 and "missing keys" in str(e.value)


def test_truncated_json_is_reported_as_truncated():
    c, t, _ = client(ok('{"a": "long', finish="length"), ok('{"a": "long', finish="length"))
    with pytest.raises(GeminiError) as e:
        c.chat_json("s", "u")
    assert e.value.code == "truncated"


def test_json_must_be_an_object():
    c, t, _ = client(ok("[1, 2]"), ok('{"ok": true}'))
    assert c.chat_json("s", "u")[0] == {"ok": True}


# ---------- the key ----------

def test_no_key_means_no_request():
    t = Script()
    c = GeminiClient("", transport=t)
    assert not c.configured
    with pytest.raises(GeminiError) as e:
        c.chat("s", "u")
    assert e.value.code == "not_configured" and t.calls == []


def test_key_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", f"  {KEY}\n")
    t = Script(ok("x"))
    GeminiClient(transport=t).chat("s", "u")
    assert t.calls[0]["headers"]["Authorization"] == f"Bearer {KEY}"                 # trimmed


def test_the_key_never_appears_in_repr_errors_or_output(capsys, caplog):
    caplog.set_level(logging.DEBUG)
    c, t, _ = client(err(403), err(404), err(429), err(429), err(401))
    with pytest.raises(GeminiError) as e:
        c.chat("s", "u")
    c2, _, _ = client(ok("not json"), err(403), err(404), err(429), err(429), err(500), err(500))
    with pytest.raises(GeminiError) as e2:
        c2.chat_json("s", "u")
    cap = capsys.readouterr()                                                         # read once: stdout and stderr
    for text in (repr(c), repr(c2), str(e.value), str(e2.value), repr(e.value), cap.out, cap.err, caplog.text):
        assert KEY not in text and "SECRET" not in text
    assert not caplog.records                                                         # nothing logged at all


# ---------- the real transport, against a local server ----------

class _Handler(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        _Handler.seen.append((self.path, dict(self.headers), json.loads(body)))
        model = json.loads(body)["model"]
        if model == MODELS[0]:
            self.send_response(403); out = b'{"error": {"status": "PERMISSION_DENIED", "message": "no"}}'
        else:
            self.send_response(200); out = json.dumps({"choices": [{"message": {"content": "pong"}, "finish_reason": "stop"}]}).encode()
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(out)))
        self.end_headers(); self.wfile.write(out)

    def log_message(self, *a):
        pass


def test_default_transport_over_real_http():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_port}/v1/chat"
        c = GeminiClient(KEY, base_url=url, timeout=5)
        r = c.chat("s", "u")
        assert r.text == "pong" and r.model == MODELS[1] and c.dead == {MODELS[0]: "403/PERMISSION_DENIED"}
        path, headers, body = _Handler.seen[-1]
        assert path == "/v1/chat" and headers["Authorization"] == f"Bearer {KEY}"
        assert default_transport(url, {"Content-Type": "application/json"}, json.dumps({"model": MODELS[0]}).encode(), 5)[0] == 403
    finally:
        srv.shutdown()
    with pytest.raises(GeminiError):                                                  # connection refused: handled, safe message
        GeminiClient(KEY, base_url="http://127.0.0.1:9/x", timeout=1, sleep=lambda s: None, models=("m1",)).chat("s", "u")


# ---------- engine endpoints: status and ping never expose the key ----------

def test_status_and_ping_endpoints(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    import risk_engine.gemini as gem
    import risk_engine.service as service
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "secret")
    c, h = TestClient(service.app), {"X-Engine-Key": "secret"}
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert c.get("/gemini/status").status_code == 401
    assert c.get("/gemini/status", headers=h).json()["configured"] is False
    r = c.post("/gemini/ping", headers=h).json()
    assert r["ok"] is False and r["code"] == "not_configured"

    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    assert c.get("/gemini/status", headers=h).json() == {"configured": True, "models": list(MODELS)}
    t = Script(err(403, "PERMISSION_DENIED"), ok("pong"))
    monkeypatch.setattr(gem, "default_transport", t)
    monkeypatch.setattr(gem.GeminiClient, "__init__", (lambda orig: lambda self, *a, **k: orig(self, *a, transport=t, **k))(gem.GeminiClient.__init__))
    r = c.post("/gemini/ping", headers=h).json()
    assert r == {"ok": True, "model": MODELS[1], "skipped": {MODELS[0]: "403/PERMISSION_DENIED"}}
    assert KEY not in json.dumps(r) and KEY not in c.get("/gemini/status", headers=h).text
