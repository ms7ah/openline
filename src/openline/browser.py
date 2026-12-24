"""The API without a server: the web UI calls this inside Pyodide.

Takes and returns the same JSON as ``/api/simulate`` and ``/api/compare``
(see ``web/src/engine.worker.ts``), so the UI does not care where a run
happened. It must not import FastAPI, which is not shipped to the browser.
"""

from __future__ import annotations

import json

from pydantic import ValidationError

from .model import Line
from .service import CompareRequest, RunTooLarge, compare_lines, invalid_input, simulate_line


def call(action: str, body: str, trace_points: int = 0) -> tuple[int, str]:
    """Run ``action`` ("simulate" or "compare"); return an HTTP-like status and JSON text."""
    try:
        data = json.loads(body)
        if action == "simulate":
            res = simulate_line(Line.model_validate(data), trace_points)
        elif action == "compare":
            res = compare_lines(CompareRequest.model_validate(data), trace_points)
        else:
            raise ValueError(f"unknown action {action!r}")
    except ValidationError as e:
        return 422, json.dumps(invalid_input(e.errors()))
    except RunTooLarge as e:
        return 413, json.dumps({"error": "run_too_large", "message": e.message})
    # Pydantic's JSON writer turns NaN/inf into null, as the HTTP API does.
    return 200, res.model_dump_json(by_alias=True)
