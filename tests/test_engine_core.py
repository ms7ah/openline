"""M1 engine checks: exact deterministic behaviour, conservation, reproducibility."""

import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from openline import run, simulate_once
from openline.cli import main
from openline.model import Line

EXAMPLES = Path(__file__).resolve().parents[1] / "src" / "openline" / "examples"


def test_deterministic_saturated_line_runs_at_bottleneck_rate(line_factory):
    # V1: TH = 1 / max(t_i) = 1/5 per min = 12/h; bottleneck = s2.
    line = line_factory([2, 5, 3, 4], run={"horizon": 6200, "warmup": 200, "replications": 1})
    r = simulate_once(line)
    assert r.throughput_per_hour == pytest.approx(12.0, abs=60 / 6000)  # +-1 job
    assert line.stations[r.bottleneck].id == "s2"
    assert r.stations[1].utilisation == pytest.approx(1.0)
    # s1 also runs flat out (unlimited buffer behind it): the tie-break must still pick s2
    assert r.stations[0].utilisation == pytest.approx(1.0)
    assert r.stations[2].utilisation == pytest.approx(3 / 5, abs=1e-3)


def test_deterministic_line_with_zero_buffers_blocks_fast_upstream(line_factory):
    line = line_factory(
        [2, 5, 3, 4],
        buffers=[None, 0, 0, 0],
        run={"horizon": 6200, "warmup": 200, "replications": 1},
    )
    r = simulate_once(line)
    assert r.throughput_per_hour == pytest.approx(12.0, abs=60 / 6000)
    assert line.stations[r.bottleneck].id == "s2"
    assert r.stations[0].utilisation == pytest.approx(2 / 5, abs=1e-3)
    assert r.stations[0].blocked == pytest.approx(3 / 5, abs=1e-3)


def test_deterministic_arrivals_give_raw_process_time_cycle_time(line_factory):
    # Arrivals every 6 min, slower than every station: nobody waits, CT = sum(t_i) = 14.
    line = line_factory(
        [2, 5, 3, 4],
        source={"type": "arrivals", "interarrival": {"type": "deterministic", "value": 6}},
        run={"horizon": 6000, "warmup": 600, "replications": 1},
    )
    r = simulate_once(line)
    assert r.avg_cycle_time == pytest.approx(14.0)
    assert r.throughput_per_hour == pytest.approx(10.0, abs=60 / 5400)
    assert all(s.avg_wait == 0 for s in r.stations)
    # Little's law exactly: WIP = TH * CT = (1/6) * 14
    assert r.avg_wip == pytest.approx(14 / 6, rel=1e-2)


def test_zero_buffer_blocks_upstream(line_factory):
    # s1 (1 min) feeds s2 (4 min) with no buffer: s1 is blocked 3 of every 4 minutes.
    line = line_factory(
        [1, 4], buffers=[None, 0], run={"horizon": 4100, "warmup": 100, "replications": 1}
    )
    r = simulate_once(line)
    assert r.throughput_per_hour == pytest.approx(15.0, abs=0.1)
    assert r.stations[0].blocked == pytest.approx(0.75, abs=1e-3)
    assert r.stations[0].utilisation == pytest.approx(0.25, abs=1e-3)
    assert r.avg_wip == pytest.approx(2.0, abs=1e-2)  # one job on each machine


def test_parallel_machines_add_capacity(line_factory):
    line = line_factory([6], machines=[3], run={"horizon": 6100, "warmup": 100, "replications": 1})
    r = simulate_once(line)
    assert r.throughput_per_hour == pytest.approx(30.0, abs=0.1)


def test_conwip_holds_wip_constant(line_factory):
    line = line_factory([2, 2, 2], source={"type": "conwip", "wip": 4})
    r = simulate_once(line)
    assert r.avg_wip == pytest.approx(4.0)
    assert r.wip_at_end == 4


@pytest.mark.parametrize(
    "source",
    [
        {"type": "saturated"},
        {"type": "conwip", "wip": 5},
        {"type": "arrivals", "interarrival": {"type": "exponential", "mean": 3.0}},
    ],
)
def test_conservation(line_factory, source):
    # V10: everything released either left or is still inside.
    exp = {"type": "exponential", "mean": 2.5}
    line = line_factory([exp, exp, exp], source=source, buffers=[2, 1, 0])
    for rep in range(3):
        r = simulate_once(line, rep)
        assert r.released == r.departed + r.wip_at_end
        assert r.wip_at_end >= 0


def test_finite_first_buffer_loses_arrivals(line_factory):
    line = line_factory(
        [{"type": "exponential", "mean": 1.0}],
        buffers=[1],
        source={"type": "arrivals", "interarrival": {"type": "exponential", "mean": 1.0}},
    )
    r = simulate_once(line)
    assert r.lost > 0
    assert r.avg_wip <= 2.0


