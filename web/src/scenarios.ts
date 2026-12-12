import { exportLine, label, parseLine } from "./line";
import type { CompareResponse, Line, Scenario, Station } from "./types";

export const MAX_SCENARIOS = 4;

/** A new scenario name not yet used, like "Scenario 2". */
export function nextName(scenarios: Scenario[]): string {
  const used = new Set(scenarios.map((s) => s.name));
  for (let i = scenarios.length + 1; ; i++) if (!used.has(`Scenario ${i}`)) return `Scenario ${i}`;
}

/** Scenarios must share run settings (common random numbers need the same
 * seed, horizon and replications). The baseline's settings win. */
export function syncRun(scenarios: Scenario[], run: Line["run"]): Scenario[] {
  return scenarios.map((s) => (s.line.run === run ? s : { ...s, line: { ...s.line, run } }));
}

let seq = 0;
/** A fresh client-side scenario id. */
export function newId(): string {
  seq += 1;
  return `sc${Date.now().toString(36)}${seq}`;
}

/** Give every scenario an id (files and old saves have none). */
export function withIds(scenarios: Scenario[]): Scenario[] {
  const seen = new Set<string>();
  return scenarios.map((s) => {
    const id = s.id && !seen.has(s.id) ? s.id : newId();
    seen.add(id);
    return s.id === id ? s : { ...s, id };
  });
}

export type QuickChange = "machine" | "buffer" | "faster";

export function quickChange(line: Line, stationId: string, kind: QuickChange): { line: Line; name: string } | null {
  const i = line.stations.findIndex((s) => s.id === stationId);
  if (i < 0) return null;
  const s = line.stations[i];
  let next: Station;
  let name: string;
  if (kind === "machine") {
    const m = s.machines ?? 1;
    if (m >= 50) return null;
    next = { ...s, machines: m + 1 };
    name = `+1 machine at ${label(s)}`;
  } else if (kind === "buffer") {
    // the buffer that protects the bottleneck from starving is the one in front of it
    if (s.buffer === null || s.buffer === undefined) return null;
    // with an always-full release the first station's buffer is ignored by the model
    if (i === 0 && (line.source?.type ?? "saturated") === "saturated") return null;
    next = { ...s, buffer: s.buffer * 2 || 2 };
    name = `Buffer ×2 before ${label(s)}`;
  } else {
    const d = s.process_time;
    const f = 0.9;
    const scaled =
      d.type === "deterministic"
        ? { ...d, value: d.value * f }
        : d.type === "uniform"
          ? { ...d, low: d.low * f, high: d.high * f }
          : d.type === "triangular"
            ? { ...d, low: d.low * f, mode: d.mode * f, high: d.high * f }
            : d.type === "exponential"
              ? { ...d, mean: d.mean * f }
              : { ...d, mean: d.mean * f, sd: d.sd * f };
    next = { ...s, process_time: roundDist(scaled) };
    name = `${label(s)} 10% faster`;
  }
  const stations = [...line.stations];
  stations[i] = next;
  return { line: { ...line, stations }, name: name.slice(0, 60) };
}

function roundDist<T extends object>(d: T): T {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(d)) out[k] = typeof v === "number" ? Math.round(v * 1000) / 1000 : v;
  return out as T;
}

/** What a comparison depends on: the models, in order. Names of scenarios,
 * lines and stations are labels and leave the result as it is. */
export function compareKey(scenarios: Scenario[]): string {
  return JSON.stringify(
    scenarios.map((s) => ({ ...s.line, name: undefined, stations: s.line.stations.map((x) => ({ ...x, name: undefined })) })),
  );
}

