"""Schema behaviour: serialisation, warnings, distributions, event hook."""

import json

import numpy as np
import pytest

from openline import simulate_once
from openline.distributions import Normal
from openline.model import Line


def _line(**kw):
    base = {
        "stations": [
            {"id": "a", "process_time": {"type": "exponential", "mean": 2.0}},
            {"id": "b", "process_time": {"type": "exponential", "mean": 3.0}},
        ],
        "run": {"horizon": 1000, "warmup": 100, "replications": 2},
    }
    base.update(kw)
    return Line.model_validate(base)


def test_round_trip_uses_public_field_names():
    line = _line()
    dumped = line.model_dump(mode="json")
    assert dumped["stations"][0]["process_time"] == {"type": "exponential", "mean": 2.0}
    assert Line.model_validate(json.loads(line.model_dump_json())) == line


def test_unstable_saturated_line_warns():
    # b is slower than a and has an unlimited buffer: WIP grows forever.
    w = _line().warnings()
    assert len(w) == 1 and "'b' is unstable" in w[0]


def test_finite_buffer_or_conwip_is_stable():
    stations = _line().model_dump()["stations"]
    stations[1]["buffer"] = 3
    assert _line(stations=stations).warnings() == []
    assert _line(source={"type": "conwip", "wip": 3}).warnings() == []


def test_arrivals_above_capacity_warn():
    src = {"type": "arrivals", "interarrival": {"type": "exponential", "mean": 2.5}}
    w = _line(source=src).warnings()
    assert any("'b' is unstable" in x for x in w)
    assert not any("'a'" in x for x in w)


def test_saturated_first_buffer_ignored_warning():
    stations = _line().model_dump()["stations"]
    stations[0]["buffer"] = 4
    stations[1]["buffer"] = 4
    assert any("ignored" in x for x in _line(stations=stations).warnings())


def test_truncated_normal_mean_and_one_draw_per_sample():
    d = Normal(mean=5.0, sd=1.0)
    rng = np.random.default_rng(1)
    xs = [d.sample(rng) for _ in range(50000)]
    assert np.mean(xs) == pytest.approx(5.0, rel=0.01)
    assert np.std(xs) == pytest.approx(1.0, rel=0.03)
    # exactly one uniform per sample keeps streams aligned (common random numbers)
    a, b = np.random.default_rng(7), np.random.default_rng(7)
    d.sample(a)
    b.random()
    assert a.random() == b.random()


def test_event_hook_sees_every_job_event():
    line = _line(
        stations=[{"id": "a", "process_time": {"type": "deterministic", "value": 1}}],
        run={"horizon": 10.5, "warmup": 0, "replications": 1},
    )
    events = []
    r = simulate_once(line, hook=lambda t, e, j, s: events.append((t, e, j, s)))
    kinds = [e for _, e, _, _ in events]
    assert kinds.count("depart") == r.departed == 10
    assert events[0] == (0.0, "release", 1, "a")
