from datetime import date

import pytest
from fastapi.testclient import TestClient

import risk_engine.service as svc
from risk_engine.importer import parse_rows

from .test_sync import ASIANPAINT_ROWS, GTT_SPLIT, HDR, HOLD, FakeKite


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(svc, "ENGINE_KEY", "secret")
    monkeypatch.setattr(svc, "KiteClient", lambda key, token: FakeKite(HOLD, [], GTT_SPLIT))
    st = svc.store()
    st.add_trades(parse_rows([HDR] + ASIANPAINT_ROWS)[0])
    return TestClient(svc.app)


def test_auth_required(client):
    assert client.post("/sync").status_code == 401
    assert client.get("/health").json() == {"ok": True}


def test_session_then_sync(client):
    h = {"X-Engine-Key": "secret"}
    r = client.post("/sync?prices=false", headers=h).json()
    assert r["ok"] is False and r["reason"] == "not_logged_in"
    assert client.post("/session", headers=h, json={"access_token": "tok", "user_id": "AB1234"}).json()["date"] == date.today().isoformat()
    r = client.post("/sync?prices=false", headers=h).json()
    assert r["ok"] is True and r["positions"][0]["symbol"] == "ASIANPAINT"
    assert "Stop check" in r["message"]
    rep = client.get("/report", headers=h).json()
    assert rep["positions"][0]["final"] == pytest.approx(356.61, abs=0.01)
