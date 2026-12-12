export type Selection =
  | { kind: "station"; index: number; focus?: "buffer" }
  | { kind: "source" }
  | { kind: "run" }
  | null;
