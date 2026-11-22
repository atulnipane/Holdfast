"""v0.8.1 test plan, part 6: promises enforced (G1-G3). G4 (the Mac commands) is in test_v081_cli.py.

Guide references are to docs/current/Aerohero_Product_and_User_Guide_v4.md, sections 13.5.6 and 14.5.
"""
import ast
import io
import json
import re
import time
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import risk_engine
import risk_engine.service as service
from risk_engine import kite
from risk_engine.kite import KiteClient, KiteError

PKG = Path(risk_engine.__file__).parent
OPEN = {"/health"}                                       # open on purpose (guide 13.5.6)
FASTAPI_DOCS = {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}


def routes():
    out = []
    for r in service.app.routes:
        if isinstance(r, APIRoute):
            for m in r.methods:
                out.append((m, r.path))
    return sorted(out)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "r.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "right-key")
    return TestClient(service.app, raise_server_exceptions=False)


def fill(path):
    return re.sub(r"\{[^}]+\}", "x", path)


# ---------- G1: every endpoint refuses a missing or wrong key (guide 13.5.6; G3) ----------

def test_g1_the_route_list_is_what_the_guide_documents():
    paths = {p for _, p in routes()}
    assert len(paths - OPEN - FASTAPI_DOCS) >= 25                    # 27 documented in the Architecture guide v3
    assert "/health" in paths


@pytest.mark.parametrize("method,path", [r for r in routes() if r[1] not in OPEN | FASTAPI_DOCS])
@pytest.mark.parametrize("key", [None, "wrong-key", "", "right-key "])
def test_g1_every_endpoint_refuses_a_missing_or_wrong_key(client, method, path, key):
    headers = {} if key is None else {"X-Engine-Key": key}
    r = client.request(method, fill(path), headers=headers, json={})
    assert r.status_code == 401, (method, path, r.status_code)
    assert r.json() == {"detail": "Missing or wrong X-Engine-Key"}


@pytest.mark.parametrize("method,path", [r for r in routes() if r[1] not in OPEN | FASTAPI_DOCS])
def test_g1_with_no_key_configured_everything_is_refused(client, monkeypatch, method, path):
    monkeypatch.setattr(service, "ENGINE_KEY", "")
    for key in (None, ""):
        headers = {} if key is None else {"X-Engine-Key": key}
        assert client.request(method, fill(path), headers=headers, json={}).status_code == 401


def test_g1_health_is_open_and_says_only_that_the_engine_is_alive(client):
    r = client.get("/health")
    assert r.status_code == 200 and set(r.json()) <= {"ok", "version"}


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_g1_p12_fastapi_pages_are_not_open(client, path):
    assert client.get(path).status_code == 404


# ---------- G2: the Kite client can only read (guide 13.5.6, 14.5; G6, T5) ----------

class _Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


def test_g2_every_kite_call_is_a_get_without_a_body(monkeypatch):
    seen = []

    def fake_urlopen(req, timeout=None):
        seen.append(req)
        return _Resp(json.dumps({"status": "success", "data": []}).encode())
    monkeypatch.setattr(kite.urllib.request, "urlopen", fake_urlopen)
    c = KiteClient("key", "token", base="https://kite.example")
    public = [n for n in dir(c) if not n.startswith("_") and callable(getattr(c, n))]
    assert set(public) == {"profile", "holdings", "positions", "trades", "gtts"}
    for n in public:
        getattr(c, n)()
    assert len(seen) == 5
    assert all(r.get_method() == "GET" and r.data is None for r in seen)
    assert sorted(r.full_url.replace("https://kite.example", "") for r in seen) == \
        ["/gtt/triggers", "/portfolio/holdings", "/portfolio/positions", "/trades", "/user/profile"]


def test_g2_the_kite_module_has_no_way_to_send_anything_but_get():
    src = (PKG / "kite.py").read_text()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "Request":
            kws = {k.arg for k in node.keywords}
            assert "data" not in kws and "method" not in kws
    for word in ("POST", "PUT", "DELETE", "PATCH", "/orders", "place_order", "modify", "cancel"):
        assert word not in src, word


def test_g2_no_other_engine_module_talks_to_kite():
    for f in PKG.glob("*.py"):
        if f.name == "kite.py":
            continue
        src = f.read_text()
        assert "api.kite.trade" not in src and "kite.trade" not in src, f.name
        assert "/gtt/triggers" not in src or f.name == "kite.py", f.name


