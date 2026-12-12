"""Validation suite: the simulator against queueing theory.

Each check builds a line, simulates it, and compares the simulated estimate
with an exact or closed-form value from :mod:`openline.analytic`.

Acceptance for stochastic checks: the relative error of the mean is at most 2%
(5% in the quick CI profile) and the exact value lies inside the simulation's
confidence interval at a Bonferroni-corrected level. With about 40 stochastic
checks, plain 95% intervals would leave roughly a 1-in-7 chance of every check
passing even for a perfect engine; the correction holds the chance of any
spurious failure across the whole suite to 5%. The report separately counts
how many exact values fall inside the plain 95% intervals, which should be
about 95% of them. Deterministic checks must match exactly.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass

from . import analytic as A
from .engine import simulate_once
from .model import Line
from .stats import Estimate, run


@dataclass
class Check:
    id: str  # V-number from the spec
    case: str  # human description of the test line
    metric: str
    exact: float
    mean: float
    half_width: float  # 0 for deterministic checks
    reference: str  # where the exact value comes from
    deterministic: bool = False
    tolerance: float | None = None  # if set: pass iff relative error <= tolerance
    widen: float = 1.0  # multiplier on the 95% half-width for the pass test (Bonferroni)

    @property
    def rel_error(self) -> float:
        if self.exact == 0:
            return abs(self.mean)
        return abs(self.mean - self.exact) / abs(self.exact)

    @property
    def in_ci(self) -> bool:
        if self.deterministic:
            return self.rel_error < 1e-6
        return abs(self.mean - self.exact) <= self.half_width

    def passed(self, profile: str = "full") -> bool:
        if self.tolerance is not None:
            return self.rel_error <= self.tolerance
        if self.deterministic:
            return self.in_ci
        max_err = 0.02 if profile == "full" else 0.05
        return abs(self.mean - self.exact) <= self.widen * self.half_width and (
            self.rel_error <= max_err
        )

    @property
    def stochastic(self) -> bool:
        return not self.deterministic and self.tolerance is None


# --- helpers -------------------------------------------------------------------


def _exp(mean: float) -> dict:
    return {"type": "exponential", "mean": mean}


def _det(v: float) -> dict:
    return {"type": "deterministic", "value": v}


def _line(stations, source, horizon, warmup, reps, seed=20270120, calendar=None) -> Line:
    return Line.model_validate(
        {
            "calendar": calendar,
            "stations": [
                {"id": f"s{i + 1}", **s} if "id" not in s else s for i, s in enumerate(stations)
            ],
            "source": source,
            "run": {"horizon": horizon, "warmup": warmup, "replications": reps, "seed": seed},
        }
    )


def _arrivals(mean: float) -> dict:
    return {"type": "arrivals", "interarrival": _exp(mean)}


def _chk(id_, case, metric, exact, est: Estimate, ref) -> Check:
    return Check(id_, case, metric, float(exact), est.mean, est.half_width, ref)


@dataclass(frozen=True)
class Profile:
    name: str
    jobs: float  # approximate jobs per replication for open queues
    reps: int


PROFILES = {
    "quick": Profile("quick", 15_000, 10),
    "full": Profile("full", 400_000, 30),
}


# --- the checks ---------------------------------------------------------------


def v1_deterministic(p: Profile) -> list[Check]:
    out = []
    times = [2.0, 5.0, 3.0, 4.0]
    line = _line(
        [{"process_time": _det(t), "buffer": 0} for t in times], {"type": "saturated"}, 6200, 200, 1
    )
    s, _ = run(line)
    case = "Deterministic 4 stations (2, 5, 3, 4 min), no buffers, saturated"
    out.append(
        Check(
            "V1",
            case,
            "throughput (/h)",
            60 / max(times),
            s.throughput_per_hour.mean,
            0,
            "TH = 1 / max(t)",
            True,
        )
    )
    out.append(
        Check(
            "V1",
            case,
            "bottleneck = s2 (1 = yes)",
            1.0,
            float(s.bottleneck == "s2"),
            0,
            "argmax(t)",
            True,
        )
    )
    line = _line(
        [{"process_time": _det(t)} for t in times],
        {"type": "arrivals", "interarrival": _det(6.0)},
        6000,
        600,
        1,
    )
    s, _ = run(line)
    out.append(
        Check(
            "V1",
            "Same line, one arrival every 6 min",
            "cycle time (min)",
            sum(times),
            s.avg_cycle_time.mean,
            0,
            "CT = sum(t), no queueing",
            True,
        )
    )
    return out


def _open_run(stations, lam, p: Profile, warmup_jobs=2000):
    horizon = p.jobs / lam
    line = _line(
        stations, _arrivals(1 / lam), horizon + warmup_jobs / lam, warmup_jobs / lam, p.reps
    )
    return run(line)[0]


def v2_mm1(p: Profile) -> list[Check]:
    out = []
    for rho in [0.5, 0.8, 0.9] if p.name == "full" else [0.5, 0.8]:
        lam, mu = rho, 1.0
        ex = A.mm1(lam, mu)
        s = _open_run([{"process_time": _exp(1 / mu)}], lam, p)
        case = f"M/M/1, rho = {rho}"
        out += [
            _chk("V2", case, "time in system W (min)", ex.W, s.avg_cycle_time, "1/(mu-lambda)"),
            _chk("V2", case, "number in system L", ex.L, s.avg_wip, "rho/(1-rho)"),
            _chk(
                "V2", case, "queue time Wq (min)", ex.Wq, s.stations[0].avg_wait, "rho/(mu-lambda)"
            ),
            _chk("V2", case, "utilisation", ex.utilisation, s.stations[0].utilisation, "rho"),
        ]
    return out


def v3_mmc(p: Profile) -> list[Check]:
    out = []
    for c, rho in [(2, 0.8), (3, 0.9)]:
        mu = 1.0
        lam = rho * c * mu
        ex = A.mmc(lam, mu, c)
        s = _open_run([{"process_time": _exp(1 / mu), "machines": c}], lam, p)
        case = f"M/M/{c}, rho = {rho}"
        out += [
            _chk("V3", case, "queue time Wq (min)", ex.Wq, s.stations[0].avg_wait, "Erlang C"),
            _chk("V3", case, "number in system L", ex.L, s.avg_wip, "Erlang C + Little"),
        ]
    # finite capacity: M/M/1/K
    for rho, K in [(0.9, 5), (1.2, 4)]:
        lam, mu = rho, 1.0
        ex = A.mm1k(lam, mu, K)
        s = _open_run([{"process_time": _exp(1 / mu), "buffer": K - 1}], lam, p)
        case = f"M/M/1/{K}, rho = {rho}"
        out += [
            _chk(
                "V3",
                case,
                "loss probability",
                ex.loss_probability,
                s.loss_probability,
                "p_K of the birth-death chain",
            ),
            _chk("V3", case, "number in system L", ex.L, s.avg_wip, "birth-death chain"),
        ]
    return out


def v4_jackson(p: Profile) -> list[Check]:
    lam = 1.0
    means = [0.6, 0.75, 0.85]
    st, total = A.jackson_tandem(lam, [1 / m for m in means])
    s = _open_run([{"process_time": _exp(m)} for m in means], lam, p)
    case = "Jackson tandem, 3 x M/M/1, rho = 0.6 / 0.75 / 0.85"
    out = [
        _chk(
            "V4",
            case,
            "total time in system (min)",
            total,
            s.avg_cycle_time,
            "sum of 1/(mu_i - lambda)",
        )
    ]
    for i, (q, ss) in enumerate(zip(st, s.stations, strict=True)):
        out.append(
            _chk(
                "V4",
                case,
                f"time at station {i + 1} (min)",
                q.W,
                ss.avg_time_in_station,
                "independent M/M/1",
            )
        )
    return out


def v6_factory_physics(p: Profile) -> list[Check]:
    out = []
    times = [120.0, 300.0, 600.0, 180.0]  # Penny Fab, minutes
    machines = [1, 2, 6, 2]
    fp = A.factory_physics(times, machines)
    stations = lambda dist: [
        {"process_time": dist(t), "machines": c} for t, c in zip(times, machines, strict=True)
    ]
    # Deterministic Penny Fab hits the best case exactly.
    for w in (2, 8, 12):
        line = _line(stations(_det), {"type": "conwip", "wip": w}, 60 * 24 * 60, 60 * 4 * 60, 1)
        s, _ = run(line)
        th, ct = fp.best(w)
        case = f"Penny Fab, deterministic, CONWIP w = {w}"
        out.append(
            Check(
                "V6",
                case,
                "throughput (/h)",
                th * 60,
                s.throughput_per_hour.mean,
                0,
                "best case: min(w/T0, rb)",
                True,
            )
        )
        out.append(
            Check(
                "V6",
                case,
                "cycle time (min)",
                ct,
                s.avg_cycle_time.mean,
                0,
                "best case: max(T0, w/rb)",
                True,
            )
        )
    # Exponential Penny Fab matches exact mean-value analysis.
    horizon = (p.jobs / 4) / fp.rb
    mva = A.mva_closed_line(times, machines, 16)
    for w in (4, 8, 16):
        line = _line(
            stations(_exp), {"type": "conwip", "wip": w}, horizon + 50 * 1200, 50 * 1200, p.reps
        )
        s, _ = run(line)
        X, CT = mva[w - 1]
        case = f"Penny Fab, exponential, CONWIP w = {w}"
        out.append(
            _chk(
                "V6",
                case,
                "throughput (/h)",
                X * 60,
                s.throughput_per_hour,
                "exact load-dependent MVA",
            )
        )
        out.append(
            _chk("V6", case, "cycle time (min)", CT, s.avg_cycle_time, "exact load-dependent MVA")
        )
    # Balanced single-machine exponential line is exactly the practical worst case.
    pw = A.factory_physics([10.0] * 4, [1] * 4)
    for w in (2, 6):
        line = _line(
            [{"process_time": _exp(10.0)} for _ in range(4)],
            {"type": "conwip", "wip": w},
            p.jobs * 10 / 4 + 2000,
            2000,
            p.reps,
        )
        s, _ = run(line)
        th, ct = pw.pwc(w)
        case = f"Balanced 4 x exponential(10 min), CONWIP w = {w}"
        out.append(
            _chk(
                "V6",
                case,
                "throughput (/h)",
                th * 60,
                s.throughput_per_hour,
                "practical worst case",
            )
        )
    return out


def v7_breakdowns_shifts_quality(p: Profile) -> list[Check]:
    """Availability, shift calendars, scrap and OEE on lines where the long-run
    answer is known exactly."""
    out = []
    days = max(10, int(p.jobs / 1440))
    horizon, warmup = 1440 * (days + 1), 1440
    fail = {"mtbf": 90.0, "mttr": 10.0}

    # Saturated single machine, deterministic 1-min jobs, exponential failures:
    # renewal-reward gives availability MTBF/(MTBF+MTTR) = 0.9 and TH = 54/h.
    line = _line(
        [{"process_time": _det(1.0), "failures": fail}],
        {"type": "saturated"},
        horizon,
        warmup,
        p.reps,
    )
    s, _ = run(line)
    case = "1 machine, 1-min jobs, failures MTBF 90 / MTTR 10 (operating time), saturated"
    out.append(
        _chk("V7", case, "throughput (/h)", 54.0, s.throughput_per_hour, "60 x MTBF/(MTBF+MTTR)")
    )
    out.append(
        _chk("V7", case, "OEE availability", 0.9, s.stations[0].availability, "MTBF/(MTBF+MTTR)")
    )

    # Same machine with exponential repair AND exponential jobs, fed by Poisson
    # arrivals: utilisation (busy share) must equal lambda x te regardless.
    line = _line(
        [{"process_time": _exp(1.0), "failures": fail}], _arrivals(1 / 0.6), horizon, warmup, p.reps
    )
    s, _ = run(line)
    case = "M/M/1 with failures, lambda = 0.6/min, MTBF 90 / MTTR 10"
    out.append(
        _chk("V7", case, "busy share", 0.6, s.stations[0].utilisation, "flow balance: lambda x te")
    )
    out.append(
        _chk(
            "V7",
            case,
            "down share",
            0.6 * 10 / 90,
            s.stations[0].down,
            "busy x MTTR / MTBF (failures per operating minute x repair)",
        )
    )

    # Shift calendar: 8 h on, 16 h off, deterministic jobs: exactly a third of capacity.
    cal = {"periods": [{"minutes": 480}, {"minutes": 960, "working": False}]}
    line = _line(
        [{"process_time": _det(1.0)}, {"process_time": _det(0.5), "buffer": 2}],
        {"type": "saturated"},
        1440 * 6,
        1440,
        1,
        calendar=cal,
    )
    s, _ = run(line)
    case = "2 machines, deterministic, one 8-hour shift a day"
    out.append(
        Check(
            "V7",
            case,
            "throughput per clock hour",
            20.0,
            s.throughput_per_hour.mean,
            0,
            "60 x 8/24",
            True,
        )
    )
    out.append(
        Check("V7", case, "off-shift share", 2 / 3, s.stations[0].off_shift.mean, 0, "16/24", True)
    )
    out.append(
        Check(
            "V7",
            case,
            "OEE of the bottleneck",
            1.0,
            s.stations[0].oee.mean,
            0,
            "no losses inside working hours",
            True,
        )
    )

    # Scrap and quality: 10% scrap at station 1 of 2.
    line = _line(
        [
            {"process_time": _det(1.0), "scrap": 0.1, "failures": fail},
            {"process_time": _det(0.5), "buffer": 3},
        ],
        {"type": "saturated"},
        horizon,
        warmup,
        p.reps,
    )
    s, _ = run(line)
    case = "Failures as above + 10% scrap at station 1, saturated"
    out.append(
        _chk(
            "V7",
            case,
            "good throughput (/h)",
            54.0 * 0.9,
            s.throughput_per_hour,
            "60 x A x (1 - scrap)",
        )
    )
    out.append(
        _chk(
            "V7",
            case,
            "OEE at station 1",
            0.9 * 1.0 * 0.9,
            s.stations[0].oee,
            "A x P x Q = 0.9 x 1 x 0.9",
        )
    )
    return out


def v8_two_station(p: Profile) -> list[Check]:
    out = []
    for mu1, mu2, b in [(1.0, 1.0, 0), (1.0, 1.0, 3), (1.0, 0.8, 1), (0.8, 1.0, 2)]:
        exact = A.two_station_bas(mu1, mu2, b) * 60
        line = _line(
            [{"process_time": _exp(1 / mu1)}, {"process_time": _exp(1 / mu2), "buffer": b}],
            {"type": "saturated"},
            p.jobs + 2000,
            2000,
            p.reps,
        )
        s, _ = run(line)
        case = f"2 stations, exp rates {mu1:g}/{mu2:g} per min, buffer {b}, saturated"
        out.append(
            _chk(
                "V8",
                case,
                "throughput (/h)",
                exact,
                s.throughput_per_hour,
                "exact Markov chain (blocking after service)",
            )
        )
    return out


def v5_littles_law(checks_lines: Iterable[tuple[str, Line]]) -> list[Check]:
    """Little's law, L = TH x W, for the whole line and for every station.

    Each side is measured independently: L is a time average of the WIP
    counter, TH counts completions, W averages each job's own timestamps.
    The law holds up to end effects (jobs already inside at the start or
    end of the window), so the check uses a 1% tolerance on long runs.
    """
    out = []
    for case, line in checks_lines:
        _, reps = run(line)
        gaps = [
            abs(r.avg_wip - r.throughput_per_hour / 60 * r.avg_cycle_time) / r.avg_wip for r in reps
        ]
        out.append(
            Check(
                "V5",
                case,
                "line: |L - TH x W| / L (worst replication)",
                0.0,
                max(gaps),
                0,
                "Little's law",
                tolerance=0.01,
            )
        )
        worst = 0.0
        for r in reps:
            for st in r.stations:
                if st.avg_wip > 0:
                    rhs = st.throughput_per_hour / 60 * st.avg_time_in_station
                    worst = max(worst, abs(st.avg_wip - rhs) / st.avg_wip)
        out.append(
            Check(
                "V5",
                case,
                "each station: |L - TH x W| / L (worst)",
                0.0,
                worst,
                0,
                "Little's law per station",
                tolerance=0.01,
            )
        )
    return out


def v5_cases(p: Profile) -> list[tuple[str, Line]]:
    reps = 5
    return [
        (
            "Open line, lognormal + triangular, finite buffers",
            _line(
                [
                    {"process_time": _exp(0.7)},
                    {"process_time": {"type": "lognormal", "mean": 0.8, "sd": 1.2}, "buffer": 2},
                    {
                        "process_time": {
                            "type": "triangular",
                            "low": 0.2,
                            "mode": 0.6,
                            "high": 1.4,
                        },
                        "buffer": 1,
                    },
                ],
                _arrivals(1.3),
                p.jobs * 2,
                500,
                reps,
            ),
        ),
        (
            "Saturated example line (examples/four_station.json shape)",
            _line(
                [
                    {"process_time": _exp(4)},
                    {"process_time": {"type": "lognormal", "mean": 5, "sd": 2}, "buffer": 5},
                    {
                        "process_time": {"type": "triangular", "low": 3, "mode": 6, "high": 9},
                        "machines": 2,
                        "buffer": 5,
                    },
                    {"process_time": {"type": "normal", "mean": 4.5, "sd": 1}, "buffer": 5},
                ],
                {"type": "saturated"},
                p.jobs,
                500,
                reps,
            ),
        ),
    ]


def v9_reproducibility(p: Profile) -> list[Check]:
    line = _line(
        [{"process_time": _exp(1)}, {"process_time": _exp(1.1), "buffer": 2}],
        _arrivals(1.3),
        5000,
        500,
        3,
    )
    a = run(line)[0].model_dump_json()
    b = run(line)[0].model_dump_json()
    other = line.model_copy(update={"run": line.run.model_copy(update={"seed": 1})})
    c = run(other)[0].model_dump_json()
    return [
        Check(
            "V9",
            "Same line, same seed, run twice",
            "identical output (1 = yes)",
            1.0,
            float(a == b),
            0,
            "determinism",
            True,
        ),
        Check(
            "V9",
            "Same line, different seed",
            "different output (1 = yes)",
            1.0,
            float(a != c),
            0,
            "independent streams",
            True,
        ),
    ]


def v10_conservation(p: Profile) -> list[Check]:
    """Every released job is either gone or physically somewhere in the line.

    released - departed comes from two counters; the right-hand side counts
    the jobs actually sitting in buffers and on machines at the end. And the
    per-station WIP averages, kept separately, must add up to the line's.
    """
    out = []
    for name, src in [
        ("saturated", {"type": "saturated"}),
        ("arrivals", _arrivals(0.9)),
        ("CONWIP 6", {"type": "conwip", "wip": 6}),
    ]:
        line = _line(
            [
                {"process_time": _exp(0.8), "scrap": 0.05},
                {"process_time": _exp(1.0), "buffer": 1, "failures": {"mtbf": 50, "mttr": 5}},
                {"process_time": _exp(0.9), "buffer": 0, "machines": 2, "scrap": 0.02},
            ],
            src,
            20000,
            100,
            1,
            calendar={"periods": [{"minutes": 400}, {"minutes": 80, "working": False}]},
        )
        bad = 0
        gap = 0.0
        for rep in range(10):
            r = simulate_once(line, rep)
            bad += r.released - r.departed - r.scrapped != r.jobs_present_at_end
            gap = max(gap, abs(sum(st.avg_wip for st in r.stations) - r.avg_wip) / r.avg_wip)
        case = f"3 stations, finite buffers, failures, scrap, shifts, {name} source, 10 runs"
        out.append(
            Check(
                "V10",
                case,
                "runs where released - departed - scrapped != jobs found",
                0.0,
                float(bad),
                0,
                "conservation of jobs",
                True,
            )
        )
        out.append(
            Check(
                "V10",
                case,
                "|sum of station WIP - line WIP| / line WIP",
                0.0,
                gap,
                0,
                "two independent WIP tallies",
                tolerance=1e-9,
            )
        )
    return out


SUITE: list[Callable[[Profile], list[Check]]] = [
    v1_deterministic,
    v2_mm1,
    v3_mmc,
    v4_jackson,
    v6_factory_physics,
    v7_breakdowns_shifts_quality,
    v8_two_station,
    v9_reproducibility,
    v10_conservation,
]


def _run_one(args) -> list[dict]:
    fn_name, profile = args
    fn = globals()[fn_name]
    return [asdict(c) for c in fn(PROFILES[profile])]


def _run_little(profile: str) -> list[dict]:
    return [asdict(c) for c in v5_littles_law(v5_cases(PROFILES[profile]))]


def run_suite(profile: str = "full", workers: int | None = None) -> list[Check]:
    """Run every check. Uses one process per check group."""
    jobs = [(f.__name__, profile) for f in SUITE]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futures = [ex.submit(_run_one, j) for j in jobs] + [ex.submit(_run_little, profile)]
        rows = [Check(**d) for f in futures for d in f.result()]
    order = {f"V{i}": i for i in range(1, 11)}
    rows.sort(key=lambda c: order.get(c.id, 99))
    m = sum(r.stochastic for r in rows)
    widen = bonferroni_widen(m)
    for r in rows:
        if r.stochastic:
            r.widen = widen
    return rows


def bonferroni_widen(m: int, family_alpha: float = 0.05) -> float:
    """Factor turning a 95% half-width into a (1 - family_alpha/m) one (normal approx.)."""
    from statistics import NormalDist

    z = NormalDist().inv_cdf(1 - family_alpha / (2 * max(m, 1)))
    return z / NormalDist().inv_cdf(0.975)


def to_json(rows: list[Check], profile: str) -> str:
    return json.dumps(
        [
            asdict(r) | {"rel_error": r.rel_error, "in_ci": r.in_ci, "passed": r.passed(profile)}
            for r in rows
        ],
        indent=2,
        default=lambda x: None if isinstance(x, float) and math.isnan(x) else x,
    )
