"""Run replications and summarise them with 95% confidence intervals."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import asdict

import numpy as np
from pydantic import BaseModel

from .analytic import kingman_line
from .engine import ReplicationResult, simulate_once
from .model import Line

# Two-sided 95% Student-t critical values, t_{0.975, df}. Kept as a table so the
# engine has no SciPy dependency (smaller serverless bundle, Pyodide-friendly).
_T975 = {
    1: 12.706,
    2: 4.303,
    3: 3.182,
    4: 2.776,
    5: 2.571,
    6: 2.447,
    7: 2.365,
    8: 2.306,
    9: 2.262,
    10: 2.228,
    11: 2.201,
    12: 2.179,
    13: 2.160,
    14: 2.145,
    15: 2.131,
    16: 2.120,
    17: 2.110,
    18: 2.101,
    19: 2.093,
    20: 2.086,
    21: 2.080,
    22: 2.074,
    23: 2.069,
    24: 2.064,
    25: 2.060,
    26: 2.056,
    27: 2.052,
    28: 2.048,
    29: 2.045,
    30: 2.042,
    40: 2.021,
    60: 2.000,
    120: 1.980,
}


def t975(df: int) -> float:
    if df < 1:
        return math.nan
    if df in _T975:
        return _T975[df]
    if df > 120:
        return 1.960
    keys = sorted(_T975)
    lo = max(k for k in keys if k < df)
    hi = min(k for k in keys if k > df)
    # interpolate linearly in 1/df, which is close to exact for t quantiles
    w = (1 / df - 1 / hi) / (1 / lo - 1 / hi)
    return _T975[hi] + w * (_T975[lo] - _T975[hi])


class Estimate(BaseModel):
    mean: float
    half_width: float  # 95% CI half-width; NaN with one replication
    sd: float
    n: int

    @property
    def low(self) -> float:
        return self.mean - self.half_width

    @property
    def high(self) -> float:
        return self.mean + self.half_width

    def contains(self, x: float) -> bool:
        return self.low <= x <= self.high


def estimate(values) -> Estimate:
    a = np.asarray([v for v in values if not math.isnan(v)], dtype=float)
    n = len(a)
    if n == 0:
        return Estimate(mean=math.nan, half_width=math.nan, sd=math.nan, n=0)
    m = float(a.mean())
    if n == 1:
        return Estimate(mean=m, half_width=math.nan, sd=math.nan, n=1)
    sd = float(a.std(ddof=1))
    return Estimate(mean=m, half_width=t975(n - 1) * sd / math.sqrt(n), sd=sd, n=n)


class StationSummary(BaseModel):
    id: str
    name: str
    machines: int
    capacity_per_hour: float
    utilisation: Estimate
    blocked: Estimate
    starved: Estimate
    avg_queue: Estimate
    avg_wip: Estimate
    avg_wait: Estimate
    avg_time_in_station: Estimate
    throughput_per_hour: Estimate
    sole_bottleneck: Estimate  # share of time this station alone limited the line
    shifting_bottleneck: Estimate  # share of time it shared the role during a hand-over
    bottleneck_share: float  # share of replications where this station was the main bottleneck
    predicted_wait: float | None = None  # Kingman/VUT queue time (min), open lines only


class Summary(BaseModel):
    line: str
    replications: int
    window_minutes: float
    throughput_per_hour: Estimate
    avg_wip: Estimate
    avg_cycle_time: Estimate
    loss_probability: Estimate
    bottleneck: str
    bottleneck_share: float
    stations: list[StationSummary]
    warnings: list[str] = []
    wip_trace: list[tuple[float, int]] | None = None


def _empirical_warnings(line: Line, reps: list[ReplicationResult]) -> list[str]:
    out = []
    growing = sum(r.wip_growing for r in reps)
    if growing * 2 >= len(reps):
        first = float(np.mean([r.wip_first_half for r in reps]))
        second = float(np.mean([r.wip_second_half for r in reps]))
        worst = max(
            range(len(line.stations)),
            key=lambda i: float(np.mean([r.stations[i].avg_queue for r in reps])),
        )
        out.append(
            f"WIP kept growing during the run (average {first:.1f} in the first half, "
            f"{second:.1f} in the second), so the line never settled and the results depend on "
            f"run length. The longest queue is in front of '{line.stations[worst].id}'. "
            "Blocking from small buffers can push a station past its capacity even when the "
            "nominal rates look fine."
        )
    return out


def run(line: Line, *, trace_points: int = 0) -> tuple[Summary, list[ReplicationResult]]:
    """Run all replications of ``line`` and summarise them."""
    reps = [
        simulate_once(line, r, trace=(r == 0 and trace_points > 0))
        for r in range(line.run.replications)
    ]
    return summarise(line, reps, trace_points=trace_points), reps


def summarise(line: Line, reps: list[ReplicationResult], *, trace_points: int = 0) -> Summary:
    n = len(reps)
    caps = line.capacity_per_hour()
    bn_counts = Counter(r.bottleneck for r in reps)
    predicted = kingman_line(line)
    stations = []
    for i, s in enumerate(line.stations):
        per = [asdict(r.stations[i]) for r in reps]
        stations.append(
            StationSummary(
                id=s.id,
                name=s.label,
                machines=s.machines,
                capacity_per_hour=caps[i],
                bottleneck_share=bn_counts.get(i, 0) / n,
                predicted_wait=predicted[i] if predicted else None,
                **{
                    k: estimate(p[k] for p in per)
                    for k in (
                        "utilisation",
                        "blocked",
                        "starved",
                        "avg_queue",
                        "avg_wip",
                        "avg_wait",
                        "avg_time_in_station",
                        "sole_bottleneck",
                        "shifting_bottleneck",
                        "throughput_per_hour",
                    )
                },
            )
        )
    bn_index, bn_n = bn_counts.most_common(1)[0]
    trace = reps[0].wip_trace
    if trace and trace_points and len(trace) > trace_points:
        step = len(trace) / trace_points
        trace = [trace[int(k * step)] for k in range(trace_points)] + [trace[-1]]
    return Summary(
        line=line.name,
        replications=n,
        window_minutes=line.run.horizon - line.run.warmup,
        throughput_per_hour=estimate(r.throughput_per_hour for r in reps),
        avg_wip=estimate(r.avg_wip for r in reps),
        avg_cycle_time=estimate(r.avg_cycle_time for r in reps),
        loss_probability=estimate(r.loss_probability for r in reps),
        bottleneck=line.stations[bn_index].id,
        bottleneck_share=bn_n / n,
        stations=stations,
        warnings=line.warnings() + _empirical_warnings(line, reps),
        wip_trace=trace if trace_points else None,
    )
