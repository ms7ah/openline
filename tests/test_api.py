import json
from importlib import resources

import pytest
from fastapi.testclient import TestClient

from openline import api, service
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
        assert service.estimated_visits(line) <= service.MAX_VISITS, e["id"]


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
    assert j["error"] == "invalid_input"
    assert j["errors"][0]["field"] == "stations.1.process_time.mean"
    assert j["message"].startswith("stations.1.process_time.mean: ")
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
    monkeypatch.setattr(service, "CPU_BUDGET_S", -1.0)
    r = client.post("/api/simulate", json=small(example("four_station")))
    assert r.status_code == 413
    assert "did not finish" in r.json()["message"]


def test_conwip_cap():
    body = small(example("penny_fab"))
    body["source"]["wip"] = service.MAX_CONWIP + 1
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
    sc = [{"name": str(i), "line": base} for i in range(4)]
    # the shipped example compares four ways within the budget
    assert (
        sum(service.estimated_visits(Line.model_validate(base)) for _ in sc)
        <= service.COMPARE_MAX_VISITS
    )
    base["run"]["horizon"] *= 2  # each still fits a single run, four together do not
    assert service.estimated_visits(Line.model_validate(base)) <= service.MAX_VISITS
    r = client.post("/api/compare", json={"scenarios": sc})
    assert r.status_code == 413, r.text
    msg = r.json()["message"]
    assert msg.startswith("These 4 scenarios need about"), msg
    assert "use at most 22 replications" in msg, msg


def test_compare_hint_fits_every_scenario():
    base = example("four_station")
    big = json.loads(json.dumps(base))
    big["stations"][1]["machines"] = 2  # +1 welder: more visits per replication
    for line in (base, big):
        line["run"]["replications"] = 72
    body = {"scenarios": [{"name": "a", "line": base}, {"name": "b", "line": big}]}
    r = client.post("/api/compare", json=body)
    assert r.status_code == 413, r.text
    msg = r.json()["message"]
    assert "Scenario 'b' needs about" in msg, msg
    n = int(msg.split("use at most ")[1].split(" ")[0])
    for line in (base, big):
        line["run"]["replications"] = n
    assert client.post("/api/compare", json=body).status_code == 200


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


# --- reviewer repros: runs that used to dodge the budget ----------------------

ON_OFF = {"periods": [{"minutes": 1}, {"minutes": 1, "working": False}]}


def test_calendar_cycles_capped():
    line = {
        "source": {"type": "arrivals", "interarrival": {"type": "deterministic", "value": 1e9}},
        "stations": [{"id": "a", "process_time": {"type": "deterministic", "value": 1}}],
        "calendar": ON_OFF,
        "run": {"horizon": 1e8, "replications": 1},
    }
    r = client.post("/api/simulate", json=line)
    assert r.status_code == 413 and "calendar" in r.json()["message"]


def test_shift_changes_count_toward_budget():
    line = {
        "stations": [
            {"id": f"s{i}", "process_time": {"type": "deterministic", "value": 1e6}, "machines": 10}
            for i in range(50)
        ],
        "calendar": ON_OFF,
        "run": {"horizon": 20000, "warmup": 0, "replications": 1},
    }
    r = client.post("/api/simulate", json=line)
    assert r.status_code == 413


def test_total_machines_capped():
    line = {
        "stations": [
            {"id": f"s{i}", "process_time": {"type": "exponential", "mean": 1}, "machines": 50}
            for i in range(50)
        ],
        "run": {"horizon": 1, "warmup": 0, "replications": 1},
    }
    r = client.post("/api/simulate", json=line)
    assert r.status_code == 413 and "machines" in r.json()["message"]


def test_fast_first_station_counted():
    line = {
        "stations": [
            {"id": "a", "process_time": {"type": "deterministic", "value": 0.0001}},
            {"id": "b", "process_time": {"type": "deterministic", "value": 1e6}},
        ],
        "run": {"horizon": 1e6, "warmup": 0, "replications": 1},
    }
    r = client.post("/api/simulate", json=line)
    assert r.status_code == 413 and "too large" in r.json()["message"]


