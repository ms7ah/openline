import { useState } from "react";
import { MAX_SCENARIOS, nameError } from "../scenarios";
import type { Scenario } from "../types";

/** Tabs above the canvas: the baseline and up to three what-ifs. */
export function Scenarios(p: {
  scenarios: Scenario[];
  active: number;
  errors: number[];
  onPick: (i: number) => void;
  onAdd: () => void;
  onRename: (i: number, name: string) => void;
  onRemove: (i: number) => void;
}) {
  const [editing, setEditing] = useState<{ i: number; text: string } | null>(null);
  const others = editing ? p.scenarios.filter((_, j) => j !== editing.i).map((s) => s.name) : [];
  const problem = editing ? nameError(editing.text, others) : null;
  const commit = () => {
    if (editing && !problem && editing.text.trim() !== p.scenarios[editing.i]?.name)
      p.onRename(editing.i, editing.text.trim());
    setEditing(null);
  };
  const full = p.scenarios.length >= MAX_SCENARIOS;
  return (
    <nav className="scenarios" aria-label="Scenarios">
      <div role="tablist" className="scenario-tabs">
        {p.scenarios.map((s, i) =>
          editing?.i === i ? (
            <span key={i} className="scenario-tab is-on is-editing">
              <input
                autoFocus
                aria-label="Scenario name"
                aria-invalid={!!problem}
                value={editing.text}
                maxLength={60}
                onChange={(e) => setEditing({ i, text: e.target.value })}
                onBlur={commit}
                onKeyDown={(e) => {
                  if (e.key === "Enter") commit();
                  else if (e.key === "Escape") setEditing(null);
                }}
              />
              {problem && <span className="scenario-error">{problem}</span>}
            </span>
          ) : (
            <span key={i} className={`scenario-tab${i === p.active ? " is-on" : ""}`}>
              <button
                role="tab"
                aria-selected={i === p.active}
                className="scenario-name"
                onClick={() => p.onPick(i)}
                onDoubleClick={() => setEditing({ i, text: s.name })}
                title={i === 0 ? "The baseline: every other scenario is compared with it. Double-click to rename." : "Double-click to rename"}
              >
                {i === 0 && p.scenarios.length > 1 && <span className="scenario-kicker">base</span>}
                {s.name}
                {p.errors[i] > 0 && (
                  <span className="scenario-bad" aria-label={`${p.errors[i]} problems`}>
                    ●
                  </span>
                )}
              </button>
              {i === p.active && (
                <button className="scenario-icon" aria-label={`Rename ${s.name}`} title="Rename" onClick={() => setEditing({ i, text: s.name })}>
                  ✎
                </button>
              )}
              {p.scenarios.length > 1 && (
                <button
                  className="scenario-icon"
                  aria-label={`Remove ${s.name}`}
                  title={i === 0 ? "Remove (the next scenario becomes the baseline)" : "Remove (Ctrl+Z brings it back)"}
                  onClick={() => p.onRemove(i)}
                >
                  ×
                </button>
              )}
            </span>
          ),
        )}
      </div>
      <button
        className="scenario-add"
        onClick={p.onAdd}
        disabled={full}
        title={full ? `Up to ${MAX_SCENARIOS} scenarios` : "Copy this scenario so you can change it and compare"}
      >
        + What-if
      </button>
      <span className="scenario-hint">
        {p.scenarios.length > 1
          ? "Each scenario runs on the same random numbers, so differences come from your changes."
          : "Copy the line, change something, and compare."}
      </span>
    </nav>
  );
}
