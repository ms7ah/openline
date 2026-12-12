import type { Distribution, DistType, Failures, Line, Source, Station } from "./types";

export const DIST_LABELS: Record<DistType, string> = {
  deterministic: "Fixed",
  exponential: "Exponential",
  uniform: "Uniform",
  triangular: "Triangular",
  normal: "Normal",
  lognormal: "Lognormal",
};

export function distMean(d: Distribution): number {
  switch (d.type) {
    case "deterministic":
      return d.value;
    case "uniform":
      return (d.low + d.high) / 2;
    case "triangular":
      return (d.low + d.mode + d.high) / 3;
    default:
      return d.mean;
  }
}

/** A distribution of another type with about the same mean. */
export function convertDist(d: Distribution, type: DistType): Distribution {
  const m = Math.max(distMean(d), 0.01);
  const r = (x: number) => Math.round(x * 100) / 100;
  switch (type) {
    case "deterministic":
      return { type, value: r(m) };
    case "exponential":
      return { type, mean: r(m) };
    case "uniform":
      return { type, low: r(m * 0.5), high: r(m * 1.5) };
    case "triangular":
      return { type, low: r(m * 0.5), mode: r(m), high: r(m * 1.5) };
    case "normal":
      return { type, mean: r(m), sd: r(m * 0.2) };
    case "lognormal":
      return { type, mean: r(m), sd: r(m * 0.5) };
  }
}

export function describeDist(d: Distribution): string {
  const f = (x: number) => (typeof x === "number" && Number.isFinite(x) ? String(parseFloat(x.toFixed(2))) : "?");
  switch (d.type) {
    case "deterministic":
      return `${f(d.value)} min`;
    case "exponential":
      return `exp ${f(d.mean)} min`;
    case "uniform":
      return `U(${f(d.low)}, ${f(d.high)})`;
    case "triangular":
      return `T(${f(d.low)}, ${f(d.mode)}, ${f(d.high)})`;
    case "normal":
      return `N(${f(d.mean)}, ${f(d.sd)})`;
    case "lognormal":
      return `LN(${f(d.mean)}, ${f(d.sd)})`;
  }
}

export function failureMeans(f: Failures): { mtbf: number; mttr: number } | null {
  if ("mtbf" in f) return { mtbf: f.mtbf, mttr: f.mttr };
  return null; // full distributions: edited as JSON only
}

export function label(s: Station): string {
  return s.name || s.id;
}

/** Next unused id like "s4". Ids are stable: random numbers are drawn per id. */
export function nextId(line: Line): string {
  const used = new Set(line.stations.map((s) => s.id));
  for (let i = line.stations.length + 1; ; i++) {
    if (!used.has(`s${i}`)) return `s${i}`;
  }
}

export function newStation(line: Line): Station {
  const id = nextId(line);
  return {
    id,
    name: `Station ${line.stations.length + 1}`,
    process_time: { type: "exponential", mean: 5 },
    machines: 1,
    buffer: 5,
  };
}

export const BLANK_LINE: Line = {
  name: "My line",
  source: { type: "saturated" },
  stations: [
    { id: "s1", name: "Station 1", process_time: { type: "exponential", mean: 4 }, machines: 1 },
    { id: "s2", name: "Station 2", process_time: { type: "exponential", mean: 5 }, machines: 1, buffer: 5 },
  ],
  run: { horizon: 9600, warmup: 480, replications: 20, seed: 12345 },
};

/** Parse user-supplied JSON into a Line. Throws with a readable message if
 * the file is not a line at all; unknown keys are dropped and reported, and
 * values the engine would reject are left for validateLine to flag in place. */
