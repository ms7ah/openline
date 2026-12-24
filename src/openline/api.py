"""HTTP API: run a line or compare scenarios over JSON.

Deployed as a Vercel Function (see ``app.py`` at the repo root). The work and
its guards live in ``service.py``; a run that is too large gets HTTP 413 and
never runs into the function timeout silently.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .model import Line
from .service import (
    COMPARE_CPU_BUDGET_S,
    COMPARE_MAX_VISITS,
    CPU_BUDGET_S,
    MAX_TRACE_POINTS,
    MAX_VISITS,
    CompareRequest,
    CompareResponse,
    RunTooLarge,
    SimulateResponse,
    __version__,
    compare_lines,
    examples_list,
    invalid_input,
    simulate_line,
)

app = FastAPI(
    title="OpenLine API",
    version=__version__,
    summary="Discrete-event simulation of production lines.",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"])


def _error(status: int, code: str, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code, "message": message, **extra})


@app.exception_handler(RequestValidationError)
async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
    body = invalid_input(exc.errors())
    return JSONResponse(status_code=422, content=body)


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
    return examples_list()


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
    found = next((e for e in examples_list() if e["id"] == example_id), None)
    if found is None:
        ids = ", ".join(e["id"] for e in examples_list())
        return _error(404, "not_found", f"No example '{example_id}'. Try: {ids}.")
    data = found["line"]
    overrides = {"horizon": horizon, "warmup": warmup, "replications": replications, "seed": seed}
    data["run"].update({k: v for k, v in overrides.items() if v is not None})
    try:
        line = Line.model_validate(data)
    except ValidationError as e:
        raise RequestValidationError(e.errors()) from None
    return _json(simulate_line(line, trace_points))


@app.post("/api/simulate", response_model=SimulateResponse)
def simulate(
    line: Line,
    trace_points: Annotated[int, Query(ge=0, le=MAX_TRACE_POINTS)] = 0,
) -> Response:
    return _json(simulate_line(line, trace_points))


@app.post("/api/compare", response_model=CompareResponse)
def compare(
    req: CompareRequest,
    trace_points: Annotated[int, Query(ge=0, le=MAX_TRACE_POINTS)] = 0,
) -> Response:
    return _json(compare_lines(req, trace_points))


__all__ = ["app"]
