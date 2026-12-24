import { EngineUnavailable, examplesUrl, LOCAL, runLocal, type Action } from "./engine";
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

const POINTS = 400; // resolution of the WIP trace

function parse<T>(status: number, text: string): T {
  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    body = null;
  }
  if (status >= 200 && status < 300) return body as T;
  const err =
    body && typeof body === "object" && "message" in body
      ? (body as ApiError)
      : {
          error: "http",
          message:
            status === 504
              ? "The server took too long. Try fewer replications or a shorter horizon."
              : `The server answered ${status}.`,
        };
  throw new RequestFailed(status, err);
}

async function http<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, init);
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new RequestFailed(0, {
      error: "network",
      message: "Could not reach the simulation server. Check your connection and try again.",
    });
  }
  return parse<T>(res.status, await res.text());
}

async function post<T>(action: Action, data: unknown, signal?: AbortSignal): Promise<T> {
  const body = JSON.stringify(data);
  if (!LOCAL) {
    return http<T>(`${BASE}/api/${action}?trace_points=${POINTS}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body,
      signal,
    });
  }
  try {
    const r = await runLocal(action, body, POINTS, signal);
    return parse<T>(r.status, r.text);
  } catch (e) {
    if (e instanceof RequestFailed || (e as Error).name === "AbortError") throw e;
    console.error(e);
    if (!(e instanceof EngineUnavailable)) {
      throw new RequestFailed(500, { error: "internal", message: "Unexpected error in the simulator. Please report this line." });
    }
    throw new RequestFailed(0, {
      error: "engine",
      message: "The simulator could not be downloaded. Check your connection and press Run again.",
    });
  }
}

export function fetchExamples(): Promise<Example[]> {
  return http<Example[]>(LOCAL ? examplesUrl() : `${BASE}/api/examples`);
}

export function simulate(line: Line, signal?: AbortSignal): Promise<SimulateResponse> {
  return post<SimulateResponse>("simulate", line, signal);
}

export function compare(scenarios: Scenario[], signal?: AbortSignal): Promise<CompareResponse> {
  return post<CompareResponse>("compare", { scenarios: scenarios.map(({ name, line }) => ({ name, line })) }, signal);
}
