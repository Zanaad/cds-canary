import threading
import time

import httpx
import pytest
import uvicorn

from canary.main import app


@pytest.fixture(scope="module")
def api():  # a real server: SSE needs a streaming client
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10) as client:
        yield client
    server.should_exit = True
    thread.join(5)


def wait(fn, seconds=60):
    end = time.time() + seconds
    while not (result := fn()):
        assert time.time() < end, "timed out"
        time.sleep(0.1)
    return result


def error(r, status):
    assert (
        r.status_code == status
        and r.json()["error"]["code"] == httpx.codes(status).name
    ), r.text


def test_idle_errors(api):
    assert api.get("/api/health").json() == {"status": "ok", "replay_state": "IDLE"}
    assert {"meta", "tables"} <= set(
        api.get("/api/eval/latest").json()
    )  # works while idle
    error(api.get("/api/missing"), 404)
    error(api.get("/api/overview"), 503)
    error(api.post("/api/replay/pause"), 409)
    error(api.put("/api/replay/speed", json={"speed": 7}), 400)


def test_stream_delivers_state_and_tick(
    api,
):  # §14: within 2 s of connecting to a running replay
    assert (
        api.post("/api/replay/start", json={"seed": 203}).json()["state"]
        == "WARMING_UP"
    )
    error(api.post("/api/replay/start"), 409)
    wait(lambda: api.get("/api/replay").json()["state"] == "RUNNING")
    seen, start = set(), time.time()
    with api.stream("GET", "/api/stream") as r:
        for line in r.iter_lines():
            if line.startswith("event: "):
                seen.add(line[7:])
            if {"replay.state", "tick"} <= seen:
                break
    assert time.time() - start < 2


def test_monitoring_endpoints(api):
    assert api.put("/api/replay/speed", json={"speed": 360}).json()["speed"] == 360
    overview = api.get("/api/overview").json()
    assert sum(overview["rules_by_status"].values()) == 6
    rules = api.get("/api/rules").json()
    assert {r["id"] for r in rules} >= {"HYPERK_001", "AMIOTSH_001"}
    assert api.get("/api/rules/HYPERK_001").json()["status"] in ("HEALTHY", "DEGRADED")
    error(api.get("/api/rules/NOPE"), 404)
    ts = api.get("/api/rules/HYPERK_001/timeseries", params={"window_hours": 24}).json()
    assert 0 < len(ts["points"]) <= 24 and len(ts["points"][0]["band"]) == 2
    error(
        api.get("/api/rules/HYPERK_001/timeseries", params={"window_hours": 999}), 400
    )
    assert api.get("/api/rules/HYPERK_001/versions").json()[0]["kind"] == "initial"
    assert api.get("/api/concepts/potassium_serum/timeseries").json()["points"]
    error(api.get("/api/concepts/nope/timeseries"), 404)
    assert {f["feed"] for f in api.get("/api/feeds").json()} == {
        "lab",
        "pharmacy",
        "adt",
    }
    lineage = api.get("/api/lineage").json()
    assert ["concept:potassium_serum", "rule:HYPERK_001"] in lineage["edges"]
    assert "canary_open_incidents" in api.get("/metrics").text


def test_fault_incident_lifecycle(api):
    assert len(api.get("/api/faults/catalog").json()) == 9
    error(api.post("/api/faults", json={"type": "NOPE"}), 400)
    error(
        api.post(
            "/api/faults", json={"type": "THRESHOLD_MUTATION", "params": {"factor": 99}}
        ),
        400,
    )
    r = api.post("/api/faults", json={"type": "THRESHOLD_MUTATION"})
    assert r.status_code == 201 and r.json()["start_sim_min"] % 15 == 0
    fault = r.json()
    error(api.post("/api/faults", json={"type": "THRESHOLD_MUTATION"}), 409)
    assert [f["fault_id"] for f in api.get("/api/faults/active").json()] == [
        fault["fault_id"]
    ]
    inc = wait(lambda: api.get("/api/incidents", params={"status": "open"}).json())[0]
    assert inc["root_node"] == "rule:HYPERK_001"
    detail = api.get(f"/api/incidents/{inc['incident_id']}").json()
    assert {s["detector"] for s in detail["signals"]} >= {"config_guardrail"}
    error(api.get("/api/incidents/I99999"), 404)
    assert (
        api.post(f"/api/incidents/{inc['incident_id']}/ack").json()["status"]
        == "acknowledged"
    )
    assert (
        api.post(f"/api/incidents/{inc['incident_id']}/resolve").json()["status"]
        == "resolved"
    )
    error(api.post(f"/api/incidents/{inc['incident_id']}/resolve"), 409)
    assert (
        api.delete(f"/api/faults/{fault['fault_id']}").json()["end_sim_min"] is not None
    )
    error(api.delete("/api/faults/F999"), 404)
    api.post("/api/faults", json={"type": "CENSUS_SURGE"})
    assert len(api.post("/api/faults/clear-all").json()) == 1
    run_id = api.get("/api/replay").json()["run_id"]
    wait(
        lambda: len(api.get(f"/api/runs/{run_id}/journal").json()) == 4
    )  # 2 applies + 2 clears, persisted
    error(api.get("/api/runs/999/journal"), 404)


def test_pause_resume_reset(api):
    assert api.post("/api/replay/pause").json()["state"] == "PAUSED"
    error(api.post("/api/replay/pause"), 409)
    assert api.post("/api/replay/resume").json()["state"] == "RUNNING"
    assert api.post("/api/replay/reset").json()["state"] == "IDLE"
    error(api.get("/api/rules"), 503)