const csvCell = (v: unknown) => {
  if (v === null || v === undefined) return "";
  let t = String(v);
  // text that a spreadsheet would run as a formula is kept as text
  if (typeof v === "string" && /^[=+\-@\t\r]/.test(t)) t = `'${t}`;
  return /[",\n\r]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
};

/** Long-format CSV: one row per scenario × measure, plus station rows.
 * Shares (utilisation, OEE, scrap…) are fractions from 0 to 1. */
export function compareCsv(res: CompareResponse): string {
  const rows: unknown[][] = [
    [
      "scenario",
      "station_id",
      "station_name",
      "measure",
      "unit",
      "mean",
      "ci95_half_width",
      "delta_vs_baseline",
      "delta_ci95_half_width",
      "significant",
    ],
  ];
  const units = { throughput_per_hour: "jobs/h", avg_cycle_time: "min", avg_wip: "jobs" } as const;
  for (const sc of res.scenarios) {
    const s = sc.summary;
    for (const k of ["throughput_per_hour", "avg_cycle_time", "avg_wip"] as const) {
      const d = sc.vs_baseline?.[k];
      const comparable = !!d && d.mean !== null;
      rows.push([
        sc.name,
        "",
        "",
        k,
        units[k],
        s[k].mean,
        s[k].half_width,
        d?.mean ?? "",
        d?.half_width ?? "",
        sc.vs_baseline && comparable ? sc.vs_baseline.significant[k] : "",
      ]);
    }
    const bn = s.stations.find((x) => x.id === s.bottleneck);
    rows.push([sc.name, s.bottleneck ?? "", bn?.name ?? "", "bottleneck", "", "", "", "", "", ""]);
    rows.push([sc.name, "", "", "scrap_rate", "fraction", s.scrap_rate.mean, s.scrap_rate.half_width, "", "", ""]);
    rows.push([sc.name, "", "", "loss_probability", "fraction", s.loss_probability.mean, s.loss_probability.half_width, "", "", ""]);
    for (const st of s.stations) {
      for (const k of ["utilisation", "blocked", "starved", "down", "off_shift", "oee", "sole_bottleneck"] as const)
        rows.push([sc.name, st.id, st.name, k, "fraction", st[k].mean, st[k].half_width, "", "", ""]);
      rows.push([sc.name, st.id, st.name, "avg_queue", "jobs", st.avg_queue.mean, st.avg_queue.half_width, "", "", ""]);
    }
  }
  return rows.map((r) => r.map(csvCell).join(",")).join("\n") + "\n";
}

export function scenariosJson(scenarios: Scenario[]): string {
  return JSON.stringify({ scenarios: scenarios.map((s) => ({ name: s.name, line: JSON.parse(exportLine(s.line)) })) }, null, 2) + "\n";
}

export const BASELINE = "Baseline";

/** Problem with a scenario name, or null. Names must be unique (the server
 * pairs results by them) and 1 to 60 characters. */
export function nameError(name: string, others: string[]): string | null {
  const n = name.trim();
  if (!n) return "A scenario needs a name.";
  if (n.length > 60) return "Keep scenario names to 60 characters.";
  if (others.includes(n)) return `There is already a scenario called "${n}".`;
  return null;
}

/** A unique name based on `want`: "X", then "X (2)", "X (3)"… */
export function uniqueName(want: string, scenarios: Scenario[]): string {
  const used = new Set(scenarios.map((s) => s.name));
  const base = want.trim().slice(0, 54) || "Scenario";
  if (!used.has(base)) return base;
  for (let i = 2; ; i++) if (!used.has(`${base} (${i})`)) return `${base} (${i})`;
}

/** Read a saved or imported file: a scenario set ({"scenarios": [...]}) or a
 * single line. Throws on structural problems, like parseLine. */
export function parseScenarios(text: string): {
  scenarios: Scenario[];
  dropped: string[];
  cut: number;
  /** Names of scenarios whose run settings were replaced by the baseline's. */
  synced: string[];
} {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch (e) {
    throw new Error(`Not valid JSON: ${(e as Error).message}`);
  }
  const list = (data as { scenarios?: unknown } | null)?.scenarios;
  if (!Array.isArray(list)) {
    const { line, dropped } = parseLine(text);
    return { scenarios: withIds([{ name: BASELINE, line }]), dropped, cut: 0, synced: [] };
  }
  if (!list.length) throw new Error('"scenarios" is empty.');
  const out: Scenario[] = [];
  const dropped: string[] = [];
  list.slice(0, MAX_SCENARIOS).forEach((item, i) => {
    const it = item as { name?: unknown; line?: unknown; id?: unknown } | null;
    if (!it || typeof it !== "object" || !it.line) throw new Error(`Scenario ${i + 1} has no line.`);
    let parsed;
    try {
      parsed = parseLine(JSON.stringify(it.line));
    } catch (e) {
      throw new Error(`Scenario ${i + 1}: ${(e as Error).message}`);
    }
    dropped.push(...parsed.dropped.map((d) => `scenarios[${i}].${d}`));
    const fallback = i === 0 ? BASELINE : `Scenario ${i + 1}`;
    const want = typeof it.name === "string" && it.name.trim() ? it.name : fallback;
    out.push({ name: uniqueName(want, out), line: parsed.line, ...(typeof it.id === "string" ? { id: it.id } : {}) });
  });
  const runKey = (l: Line) => JSON.stringify([l.run?.horizon, l.run?.warmup, l.run?.replications, l.run?.seed]);
  const synced = out.slice(1).filter((s) => runKey(s.line) !== runKey(out[0].line)).map((s) => s.name);
  return {
    scenarios: withIds(syncRun(out, out[0].line.run)),
    dropped,
    cut: Math.max(0, list.length - MAX_SCENARIOS),
    synced,
  };
}
