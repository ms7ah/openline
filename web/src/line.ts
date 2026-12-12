import type { Distribution, DistType, Failures, Line, Station } from "./types";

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
  const f = (x: number) => (Number.isInteger(x) ? String(x) : x.toFixed(2).replace(/0+$/, ""));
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

/** Parse user-supplied JSON into a Line. Throws with a readable message. */
export function parseLine(text: string): Line {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch (e) {
    throw new Error(`Not valid JSON: ${(e as Error).message}`);
  }
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    throw new Error("Expected a JSON object with a \"stations\" list.");
  }
  const line = data as Line;
  if (!Array.isArray(line.stations) || line.stations.length === 0) {
    throw new Error("The line needs a non-empty \"stations\" list.");
  }
  for (const [i, s] of line.stations.entries()) {
    if (typeof s?.id !== "string" || !s.id) throw new Error(`Station ${i + 1} has no id.`);
    if (typeof s.process_time?.type !== "string")
      throw new Error(`Station '${s.id}' has no process_time.`);
  }
  return line;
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
