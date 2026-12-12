import json
from importlib import resources

import pytest
from fastapi.testclient import TestClient

from openline import api
from openline.model import Line
from openline.stats import run

client = TestClient(api.app)


def example(name: str) -> dict:
    return json.loads(resources.files("openline").joinpath(f"examples/{name}.json").read_text())


def small(line: dict, reps: int = 3, horizon: float = 3000) -> dict:
    line = json.loads(json.dumps(line))
    line["run"].update(replications=reps, horizon=horizon, warmup=300)
    return line


def test_health_and_examples():
    assert client.get("/api/health").json()["ok"] is True
    ex = client.get("/api/examples").json()
    assert {e["id"] for e in ex} == {"four_station", "penny_fab", "shifts_breakdowns_scrap"}
    for e in ex:  # served lines round-trip through the model and fit the budget
        line = Line.model_validate(e["line"])
        assert api.estimated_visits(line) <= api.MAX_VISITS, e["id"]


def test_examples_run_within_budget():
    for e in client.get("/api/examples").json():
        r = client.post("/api/simulate", json=e["line"])
        assert r.status_code == 200, (e["id"], r.text)


def test_simulate_matches_library_for_same_seed():
    body = small(example("four_station"))
    r = client.post("/api/simulate", json=body)
    assert r.status_code == 200, r.text
    got = r.json()["summary"]
    want, _ = run(Line.model_validate(body))
    assert got["throughput_per_hour"]["mean"] == pytest.approx(want.throughput_per_hour.mean)
    assert got["bottleneck"] == want.bottleneck
    assert [s["id"] for s in got["stations"]] == ["cut", "weld", "paint", "assemble"]


def test_nan_becomes_null():
    body = small(example("four_station"), reps=1)
    r = client.post("/api/simulate", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["throughput_per_hour"]["half_width"] is None


def test_trace_points():
    body = small(example("four_station"), reps=1)
    r = client.post("/api/simulate?trace_points=50", json=body)
    trace = r.json()["summary"]["wip_trace"]
    assert 2 <= len(trace) <= 51
    assert client.post("/api/simulate?trace_points=99999", json=body).status_code == 422


def test_invalid_line_has_readable_errors():
    body = small(example("four_station"))
    body["stations"][1]["process_time"]["mean"] = -1
    r = client.post("/api/simulate", json=body)
    assert r.status_code == 422
    j = r.json()
    assert j["error"] == "invalid_line"
    assert j["errors"][0]["field"].startswith("stations.1.process_time")
    r = client.post(
        "/api/simulate", content=b"{not json", headers={"content-type": "application/json"}
    )
    assert r.status_code == 422
    r = client.post("/api/simulate", json={"stations": []})
    assert r.status_code == 422


def test_too_large_rejected_before_running():
    body = example("four_station")
    body["run"]["horizon"] = 10_000_000
    r = client.post("/api/simulate", json=body)
    assert r.status_code == 413
    msg = r.json()["message"]
    assert "too large" in msg and "horizon" in msg


def test_unstable_open_line_counts_arrivals():
    line = {
        "source": {"type": "arrivals", "interarrival": {"type": "exponential", "mean": 0.01}},
        "stations": [{"id": "a", "process_time": {"type": "deterministic", "value": 10}}],
        "run": {"horizon": 100000, "replications": 5},
    }
    assert client.post("/api/simulate", json=line).status_code == 413


def test_time_budget_stops_run(monkeypatch):
    monkeypatch.setattr(api, "TIME_BUDGET_S", 0.0)
    r = client.post("/api/simulate", json=small(example("four_station")))
    assert r.status_code == 413
    assert "did not finish" in r.json()["message"]


def test_conwip_cap():
    body = small(example("penny_fab"))
    body["source"]["wip"] = api.MAX_CONWIP + 1
    assert client.post("/api/simulate", json=body).status_code == 413


def test_compare_paired_deltas():
    base = small(example("four_station"), reps=10)
    faster = json.loads(json.dumps(base))
    faster["stations"][1]["process_time"] = {"type": "lognormal", "mean": 4.0, "sd": 1.6}
    same = json.loads(json.dumps(base))
    r = client.post(
        "/api/compare",
        json={
            "scenarios": [
                {"name": "today", "line": base},
                {"name": "faster weld", "line": faster},
                {"name": "copy", "line": same},
            ]
        },
    )
    assert r.status_code == 200, r.text
    res = r.json()["scenarios"]
    assert res[0]["vs_baseline"] is None
    d = res[1]["vs_baseline"]
    assert d["throughput_per_hour"]["mean"] > 0 and d["significant"]["throughput_per_hour"]
    # identical scenario under common random numbers: zero difference exactly
    c = res[2]["vs_baseline"]
    assert c["throughput_per_hour"]["mean"] == 0 and c["throughput_per_hour"]["sd"] == 0
    assert not c["significant"]["throughput_per_hour"]


def test_compare_rejects_mismatched_runs_and_names():
    base = small(example("four_station"))
    other = small(example("four_station"))
    other["run"]["seed"] = 1
    r = client.post(
        "/api/compare",
        json={"scenarios": [{"name": "a", "line": base}, {"name": "b", "line": other}]},
    )
    assert r.status_code == 422 and "run settings" in r.json()["message"]
    r = client.post(
        "/api/compare",
        json={"scenarios": [{"name": "a", "line": base}, {"name": "a", "line": base}]},
    )
    assert r.status_code == 422
    r = client.post("/api/compare", json={"scenarios": [{"name": "a", "line": base}] * 5})
    assert r.status_code == 422


def test_compare_total_budget():
    base = example("four_station")
    base["run"]["horizon"] = api.MAX_VISITS / 4 / 30 / (1 / 5) * 0.4  # each fits, four do not
    sc = [{"name": str(i), "line": base} for i in range(4)]
    r = client.post("/api/compare", json={"scenarios": sc})
    assert r.status_code == 413, r.text
    assert r.json()["message"].startswith("Together")


def test_example_get_endpoint_matches_post():
    body = example("four_station")
    body["run"].update(replications=3, horizon=3000)
    got = client.get("/api/examples/four_station/simulate?replications=3&horizon=3000").json()
    want = client.post("/api/simulate", json=body).json()
    assert got["summary"] == want["summary"]
    assert client.get("/api/examples/nope/simulate").status_code == 404
    r = client.get("/api/examples/four_station/simulate?horizon=10000000")
    assert r.status_code == 413
    # warm-up longer than the horizon is a validation error, not a crash
    r = client.get("/api/examples/four_station/simulate?horizon=100")
    assert r.status_code == 422, r.text