export function parseLine(text: string): { line: Line; dropped: string[] } {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch (e) {
    throw new Error(`Not valid JSON: ${(e as Error).message}`);
  }
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    throw new Error('Expected a JSON object with a "stations" list.');
  }
  const raw = data as Line;
  if (!Array.isArray(raw.stations) || raw.stations.length === 0) {
    throw new Error('The line needs a non-empty "stations" list.');
  }
  raw.stations.forEach((s, i) => {
    if (!s || typeof s !== "object" || Array.isArray(s)) throw new Error(`Station ${i + 1} is not an object.`);
    if (typeof s.id !== "string") throw new Error(`Station ${i + 1} has no id.`);
    const d = s.process_time as unknown;
    if (!d || typeof d !== "object" || !((d as Distribution).type in DIST_LABELS))
      throw new Error(`Station '${s.id}' has no valid process_time (one of ${Object.keys(DIST_LABELS).join(", ")}).`);
  });
  const src = raw.source as unknown;
  if (src !== undefined) {
    const t = (src as Source | null)?.type;
    if (t !== "saturated" && t !== "arrivals" && t !== "conwip")
      throw new Error('"source" must have type saturated, arrivals or conwip.');
    if (t === "arrivals" && !(src as { interarrival?: Distribution }).interarrival?.type)
      throw new Error("Arrivals need an interarrival distribution.");
  }
  if (raw.calendar && !Array.isArray(raw.calendar.periods))
    throw new Error('"calendar" needs a "periods" list.');
  if (raw.run !== undefined && (typeof raw.run !== "object" || raw.run === null))
    throw new Error('"run" must be an object.');
  return stripUnknown(raw);
}

export function exportLine(line: Line): string {
  return JSON.stringify(line, null, 2) + "\n";
}

/** Move station at index `from` to index `to`. */
export function moveStation(line: Line, from: number, to: number): Line {
  const stations = [...line.stations];
  const [s] = stations.splice(from, 1);
  stations.splice(to, 0, s);
  return { ...line, stations };
}

/** Map a server error field like "stations.2.process_time.mean" to a station index. */
export function stationIndexOf(field: string): number | null {
  const m = /^stations\.(\d+)/.exec(field);
  return m ? Number(m[1]) : null;
}

// --- validation (mirrors the server's rules so problems show where they are) ---

export interface FieldError {
  field: string;
  message: string;
}

const isNum = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);

const DIST_KEYS: Record<DistType, string[]> = {
  deterministic: ["value"],
  exponential: ["mean"],
  uniform: ["low", "high"],
  triangular: ["low", "mode", "high"],
  normal: ["mean", "sd"],
  lognormal: ["mean", "sd"],
};

export function validateDist(d: unknown, at: string, positiveMean = false): FieldError[] {
  const out: FieldError[] = [];
  const e = (field: string, message: string) => out.push({ field: `${at}.${field}`, message });
  if (!d || typeof d !== "object" || !("type" in d) || !((d as Distribution).type in DIST_KEYS)) {
    return [{ field: at, message: "Choose a distribution" }];
  }
  const x = d as Record<string, unknown> & Distribution;
  for (const k of DIST_KEYS[x.type]) {
    if (!isNum(x[k])) e(k, "Enter a number");
    else if ((x[k] as number) < 0) e(k, "Must be 0 or more");
  }
  if (out.length) return out;
  switch (x.type) {
    case "exponential":
    case "lognormal":
    case "normal":
      if (x.mean <= 0) e("mean", "Must be above 0");
      if (x.type === "lognormal" && x.sd <= 0) e("sd", "Must be above 0");
      if (x.type === "normal" && x.sd > x.mean / 2)
        e("sd", `At most half the mean (${x.mean / 2}); use Lognormal for more spread`);
      break;
    case "uniform":
      if (x.high < x.low) e("high", "Max must be at least Min");
      break;
    case "triangular":
      if (!(x.low <= x.mode && x.mode <= x.high)) e("mode", "Need Min ≤ Mode ≤ Max");
      else if (x.low >= x.high) e("high", "Max must be above Min");
      break;
  }
  if (positiveMean && !out.length && distMean(x) <= 0) out.push({ field: at, message: "Mean must be above 0" });
  return out;
}

