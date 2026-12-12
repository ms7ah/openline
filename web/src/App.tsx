import { ReactFlowProvider } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchExamples, RequestFailed, simulate } from "./api";
import { Canvas } from "./components/Canvas";
import { Inspector } from "./components/Inspector";
import { Results } from "./components/Results";
import { BLANK_LINE, exportLine, moveStation, newStation, parseLine, stationIndexOf } from "./line";
import type { Selection } from "./selection";
import type { ApiError, Example, Line, SimulateResponse } from "./types";

const STORE = "openline:line";

function loadSaved(): Line | null {
  try {
    const t = localStorage.getItem(STORE);
    return t ? parseLine(t) : null;
  } catch {
    return null;
  }
}

function useHistory(initial: Line) {
  const [state, setState] = useState({ past: [] as Line[], now: initial, future: [] as Line[] });
  const set = useCallback((next: Line) => {
    setState((s) => (next === s.now ? s : { past: [...s.past, s.now].slice(-100), now: next, future: [] }));
  }, []);
  const undo = useCallback(() => {
    setState((s) =>
      s.past.length ? { past: s.past.slice(0, -1), now: s.past[s.past.length - 1], future: [s.now, ...s.future] } : s,
    );
  }, []);
  const redo = useCallback(() => {
    setState((s) => (s.future.length ? { past: [...s.past, s.now], now: s.future[0], future: s.future.slice(1) } : s));
  }, []);
  return { line: state.now, set, undo, redo, canUndo: state.past.length > 0, canRedo: state.future.length > 0 };
}

export function App() {
  const h = useHistory(loadSaved() ?? BLANK_LINE);
  const line = h.line;
  const [selection, setSelection] = useState<Selection>({ kind: "run" });
  const [examples, setExamples] = useState<Example[]>([]);
  const [result, setResult] = useState<{ res: SimulateResponse; json: string; line: Line } | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [running, setRunning] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fetchExamples()
      .then(setExamples)
      .catch(() => setExamples([]));
  }, []);

  const json = useMemo(() => JSON.stringify(line), [line]);
  useEffect(() => {
    localStorage.setItem(STORE, json);
  }, [json]);

  const replace = useCallback(
    (next: Line, why?: string) => {
      h.set(next);
      setResult(null);
      setError(null);
      setSelection({ kind: "run" });
      if (why) setNotice(why);
    },
    [h],
  );

  const run = useCallback(async () => {
    abort.current?.abort();
    const ctl = new AbortController();
    abort.current = ctl;
    setRunning(true);
    setError(null);
    setNotice(null);
    const sent = line;
    try {
      const res = await simulate(sent, ctl.signal);
      setResult({ res, json: JSON.stringify(sent), line: sent });
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      setError(e instanceof RequestFailed ? e.body : { error: "client", message: String(e) });
    } finally {
      if (abort.current === ctl) setRunning(false);
    }
  }, [line]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement;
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

  const errors = error?.errors ?? [];
  const errorStations = useMemo(
    () => new Set(errors.map((e) => stationIndexOf(e.field)).filter((i): i is number => i !== null)),
    [errors],
  );

  const onImport = async (file: File) => {
    try {
      const l = parseLine(await file.text());
      replace(l, `Imported ${file.name}.`);
    } catch (e) {
      setError({ error: "import", message: (e as Error).message });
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

  const stale = !!result && result.json !== json;
  const shownSummary = result && !stale ? result.res.summary : undefined;

  return (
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
          <button className="run" onClick={run} disabled={running} title="Run (Ctrl+Enter)">
            {running ? (
              <>
                <span className="spinner" aria-hidden /> Running {line.run?.replications ?? 30} replications
              </>
            ) : (
              <>▶ Run</>
            )}
          </button>
        </div>
      </header>

      {(error || notice) && (
        <div className={`banner${error ? " is-error" : ""}`} role={error ? "alert" : "status"}>
          {error ? (
            <>
              <strong>{error.error === "run_too_large" ? "Run too large." : "Can't run this line."}</strong>{" "}
              {error.message}
              {errors.length > 1 && <span className="more"> ({errors.length} problems; see the red stations)</span>}
              {errors[0] && stationIndexOf(errors[0].field) !== null && (
                <button
                  className="link"
                  onClick={() => setSelection({ kind: "station", index: stationIndexOf(errors[0].field)! })}
                >
                  Show
                </button>
              )}
            </>
          ) : (
            notice
          )}
          <button className="close" aria-label="Dismiss" onClick={() => (setError(null), setNotice(null))}>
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
            Build the line above, then press <kbd>▶ Run</kbd>. OpenLine simulates it many times and reports throughput,
            cycle time, WIP, OEE and the bottleneck, each with a 95% confidence interval.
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
  );
}
