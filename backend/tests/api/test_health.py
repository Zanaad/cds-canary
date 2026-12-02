from fastapi.testclient import TestClient

from canary.main import app

client = TestClient(app)


def test_health():
    assert client.get("/api/health").json() == {"status": "ok", "replay_state": "IDLE"}
    r = client.get("/api/missing")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
