import type { Estimate } from "./types";

export function num(x: number | null | undefined, digits = 2): string {
  if (x === null || x === undefined || !Number.isFinite(x)) return "n/a";
  return x.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function pct(x: number | null | undefined, digits = 1): string {
  if (x === null || x === undefined || !Number.isFinite(x)) return "n/a";
  return `${(x * 100).toFixed(digits)}%`;
}

/** "11.85 ± 0.05" (half-width omitted with one replication). */
export function est(e: Estimate, digits = 2, asPct = false): string {
  const f = asPct ? (x: number | null) => pct(x, digits) : (x: number | null) => num(x, digits);
  if (e.mean === null) return "n/a";
  if (e.half_width === null) return f(e.mean);
  return `${f(e.mean)} ± ${asPct ? (e.half_width * 100).toFixed(digits) : num(e.half_width, digits)}`;
}

/** Digits that keep about three significant figures for small values. */
export function autoDigits(x: number | null | undefined, base = 2): number {
  if (x === null || x === undefined || !Number.isFinite(x) || x === 0) return base;
  const a = Math.abs(x);
  return a >= 1 ? base : Math.min(4, Math.max(base, 2 - Math.floor(Math.log10(a))));
}