def test_same_seed_same_result_and_different_seed_differs(line_factory):
    # V9
    exp = {"type": "exponential", "mean": 3.0}
    line = line_factory([exp, exp], buffers=[None, 2])
    a, _ = run(line)
    b, _ = run(line)
    assert a.model_dump_json() == b.model_dump_json()
    other = line.model_copy(update={"run": line.run.model_copy(update={"seed": 999})})
    c, _ = run(other)
    assert c.throughput_per_hour.mean != a.throughput_per_hour.mean


def test_common_random_numbers_keyed_by_station_id(line_factory):
    # Adding a station must not change the random draws of the others.
    exp = {"type": "exponential", "mean": 3.0}
    base = line_factory([exp])
    longer = line_factory([exp, 0.1])
    assert simulate_once(base).stations[0].utilisation == pytest.approx(
        simulate_once(longer).stations[0].utilisation, abs=0.02
    )


def test_littles_law_holds_on_random_line(line_factory):
    # V5 (sanity version; M2 has the full check)
    line = line_factory(
        [{"type": "exponential", "mean": 2.0}, {"type": "lognormal", "mean": 2.5, "sd": 1.5}],
        source={"type": "arrivals", "interarrival": {"type": "exponential", "mean": 3.0}},
        run={"horizon": 50000, "warmup": 1000, "replications": 1},
    )
    r = simulate_once(line)
    assert r.avg_wip == pytest.approx(r.throughput_per_hour / 60 * r.avg_cycle_time, rel=0.02)


def test_mm1_sanity(line_factory):
    # rho = 0.5: W = 1/(mu - lambda) = 2 min, L = 1. Full check with CIs is in M2.
    line = line_factory(
        [{"type": "exponential", "mean": 1.0}],
        source={"type": "arrivals", "interarrival": {"type": "exponential", "mean": 2.0}},
        run={"horizon": 20000, "warmup": 500, "replications": 10},
    )
    s, _ = run(line)
    assert s.avg_cycle_time.contains(2.0) or math.isclose(s.avg_cycle_time.mean, 2.0, rel_tol=0.03)
    assert s.avg_wip.mean == pytest.approx(1.0, rel=0.05)


def test_utilisation_categories_sum_to_one():
    line = Line.model_validate(json.loads((EXAMPLES / "four_station.json").read_text()))
    line = line.model_copy(update={"run": line.run.model_copy(update={"replications": 2})})
    s, _ = run(line)
    for st in s.stations:
        total = st.utilisation.mean + st.blocked.mean + st.starved.mean
        assert total == pytest.approx(1.0, abs=1e-9)
    assert s.bottleneck == "weld"


@pytest.mark.parametrize(
    "bad",
    [
        {"stations": []},
        {"stations": [{"id": "a", "process_time": {"type": "deterministic", "value": 1}}] * 2},
        {"stations": [{"id": "a", "process_time": {"type": "normal", "mean": 1, "sd": 5}}]},
        {
            "stations": [{"id": "a", "process_time": {"type": "deterministic", "value": 1}}],
            "run": {"horizon": 10, "warmup": 20},
        },
        {
            "stations": [
                {"id": "a", "process_time": {"type": "deterministic", "value": 1}, "speed": 2}
            ]
        },
    ],
)
def test_invalid_lines_rejected(bad):
    with pytest.raises(ValidationError):
        Line.model_validate(bad)


def test_cli_text_and_json(capsys):
    assert main(["run", str(EXAMPLES / "four_station.json"), "-n", "2"]) == 0
    assert "Bottleneck" in capsys.readouterr().out
    assert main(["run", str(EXAMPLES / "four_station.json"), "-n", "2", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["replications"] == 2 and data["wip_trace"]


def test_cli_rejects_bad_file(tmp_path, capsys):
    f = tmp_path / "bad.json"
    f.write_text('{"stations": []}')
    assert main(["run", str(f)]) == 2


def test_mm1k_loss_probability(line_factory):
    # M/M/1/K with rho = 1 and K = 3 (buffer 2 + 1 machine): P(loss) = 1/(K+1) = 0.25
    line = line_factory(
        [{"type": "exponential", "mean": 1.0}],
        buffers=[2],
        source={"type": "arrivals", "interarrival": {"type": "exponential", "mean": 1.0}},
        run={"horizon": 20000, "warmup": 200, "replications": 10},
    )
    s, _ = run(line)
    assert s.loss_probability.mean == pytest.approx(0.25, abs=0.01)
