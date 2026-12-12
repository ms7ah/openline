import { useEffect, useRef } from "react";
import { failureMeans, fieldLabel, label, type FieldError } from "../line";
import type { Selection } from "../selection";
import type { Line, Period, Source, Station } from "../types";
import { DistributionField, NumberField, Select, TextField, Toggle } from "./fields";

export interface InspectorProps {
  line: Line;
  selection: Selection;
  errors: FieldError[];
  onChange: (line: Line, mergeKey?: string) => void;
  onSelect: (s: Selection) => void;
  onRemove: (index: number) => void;
  onDuplicate: (index: number) => void;
  onMove: (from: number, to: number) => void;
  /** Number of scenarios sharing the run settings. */
  scenarios?: number;
}

function Errors({ errors, prefix, line }: { errors: FieldError[]; prefix: string; line: Line }) {
  const mine = errors.filter((e) => e.field === prefix || e.field.startsWith(prefix + "."));
  if (!mine.length) return null;
  return (
    <ul className="inline-errors" role="alert">
      {mine.map((e, i) => (
        <li key={i}>
          <strong>{fieldLabel(e.field, line).split(" › ").slice(prefix.startsWith("stations") ? 1 : 0).join(" › ") || "Line"}</strong>
          : {e.message}
        </li>
      ))}
    </ul>
  );
}

const errAt = (errors: FieldError[], field: string) => errors.find((e) => e.field === field)?.message;

function StationPanel(p: InspectorProps & { index: number; focusBuffer: boolean }) {
  const s = p.line.stations[p.index];
  const n = p.line.stations.length;
  const update = (patch: Partial<Station>) => {
    const stations = [...p.line.stations];
    stations[p.index] = { ...s, ...patch };
    p.onChange({ ...p.line, stations }, `st${p.index}:${Object.keys(patch).join(",")}`);
  };
  const at = `stations.${p.index}`;
  const E = (f: string) => errAt(p.errors, `${at}.${f}`);
  const fm = s.failures ? failureMeans(s.failures) : null;
  const idTaken = p.line.stations.some((o, i) => i !== p.index && o.id === s.id);
  return (
    <div className="panel-body">
      <div className="panel-title">
        <span className="kicker">Station {String(p.index + 1).padStart(2, "0")}</span>
        <h2>{label(s)}</h2>
      </div>
      <Errors errors={p.errors} prefix={at} line={p.line} />
      <TextField label="Name" value={s.name ?? ""} placeholder={s.id} maxLength={60} onChange={(v) => update({ name: v || null })} />
      <TextField
        label="Id"
        value={s.id}
        maxLength={40}
        onChange={(v) => update({ id: v })}
        error={E("id") ?? (idTaken ? "Another station already uses this id" : undefined)}
        hint="Keep it fixed when comparing scenarios"
      />
      <DistributionField
        label="Process time"
        value={s.process_time}
        onChange={(d) => update({ process_time: d })}
        errors={p.errors}
        at={`${at}.process_time`}
      />
      <div className="row">
        <NumberField
          label="Parallel machines"
          integer
          min={1}
          max={50}
          value={s.machines ?? 1}
          error={E("machines")}
          onChange={(v) => update({ machines: v })}
        />
      </div>
      <fieldset className="dist">
        <legend>Input buffer</legend>
        <Toggle
          label="Unlimited"
          checked={s.buffer === null || s.buffer === undefined}
          onChange={(v) => update({ buffer: v ? null : 5 })}
        />
        {s.buffer !== null && s.buffer !== undefined && (
          <NumberField
            label="Capacity"
            integer
            min={0}
            value={s.buffer}
            unit="jobs"
            autoFocus={p.focusBuffer}
            error={E("buffer")}
            onChange={(v) => update({ buffer: v })}
            hint={
              p.index === 0
                ? p.line.source?.type === "arrivals"
                  ? "Arrivals that find it full are lost"
                  : "Not used: the first station draws material directly"
                : "Jobs waiting in front of this station; a full buffer blocks the one before"
            }
          />
        )}
      </fieldset>
      <fieldset className="dist">
        <legend>Breakdowns</legend>
        <Toggle
          label="Machines break down"
          checked={!!s.failures}
          onChange={(v) => update({ failures: v ? { mtbf: 480, mttr: 30 } : null })}
        />
        {s.failures && fm && (
          <div className="row">
            <NumberField
              label="MTBF"
              unit="min"
              min={0.01}
              value={fm.mtbf}
              error={E("failures.mtbf")}
              onChange={(v) => update({ failures: { mtbf: v, mttr: fm.mttr } })}
              hint="Mean operating time between failures"
            />
            <NumberField
              label="MTTR"
              unit="min"
              min={0.0001}
              value={fm.mttr}
              error={E("failures.mttr")}
              onChange={(v) => update({ failures: { mtbf: fm.mtbf, mttr: v } })}
              hint="Mean time to repair"
            />
          </div>
        )}
        {s.failures && !fm && (
          <p className="note">Custom failure distributions from the imported file. Edit them in the JSON.</p>
        )}
      </fieldset>
      <NumberField
        label="Scrap"
        unit="%"
        min={0}
        max={99}
        value={Math.round((s.scrap ?? 0) * 1000) / 10}
        error={E("scrap")}
        onChange={(v) => update({ scrap: v / 100 })}
        hint="Share of jobs scrapped after processing here"
      />
      <div className="button-row">
        <button disabled={p.index === 0} onClick={() => p.onMove(p.index, p.index - 1)} aria-label="Move left">
          ← Move
        </button>
        <button disabled={p.index === n - 1} onClick={() => p.onMove(p.index, p.index + 1)} aria-label="Move right">
          Move →
        </button>
        <button onClick={() => p.onDuplicate(p.index)}>Duplicate</button>
        <button className="danger" disabled={n === 1} onClick={() => p.onRemove(p.index)}>
          Remove
        </button>
      </div>
    </div>
  );
}

