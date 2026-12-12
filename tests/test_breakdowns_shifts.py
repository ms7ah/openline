"""M3: breakdowns, shift calendars, scrap and OEE."""

import pytest
from pydantic import ValidationError

from openline import run, simulate_once
from openline.model import Calendar, Line


def _line(stations, **kw):
    data = {"stations": stations, "run": {"horizon": 14400, "warmup": 1440, "replications": 3}}
    data.update(kw)
    return Line.model_validate(data)


DET1 = {"type": "deterministic", "value": 1.0}
CAL_8H = {"periods": [{"minutes": 480}, {"minutes": 960, "working": False}]}


def test_mtbf_shorthand_becomes_exponential():
    line = _line([{"id": "a", "process_time": DET1, "failures": {"mtbf": 90, "mttr": 10}}])
    f = line.stations[0].failures
    assert f.ttf.type == "exponential" and f.ttf.mean == 90
    assert f.availability == pytest.approx(0.9)
    assert line.capacity_per_hour()[0] == pytest.approx(54.0)


@pytest.mark.parametrize(
    "bad",
    [
        {"mtbf": 90},
        {"ttf": {"type": "deterministic", "value": 0}, "ttr": DET1},
    ],
)
def test_bad_failures_rejected(bad):
    with pytest.raises(ValidationError):
        _line([{"id": "a", "process_time": DET1, "failures": bad}])


def test_deterministic_failures_exact():
    # Fails after exactly 9 min of work, repair takes exactly 1 min: A = 0.9,
    # and it is never down while idle (operating-time failures).
    fail = {"ttf": {"type": "deterministic", "value": 9}, "ttr": DET1}
    r = simulate_once(
        _line(
            [{"id": "a", "process_time": DET1, "failures": fail}],
            run={"horizon": 1000, "warmup": 0, "replications": 1},
        )
    )
    assert r.throughput_per_hour == pytest.approx(54.0, abs=0.1)
    assert r.stations[0].down == pytest.approx(0.1, abs=1e-3)
    assert r.stations[0].availability == pytest.approx(0.9, abs=1e-3)


