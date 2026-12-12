import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { distMean } from "./line";
import {
  compareCsv,
  compareKey,
  nameError,
  nextName,
  parseScenarios,
  quickChange,
  scenariosJson,
  syncRun,
  uniqueName,
} from "./scenarios";
import type { CompareResponse, Estimate, Line, Scenario, StationSummary, Summary } from "./types";

const four: Line = JSON.parse(
  readFileSync(fileURLToPath(new URL("../../src/openline/examples/four_station.json", import.meta.url)), "utf8"),
);

describe("quickChange", () => {
  it("adds a machine without touching other stations", () => {
    const q = quickChange(four, "weld", "machine")!;
    const i = four.stations.findIndex((s) => s.id === "weld");
    expect(q.line.stations[i].machines).toBe((four.stations[i].machines ?? 1) + 1);
    expect(q.line.stations.filter((_, j) => j !== i)).toEqual(four.stations.filter((_, j) => j !== i));
    expect(q.name).toMatch(/^\+1 machine at /);
    expect(four.stations[i].machines ?? 1).toBe(1); // input not mutated
  });
  it("doubles the buffer in front, and refuses an unlimited one", () => {
    const q = quickChange(four, "weld", "buffer")!;
    const i = four.stations.findIndex((s) => s.id === "weld");
    expect(q.line.stations[i].buffer).toBe((four.stations[i].buffer as number) * 2);
    const zero = { ...four, stations: four.stations.map((s) => (s.id === "weld" ? { ...s, buffer: 0 } : s)) };
    expect(quickChange(zero, "weld", "buffer")!.line.stations[i].buffer).toBe(2);
    const inf = { ...four, stations: four.stations.map((s) => (s.id === "weld" ? { ...s, buffer: null } : s)) };
    expect(quickChange(inf, "weld", "buffer")).toBeNull();
  });
  it("cuts the mean process time by 10% for every distribution", () => {
    for (const s of four.stations) {
      const q = quickChange(four, s.id, "faster")!;
      const after = q.line.stations.find((x) => x.id === s.id)!.process_time;
      expect(distMean(after)).toBeCloseTo(distMean(s.process_time)! * 0.9, 2);
      expect(after.type).toBe(s.process_time.type);
    }
  });
  it("skips the first buffer when the release is always full", () => {
    expect(quickChange(four, four.stations[0].id, "buffer")).toBeNull();
    const arrivals: Line = { ...four, source: { type: "arrivals", interarrival: { type: "exponential", mean: 6 } } };
    const first = { ...arrivals, stations: arrivals.stations.map((s, i) => (i === 0 ? { ...s, buffer: 4 } : s)) };
    expect(quickChange(first, four.stations[0].id, "buffer")!.line.stations[0].buffer).toBe(8);
  });
  it("returns null for an unknown station", () => {
    expect(quickChange(four, "nope", "machine")).toBeNull();
  });
});

describe("names", () => {
  const sc: Scenario[] = [
    { name: "Baseline", line: four },
    { name: "Scenario 2", line: four },
  ];
  it("validates", () => {
    expect(nameError("  ", [])).toMatch(/needs a name/);
    expect(nameError("Baseline", ["Baseline"])).toMatch(/already/);
    expect(nameError("x".repeat(61), [])).toMatch(/60/);
    expect(nameError(" ok ", ["Baseline"])).toBeNull();
  });
  it("makes unique names", () => {
    expect(nextName(sc)).toBe("Scenario 3");
    expect(uniqueName("Baseline", sc)).toBe("Baseline (2)");
    expect(uniqueName("New", sc)).toBe("New");
  });
});

describe("run settings", () => {
  it("syncRun copies the baseline run to all scenarios", () => {
    const run = { ...four.run, replications: 7 };
    const out = syncRun([{ name: "a", line: four }, { name: "b", line: { ...four, run: { ...four.run, seed: 1 } } }], run);
    expect(out.every((s) => s.line.run === run)).toBe(true);
  });
});