function SourcePanel(p: InspectorProps) {
  const src: Source = p.line.source ?? { type: "saturated" };
  const set = (source: Source) => p.onChange({ ...p.line, source }, "source");
  return (
    <div className="panel-body">
      <div className="panel-title">
        <span className="kicker">Release</span>
        <h2>How work enters the line</h2>
      </div>
      <Errors errors={p.errors} prefix="source" line={p.line} />
      <Select
        label="Policy"
        value={src.type}
        options={[
          { value: "saturated", label: "Always material (push)" },
          { value: "arrivals", label: "Random arrivals (open line)" },
          { value: "conwip", label: "CONWIP (fixed WIP cap)" },
        ]}
        onChange={(t) =>
          set(
            t === "saturated"
              ? { type: "saturated" }
              : t === "arrivals"
                ? { type: "arrivals", interarrival: { type: "exponential", mean: 6 } }
                : { type: "conwip", wip: 10 },
          )
        }
      />
      {src.type === "saturated" && (
        <p className="note">The first station never waits for material. Throughput is set by the line itself.</p>
      )}
      {src.type === "arrivals" && (
        <DistributionField
          label="Time between arrivals"
          value={src.interarrival}
          onChange={(d) => set({ type: "arrivals", interarrival: d })}
          errors={p.errors}
          at="source.interarrival"
        />
      )}
      {src.type === "conwip" && (
        <NumberField
          label="WIP cap"
          integer
          min={1}
          max={5000}
          unit="jobs"
          value={src.wip}
          error={errAt(p.errors, "source.wip")}
          onChange={(v) => set({ type: "conwip", wip: v })}
          hint="A new job is released only when one leaves"
        />
      )}
    </div>
  );
}

const PRESETS: Record<string, Period[]> = {
  "One 8 h shift": [
    { minutes: 240 },
    { minutes: 30, working: false, label: "break" },
    { minutes: 210 },
    { minutes: 960, working: false, label: "night" },
  ],
  "Two 8 h shifts": [
    { minutes: 480 },
    { minutes: 480 },
    { minutes: 480, working: false, label: "night" },
  ],
};