def test_g2_kite_errors_are_reported_from_status_and_kites_label(monkeypatch):
    import urllib.error

    def refuse(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {},
                                     io.BytesIO(json.dumps({"message": "Incorrect api_key or access_token"}).encode()))
    monkeypatch.setattr(kite.urllib.request, "urlopen", refuse)
    with pytest.raises(KiteError, match=r"^/portfolio/holdings: 403 Incorrect api_key or access_token$"):
        KiteClient("key", "token").holdings()
    with pytest.raises(KiteError, match="Missing Kite API key"):
        KiteClient("", "token")


def test_g2_network_failure_and_unexpected_answers(monkeypatch):
    import urllib.error
    monkeypatch.setattr(kite.urllib.request, "urlopen", lambda req, timeout=None: (_ for _ in ()).throw(
        urllib.error.URLError("no route")))
    with pytest.raises(KiteError, match="/trades: no route"):
        KiteClient("k", "t").trades()
    monkeypatch.setattr(kite.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp(json.dumps({"status": "error", "message": "Token expired"}).encode()))
    with pytest.raises(KiteError, match="/gtt/triggers: Token expired"):
        KiteClient("k", "t").gtts()


# ---------- G3: /prices/backfill and /replay (guide 13.5.6; G4) ----------

H = {"X-Engine-Key": "right-key"}


def test_g3_backfill_needs_since_or_refill(client):
    r = client.post("/prices/backfill", headers=H)
    assert r.status_code == 400 and r.json()["detail"] == "Give since=YYYY-MM-DD, or refill=true"


def test_g3_backfill_runs_in_the_background_and_reports_progress(client, monkeypatch):
    calls = []

    def fake_range(start, end, have, log=print, on_day=None, **k):
        log("2026-11-11: 2 securities")
        on_day(start, [{"date": "2026-11-11", "isin": "INE1", "symbol": "X", "series": "EQ", "open": 1, "high": 1,
                        "low": 1, "close": 1, "volume": 1}])
        calls.append((start, end))
    monkeypatch.setattr(service, "fetch_range", fake_range)
    r = client.post("/prices/backfill?since=2026-11-11", headers=H).json()
    assert r == {"ok": True, "mode": "since 2026-11-11"}
    for _ in range(100):
        st = client.get("/prices/backfill", headers=H).json()
        if not st["running"] and any(x.startswith("done") for x in st["log"]):
            break
        time.sleep(0.02)
    assert "2026-11-11: 2 securities" in st["log"]
    assert st["log"][-1].startswith("done: 1 days, 1 rows kept")


def test_g3_a_second_backfill_while_one_runs_is_refused(client, monkeypatch):
    monkeypatch.setitem(service._backfill, "running", True)
    assert client.post("/prices/backfill?since=2026-01-01", headers=H).json() == {"ok": False, "reason": "already_running"}


def test_g3_replay_answers_and_refuses_a_bad_mode(client):
    ok = client.get("/replay?mode=weekly", headers=H)
    assert ok.status_code == 200 and ok.json()["mode"] == "weekly" and "summary" in ok.json()
    bad = client.get("/replay?mode=hourly", headers=H)
    assert bad.status_code == 400 and bad.json()["detail"] == "mode must be daily or weekly"


def test_g3_p11_replay_with_a_bad_variant_is_refused_clearly(client):
    for spec in ("stop=bogus", "trail=bogus", "tf=hourly"):
        r = client.get(f"/replay?mode=weekly&variant={spec}", headers=H)
        assert r.status_code == 400 and r.json()["detail"].startswith("Bad variant:"), spec


# ---------- U1, U2: tidy-ups (guide 6.6 and Appendix D reject "GTT at the thesis stop") ----------

def test_u1_the_old_gtt_at_the_stop_rule_is_gone():
    from risk_engine import sync
    assert not hasattr(sync, "recommend") and not hasattr(sync, "gtt_spec")
    for f in PKG.glob("*.py"):
        assert "gtt_spec" not in f.read_text() and "def recommend(" not in f.read_text(), f.name


@pytest.mark.parametrize("name", ["ai.py", "analyst.py", "delivery.py"])
def test_u2_comments_point_to_the_current_register(name):
    head = (PKG / name).read_text()[:600]
    assert "docs/current/decision-register.md" in head and "(docs/decision-register.md" not in head
