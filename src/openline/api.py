"""HTTP API: run a line or compare scenarios over JSON.

Deployed as a Vercel Function (see ``app.py`` at the repo root). A request
never runs into the function timeout silently. Three guards:

1. Hard caps on the shape of a run: total machines, CONWIP level, shift
   cycles in the horizon.
2. Before running, the work is estimated from the line's own rates (station
   visits per replication, plus breakdowns, shift changes and set-up cost).
   Anything above ``MAX_VISITS`` is refused with HTTP 413 and a run that fits.
3. While running, the engine checks every 1,024 events (``engine.Limits``):
   CPU time used, wall time, and jobs piling up in the line. Any of them
   stops the run with HTTP 413 and a readable reason.
"""

from __future__ import annotations

import math
import os
import time
from importlib import resources
from importlib.metadata import PackageNotFoundError, version
from typing import Annotated, Any

import numpy as np
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError, model_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

from .engine import Limits, ReplicationResult, RunAborted, simulate_once
from .model import ArrivalSource, ConwipSource, Line
from .stats import Estimate, Summary, estimate, summarise

MAX_VISITS = int(os.environ.get("OPENLINE_MAX_VISITS", "600000"))
CPU_BUDGET_S = float(os.environ.get("OPENLINE_CPU_BUDGET_S", "15"))
WALL_BUDGET_S = float(os.environ.get("OPENLINE_WALL_BUDGET_S", "45"))  # Vercel limit is 60 s
# A comparison runs every scenario in one request, so it gets a larger total
# budget (still inside the wall budget on Vercel: about 26 s at 58k visits/s).
COMPARE_MAX_VISITS = int(os.environ.get("OPENLINE_COMPARE_MAX_VISITS", "1500000"))
COMPARE_CPU_BUDGET_S = float(os.environ.get("OPENLINE_COMPARE_CPU_BUDGET_S", "36"))
MAX_WIP = 100_000
MAX_MACHINES = 500
MAX_CONWIP = 5_000
MAX_SHIFT_CYCLES = 20_000
MAX_PERIODS = 200
MAX_SCENARIOS = 4
MAX_TRACE_POINTS = 2_000
SETUP_COST = 5  # visits-equivalent per machine process and random stream, per replication

try:
    __version__ = version("openline")
except PackageNotFoundError:  # running from a source checkout on Vercel
    __version__ = "0.1.0"


