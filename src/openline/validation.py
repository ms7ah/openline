"""Validation suite: the simulator against queueing theory.

Each check builds a line, simulates it, and compares the simulated estimate
with an exact or closed-form value from :mod:`openline.analytic`.

Acceptance (spec §6) for stochastic checks: the exact value lies inside the
95% confidence interval and the relative error of the mean is at most 2%.
Deterministic checks must match exactly.

``profile="full"`` uses long runs and is what ``VALIDATION.md`` reports.
``profile="quick"`` is the CI version: shorter runs, so only the CI
criterion with a 1.5x margin and a 5% error bound are enforced.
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
        if profile == "full":
            return self.in_ci and self.rel_error <= 0.02
        return abs(self.mean - self.exact) <= 1.5 * self.half_width and self.rel_error <= 0.05


# --- helpers -------------------------------------------------------------------


def _exp(mean: float) -> dict:
    return {"type": "exponential", "mean": mean}


def _det(v: float) -> dict:
    return {"type": "deterministic", "value": v}


def _line(stations, source, horizon, warmup, reps, seed=20270120) -> Line:
    return Line.model_validate(
        {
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
    """Little's law two ways.

    1. Sample-path identity (exact, any run length): the area under the WIP
       curve over the window equals the sum, over jobs, of the time each spent
       in the line inside the window. Uses the event hook, so it checks the
       engine's WIP accounting against its own job log.
    2. Long-run form L = TH x W, which holds up to end effects (jobs already
       inside at the start or end of the window), so it gets a 1% tolerance.
    """
    out = []
    for case, line in checks_lines:
        t0, t1 = line.run.warmup, line.run.horizon
        worst = 0.0
        for rep in range(line.run.replications):
            released: dict[int, float] = {}
            departed: dict[int, float] = {}

            def hook(t, ev, job, _st, released=released, departed=departed):
                if ev == "release":
                    released[job] = t
                elif ev == "depart":
                    departed[job] = t

            r = simulate_once(line, rep, hook=hook)
            area = sum(
                max(0.0, min(departed.get(j, t1), t1) - max(a, t0)) for j, a in released.items()
            )
            worst = max(worst, abs(area / (t1 - t0) - r.avg_wip) / r.avg_wip)
        out.append(
            Check(
                "V5",
                case,
                "sample-path L vs job log (max rel. gap)",
                0.0,
                worst,
                0,
                "Little's law, sample-path identity",
                tolerance=1e-9,
            )
        )
        s, _ = run(line)
        out.append(
            Check(
                "V5",
                case,
                "L vs TH x W",
                s.avg_wip.mean,
                s.throughput_per_hour.mean / 60 * s.avg_cycle_time.mean,
                0,
                "Little's law, long-run",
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
    out = []
    for name, src in [
        ("saturated", {"type": "saturated"}),
        ("arrivals", _arrivals(0.9)),
        ("CONWIP 6", {"type": "conwip", "wip": 6}),
    ]:
        line = _line(
            [
                {"process_time": _exp(0.8)},
                {"process_time": _exp(1.0), "buffer": 1},
                {"process_time": _exp(0.9), "buffer": 0},
            ],
            src,
            20000,
            100,
            1,
        )
        bad = 0
        for rep in range(10):
            r = simulate_once(line, rep)
            bad += r.released != r.departed + r.wip_at_end
        out.append(
            Check(
                "V10",
                f"3 stations, finite buffers, {name} source, 10 runs",
                "runs violating released = departed + WIP",
                0.0,
                float(bad),
                0,
                "conservation of jobs",
                True,
            )
        )
    return out


SUITE: list[Callable[[Profile], list[Check]]] = [
    v1_deterministic,
    v2_mm1,
    v3_mmc,
    v4_jackson,
    v6_factory_physics,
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
    return rows


def to_json(rows: list[Check], profile: str) -> str:
    return json.dumps(
        [
            asdict(r) | {"rel_error": r.rel_error, "in_ci": r.in_ci, "passed": r.passed(profile)}
            for r in rows
        ],
        indent=2,
        default=lambda x: None if isinstance(x, float) and math.isnan(x) else x,
    )
