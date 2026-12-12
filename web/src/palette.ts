import type { Estimate, StationSummary } from "./types";

// Dark-surface steps of the validated reference palette (dataviz skill), in its
// fixed categorical order. Off-shift is neutral gray: "nothing happening".
export const STATE_COLORS = {
  busy: "#338ced",
  blocked: "#e76624",
  starved: "#00a888",
  down: "#d28e05",
  off_shift: "#5a5a5a",
} as const;

export const STATE_LABELS: Record<keyof typeof STATE_COLORS, string> = {
  busy: "Busy",
  blocked: "Blocked",
  starved: "Starved",
  down: "Down",
  off_shift: "Off shift",
};

export const STATES = Object.keys(STATE_COLORS) as (keyof typeof STATE_COLORS)[];

export const ACCENT = "#ff3b30"; // bottleneck / brand accent, always paired with a label


const FIELD = {
  busy: "utilisation",
  blocked: "blocked",
  starved: "starved",
  down: "down",
  off_shift: "off_shift",
} as const satisfies Record<keyof typeof STATE_COLORS, keyof StationSummary>;

/** Share of time a station spent in a state (the five shares sum to 1). */
export function share(r: StationSummary, k: keyof typeof STATE_COLORS): Estimate {
  return r[FIELD[k]];
}
