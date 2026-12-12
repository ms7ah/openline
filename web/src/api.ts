import type { ApiError, CompareResponse, Example, Line, Scenario, SimulateResponse } from "./types";

const BASE = import.meta.env.VITE_API_BASE ?? "";

export class RequestFailed extends Error {
  constructor(
    public status: number,
    public body: ApiError,
  ) {
    super(body.message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, init);
  } catch {
    throw new RequestFailed(0, {
      error: "network",
      message: "Could not reach the simulation server. Check your connection and try again.",
    });
  }
  const text = await res.text();
  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    body = null;
  }
  if (!res.ok) {
    const err =
      body && typeof body === "object" && "message" in body
        ? (body as ApiError)
        : {
            error: "http",
            message:
              res.status === 504
                ? "The server took too long. Try fewer replications or a shorter horizon."
                : `The server answered ${res.status}.`,
          };
    throw new RequestFailed(res.status, err);
  }
  return body as T;
}

export function fetchExamples(): Promise<Example[]> {
  return call<Example[]>("/api/examples");
}

export function simulate(line: Line, signal?: AbortSignal): Promise<SimulateResponse> {
  return call<SimulateResponse>("/api/simulate?trace_points=400", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(line),
    signal,
  });
}

export function compare(scenarios: Scenario[], signal?: AbortSignal): Promise<CompareResponse> {
  return call<CompareResponse>("/api/compare?trace_points=400", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ scenarios: scenarios.map(({ name, line }) => ({ name, line })) }),
    signal,
  });
}
