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


def test_growing_wip_is_flagged_even_when_nominal_rates_look_fine():
    # Arrivals every 1.0 min; both stations nominally faster, but the variable
    # second station with a 1-place buffer blocks the first often enough to make
    # its effective capacity drop below the arrival rate.
    from openline import run

    line = Line.model_validate(
        {
            "source": {"type": "arrivals", "interarrival": {"type": "exponential", "mean": 1.0}},
            "stations": [
                {"id": "a", "process_time": {"type": "exponential", "mean": 0.7}},
                {
                    "id": "b",
                    "process_time": {"type": "lognormal", "mean": 0.8, "sd": 2.0},
                    "buffer": 1,
                },
            ],
            "run": {"horizon": 30000, "warmup": 500, "replications": 3},
        }
    )
    assert line.warnings() == []  # the static check cannot see it
    s, _ = run(line)
    assert any("WIP kept growing" in w and "'a'" in w for w in s.warnings)


def test_stable_line_has_no_growth_warning():
    from openline import run

    s, _ = run(
        _line(source={"type": "arrivals", "interarrival": {"type": "exponential", "mean": 4.0}})
    )
    assert s.warnings == []
    assert all(st.predicted_wait is not None for st in s.stations)


@pytest.mark.parametrize(
    "data",
    [
        {
            "source": {"type": "arrivals", "interarrival": {"type": "deterministic", "value": 0}},
            "stations": [{"id": "a", "process_time": {"type": "exponential", "mean": 1}}],
        },
        {"stations": [{"id": "a", "process_time": {"type": "deterministic", "value": 0}}]},
        {
            "source": {"type": "conwip", "wip": 3},
            "stations": [{"id": "a", "process_time": {"type": "uniform", "low": 0, "high": 0}}],
        },
    ],
)
def test_zero_time_loops_are_rejected_instead_of_hanging(data):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Line.model_validate(data)


def test_zero_time_station_is_fine_when_something_else_takes_time():
    from openline import run

    line = Line.model_validate(
        {
            "stations": [
                {"id": "a", "process_time": {"type": "deterministic", "value": 1}},
                {"id": "b", "process_time": {"type": "deterministic", "value": 0}},
            ],
            "run": {"horizon": 100, "warmup": 10, "replications": 1},
        }
    )
    s, _ = run(line)
    assert s.throughput_per_hour.mean == pytest.approx(60)


def test_nothing_completed_is_reported_not_guessed():
    from openline import run
    from openline.cli import render

    line = _line(run={"horizon": 0.5, "warmup": 0.1, "replications": 2})
    s, _ = run(line)
    assert s.bottleneck is None
    assert any("No job left the line" in w for w in s.warnings)
    assert "none (no job completed)" in render(s)


def test_short_run_at_high_utilisation_warns():
    from openline import run

    src = {"type": "arrivals", "interarrival": {"type": "exponential", "mean": 1 / 0.95}}
    line = Line.model_validate(
        {
            "source": src,
            "stations": [{"id": "a", "process_time": {"type": "exponential", "mean": 1.0}}],
            "run": {"horizon": 2050, "warmup": 50, "replications": 10},
        }
    )
    s, _ = run(line)
    assert any("needs about" in w and "'a'" in w for w in s.warnings)