def test_wip_cap_stops_pile_up(monkeypatch):
    monkeypatch.setattr(service, "MAX_WIP", 500)
    line = {
        "source": {"type": "arrivals", "interarrival": {"type": "exponential", "mean": 1}},
        "stations": [{"id": "a", "process_time": {"type": "exponential", "mean": 2}}],
        "run": {"horizon": 20000, "warmup": 0, "replications": 2},
    }
    r = client.post("/api/simulate", json=line)
    assert r.status_code == 413 and "piled up" in r.json()["message"]


def test_guarded_run_matches_unguarded():
    from openline.engine import Limits, simulate_once

    line = Line.model_validate(example("shifts_breakdowns_scrap"))
    a = simulate_once(line, 3)
    b = simulate_once(line, 3, limits=Limits(cpu_deadline=1e12, max_wip=10**9, every=7))
    assert a == b


@pytest.mark.parametrize("literal", ["Infinity", "NaN", "-Infinity"])
def test_non_finite_numbers_rejected(literal):
    body = json.dumps(small(example("four_station")))
    bad = body.replace('"mean": 4.0', f'"mean": {literal}', 1)
    assert bad != body
    r = client.post("/api/simulate", content=bad, headers={"content-type": "application/json"})
    assert r.status_code == 422, r.text
    assert r.json()["errors"][0]["field"] == "stations.0.process_time.mean"


def test_uniform_infinite_high_rejected():
    body = json.dumps(small(example("four_station")))
    body = body.replace(
        '{"type": "exponential", "mean": 4.0}', '{"type": "uniform", "low": 1, "high": Infinity}'
    )
    r = client.post("/api/simulate", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 422, r.text


def test_error_formats():
    r = client.post(
        "/api/simulate", content=b'{"a": ', headers={"content-type": "application/json"}
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["field"] == "body"
    assert "not valid JSON" in r.json()["message"]
    assert client.get("/api/nope").json()["error"] == "not_found"
    assert client.post("/api/health").json()["error"] == "method_not_allowed"
    body = small(example("four_station"))
    body["stations"][1]["id"] = "cut"
    m = client.post("/api/simulate", json=body).json()["message"]
    assert not m.startswith("Value error") and "unique" in m
    body = small(example("four_station"))
    body["source"] = {"type": "arrivals", "interarrival": {"type": "exponential", "mean": -1}}
    r = client.post("/api/simulate", json=body).json()
    assert r["errors"][0]["field"] == "source.interarrival.mean"


def test_hint_never_suggests_horizon_below_warmup():
    body = example("four_station")
    body["run"].update(warmup=9000, replications=1000)
    m = client.post("/api/simulate", json=body).json()["message"]
    assert "horizon of at most" not in m
    assert "replications" in m


def test_compare_notes_when_ids_differ():
    base = small(example("four_station"), reps=3)
    renamed = json.loads(json.dumps(base))
    renamed["stations"][1]["id"] = "WELD"
    r = client.post(
        "/api/compare",
        json={"scenarios": [{"name": "a", "line": base}, {"name": "b", "line": renamed}]},
    ).json()
    assert r["scenarios"][1]["notes"] and "'WELD'" in r["scenarios"][1]["notes"][0]


def test_compare_trace_points():
    base = small(example("four_station"))
    body = {"scenarios": [{"name": "a", "line": base}, {"name": "b", "line": base}]}
    plain = client.post("/api/compare", json=body).json()
    assert plain["scenarios"][0]["summary"]["wip_trace"] is None
    got = client.post("/api/compare?trace_points=50", json=body).json()
    for sc in got["scenarios"]:
        assert 2 <= len(sc["summary"]["wip_trace"]) <= 51  # same rule as /api/simulate