describe("parseScenarios", () => {
  it("reads a single line as a baseline", () => {
    const r = parseScenarios(JSON.stringify(four));
    expect(r.scenarios).toHaveLength(1);
    expect(r.scenarios[0].name).toBe("Baseline");
  });
  it("round-trips an export", () => {
    const sc: Scenario[] = [
      { name: "Baseline", line: four },
      { name: "+1 weld", line: quickChange(four, "weld", "machine")!.line },
    ];
    const back = parseScenarios(scenariosJson(sc));
    expect(back.scenarios.map(({ name, line }) => ({ name, line }))).toEqual(sc);
    expect(new Set(back.scenarios.map((s) => s.id)).size).toBe(2);
    expect(back.synced).toEqual([]);
    expect(back.dropped).toEqual([]);
  });
  it("fixes names, keeps four, aligns run settings and reports junk", () => {
    const other = { ...four, run: { ...four.run, seed: 99 }, junk: 1 };
    const text = JSON.stringify({
      scenarios: [
        { name: "A", line: four },
        { name: "A", line: other },
        { line: four },
        { name: "", line: four },
        { name: "E", line: four },
      ],
    });
    const r = parseScenarios(text);
    expect(r.scenarios.map((s) => s.name)).toEqual(["A", "A (2)", "Scenario 3", "Scenario 4"]);
    expect(r.cut).toBe(1);
    expect(r.scenarios.every((s) => s.line.run!.seed === four.run!.seed)).toBe(true);
    expect(r.dropped).toEqual(["scenarios[1].junk"]);
    expect(r.synced).toEqual(["A (2)"]);
  });
  it("rejects broken input with a readable message", () => {
    expect(() => parseScenarios("{")).toThrow(/Not valid JSON/);
    expect(() => parseScenarios('{"scenarios": []}')).toThrow(/empty/);
    expect(() => parseScenarios('{"scenarios": [{"name": "x"}]}')).toThrow(/Scenario 1 has no line/);
    expect(() => parseScenarios('{"scenarios": [{"line": {"stations": []}}]}')).toThrow(/Scenario 1:/);
  });
});

describe("compareKey", () => {
  it("ignores scenario, line and station names but not models", () => {
    const a: Scenario[] = [{ name: "a", line: four }];
    const renamed = [{ name: "a", line: { ...four, name: "x", stations: four.stations.map((s) => ({ ...s, name: "y" })) } }];
    expect(compareKey(renamed)).toBe(compareKey(a));
    expect(compareKey([{ name: "b", line: four }])).toBe(compareKey(a));
    expect(compareKey([{ name: "a", line: quickChange(four, "weld", "machine")!.line }])).not.toBe(compareKey(a));
  });
});

describe("compareCsv", () => {
  const e = (mean: number | null, hw: number | null = 0.1): Estimate => ({ mean, half_width: hw, sd: 0, n: 2 });
  const st = (id: string): StationSummary =>
    new Proxy({ id, name: `Name, "${id}"` } as unknown as StationSummary, {
      get: (t, k) => (k in t ? t[k as keyof StationSummary] : e(0.5)),
    });
  const summary = (tp: number): Summary =>
    ({
      line: "l",
      replications: 2,
      window_minutes: 100,
      throughput_per_hour: e(tp),
      avg_wip: e(3),
      avg_cycle_time: e(10),
      loss_probability: e(0),
      scrap_rate: e(0),
      bottleneck: "s1",
      bottleneck_share: 0.5,
      stations: [st("s1")],
      warnings: [],
      wip_trace: null,
    }) as Summary;
  const res: CompareResponse = {
    baseline: "Base",
    elapsed_s: 1,
    version: "x",
    scenarios: [
      { name: "Base", summary: summary(10), vs_baseline: null, notes: [] },
      {
        name: 'Faster, "s1"',
        summary: summary(11),
        vs_baseline: {
          throughput_per_hour: e(1, 0.2),
          avg_wip: e(0, 0),
          avg_cycle_time: e(-1, 0.5),
          significant: { throughput_per_hour: true, avg_wip: false, avg_cycle_time: true },
        },
        notes: [],
      },
    ],
  };
  it("writes one row per measure with deltas, quoting commas and quotes", () => {
    const rows = compareCsv(res).trim().split("\n");
    expect(rows[0]).toBe(
      "scenario,station_id,station_name,measure,unit,mean,ci95_half_width,delta_vs_baseline,delta_ci95_half_width,significant",
    );
    expect(rows).toContain("Base,,,throughput_per_hour,jobs/h,10,0.1,,,");
    expect(rows).toContain('"Faster, ""s1""",,,throughput_per_hour,jobs/h,11,0.1,1,0.2,true');
    expect(rows).toContain('"Faster, ""s1""",,,avg_wip,jobs,3,0.1,0,0,false');
    expect(rows.filter((r) => r.includes(",s1,") && !r.includes(",bottleneck,")).length).toBe(2 * 8);
    expect(rows).toContain('Base,s1,"Name, ""s1""",bottleneck,,,,,,');
    expect(rows).toContain("Base,,,loss_probability,fraction,0,0.1,,,");
    expect(rows.every((r) => !r.includes("undefined"))).toBe(true);
  });
  it("keeps spreadsheet formulas as text", () => {
    const evil = { ...res, scenarios: [{ ...res.scenarios[0], name: "=HYPERLINK(1)" }] };
    expect(compareCsv(evil)).toContain("\n'=HYPERLINK(1),,,throughput_per_hour");
  });
});
