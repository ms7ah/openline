import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { quickChange } from "./scenarios";
import { readShareHash, shareHash } from "./share";
import type { Line } from "./types";

const four: Line = JSON.parse(
  readFileSync(fileURLToPath(new URL("../../src/openline/examples/four_station.json", import.meta.url)), "utf8"),
);

describe("share links", () => {
  it("round-trip scenarios through the URL fragment, compactly", async () => {
    const sc = [
      { name: "Baseline", line: four, id: "x" },
      { name: "Två svetsare ✓", line: quickChange(four, "weld", "machine")!.line, id: "y" },
    ];
    const hash = await shareHash(sc);
    expect(hash).toMatch(/^#s=[A-Za-z0-9_-]+$/);
    expect(hash.length).toBeLessThan(1500);
    const back = await readShareHash(hash);
    expect(back!.scenarios.map(({ name, line }) => ({ name, line }))).toEqual(sc.map(({ name, line }) => ({ name, line })));
  });
  it("ignores other fragments and reports damaged links", async () => {
    expect(await readShareHash("")).toBeNull();
    expect(await readShareHash("#top")).toBeNull();
    const hash = await shareHash([{ name: "Baseline", line: four }]);
    await expect(readShareHash(hash.slice(0, hash.length / 2))).rejects.toThrow(/incomplete or damaged/);
    await expect(readShareHash("#s=!!!")).rejects.toThrow(/incomplete or damaged/);
  });
});
