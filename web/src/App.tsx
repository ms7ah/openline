import { ReactFlowProvider } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchExamples, RequestFailed, simulate } from "./api";
import { Canvas } from "./components/Canvas";
import { Inspector } from "./components/Inspector";
import { Results } from "./components/Results";
import {
  BLANK_LINE,
  exportLine,
  fieldLabel,
  moveStation,
  newStation,
  parseLine,
  stationIndexOf,
  validateLine,
  type FieldError,
} from "./line";
import type { Selection } from "./selection";
import type { ApiError, Example, Line, SimulateResponse } from "./types";
import { ValidityProvider } from "./validity";

const STORE = "openline:line";

function loadSaved(): Line | null {
  try {
    const t = localStorage.getItem(STORE);
    return t ? parseLine(t).line : null;
  } catch {
    localStorage.removeItem(STORE);
    return null;
  }
}

/** What the simulation depends on: everything except names. */
function modelKey(line: Line): string {
  return JSON.stringify({ ...line, name: undefined, stations: line.stations.map((s) => ({ ...s, name: undefined })) });
}

/** Undo history. Edits that share a merge key within a second (typing in one
 * field) collapse into one undo step. */
function useHistory(initial: Line) {
  const [state, setState] = useState({ past: [] as Line[], now: initial, future: [] as Line[] });
  const last = useRef<{ key?: string; t: number }>({ t: 0 });
  const set = useCallback((next: Line, key?: string) => {
    const t = Date.now();
    const merge = !!key && last.current.key === key && t - last.current.t < 1000;
    last.current = { key, t };
    setState((s) => {
      if (next === s.now) return s;
      if (merge) return { ...s, now: next, future: [] };
      return { past: [...s.past, s.now].slice(-200), now: next, future: [] };
    });
  }, []);
  const undo = useCallback(() => {
    last.current = { t: 0 };
    setState((s) =>
      s.past.length ? { past: s.past.slice(0, -1), now: s.past[s.past.length - 1], future: [s.now, ...s.future] } : s,
    );
  }, []);
  const redo = useCallback(() => {
    last.current = { t: 0 };
    setState((s) => (s.future.length ? { past: [...s.past, s.now], now: s.future[0], future: s.future.slice(1) } : s));
  }, []);
  return { line: state.now, set, undo, redo, canUndo: state.past.length > 0, canRedo: state.future.length > 0 };
}

const saved = loadSaved();

