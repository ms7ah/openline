import { useEffect, useId, useRef, useState } from "react";
import { convertDist, DIST_LABELS } from "../line";
import type { Distribution, DistType } from "../types";

export function NumberField(props: {
  label: string;
  value: number | undefined;
  onChange: (v: number) => void;
  min?: number;
  max?: number;
  step?: number;
  integer?: boolean;
  unit?: string;
  hint?: string;
  autoFocus?: boolean;
}) {
  const id = useId();
  const [text, setText] = useState(props.value === undefined ? "" : String(props.value));
  const [bad, setBad] = useState<string | null>(null);
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    // follow outside changes unless the field holds an unfinished edit
    if (document.activeElement !== ref.current)
      setText(props.value === undefined ? "" : String(props.value));
  }, [props.value]);
  useEffect(() => {
    if (props.autoFocus) ref.current?.focus();
  }, [props.autoFocus]);
  const check = (t: string): string | null => {
    if (t.trim() === "") return "Required";
    const v = Number(t);
    if (!Number.isFinite(v)) return "Not a number";
    if (props.integer && !Number.isInteger(v)) return "Whole number";
    if (props.min !== undefined && v < props.min) return `At least ${props.min}`;
    if (props.max !== undefined && v > props.max) return `At most ${props.max}`;
    return null;
  };
  return (
    <label className={`field${bad ? " is-bad" : ""}`} htmlFor={id}>
      <span className="field-label">{props.label}</span>
      <span className="field-input">
        <input
          id={id}
          ref={ref}
          inputMode="decimal"
          value={text}
          onChange={(e) => {
            const t = e.target.value;
            setText(t);
            const err = check(t);
            setBad(err);
            if (!err) props.onChange(Number(t));
          }}
          onBlur={() => {
            if (bad) {
              setText(props.value === undefined ? "" : String(props.value));
              setBad(null);
            }
          }}
          aria-invalid={!!bad}
        />
        {props.unit && <span className="field-unit">{props.unit}</span>}
      </span>
      {bad ? <span className="field-msg">{bad}</span> : props.hint ? <span className="field-hint">{props.hint}</span> : null}
    </label>
  );
}

export function TextField(props: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  hint?: string;
  maxLength?: number;
  placeholder?: string;
}) {
  const id = useId();
  return (
    <label className="field" htmlFor={id}>
      <span className="field-label">{props.label}</span>
      <span className="field-input">
        <input
          id={id}
          value={props.value}
          maxLength={props.maxLength}
          placeholder={props.placeholder}
          onChange={(e) => props.onChange(e.target.value)}
        />
      </span>
      {props.hint && <span className="field-hint">{props.hint}</span>}
    </label>
  );
}

export function Select<T extends string>(props: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
}) {
  const id = useId();
  return (
    <label className="field" htmlFor={id}>
      <span className="field-label">{props.label}</span>
      <span className="field-input">
        <select id={id} value={props.value} onChange={(e) => props.onChange(e.target.value as T)}>
          {props.options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      </span>
    </label>
  );
}

export function Toggle(props: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="toggle">
      <input type="checkbox" checked={props.checked} onChange={(e) => props.onChange(e.target.checked)} />
      <span className="toggle-track" aria-hidden />
      <span>{props.label}</span>
    </label>
  );
}

const DIST_TYPES = Object.keys(DIST_LABELS) as DistType[];

export function DistributionField(props: {
  label: string;
  value: Distribution;
  onChange: (d: Distribution) => void;
}) {
  const d = props.value;
  const set = (patch: Partial<Record<string, number>>) =>
    props.onChange({ ...d, ...patch } as Distribution);
  return (
    <fieldset className="dist">
      <legend>{props.label}</legend>
      <Select
        label="Distribution"
        value={d.type}
        options={DIST_TYPES.map((t) => ({ value: t, label: DIST_LABELS[t] }))}
        onChange={(t) => props.onChange(convertDist(d, t))}
      />
      <div className="row">
        {d.type === "deterministic" && (
          <NumberField label="Time" unit="min" min={0} value={d.value} onChange={(v) => set({ value: v })} />
        )}
        {(d.type === "exponential" || d.type === "normal" || d.type === "lognormal") && (
          <NumberField label="Mean" unit="min" min={0.0001} value={d.mean} onChange={(v) => set({ mean: v })} />
        )}
        {(d.type === "normal" || d.type === "lognormal") && (
          <NumberField
            label="Std dev"
            unit="min"
            min={d.type === "lognormal" ? 0.0001 : 0}
            max={d.type === "normal" ? d.mean / 2 : undefined}
            value={d.sd}
            onChange={(v) => set({ sd: v })}
            hint={d.type === "normal" ? "At most half the mean" : undefined}
          />
        )}
        {(d.type === "uniform" || d.type === "triangular") && (
          <NumberField label="Min" unit="min" min={0} value={d.low} onChange={(v) => set({ low: v })} />
        )}
        {d.type === "triangular" && (
          <NumberField label="Mode" unit="min" min={d.low} value={d.mode} onChange={(v) => set({ mode: v })} />
        )}
        {(d.type === "uniform" || d.type === "triangular") && (
          <NumberField label="Max" unit="min" min={d.low} value={d.high} onChange={(v) => set({ high: v })} />
        )}
      </div>
    </fieldset>
  );
}