/** Problems the server would reject, found before sending. */
export function validateLine(line: Line): FieldError[] {
  const out: FieldError[] = [];
  const e = (field: string, message: string) => out.push({ field, message });
  const ids = new Map<string, number>();
  line.stations.forEach((s, i) => {
    const at = `stations.${i}`;
    if (!s.id?.trim()) e(`${at}.id`, "Id can't be empty");
    else if (ids.has(s.id)) e(`${at}.id`, `Same id as station ${ids.get(s.id)! + 1}; ids must be unique`);
    else ids.set(s.id, i);
    out.push(...validateDist(s.process_time, `${at}.process_time`));
    const m = s.machines ?? 1;
    if (!Number.isInteger(m) || m < 1 || m > 50) e(`${at}.machines`, "1 to 50 machines");
    if (s.buffer !== null && s.buffer !== undefined && (!Number.isInteger(s.buffer) || s.buffer < 0))
      e(`${at}.buffer`, "Whole number, 0 or more");
    const sc = s.scrap ?? 0;
    if (!isNum(sc) || sc < 0 || sc >= 1) e(`${at}.scrap`, "Scrap must be 0 to 99%");
    if (s.failures) {
      if ("mtbf" in s.failures) {
        if (!isNum(s.failures.mtbf) || s.failures.mtbf < 0.01) e(`${at}.failures.mtbf`, "At least 0.01 min");
        if (!isNum(s.failures.mttr) || s.failures.mttr <= 0) e(`${at}.failures.mttr`, "Must be above 0");
      } else {
        out.push(...validateDist(s.failures.ttf, `${at}.failures.ttf`, true));
        out.push(...validateDist(s.failures.ttr, `${at}.failures.ttr`, true));
      }
    }
  });
  const src = line.source;
  if (src?.type === "arrivals") out.push(...validateDist(src.interarrival, "source.interarrival", true));
  if (src?.type === "conwip" && (!Number.isInteger(src.wip) || src.wip < 1)) e("source.wip", "Whole number, 1 or more");
  const run = line.run ?? {};
  const horizon = run.horizon ?? 9600;
  const warmup = run.warmup ?? 480;
  if (!isNum(horizon) || horizon <= 0) e("run.horizon", "Must be above 0");
  if (!isNum(warmup) || warmup < 0) e("run.warmup", "Must be 0 or more");
  else if (isNum(horizon) && warmup >= horizon) e("run.warmup", "Warm-up must be shorter than the horizon");
  const reps = run.replications ?? 30;
  if (!Number.isInteger(reps) || reps < 1 || reps > 1000) e("run.replications", "1 to 1000");
  if (line.calendar) {
    const ps = line.calendar.periods ?? [];
    if (!ps.length) e("calendar", "Add at least one period");
    ps.forEach((p, i) => {
      if (!isNum(p.minutes) || p.minutes < 1) e(`calendar.periods.${i}.minutes`, "At least 1 min");
    });
    if (ps.length && !ps.some((p) => p.working !== false)) e("calendar", "At least one period must be working time");
  }
  return out;
}

/** "stations.2.process_time.sd" -> "Station 3 › Process time › sd" */
export function fieldLabel(field: string, line?: Line): string {
  const parts = field.split(".");
  const names: Record<string, string> = {
    process_time: "Process time",
    interarrival: "Time between arrivals",
    failures: "Breakdowns",
    ttf: "Time to failure",
    ttr: "Time to repair",
    buffer: "Buffer",
    machines: "Machines",
    scrap: "Scrap",
    run: "Run",
    source: "Release",
    calendar: "Shift calendar",
    periods: "Period",
    warmup: "Warm-up",
    horizon: "Horizon",
    replications: "Replications",
    wip: "WIP cap",
    sd: "Std dev",
    low: "Min",
    high: "Max",
  };
  const out: string[] = [];
  for (let i = 0; i < parts.length; i++) {
    const p = parts[i];
    if (p === "stations" && /^\d+$/.test(parts[i + 1] ?? "")) {
      const k = Number(parts[++i]);
      const s = line?.stations[k];
      out.push(s ? `Station ${k + 1} (${label(s)})` : `Station ${k + 1}`);
    } else if (/^\d+$/.test(p)) out.push(String(Number(p) + 1));
    else out.push(names[p] ?? p);
  }
  return out.join(" › ");
}

const STATION_KEYS = new Set(["id", "name", "process_time", "machines", "buffer", "failures", "scrap"]);
const LINE_KEYS = new Set(["name", "source", "stations", "calendar", "run"]);
const RUN_KEYS = new Set(["horizon", "warmup", "replications", "seed"]);

/** Drop keys the engine does not know, returning their paths. */
export function stripUnknown(line: Line): { line: Line; dropped: string[] } {
  const dropped: string[] = [];
  const pick = <T extends object>(o: T, keys: Set<string>, at: string): T => {
    const r: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(o)) {
      if (keys.has(k)) r[k] = v;
      else dropped.push(at ? `${at}.${k}` : k);
    }
    return r as T;
  };
  const l = pick(line, LINE_KEYS, "");
  l.stations = line.stations.map((s, i) => pick(s, STATION_KEYS, `stations.${i}`));
  if (line.run && typeof line.run === "object") l.run = pick(line.run, RUN_KEYS, "run");
  return { line: l, dropped };
}