export function App() {
  const h = useHistory(saved ?? BLANK_LINE);
  const line = h.line;
  const [selection, setSelection] = useState<Selection>({ kind: "run" });
  const [examples, setExamples] = useState<Example[]>([]);
  const [result, setResult] = useState<{ res: SimulateResponse; key: string; line: Line } | null>(null);
  // a server error belongs to the exact line that was sent
  const [failure, setFailure] = useState<{ err: ApiError; json: string } | null>(null);
  const [notice, setNotice] = useState<{ text: string; error?: boolean } | null>(null);
  const [running, setRunning] = useState(false);
  const [badFields, setBadFields] = useState(0);
  const abort = useRef<AbortController | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const json = useMemo(() => JSON.stringify(line), [line]);
  useEffect(() => {
    localStorage.setItem(STORE, json);
  }, [json]);

  const clientErrors = useMemo(() => validateLine(line), [line]);
  const serverErrors: FieldError[] =
    failure && failure.json === json ? (failure.err.errors ?? []) : [];
  const errors = clientErrors.length ? clientErrors : serverErrors;
  const blocked = clientErrors.length + badFields;

  const run = useCallback(
    async (l: Line = line) => {
      if (validateLine(l).length || badFields) return;
      abort.current?.abort();
      const ctl = new AbortController();
      abort.current = ctl;
      setRunning(true);
      setFailure(null);
      setNotice(null);
      try {
        const res = await simulate(l, ctl.signal);
        setResult({ res, key: modelKey(l), line: l });
      } catch (e) {
        if ((e as Error).name === "AbortError") return;
        setFailure({
          err: e instanceof RequestFailed ? e.body : { error: "client", message: String(e) },
          json: JSON.stringify(l),
        });
      } finally {
        if (abort.current === ctl) setRunning(false);
      }
    },
    [line, badFields],
  );

  const replace = useCallback(
    (next: Line, text?: string, autorun = false) => {
      h.set(next);
      setResult(null);
      setFailure(null);
      setSelection({ kind: "run" });
      setNotice(text ? { text } : null);
      if (autorun) run(next);
    },
    [h, run],
  );

  // examples; on a first visit, open the four-station example already run
  useEffect(() => {
    fetchExamples()
      .then((ex) => {
        setExamples(ex);
        const first = ex.find((x) => x.id === "four_station");
        if (!saved && first) replace(structuredClone(first.line), undefined, true);
      })
      .catch(() => setExamples([]));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      const typing =
        (t instanceof HTMLInputElement && t.type !== "checkbox") ||
        t instanceof HTMLSelectElement ||
        t instanceof HTMLTextAreaElement;
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        run();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !typing) {
        e.preventDefault();
        if (e.shiftKey) h.redo();
        else h.undo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [run, h]);

  const errorStations = useMemo(
    () => new Set(errors.map((e) => stationIndexOf(e.field)).filter((i): i is number => i !== null)),
    [errors],
  );

  const onImport = async (file: File) => {
    try {
      const { line: l, dropped } = parseLine(await file.text());
      replace(
        l,
        `Imported ${file.name}.` +
          (dropped.length ? ` Ignored ${dropped.length} unknown field${dropped.length > 1 ? "s" : ""}: ${dropped.slice(0, 4).join(", ")}${dropped.length > 4 ? ", …" : ""}.` : ""),
      );
    } catch (e) {
      setNotice({ text: `Can't import ${file.name}. ${(e as Error).message}`, error: true });
    }
  };

  const onExport = () => {
    const blob = new Blob([exportLine(line)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${(line.name || "line").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "line"}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const add = () => {
    const s = newStation(line);
    h.set({ ...line, stations: [...line.stations, s] });
    setSelection({ kind: "station", index: line.stations.length });
  };

  const stale = !!result && result.key !== modelKey(line);
  const shownSummary = result && !stale ? result.res.summary : undefined;
  const firstError = errors[0];
  const err = failure && failure.json === json ? failure.err : null;
  const showProblem = (e: FieldError) => {
    const i = stationIndexOf(e.field);
    if (i !== null && line.stations[i]) setSelection({ kind: "station", index: i });
    else if (e.field.startsWith("source")) setSelection({ kind: "source" });
    else setSelection({ kind: "run" });
  };

  return (
    <ValidityProvider onChange={setBadFields}>
      <div
        className="app"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          const f = e.dataTransfer.files[0];
          if (f) onImport(f);
        }}
      >
        <header className="topbar">
          <div className="brand">
            <span className="logo dot">OPENLINE</span>
            <span className="tagline">production line simulator</span>
          </div>
          <div className="actions">
            <select
              aria-label="Load an example"
              value=""
              onChange={(e) => {
                const ex = examples.find((x) => x.id === e.target.value);
                if (ex) replace(structuredClone(ex.line), `Loaded "${ex.name}".`);
              }}
            >
              <option value="">Examples…</option>
              {examples.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
            <button onClick={() => replace(structuredClone(BLANK_LINE), "Started a new line.")}>New</button>
            <button onClick={add}>+ Station</button>
            <button onClick={() => fileInput.current?.click()}>Import</button>
            <input
              ref={fileInput}
              type="file"
              accept="application/json,.json"
              hidden
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) onImport(f);
                e.target.value = "";
              }}
            />
            <button onClick={onExport}>Export</button>
            <button onClick={h.undo} disabled={!h.canUndo} aria-label="Undo" title="Undo (Ctrl+Z)">
              ↶
            </button>
            <button onClick={h.redo} disabled={!h.canRedo} aria-label="Redo" title="Redo (Ctrl+Shift+Z)">
              ↷
            </button>
            {blocked && !running ? (
              <button
                className="run is-blocked"
                onClick={() => firstError && showProblem(firstError)}
                title={firstError ? `${fieldLabel(firstError.field, line)}: ${firstError.message}` : "A field holds an invalid value"}
              >
                Fix {blocked} problem{blocked > 1 ? "s" : ""}
              </button>
            ) : (
              <button className="run" onClick={() => run()} disabled={running} title="Run (Ctrl+Enter)">
                {running ? (
                  <>
                    <span className="spinner" aria-hidden /> Running {line.run?.replications ?? 30} replications
                  </>
                ) : (
                  <>▶ Run</>
                )}
              </button>
            )}
          </div>
        </header>

        {(err || notice) && (
          <div className={`banner${err || notice?.error ? " is-error" : ""}`} role={err ? "alert" : "status"}>
            {err ? (
              <>
                <strong>{err.error === "run_too_large" ? "Run too large." : "Can't run this line."}</strong>{" "}
                {err.errors?.length ? (
                  <>
                    {fieldLabel(err.errors[0].field, line)}: {err.errors[0].message}
                    {err.errors.length > 1 && <span className="more"> (+{err.errors.length - 1} more)</span>}
                    <button className="link" onClick={() => showProblem(err.errors![0])}>
                      Show
                    </button>
                  </>
                ) : (
                  err.message
                )}
              </>
            ) : (
              notice?.text
            )}
            <button className="close" aria-label="Dismiss" onClick={() => (setFailure(null), setNotice(null))}>
              ×
            </button>
          </div>
        )}

        <main className="workspace">
          <div className="canvas">
            <ReactFlowProvider>
              <Canvas
                line={line}
                summary={shownSummary}
                selection={selection}
                errorStations={errorStations}
                sourceError={errors.some((e) => e.field.startsWith("source"))}
                onSelect={setSelection}
                onAdd={add}
                onReorder={(a, b) => {
                  h.set(moveStation(line, a, b));
                  setSelection({ kind: "station", index: b });
                }}
              />
            </ReactFlowProvider>
            <div className="canvas-hint">Drag stations to reorder · click a buffer chip to set its size · + adds a station</div>
          </div>
          <Inspector
            line={line}
            selection={selection}
            errors={errors}
            onChange={h.set}
            onSelect={setSelection}
            onRemove={(i) => {
              h.set({ ...line, stations: line.stations.filter((_, j) => j !== i) });
              setSelection(line.stations.length > 1 ? { kind: "station", index: Math.max(0, i - 1) } : { kind: "run" });
            }}
            onDuplicate={(i) => {
              const s = { ...structuredClone(line.stations[i]), id: newStation(line).id };
              s.name = `${line.stations[i].name || line.stations[i].id} copy`;
              const stations = [...line.stations];
              stations.splice(i + 1, 0, s);
              h.set({ ...line, stations });
              setSelection({ kind: "station", index: i + 1 });
            }}
            onMove={(a, b) => {
              h.set(moveStation(line, a, b));
              setSelection({ kind: "station", index: b });
            }}
          />
        </main>

        {result ? (
          <Results res={result.res} line={result.line} stale={stale} />
        ) : (
          <section className="results empty">
            <p>
              Build the line above, then press <kbd>▶ Run</kbd>. OpenLine simulates it many times and reports
              throughput, cycle time, WIP, OEE and the bottleneck, each with a 95% confidence interval.
            </p>
          </section>
        )}
        <footer className="foot">
          OpenLine · discrete-event simulation on SimPy ·{" "}
          <a href="/api/docs" target="_blank" rel="noreferrer">
            API
          </a>
        </footer>
      </div>
    </ValidityProvider>
  );
}
