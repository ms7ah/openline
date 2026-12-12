"""Run replications and summarise them with 95% confidence intervals."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import asdict

import numpy as np
from pydantic import BaseModel

from .analytic import kingman_line
from .engine import ReplicationResult, simulate_once
from .model import ArrivalSource, Line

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
    down: Estimate
    off_shift: Estimate
    availability: Estimate
    performance: Estimate
    quality: Estimate
    oee: Estimate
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
    scrap_rate: Estimate  # scrapped / (scrapped + good) in the window
    bottleneck: str | None  # None when no job completed
    bottleneck_share: float
    stations: list[StationSummary]
    warnings: list[str] = []
    wip_trace: list[tuple[float, int]] | None = None


def _empirical_warnings(line: Line, reps: list[ReplicationResult]) -> list[str]:
    """Warnings that need the simulation output.

    WIP drift: for each replication take (average WIP in the second half of the
    window) - (first half). If the 95% interval of that difference lies wholly
    above zero and the rise is large, the line did not reach steady state.
    A rise of more than the first-half level itself points to an unstable
    line; a smaller one means the run is too short for this line.
    """
    out: list[str] = []
    if sum(r.departed for r in reps) == 0:
        out.append(
            "No job left the line during the run, so throughput, cycle time and the "
            "bottleneck cannot be measured. Make the run longer."
        )
        return out
    if len(reps) < 3:
        return out
    first = np.array([r.wip_first_half for r in reps])
    second = np.array([r.wip_second_half for r in reps])
    rise = estimate(second - first)
    level = float(first.mean())
    if rise.low > 0 and rise.mean > 0.10 * level + 1:
        worst = max(
            range(len(line.stations)),
            key=lambda i: float(np.mean([r.stations[i].avg_queue for r in reps])),
        )
        where = f"The longest queue is in front of '{line.stations[worst].label}'."
        if rise.mean > level:
            msg = (
                f"WIP kept growing through the run (average {level:.1f} in the first half, "
                f"{second.mean():.1f} in the second): the line looks unstable, so results "
                f"depend on run length. {where}"
            )
            if any(s.buffer is not None for s in line.stations):
                msg += (
                    " Blocking from small buffers can push a station past its capacity even "
                    "when the nominal rates look fine."
                )
        else:
            msg = (
                f"WIP was still rising at the end of the run (average {level:.1f} in the first "
                f"half, {second.mean():.1f} in the second), so the line had not settled and "
                f"WIP and cycle time are likely underestimated. Run longer or use a longer "
                f"warm-up. {where}"
            )
        out.append(msg)
    if not out:
        out += _relaxation_warnings(line, reps)
    return out


def _relaxation_warnings(line: Line, reps: list[ReplicationResult]) -> list[str]:
    """Warn when the run is short compared with how long a busy queue takes to settle.

    For an M/M/1-like queue the relaxation time is about te / (1 - sqrt(u))^2
    (Morse, 1955; Whitt). Simulations started empty need a window of many
    relaxation times, or the queue never fills up and WIP and cycle time come
    out too low, with confidence intervals that look tight but miss. Applied to
    stations with an unlimited buffer in front; finite buffers bound the queue.
    """
    if not isinstance(line.source, ArrivalSource):
        return []
    window = line.run.horizon - line.run.warmup
    worst = None
    for i, s in enumerate(line.stations):
        if s.buffer is not None:
            continue
        u = float(np.mean([r.stations[i].utilisation for r in reps]))
        if u <= 0 or u >= 1:
            continue
        relax = (s.process_time.mean / s.machines) / (1 - math.sqrt(u)) ** 2
        if 10 * relax > window and (worst is None or relax > worst[1]):
            worst = (s.label, relax, u)
    if worst is None:
        return []
    sid, relax, u = worst
    return [
        (
            f"Station '{sid}' runs at {u:.0%} utilisation. Its queue needs about {relax:,.0f} min "
            f"to settle, but the run collects statistics for only {window:,.0f} min, so WIP, "
            "waiting and cycle time are probably underestimated and their confidence intervals "
            f"too optimistic. Run for at least {10 * relax:,.0f} min after warm-up."
        )
    ]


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
                oee=estimate(r.stations[i].oee for r in reps),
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
                        "down",
                        "off_shift",
                        "availability",
                        "performance",
                        "quality",
                        "throughput_per_hour",
                    )
                },
            )
        )
    bn_index, bn_n = bn_counts.most_common(1)[0]
    nothing_done = sum(r.departed for r in reps) == 0 or all(
        st.sole_bottleneck + st.shifting_bottleneck == 0 for r in reps for st in r.stations
    )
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
        scrap_rate=estimate(
            r.scrapped_in_window / (r.scrapped_in_window + r.departed_in_window)
            if r.scrapped_in_window + r.departed_in_window
            else math.nan
            for r in reps
        ),
        bottleneck=None if nothing_done else line.stations[bn_index].id,
        bottleneck_share=0.0 if nothing_done else bn_n / n,
        stations=stations,
        warnings=line.warnings() + _empirical_warnings(line, reps),
        wip_trace=trace if trace_points else None,
    )