function RunPanel(p: InspectorProps) {
  const run = p.line.run ?? {};
  const setRun = (patch: Partial<NonNullable<Line["run"]>>) =>
    p.onChange({ ...p.line, run: { ...run, ...patch } }, `run:${Object.keys(patch).join(",")}`);
  const periods = p.line.calendar?.periods ?? null;
  const setPeriods = (ps: Period[] | null) =>
    p.onChange({ ...p.line, calendar: ps ? { periods: ps } : null }, "calendar");
  const horizon = run.horizon ?? 9600;
  return (
    <div className="panel-body">
      <div className="panel-title">
        <span className="kicker">Run</span>
        <h2>Settings</h2>
      </div>
      {(p.scenarios ?? 1) > 1 && (
        <p className="note shared-note">
          Horizon, warm-up, replications and seed apply to all {p.scenarios} scenarios, so they are compared on the
          same random numbers.
        </p>
      )}
      <Errors errors={p.errors} prefix="run" line={p.line} />
      <Errors errors={p.errors} prefix="calendar" line={p.line} />
      <TextField label="Line name" value={p.line.name ?? ""} maxLength={80} onChange={(v) => p.onChange({ ...p.line, name: v }, "name")} />
      <div className="row">
        <NumberField
          label="Horizon"
          unit="min"
          min={1}
          value={horizon}
          error={errAt(p.errors, "run.horizon")}
          onChange={(v) => setRun({ horizon: v })}
          hint={`${(horizon / 60).toFixed(0)} h, ${(horizon / 1440).toFixed(1)} days`}
        />
        <NumberField
          label="Warm-up"
          unit="min"
          min={0}
          value={run.warmup ?? 480}
          error={errAt(p.errors, "run.warmup")}
          onChange={(v) => setRun({ warmup: v })}
          hint="Excluded from results"
        />
      </div>
      <div className="row">
        <NumberField
          label="Replications"
          integer
          min={1}
          max={1000}
          value={run.replications ?? 30}
          error={errAt(p.errors, "run.replications")}
          onChange={(v) => setRun({ replications: v })}
          hint="More gives tighter ± intervals"
        />
        <NumberField label="Seed" integer min={0} value={run.seed ?? 12345} onChange={(v) => setRun({ seed: v })} />
      </div>
      <fieldset className="dist">
        <legend>Shift calendar</legend>
        <Toggle
          label="Line follows a shift pattern"
          checked={!!periods}
          onChange={(v) => setPeriods(v ? PRESETS["One 8 h shift"] : null)}
        />
        {periods && (
          <>
            <div className="button-row">
              {Object.keys(PRESETS).map((k) => (
                <button key={k} onClick={() => setPeriods(PRESETS[k])}>
                  {k}
                </button>
              ))}
            </div>
            <ol className="periods">
              {periods.map((per, i) => (
                <li key={i} className={per.working === false ? "off" : "on"}>
                  <NumberField
                    label={per.working === false ? "Off" : "Work"}
                    unit="min"
                    min={1}
                    value={per.minutes}
                    onChange={(v) => setPeriods(periods.map((q, j) => (j === i ? { ...q, minutes: v } : q)))}
                  />
                  <Toggle
                    label="Working"
                    checked={per.working !== false}
                    onChange={(v) => setPeriods(periods.map((q, j) => (j === i ? { ...q, working: v } : q)))}
                  />
                  <button
                    aria-label="Remove period"
                    disabled={periods.length === 1}
                    onClick={() => setPeriods(periods.filter((_, j) => j !== i))}
                  >
                    ×
                  </button>
                </li>
              ))}
            </ol>
            <button onClick={() => setPeriods([...periods, { minutes: 60 }])}>+ Period</button>
            <p className="note">
              The pattern repeats from minute 0. Off shift, machines stop and jobs resume next shift.
            </p>
          </>
        )}
      </fieldset>
    </div>
  );
}

let lastInput = 0;
if (typeof window !== "undefined")
  for (const t of ["pointerdown", "keydown"]) window.addEventListener(t, () => (lastInput = Date.now()), true);

export function Inspector(p: InspectorProps) {
  const sel = p.selection;
  const ref = useRef<HTMLElement>(null);
  const key = sel?.kind === "station" ? `st${sel.index}` : (sel?.kind ?? "run");
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.scrollTop = 0;
    // stacked layout: bring the panel into view when the user picked something
    // (not when the app resets the selection on load or on opening a line)
    const byUser = Date.now() - lastInput < 800;
    if (byUser && window.matchMedia("(max-width: 900px)").matches && sel)
      el.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const stationOk = sel?.kind === "station" && !!p.line.stations[sel.index];
  return (
    <aside className="inspector" aria-label="Properties" ref={ref}>
      <nav className="tabs">
        <button className={sel?.kind === "source" ? "on" : ""} onClick={() => p.onSelect({ kind: "source" })}>
          Release
        </button>
        <button
          className={stationOk ? "on" : ""}
          onClick={() => p.onSelect({ kind: "station", index: sel?.kind === "station" ? sel.index : 0 })}
        >
          Station
        </button>
        <button className={!stationOk && sel?.kind !== "source" ? "on" : ""} onClick={() => p.onSelect({ kind: "run" })}>
          Run
        </button>
      </nav>
      {sel?.kind === "station" && p.line.stations[sel.index] ? (
        <StationPanel key={sel.index} {...p} index={sel.index} focusBuffer={sel.focus === "buffer"} />
      ) : sel?.kind === "source" ? (
        <SourcePanel {...p} />
      ) : (
        <RunPanel {...p} />
      )}
    </aside>
  );
}
