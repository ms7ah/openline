"""The in-browser entry point answers exactly like the HTTP API."""

import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from openline import api, browser
from openline.service import examples_list

client = TestClient(api.app)
EXAMPLES = {e["id"]: e["line"] for e in examples_list()}


def small(name: str) -> dict:
    line = json.loads(json.dumps(EXAMPLES[name]))
    line["run"].update(replications=3, horizon=3000, warmup=300)
    return line


def both(action: str, body: dict) -> tuple[int, dict]:
    status, text = browser.call(action, json.dumps(body), 50)
    got = json.loads(text)
    r = client.post(f"/api/{action}?trace_points=50", json=body)
    want = r.json()
    got.pop("elapsed_s", None), want.pop("elapsed_s", None)
    assert (status, got) == (r.status_code, want)
    return status, got


@pytest.mark.parametrize("name", EXAMPLES)
def test_simulate_same_as_api(name):
    assert both("simulate", small(name))[0] == 200


def test_compare_same_as_api():
    a, b = small("four_station"), small("four_station")
    b["stations"][1]["machines"] = 2
    status, res = both(
        "compare", {"scenarios": [{"name": "a", "line": a}, {"name": "b", "line": b}]}
    )
    assert status == 200 and res["scenarios"][1]["vs_baseline"]


def test_errors_same_as_api():
    bad = small("four_station")
    bad["stations"][1]["process_time"]["mean"] = -1
    status, res = both("simulate", bad)
    assert status == 422 and res["errors"][0]["field"] == "stations.1.process_time.mean"
    good = small("four_station")
    status, res = both(
        "compare", {"scenarios": [{"name": "a", "line": good}, {"name": "b", "line": bad}]}
    )
    assert res["errors"][0]["field"] == "scenarios.1.line.stations.1.process_time.mean"
    big = small("four_station")
    big["run"]["horizon"] = 1e7
    assert both("simulate", big)[0] == 413


def test_does_not_need_fastapi():
    code = "import sys; sys.modules['fastapi'] = None; import openline.browser"
    subprocess.run([sys.executable, "-c", code], check=True)
