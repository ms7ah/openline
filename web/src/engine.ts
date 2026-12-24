/** The simulation engine in the visitor's browser (static builds, see scripts/build_pages.py). */
import { useSyncExternalStore } from "react";

export type Action = "simulate" | "compare";

export type ToWorker =
  | { type: "boot"; runtime: string; packages: string[]; wheels: string[] }
  | { type: "run"; id: number; action: Action; body: string; points: number };

export type FromWorker =
  | { type: "ready" }
  | { type: "failed"; message: string }
  | { type: "done"; id: number; status: number; text: string }
  | { type: "crashed"; id: number; message: string };

interface Config {
  runtime: string;
  packages: string[];
  wheels: string[];
  examples: string;
}

/** Set by the static build; without it the UI talks to the HTTP API. */
export const LOCAL: Config | null = import.meta.env.VITE_ENGINE ? JSON.parse(import.meta.env.VITE_ENGINE) : null;

const absolute = (path: string) => new URL(path, document.baseURI).href;

export const examplesUrl = () => absolute(LOCAL!.examples);

interface Job {
  resolve: (r: { status: number; text: string }) => void;
  reject: (e: Error) => void;
}

interface Engine {
  worker: Worker;
  ready: Promise<void>;
  jobs: Map<number, Job>;
}

let engine: Engine | null = null;
let nextId = 1;
let loading = false;
const listeners = new Set<() => void>();

function setLoading(v: boolean) {
  loading = v;
  listeners.forEach((f) => f());
}

function stop(e: Engine, why: Error) {
  e.worker.terminate();
  if (engine === e) engine = null;
  e.jobs.forEach((j) => j.reject(why));
  e.jobs.clear();
}

function start(): Engine {
  const worker = new Worker(new URL("./engine.worker.ts", import.meta.url), { type: "module" });
  const jobs: Engine["jobs"] = new Map();
  let settle: { resolve: () => void; reject: (e: Error) => void };
  const ready = new Promise<void>((resolve, reject) => (settle = { resolve, reject }));
  ready.catch(() => {}); // reported by whoever runs a job
  const e: Engine = { worker, ready, jobs };
  const fail = (message: string) => {
    const why = new Error(message);
    settle.reject(why);
    stop(e, why);
    setLoading(false);
  };
  worker.onmessage = ({ data: m }: MessageEvent<FromWorker>) => {
    if (m.type === "ready") {
      settle.resolve();
      setLoading(false);
    } else if (m.type === "failed") {
      fail(m.message);
    } else {
      const job = jobs.get(m.id);
      jobs.delete(m.id);
      if (m.type === "done") job?.resolve(m);
      else {
        job?.reject(new Error(m.message));
        stop(e, new Error(m.message)); // Python may be left in a bad state: start fresh next time
      }
    }
  };
  worker.onerror = (ev) => fail(ev.message || "The simulator could not be loaded.");
  const { runtime, packages, wheels } = LOCAL!;
  const boot: ToWorker = { type: "boot", runtime: absolute(runtime), packages, wheels: wheels.map(absolute) };
  worker.postMessage(boot);
  engine = e;
  setLoading(true);
  return e;
}

/** Download and start Python ahead of the first run. */
export function warmUp() {
  if (LOCAL && !engine) start();
}

export class EngineUnavailable extends Error {}

export async function runLocal(action: Action, body: string, points: number, signal?: AbortSignal) {
  const aborted = () => new DOMException("Aborted", "AbortError");
  if (signal?.aborted) throw aborted();
  const e = engine ?? start();
  try {
    await e.ready;
  } catch (err) {
    throw signal?.aborted ? aborted() : new EngineUnavailable((err as Error).message);
  }
  if (signal?.aborted) throw aborted();
  if (engine !== e) return runLocal(action, body, points, signal); // replaced while waiting
  return new Promise<{ status: number; text: string }>((resolve, reject) => {
    const id = nextId++;
    // Python can't be interrupted from outside, so a cancelled run ends with its worker
    const onAbort = () => {
      if (!e.jobs.delete(id)) return;
      reject(aborted());
      stop(e, aborted());
      start();
    };
    const done = () => signal?.removeEventListener("abort", onAbort);
    e.jobs.set(id, {
      resolve: (r) => (done(), resolve(r)),
      reject: (err) => (done(), reject(err)),
    });
    signal?.addEventListener("abort", onAbort, { once: true });
    const m: ToWorker = { type: "run", id, action, body, points };
    e.worker.postMessage(m);
  });
}

/** True while the browser downloads and starts the engine. */
export function useEngineLoading(): boolean {
  return useSyncExternalStore(
    (f) => (listeners.add(f), () => listeners.delete(f)),
    () => loading,
  );
}
