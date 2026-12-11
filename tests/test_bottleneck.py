"""Active-period bottleneck method."""

import numpy as np
import pytest

from openline import run, simulate_once
from openline.bottleneck import active_period_shares


def test_hand_worked_example():
    # Station A active 0-6, B active 4-10, window 0-10.
    # 0-4: only A -> A (its period, 6, is the longest covering)
    # 4-6: both cover, equal length 6 -> tie -> A (lower tie-break)
    # 6-10: B. Hand-over A->B: overlap 4-6 is shifting for both.
    sole, shift = active_period_shares([[(0, 6)], [(4, 10)]], 0, 10, tie_break=[1, 2])
    assert sole == pytest.approx([0.4, 0.4])
    assert shift == pytest.approx([0.2, 0.2])


def test_longest_period_wins():
    # B's long period dominates A's short ones, so A is never the bottleneck.
    sole, shift = active_period_shares([[(1, 2), (5, 6)], [(0, 10)]], 0, 10)
    assert sole == pytest.approx([0.0, 1.0])
    assert shift == pytest.approx([0.0, 0.0])


def test_window_clipping_and_empty():
    assert active_period_shares([[]], 0, 10) == ([0.0], [0.0])
    sole, _ = active_period_shares([[(-5, 5)]], 0, 10)
    assert sole == pytest.approx([0.5])


def test_clear_bottleneck_is_sole(line_factory):
    exp = lambda m: {"type": "exponential", "mean": m}
    line = line_factory([exp(2), exp(4), exp(2)], buffers=[None, 3, 3])
    s, _ = run(line)
    st = {x.id: x for x in s.stations}
    assert s.bottleneck == "s2"
    assert st["s2"].sole_bottleneck.mean > 0.6
    assert s.bottleneck_share == 1.0


def test_balanced_line_shows_shared_bottleneck(line_factory):
    # Three identical stations: no single bottleneck, every station takes a share.
    exp = {"type": "exponential", "mean": 3.0}
    line = line_factory([exp, exp, exp], buffers=[None, 2, 2])
    s, _ = run(line)
    shares = [x.sole_bottleneck.mean + x.shifting_bottleneck.mean for x in s.stations]
    assert min(shares) > 0.15
    # and no station dominates the way a true bottleneck does
    assert max(x.sole_bottleneck.mean for x in s.stations) < 0.6


def test_variable_upstream_station_is_detected(line_factory):
    # Reviewer case: a highly variable station (a) feeding a slightly slower,
    # deterministic one (b). Utilisation alone points only at b; the
    # active-period method shows a limits the line a meaningful share of time.
    line = line_factory(
        [{"type": "lognormal", "mean": 0.95, "sd": 3.0}, 1.0],
        buffers=[None, 2],
        run={"horizon": 20000, "warmup": 500, "replications": 5},
    )
    s, _ = run(line)
    a, b = s.stations
    assert a.sole_bottleneck.mean + a.shifting_bottleneck.mean > 0.2
    assert b.sole_bottleneck.mean + b.shifting_bottleneck.mean > 0.2


def test_shares_bounded():
    from openline.model import Line

    line = Line.model_validate(
        {
            "stations": [
                {"id": "a", "process_time": {"type": "exponential", "mean": 1}},
                {"id": "b", "process_time": {"type": "exponential", "mean": 1.1}, "buffer": 1},
            ],
            "run": {"horizon": 3000, "warmup": 100, "replications": 1},
        }
    )
    r = simulate_once(line)
    total = sum(x.sole_bottleneck + x.shifting_bottleneck / 2 for x in r.stations)
    assert 0 < total <= 1 + 1e-9
    assert np.isfinite(total)
