import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  BLANK_LINE,
  convertDist,
  distMean,
  exportLine,
  moveStation,
  newStation,
  nextId,
  parseLine,
  stationIndexOf,
  validateLine,
} from "./line";
import type { DistType } from "./types";

const EXAMPLES = fileURLToPath(new URL("../../src/openline/examples", import.meta.url));

describe("import / export", () => {
  it("round-trips every example exactly", () => {
    for (const f of readdirSync(EXAMPLES)) {
      const text = readFileSync(join(EXAMPLES, f), "utf8");
      const { line } = parseLine(text);
      expect(JSON.parse(exportLine(line))).toEqual(JSON.parse(text));
      // and exporting what was imported again changes nothing
      expect(exportLine(parseLine(exportLine(line)).line)).toBe(exportLine(line));
    }
  });

  it("rejects junk with a readable message", () => {
    expect(() => parseLine("{")).toThrow(/Not valid JSON/);
    expect(() => parseLine("[]")).toThrow(/JSON object/);
    expect(() => parseLine('{"stations": []}')).toThrow(/non-empty/);
    expect(() => parseLine('{"stations": [{"process_time": {"type": "exponential", "mean": 1}}]}')).toThrow(/no id/);
  });
});

describe("editing", () => {
  it("moves stations without losing any", () => {
    const l = { ...BLANK_LINE, stations: ["a", "b", "c", "d"].map((id) => ({ ...BLANK_LINE.stations[0], id })) };
    expect(moveStation(l, 0, 3).stations.map((s) => s.id)).toEqual(["b", "c", "d", "a"]);
    expect(moveStation(l, 3, 1).stations.map((s) => s.id)).toEqual(["a", "d", "b", "c"]);
    expect(l.stations.map((s) => s.id)).toEqual(["a", "b", "c", "d"]); // not mutated
  });

  it("gives new stations unused ids", () => {
    const l = { ...BLANK_LINE, stations: [{ ...BLANK_LINE.stations[0], id: "s3" }] };
    expect(nextId(l)).toBe("s2");
    const l2 = { ...l, stations: [...l.stations, newStation(l)] };
    expect(new Set(l2.stations.map((s) => s.id)).size).toBe(2);
  });

  it("keeps the mean when switching distribution", () => {
    const types: DistType[] = ["deterministic", "exponential", "uniform", "triangular", "normal", "lognormal"];
    for (const a of types)
      for (const b of types) {
        const d = convertDist(convertDist({ type: "exponential", mean: 7 }, a), b);
        expect(distMean(d)).toBeCloseTo(7, 1);
      }
  });

  it("maps server error fields to stations", () => {
    expect(stationIndexOf("stations.2.process_time.mean")).toBe(2);
    expect(stationIndexOf("run.horizon")).toBeNull();
  });
});

describe("validateLine", () => {
  const base = () => structuredClone(BLANK_LINE);
  it("accepts the blank line and every example", () => {
    expect(validateLine(base())).toEqual([]);
    for (const f of readdirSync(EXAMPLES))
      expect(validateLine(parseLine(readFileSync(join(EXAMPLES, f), "utf8")).line)).toEqual([]);
  });
  it("flags what the server would reject, at the field", () => {
    const l = base();
    l.stations[0].process_time = { type: "normal", mean: 1, sd: 1 };
    l.stations[1].id = "s1";
    l.run = { ...l.run, horizon: 100, warmup: 480 };
    const f = validateLine(l).map((e) => e.field);
    expect(f).toContain("stations.0.process_time.sd");
    expect(f).toContain("stations.1.id");
    expect(f).toContain("run.warmup");
  });
  it("imports partial files without crashing and drops unknown keys", () => {
    const { line, dropped } = parseLine(
      '{"foo":1,"stations":[{"id":"a","colour":"red","process_time":{"type":"exponential"}}]}',
    );
    expect(dropped).toEqual(["foo", "stations.0.colour"]);
    expect(validateLine(line)[0].field).toBe("stations.0.process_time.mean");
    expect(() => parseLine('{"source":{"type":"arrivals"},"stations":[{"id":"a","process_time":{"type":"exponential","mean":1}}]}')).toThrow(/interarrival/);
  });
});
