"""HTTP API: run a line or compare scenarios over JSON.

Deployed as a Vercel Function (see ``app.py`` at the repo root). Runs are
capped twice so a request never hits the function timeout silently:

1. Before running, the work is estimated from the line's own rates (station
   visits = jobs per replication x stations x replications). Anything above
   ``MAX_VISITS`` is rejected with HTTP 413 and a suggested smaller run.
2. While running, a clock checks elapsed time every few thousand events and
   stops the run with HTTP 413 once ``TIME_BUDGET_S`` is spent.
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
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field, ValidationError, model_validator

from .engine import ReplicationResult, simulate_once
from .model import ArrivalSource, ConwipSource, Line
from .stats import Estimate, Summary, estimate, summarise

MAX_VISITS = int(os.environ.get("OPENLINE_MAX_VISITS", "1000000"))
TIME_BUDGET_S = float(os.environ.get("OPENLINE_TIME_BUDGET_S", "20"))
MAX_SCENARIOS = 4
MAX_CONWIP = 5_000
MAX_PERIODS = 200
MAX_TRACE_POINTS = 2_000

try:
    __version__ = version("openline")
except PackageNotFoundError:  # running from a source checkout on Vercel
    __version__ = "0.1.0"


class RunTooLarge(Exception):
    def __init__(self, message: str, estimate_visits: float | None = None):
        super().__init__(message)
        self.message = message
        self.estimate_visits = estimate_visits


# ---------------------------------------------------------------- run budget


def estimated_visits(line: Line) -> float:
    """Expected station visits for the whole run (all replications).

    Jobs per replication = horizon x the rate jobs enter the line: the arrival
    rate for an open line (jobs that arrive and queue still cost events), the
    bottleneck capacity for saturated and CONWIP lines. Each job visits every
    station once; failures add two events per breakdown.
    """
    caps = [c / 60 for c in line.capacity_per_hour()]  # per minute
    finite = [c for c in caps if math.isfinite(c)]
    bottleneck = min(finite) if finite else math.inf
    if isinstance(line.source, ArrivalSource):
        rate = 1 / line.source.interarrival.mean
    else:
        rate = bottleneck
    if not math.isfinite(rate):
        rate = 0.0
    n = len(line.stations)
    jobs = rate * line.run.horizon
    failures = sum(
        2 * s.machines * line.run.horizon / max(s.failures.ttf.mean, 1e-9)
        for s in line.stations
        if s.failures
    )
    return (jobs * n + failures) * line.run.replications


def _check_size(line: Line) -> float:
    if isinstance(line.source, ConwipSource) and line.source.wip > MAX_CONWIP:
        raise RunTooLarge(f"CONWIP level {line.source.wip} is above the limit of {MAX_CONWIP}.")
    if line.calendar and len(line.calendar.periods) > MAX_PERIODS:
        raise RunTooLarge(f"The shift calendar has more than {MAX_PERIODS} periods.")
    visits = estimated_visits(line)
    if visits > MAX_VISITS:
        per_rep = visits / line.run.replications
        reps_ok = int(MAX_VISITS // per_rep)
        horizon_ok = line.run.horizon * MAX_VISITS / visits
        if reps_ok >= 2:
            hint = (
                f"use at most {reps_ok} replications, or a horizon of at most {horizon_ok:,.0f} min"
            )
        else:
            hint = f"use a horizon of at most {horizon_ok:,.0f} min"
        raise RunTooLarge(
            f"This run is too large for the web version: about {visits:,.0f} station visits, "
            f"limit {MAX_VISITS:,}. To fit, {hint}. Larger runs work in the command-line "
            "version (see the README).",
            visits,
        )
    return visits


class _Clock:
    """Event hook that stops the run when the time budget is spent."""

    __slots__ = ("deadline", "events")

    def __init__(self, deadline: float):
        self.deadline = deadline
        self.events = 0

    def __call__(self, *_: Any) -> None:
        self.events += 1
        if self.events & 4095 == 0 and time.perf_counter() > self.deadline:
            raise TimeoutError


def _run_reps(line: Line, clock: _Clock, trace: bool) -> list[ReplicationResult]:
    reps = []
    try:
        for r in range(line.run.replications):
            reps.append(simulate_once(line, r, trace=trace and r == 0, hook=clock))
    except TimeoutError:
        done = len(reps)
        raise RunTooLarge(
            f"The run did not finish within the {TIME_BUDGET_S:.0f} s limit of the web version "
            f"({done} of {line.run.replications} replications done). Use fewer replications or "
            "a shorter horizon, or run it with the command-line version (see the README)."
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
    """Scenarios run with the same seed and replication count, so each
    replication of every scenario sees the same random numbers wherever the
    lines match (common random numbers). The first scenario is the baseline."""

    scenarios: list[Scenario] = Field(min_length=2, max_length=MAX_SCENARIOS)

    @model_validator(mode="after")
    def _same_run(self) -> CompareRequest:
        base = self.scenarios[0].line.run
        for s in self.scenarios[1:]:
            r = s.line.run
            if (r.horizon, r.warmup, r.replications, r.seed) != (
                base.horizon,
                base.warmup,
                base.replications,
                base.seed,
            ):
                raise ValueError(
                    f"Scenario '{s.name}' has different run settings from the baseline. "
                    "Compared scenarios must share horizon, warm-up, replications and seed."
                )
            if r.replications < 2:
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


class CompareResponse(BaseModel):
    baseline: str
    scenarios: list[ScenarioResult]
    elapsed_s: float
    version: str


def _paired(a: list[float], b: list[float]) -> Estimate:
    return estimate(np.asarray(b, dtype=float) - np.asarray(a, dtype=float))


def _delta(base: list[ReplicationResult], other: list[ReplicationResult]) -> Delta:
    d = {
        "throughput_per_hour": _paired(
            [r.throughput_per_hour for r in base], [r.throughput_per_hour for r in other]
        ),
        "avg_wip": _paired([r.avg_wip for r in base], [r.avg_wip for r in other]),
        "avg_cycle_time": _paired(
            [r.avg_cycle_time for r in base], [r.avg_cycle_time for r in other]
        ),
    }
    sig = {
        k: bool(e.n >= 2 and math.isfinite(e.half_width) and (e.low > 0 or e.high < 0))
        for k, e in d.items()
    }
    return Delta(**d, significant=sig)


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


def _loc(loc: tuple | list) -> str:
    parts = [str(p) for p in loc if p not in ("body",)]
    # drop pydantic's discriminator/type tags like "arrivals" or "function-after[...]"
    return ".".join(p for p in parts if "[" not in p) or "body"


@app.exception_handler(RequestValidationError)
async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [
        {"field": _loc(e.get("loc", ())), "message": e.get("msg", "invalid")} for e in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={"error": "invalid_line", "message": errors[0]["message"], "errors": errors},
    )


@app.exception_handler(RunTooLarge)
async def _too_large(_: Request, exc: RunTooLarge) -> JSONResponse:
    return JSONResponse(status_code=413, content={"error": "run_too_large", "message": exc.message})


def _json(model: BaseModel) -> Response:
    # Pydantic's JSON writer turns NaN/inf into null; Starlette's encoder would raise.
    return Response(model.model_dump_json(by_alias=True), media_type="application/json")


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/api/docs")


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "version": __version__,
        "max_visits": MAX_VISITS,
        "time_budget_s": TIME_BUDGET_S,
    }


@app.get("/api/examples")
def examples() -> list[dict[str, Any]]:
    return _examples()


@app.get("/api/examples/{example_id}/simulate", response_model=SimulateResponse)
def simulate_example(
    example_id: str,
    horizon: Annotated[float | None, Query(gt=0)] = None,
    replications: Annotated[int | None, Query(ge=1, le=1000)] = None,
    seed: Annotated[int | None, Query(ge=0)] = None,
    trace_points: Annotated[int, Query(ge=0, le=MAX_TRACE_POINTS)] = 0,
) -> Response:
    """Run a served example, optionally with a different horizon, replication
    count or seed. Handy from a browser address bar."""
    found = next((e for e in _examples() if e["id"] == example_id), None)
    if found is None:
        ids = ", ".join(e["id"] for e in _examples())
        return JSONResponse(
            status_code=404,
            content={"error": "not_found", "message": f"No example '{example_id}'. Try: {ids}."},
        )
    data = found["line"]
    for k, v in (("horizon", horizon), ("replications", replications), ("seed", seed)):
        if v is not None:
            data["run"][k] = v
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
    visits = _check_size(line)
    t0 = time.perf_counter()
    reps = _run_reps(line, _Clock(t0 + TIME_BUDGET_S), trace_points > 0)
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
def compare(req: CompareRequest) -> Response:
    total = 0.0
    for s in req.scenarios:
        try:
            total += _check_size(s.line)
        except RunTooLarge as e:
            raise RunTooLarge(f"Scenario '{s.name}': {e.message}") from None
    if total > MAX_VISITS:
        raise RunTooLarge(
            f"Together the scenarios need about {total:,.0f} station visits, limit "
            f"{MAX_VISITS:,}. Use fewer replications, a shorter horizon or fewer scenarios."
        )
    t0 = time.perf_counter()
    clock = _Clock(t0 + TIME_BUDGET_S)
    runs = [_run_reps(s.line, clock, False) for s in req.scenarios]
    results = [
        ScenarioResult(
            name=s.name,
            summary=summarise(s.line, reps),
            vs_baseline=None if i == 0 else _delta(runs[0], reps),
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