def test_idle_machine_does_not_fail():
    # Fails after every 5 min of *work*; a 1-min job arrives every 10 min. With
    # operating-time failures there is one breakdown per 5 jobs, not one per
    # 5 clock minutes.
    fail = {"ttf": {"type": "deterministic", "value": 5}, "ttr": DET1}
    arr = {"type": "arrivals", "interarrival": {"type": "deterministic", "value": 10}}
    events = []
    simulate_once(
        _line(
            [{"id": "a", "process_time": DET1, "failures": fail}],
            source=arr,
            run={"horizon": 2000, "warmup": 0, "replications": 1},
        ),
        hook=lambda t, e, j, s: events.append(e),
    )
    done = events.count("finish")
    assert done >= 190
    assert events.count("breakdown") in (done // 5, done // 5 + 1)


def test_calendar_functions():
    c = Calendar.model_validate(
        {
            "periods": [
                {"minutes": 240},
                {"minutes": 30, "working": False},
                {"minutes": 210},
                {"minutes": 960, "working": False},
            ]
        }
    )
    assert c.cycle == 1440 and c.working_share == pytest.approx(450 / 1440)
    assert c.is_open(0) and not c.is_open(240) and c.is_open(270) and not c.is_open(480)
    assert c.next_open(500) == 1440 and c.next_open(250) == 270
    assert c.period_end(100) == 240
    assert c.open_minutes(0, 2880) == pytest.approx(900)
    with pytest.raises(ValidationError):
        Calendar.model_validate({"periods": [{"minutes": 10, "working": False}]})


def test_work_pauses_over_the_night_and_resumes():
    # 100-min jobs, 60 min on / 60 min off. Job 1 works 0-60 and 120-160.
    # Job 2 works 160-180, 240-300, 360-380.
    events = []
    line = _line(
        [{"id": "a", "process_time": {"type": "deterministic", "value": 100}}],
        calendar={"periods": [{"minutes": 60}, {"minutes": 60, "working": False}]},
        run={"horizon": 400, "warmup": 0, "replications": 1},
    )
    simulate_once(line, hook=lambda t, e, j, s: events.append((t, e)))
    assert [t for t, e in events if e == "depart"] == [pytest.approx(160), pytest.approx(380)]


def test_off_shift_state_and_oee_with_calendar():
    s, _ = run(
        _line(
            [{"id": "a", "process_time": DET1}],
            calendar=CAL_8H,
            run={"horizon": 1440 * 4, "warmup": 1440, "replications": 1},
        )
    )
    st = s.stations[0]
    assert st.off_shift.mean == pytest.approx(2 / 3)
    assert st.utilisation.mean == pytest.approx(1 / 3)
    assert st.oee.mean == pytest.approx(1.0)
    assert s.throughput_per_hour.mean == pytest.approx(20.0)


def test_scrap_counts_and_quality():
    s, reps = run(
        _line(
            [
                {"id": "a", "process_time": DET1, "scrap": 0.2},
                {"id": "b", "process_time": {"type": "deterministic", "value": 0.5}},
            ]
        )
    )
    assert s.scrap_rate.mean == pytest.approx(0.2, abs=0.02)
    assert s.throughput_per_hour.mean == pytest.approx(48.0, rel=0.03)
    assert s.stations[0].quality.mean == pytest.approx(0.8, abs=0.02)
    assert s.stations[1].quality.mean == 1.0
    for r in reps:
        assert r.released == r.departed + r.scrapped + r.jobs_present_at_end


def test_states_sum_to_one_with_everything_on():
    s, _ = run(
        _line(
            [
                {
                    "id": "a",
                    "process_time": {"type": "exponential", "mean": 1.0},
                    "failures": {"mtbf": 30, "mttr": 4},
                },
                {
                    "id": "b",
                    "process_time": {"type": "exponential", "mean": 1.1},
                    "buffer": 1,
                    "machines": 2,
                    "scrap": 0.05,
                    "failures": {"mtbf": 60, "mttr": 8},
                },
            ],
            calendar={"periods": [{"minutes": 300}, {"minutes": 60, "working": False}]},
        )
    )
    for st in s.stations:
        total = sum(
            getattr(st, k).mean for k in ("utilisation", "blocked", "starved", "down", "off_shift")
        )
        assert total == pytest.approx(1.0, abs=1e-9)
        assert 0 <= st.oee.mean <= 1


def test_bottleneck_shares_are_of_working_time():
    s, _ = run(
        _line(
            [
                {"id": "a", "process_time": DET1},
                {"id": "b", "process_time": {"type": "deterministic", "value": 2}, "buffer": 2},
            ],
            calendar=CAL_8H,
        )
    )
    b = s.stations[1]
    assert b.sole_bottleneck.mean + b.shifting_bottleneck.mean > 0.9


def test_breakdowns_and_shifts_lower_static_capacity_in_warning():
    arr = {"type": "arrivals", "interarrival": {"type": "exponential", "mean": 2.0}}
    # 30/h arrive around the clock; the station does 60/h but only 8 h a day = 20/h.
    w = _line([{"id": "a", "process_time": DET1}], source=arr, calendar=CAL_8H).warnings()
    assert any("'a' is unstable" in x and "off-shift" in x for x in w)


def test_kingman_not_shown_when_it_does_not_apply():
    from openline.analytic import kingman_line

    arr = {"type": "arrivals", "interarrival": {"type": "exponential", "mean": 3.0}}
    exp1 = {"type": "exponential", "mean": 1.0}
    assert kingman_line(_line([{"id": "a", "process_time": exp1}], source=arr)) is not None
    for extra in ({"failures": {"mtbf": 50, "mttr": 5}}, {"scrap": 0.1}):
        st = {"id": "a", "process_time": exp1, **extra}
        assert kingman_line(_line([st], source=arr)) is None
    assert (
        kingman_line(_line([{"id": "a", "process_time": exp1}], source=arr, calendar=CAL_8H))
        is None
    )


def test_big_machine_pool_can_still_be_the_bottleneck():
    # 50 slow machines with failures (27.3/h) feed one fast machine (30/h).
    # Speeding up the pool helps more, so the pool is the constraint.
    line = _line(
        [
            {
                "id": "a",
                "process_time": {"type": "exponential", "mean": 100},
                "machines": 50,
                "failures": {"mtbf": 100, "mttr": 10},
            },
            {"id": "b", "process_time": {"type": "exponential", "mean": 2}, "buffer": 2},
        ],
        run={"horizon": 20000, "warmup": 1000, "replications": 5},
    )
    s, _ = run(line)
    assert s.bottleneck == "a"


def test_performance_never_exceeds_one():
    s, reps = run(
        _line(
            [
                {
                    "id": "a",
                    "process_time": {"type": "lognormal", "mean": 5, "sd": 4},
                    "failures": {"mtbf": 60, "mttr": 6},
                }
            ],
            calendar={"periods": [{"minutes": 450}, {"minutes": 990, "working": False}]},
            run={"horizon": 1440 * 5, "warmup": 1440, "replications": 10},
        )
    )
    assert all(r.stations[0].performance <= 1 + 1e-12 for r in reps)
    assert s.stations[0].availability.mean == pytest.approx(60 / 66, abs=0.03)


def test_repairs_pause_off_shift():
    # Failure after exactly 50 min of work, 30-min repair, 60 min on / 60 off.
    # Breaks at t=50, repairs 50-60, (off 60-120), 120-140: back to work at 140.
    events = []
    fail = {
        "ttf": {"type": "deterministic", "value": 50},
        "ttr": {"type": "deterministic", "value": 30},
    }
    line = _line(
        [{"id": "a", "process_time": {"type": "deterministic", "value": 1000}, "failures": fail}],
        calendar={"periods": [{"minutes": 60}, {"minutes": 60, "working": False}]},
        run={"horizon": 200, "warmup": 0, "replications": 1},
    )
    simulate_once(line, hook=lambda t, e, j, s: events.append((t, e)))
    assert [t for t, e in events if e == "repaired"] == [pytest.approx(140)]


def test_too_fine_calendar_or_failures_rejected():
    with pytest.raises(ValidationError):
        _line(
            [{"id": "a", "process_time": DET1}],
            calendar={"periods": [{"minutes": 1e-10}, {"minutes": 1e-10, "working": False}]},
        )
    with pytest.raises(ValidationError):
        _line(
            [
                {
                    "id": "a",
                    "process_time": DET1,
                    "failures": {"ttf": {"type": "uniform", "low": 0, "high": 1e-6}, "ttr": DET1},
                }
            ]
        )


def test_window_entirely_off_shift_reports_no_bottleneck():
    from openline.cli import render

    line = _line(
        [{"id": "a", "process_time": DET1}],
        calendar=CAL_8H,
        run={"horizon": 1400, "warmup": 600, "replications": 2},
    )
    s, _ = run(line)
    assert s.bottleneck is None
    text = render(s)
    assert "nan" not in text and "n/a" in text
