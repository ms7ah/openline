// Mirrors the engine's JSON model (src/openline/model.py, distributions.py).

export type Distribution =
  | { type: "deterministic"; value: number }
  | { type: "exponential"; mean: number }
  | { type: "uniform"; low: number; high: number }
  | { type: "triangular"; low: number; mode: number; high: number }
  | { type: "normal"; mean: number; sd: number }
  | { type: "lognormal"; mean: number; sd: number };

export type DistType = Distribution["type"];

export type Source =
  | { type: "saturated" }
  | { type: "arrivals"; interarrival: Distribution }
  | { type: "conwip"; wip: number };

export type Failures =
  | { mtbf: number; mttr: number }
  | { ttf: Distribution; ttr: Distribution };

export interface Station {
  id: string;
  name?: string | null;
  process_time: Distribution;
  machines?: number;
  buffer?: number | null;
  failures?: Failures | null;
  scrap?: number;
}

export interface Period {
  minutes: number;
  working?: boolean;
  label?: string | null;
}

export interface RunSettings {
  horizon?: number;
  warmup?: number;
  replications?: number;
  seed?: number;
}

export interface Line {
  name?: string;
  source?: Source;
  stations: Station[];
  calendar?: { periods: Period[] } | null;
  run?: RunSettings;
}

// --- results (src/openline/stats.py Summary); NaN arrives as null ---------

export interface Estimate {
  mean: number | null;
  half_width: number | null;
  sd: number | null;
  n: number;
}

export interface StationSummary {
  id: string;
  name: string;
  machines: number;
  capacity_per_hour: number | null;
  utilisation: Estimate;
  blocked: Estimate;
  starved: Estimate;
  avg_queue: Estimate;
  avg_wip: Estimate;
  avg_wait: Estimate;
  avg_time_in_station: Estimate;
  throughput_per_hour: Estimate;
  down: Estimate;
  off_shift: Estimate;
  availability: Estimate;
  performance: Estimate;
  quality: Estimate;
  oee: Estimate;
  sole_bottleneck: Estimate;
  shifting_bottleneck: Estimate;
  bottleneck_share: number;
  predicted_wait: number | null;
}

export interface Summary {
  line: string;
  replications: number;
  window_minutes: number;
  throughput_per_hour: Estimate;
  avg_wip: Estimate;
  avg_cycle_time: Estimate;
  loss_probability: Estimate;
  scrap_rate: Estimate;
  bottleneck: string | null;
  bottleneck_share: number;
  stations: StationSummary[];
  warnings: string[];
  wip_trace: [number, number][] | null;
}

export interface SimulateResponse {
  summary: Summary;
  elapsed_s: number;
  estimated_visits: number;
  version: string;
}

export interface ApiError {
  error: string;
  message: string;
  errors?: { field: string; message: string }[];
}

export interface Example {
  id: string;
  name: string;
  line: Line;
}

export interface Delta {
  throughput_per_hour: Estimate;
  avg_wip: Estimate;
  avg_cycle_time: Estimate;
  significant: Record<"throughput_per_hour" | "avg_wip" | "avg_cycle_time", boolean>;
}

export interface ScenarioResult {
  name: string;
  summary: Summary;
  vs_baseline: Delta | null;
  notes: string[];
}

export interface CompareResponse {
  baseline: string;
  scenarios: ScenarioResult[];
  elapsed_s: number;
  version: string;
}

export interface Scenario {
  name: string;
  line: Line;
  /** Client-side only: stable across renames, reorders and undo. */
  id?: string;
}