class RunTooLarge(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


# ---------------------------------------------------------------- run budget


def estimated_visits(line: Line) -> float:
    """Expected events for the whole run, in station-visit units.

    A station can start jobs no faster than its own capacity or anything
    upstream of it (an unlimited buffer lets a fast first station run ahead of
    a slow bottleneck, so the line-wide bottleneck rate is not enough). An
    open line also pays for every arrival, admitted or lost. Breakdowns cost
    two events each, each shift change touches every machine, and each
    replication pays a set-up cost per machine and station.
    """
    run = line.run
    caps = [c / 60 for c in line.capacity_per_hour()]  # jobs per minute of working time
    if isinstance(line.source, ArrivalSource):
        inflow = 1 / line.source.interarrival.mean
    elif isinstance(line.source, ConwipSource):
        finite = [c for c in caps if math.isfinite(c)]
        inflow = min(finite) if finite else 0.0
    else:
        inflow = math.inf
    # capacities are per working minute; a calendar only works part of the horizon
    working = run.horizon
    if line.calendar is not None:
        working = line.calendar.open_minutes(0, run.horizon)
    jobs = inflow * run.horizon if math.isfinite(inflow) else 0.0
    rate = inflow
    for c in caps:
        rate = min(rate, c)
        if math.isfinite(rate):
            jobs += rate * working
    machines = sum(s.machines for s in line.stations)
    failures = sum(
        2 * s.machines * run.horizon / s.failures.ttf.mean for s in line.stations if s.failures
    )
    shifts = 0.0
    if line.calendar is not None:
        changes = run.horizon / line.calendar.cycle * len(line.calendar.periods)
        shifts = changes * (1 + machines)
    setup = SETUP_COST * (machines + 4 * len(line.stations))
    return (jobs + failures + shifts + setup) * run.replications


def _fits(line: Line, budget: float, *, who: str = "This run") -> float:
    """Refuse a run that breaks a hard cap or the visit budget; return its estimate."""
    run = line.run
    machines = sum(s.machines for s in line.stations)
    if machines > MAX_MACHINES:
        raise RunTooLarge(
            f"{who} has {machines} machines in total; the web version allows {MAX_MACHINES}."
        )
    if isinstance(line.source, ConwipSource) and line.source.wip > MAX_CONWIP:
        raise RunTooLarge(
            f"{who} has a CONWIP level of {line.source.wip}; the web version allows {MAX_CONWIP:,}."
        )
    if line.calendar is not None:
        if len(line.calendar.periods) > MAX_PERIODS:
            raise RunTooLarge(f"{who}: the shift calendar has more than {MAX_PERIODS} periods.")
        cycles = run.horizon / line.calendar.cycle
        if cycles > MAX_SHIFT_CYCLES:
            raise RunTooLarge(
                f"{who} repeats the shift calendar {cycles:,.0f} times; the web version allows "
                f"{MAX_SHIFT_CYCLES:,}. Use a horizon of at most "
                f"{MAX_SHIFT_CYCLES * line.calendar.cycle:,.0f} min."
            )
    visits = estimated_visits(line)
    if visits > budget:
        raise RunTooLarge(f"{who} is too large for the web version: {_hint(line, visits, budget)}")
    return visits


def _hint(line: Line, visits: float, budget: float) -> str:
    run = line.run
    msg = f"about {visits:,.0f} station visits, limit {budget:,.0f}. To fit, "
    reps_ok = int(budget // (visits / run.replications))
    # visits are linear in the horizon apart from the set-up cost; scale and round down
    horizon_ok = math.floor(run.horizon * budget / visits / 10) * 10
    options = []
    if reps_ok >= 2:
        options.append(f"use at most {reps_ok} replications")
    if horizon_ok > run.warmup:
        options.append(
            f"keep {run.replications} replication{'s' if run.replications > 1 else ''} with "
            f"a horizon of at most {horizon_ok:,.0f} min"
        )
    if not options:
        options.append("use fewer replications and a shorter horizon and warm-up")
    return (
        msg + ", or ".join(options) + ". Larger runs work in the command-line version "
        "(see the README)."
    )


def _limits(t_cpu: float, t_wall: float, cpu_budget: float | None = None) -> Limits:
    return Limits(
        cpu_deadline=t_cpu + (CPU_BUDGET_S if cpu_budget is None else cpu_budget),
        wall_deadline=t_wall + WALL_BUDGET_S,
        max_wip=MAX_WIP,
    )


def _run_reps(
    line: Line, limits: Limits, trace: bool, who: str = "The run"
) -> list[ReplicationResult]:
    reps: list[ReplicationResult] = []
    try:
        for r in range(line.run.replications):
            reps.append(simulate_once(line, r, trace=trace and r == 0, limits=limits))
    except RunAborted as e:
        done = f"{len(reps)} of {line.run.replications} replications done"
        if e.reason == "time":
            raise RunTooLarge(
                f"{who} did not finish within the web version's time limit ({done}). Use fewer "
                "replications or a shorter horizon, or run it with the command-line version "
                "(see the README)."
            ) from None
        raise RunTooLarge(
            f"{who} was stopped: {e.message} ({done}). Check that every station can keep up "
            "with the flow into it."
        ) from None
    return reps


# ---------------------------------------------------------------- schemas


class SimulateResponse(BaseModel):
    summary: Summary
    elapsed_s: float
    estimated_visits: float
    version: str


class Scenario(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    line: Line


class CompareRequest(BaseModel):
    """Scenarios run with the same seed and replication count. Random numbers
    are drawn per station id, so stations that keep their id see the same
    random numbers in every scenario (common random numbers), and the
    differences are paired by replication. The first scenario is the baseline."""

    scenarios: list[Scenario] = Field(min_length=2, max_length=MAX_SCENARIOS)

    @model_validator(mode="after")
    def _same_run(self) -> CompareRequest:
        base = self.scenarios[0].line.run
        key = (base.horizon, base.warmup, base.replications, base.seed)
        for s in self.scenarios[1:]:
            r = s.line.run
            if (r.horizon, r.warmup, r.replications, r.seed) != key:
                raise ValueError(
                    f"Scenario '{s.name}' has different run settings from the baseline. "
                    "Compared scenarios must share horizon, warm-up, replications and seed."
                )
        if base.replications < 2:
            raise ValueError("Comparing needs at least 2 replications.")
        names = [s.name for s in self.scenarios]
        if len(set(names)) != len(names):
            raise ValueError("Scenario names must be unique.")
        return self


class Delta(BaseModel):
    """Scenario minus baseline, paired by replication (95% CI)."""

    throughput_per_hour: Estimate
    avg_wip: Estimate
    avg_cycle_time: Estimate
    significant: dict[str, bool]


class ScenarioResult(BaseModel):
    name: str
    summary: Summary
    vs_baseline: Delta | None
    notes: list[str] = []


class CompareResponse(BaseModel):
    baseline: str
    scenarios: list[ScenarioResult]
    elapsed_s: float
    version: str


def _paired(a: list[float], b: list[float]) -> Estimate:
    return estimate(np.asarray(b, dtype=float) - np.asarray(a, dtype=float))


def _delta(base: list[ReplicationResult], other: list[ReplicationResult]) -> Delta:
    d = {
        k: _paired([getattr(r, k) for r in base], [getattr(r, k) for r in other])
        for k in ("throughput_per_hour", "avg_wip", "avg_cycle_time")
    }
    sig = {
        k: bool(e.n >= 2 and math.isfinite(e.half_width) and (e.low > 0 or e.high < 0))
        for k, e in d.items()
    }
    return Delta(**d, significant=sig)


def _crn_notes(base: Line, line: Line) -> list[str]:
    new = sorted({s.id for s in line.stations} - {s.id for s in base.stations})
    if not new:
        return []
    return [
        "Stations "
        + ", ".join(f"'{x}'" for x in new)
        + " do not appear in the baseline, so they draw different random numbers and the "
        "comparison is noisier. Keep station ids the same across scenarios where you can."
    ]


# ---------------------------------------------------------------- examples


def _examples() -> list[dict[str, Any]]:
    out = []
    for f in sorted(resources.files("openline").joinpath("examples").iterdir()):
        if f.name.endswith(".json"):
            line = Line.model_validate_json(f.read_text())
            out.append(
                {
                    "id": f.name.removesuffix(".json"),
                    "name": line.name,
                    "line": line.model_dump(mode="json", by_alias=True, exclude_none=True),
                }
            )
    return out


# ---------------------------------------------------------------- app

app = FastAPI(
    title="OpenLine API",
    version=__version__,
    summary="Discrete-event simulation of production lines.",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"])

# discriminator tags pydantic puts in error locations, e.g. stations.1.process_time.lognormal.mean
_TAGS = {
    "deterministic",
    "exponential",
    "uniform",
    "triangular",
    "normal",
    "lognormal",
    "arrivals",
    "saturated",
    "conwip",
}


def _loc(loc: tuple | list) -> str:
    parts = [str(p) for p in loc]
    if parts and parts[0] in ("body", "query", "path"):
        parts = parts[1:]
    parts = [p for p in parts if p not in _TAGS and "[" not in p]
    return ".".join(parts) or "body"


def _message(e: dict[str, Any]) -> str:
    msg = str(e.get("msg", "invalid"))
    if e.get("type") == "json_invalid":
        return f"The request body is not valid JSON: {e.get('ctx', {}).get('error', msg)}."
    return msg.removeprefix("Value error, ")


def _error(status: int, code: str, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code, "message": message, **extra})


@app.exception_handler(RequestValidationError)
async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = []
    for e in exc.errors():
        field = "body" if e.get("type") == "json_invalid" else _loc(e.get("loc", ()))
        errors.append({"field": field, "message": _message(e)})
    first = errors[0] if errors else {"field": "body", "message": "invalid request"}
    text = first["message"] if first["field"] == "body" else f"{first['field']}: {first['message']}"
    return _error(422, "invalid_input", text, errors=errors)


@app.exception_handler(RunTooLarge)
async def _too_large(_: Request, exc: RunTooLarge) -> JSONResponse:
    return _error(413, "run_too_large", exc.message)


@app.exception_handler(StarletteHTTPException)
async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
    return _error(exc.status_code, code, str(exc.detail))


@app.exception_handler(Exception)
async def _crash(_: Request, exc: Exception) -> JSONResponse:
    return _error(
        500, "internal", f"Unexpected error ({type(exc).__name__}). Please report this line."
    )


def _json(model: BaseModel) -> Response:
    # Pydantic's JSON writer turns NaN/inf into null; Starlette's encoder would raise.
    return Response(model.model_dump_json(by_alias=True), media_type="application/json")


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "version": __version__,
        "max_visits": MAX_VISITS,
        "cpu_budget_s": CPU_BUDGET_S,
        "compare_max_visits": COMPARE_MAX_VISITS,
        "compare_cpu_budget_s": COMPARE_CPU_BUDGET_S,
    }


@app.get("/api/examples")
def examples() -> list[dict[str, Any]]:
    return _examples()


@app.get("/api/examples/{example_id}/simulate", response_model=SimulateResponse)
def simulate_example(
    example_id: str,
    horizon: Annotated[float | None, Query(gt=0)] = None,
    warmup: Annotated[float | None, Query(ge=0)] = None,
    replications: Annotated[int | None, Query(ge=1, le=1000)] = None,
    seed: Annotated[int | None, Query(ge=0)] = None,
    trace_points: Annotated[int, Query(ge=0, le=MAX_TRACE_POINTS)] = 0,
) -> Response:
    """Run a served example, optionally with different run settings. Handy from
    a browser address bar."""
    found = next((e for e in _examples() if e["id"] == example_id), None)
    if found is None:
        ids = ", ".join(e["id"] for e in _examples())
        return _error(404, "not_found", f"No example '{example_id}'. Try: {ids}.")
    data = found["line"]
    overrides = {"horizon": horizon, "warmup": warmup, "replications": replications, "seed": seed}
    data["run"].update({k: v for k, v in overrides.items() if v is not None})
    try:
        line = Line.model_validate(data)
    except ValidationError as e:
        raise RequestValidationError(e.errors()) from None
    return _simulate(line, trace_points)


@app.post("/api/simulate", response_model=SimulateResponse)
def simulate(
    line: Line,
    trace_points: Annotated[int, Query(ge=0, le=MAX_TRACE_POINTS)] = 0,
) -> Response:
    return _simulate(line, trace_points)


def _simulate(line: Line, trace_points: int) -> Response:
    visits = _fits(line, MAX_VISITS)
    t0 = time.perf_counter()
    reps = _run_reps(line, _limits(time.thread_time(), t0), trace_points > 0)
    summary = summarise(line, reps, trace_points=trace_points)
    return _json(
        SimulateResponse(
            summary=summary,
            elapsed_s=round(time.perf_counter() - t0, 3),
            estimated_visits=visits,
            version=__version__,
        )
    )


@app.post("/api/compare", response_model=CompareResponse)
def compare(
    req: CompareRequest,
    trace_points: Annotated[int, Query(ge=0, le=MAX_TRACE_POINTS)] = 0,
) -> Response:
    # each scenario must fit a single run, and all of them the comparison budget
    visits = [_fits(s.line, math.inf, who=f"Scenario '{s.name}'") for s in req.scenarios]
    total = sum(visits)
    biggest = max(range(len(visits)), key=visits.__getitem__)
    if visits[biggest] > MAX_VISITS or total > COMPARE_MAX_VISITS:
        reps = req.scenarios[0].line.run.replications
        # one replication count that fits every scenario and the total (they share it)
        reps_ok = int(
            min(MAX_VISITS / (visits[biggest] / reps), COMPARE_MAX_VISITS / (total / reps))
        )
        if visits[biggest] > MAX_VISITS:
            what = (
                f"Scenario '{req.scenarios[biggest].name}' needs about {visits[biggest]:,.0f} "
                f"station visits, limit {MAX_VISITS:,.0f} per scenario"
            )
        else:
            what = (
                f"These {len(req.scenarios)} scenarios need about {total:,.0f} station visits "
                f"together, limit {COMPARE_MAX_VISITS:,.0f}"
            )
        fix = (
            f"use at most {reps_ok} replications (Run settings)"
            if reps_ok >= 2
            else "use fewer scenarios, a shorter horizon or a simpler line"
        )
        raise RunTooLarge(
            f"{what}. To fit, {fix}. Larger "
            "comparisons work in the command-line version (see the README)."
        )
    t0 = time.perf_counter()
    limits = _limits(time.thread_time(), t0, COMPARE_CPU_BUDGET_S)
    runs = [
        _run_reps(s.line, limits, trace_points > 0, who=f"Scenario '{s.name}'")
        for s in req.scenarios
    ]
    base = req.scenarios[0].line
    results = [
        ScenarioResult(
            name=s.name,
            summary=summarise(s.line, reps, trace_points=trace_points),
            vs_baseline=None if i == 0 else _delta(runs[0], reps),
            notes=[] if i == 0 else _crn_notes(base, s.line),
        )
        for i, (s, reps) in enumerate(zip(req.scenarios, runs, strict=True))
    ]
    return _json(
        CompareResponse(
            baseline=req.scenarios[0].name,
            scenarios=results,
            elapsed_s=round(time.perf_counter() - t0, 3),
            version=__version__,
        )
    )


__all__ = ["RunTooLarge", "app", "estimated_visits"]
