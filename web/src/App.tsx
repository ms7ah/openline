import { ReactFlowProvider } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { compare, fetchExamples, RequestFailed, simulate } from "./api";
import { LOCAL, useEngineLoading } from "./engine";
import { Canvas } from "./components/Canvas";
import { Comparison } from "./components/Comparison";
import { Inspector } from "./components/Inspector";
import { Results, type WhatIf } from "./components/Results";
import { Scenarios } from "./components/Scenarios";
import {
  BLANK_LINE,
  exportLine,
  fieldLabel,
  label,
  moveStation,
  newStation,
  stationIndexOf,
  validateLine,
  type FieldError,
} from "./line";
import {
  BASELINE,
  compareCsv,
  compareKey,
  MAX_SCENARIOS,
  nextName,
  parseScenarios,
  quickChange,
  scenariosJson,
  syncRun,
  uniqueName,
  withIds,
  type QuickChange,
} from "./scenarios";
import type { Selection } from "./selection";
import type { ApiError, CompareResponse, Example, Line, Scenario, SimulateResponse } from "./types";
import { readShareHash, shareHash } from "./share";
import { Intro } from "./components/Intro";
import { ValidityProvider } from "./validity";

const STORE = "openline:scenarios";
const OLD_STORE = "openline:line"; // M5 kept a single line
const BACKUP = "openline:before-share"; // your own work, kept when a share link opens

interface Saved {
  scenarios: Scenario[];
  active: number;
}

function loadSaved(): Saved | null {
  for (const key of [STORE, OLD_STORE]) {
    try {
      const t = localStorage.getItem(key);
      if (!t) continue;
      const { scenarios } = parseScenarios(t);
      const active = Number((JSON.parse(t) as { active?: unknown }).active) || 0;
      if (key === OLD_STORE) localStorage.removeItem(OLD_STORE);
      return { scenarios, active: Math.min(Math.max(0, active), scenarios.length - 1) };
    } catch {
      localStorage.removeItem(key);
    }
  }
  return null;
}

const single = (line: Line): Scenario[] => withIds([{ name: BASELINE, line }]);

/** What the simulation depends on: everything except names. */
function modelKey(line: Line): string {
  return JSON.stringify({ ...line, name: undefined, stations: line.stations.map((s) => ({ ...s, name: undefined })) });
}

/** Undo history. Edits that share a merge key within a second (typing in one
 * field) collapse into one undo step. */
function useHistory<T>(initial: T) {
  const [state, setState] = useState({ past: [] as T[], now: initial, future: [] as T[] });
  const last = useRef<{ key?: string; t: number }>({ t: 0 });
  const set = useCallback((next: T, key?: string) => {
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
  return { now: state.now, set, undo, redo, canUndo: state.past.length > 0, canRedo: state.future.length > 0 };
}

/** Where a server error field points: which scenario, and the field in its line. */
function locate(field: string, comparing: boolean): { scenario: number | null; field: string } {
  if (!comparing) return { scenario: null, field };
  const m = /^scenarios\.(\d+)\.line\.?(.*)$/.exec(field);
  // an error about a whole line has no field of its own: report it like a single run does
  return m ? { scenario: Number(m[1]), field: m[2] || "body" } : { scenario: null, field };
}

function download(name: string, text: string, type: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 0);
}

/** "…(see the README)." with the README as a link. */
function withReadmeLink(text: string) {
  const parts = text.split("see the README");
  if (parts.length !== 2) return text;
  return (
    <>
      {parts[0]}see the{" "}
      <a href="https://github.com/ms7ah/openline#quick-start" target="_blank" rel="noreferrer">
        README
      </a>
      {parts[1]}
    </>
  );
}

const slug = (t: string | null | undefined, fallback: string) =>
  (t || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || fallback;

type Result =
  | { kind: "single"; res: SimulateResponse; key: string; line: Line }
  | { kind: "compare"; res: CompareResponse; key: string; scenarios: Scenario[] };

const saved = loadSaved();

export function App() {
  const h = useHistory<Scenario[]>(saved?.scenarios ?? single(BLANK_LINE));
  const scenarios = h.now;
  // the active scenario is tracked by id, so undo and redo keep you on it
  const [activeId, setActiveId] = useState(scenarios[saved?.active ?? 0]?.id);
  const lastActive = useRef(saved?.active ?? 0);
  const found = scenarios.findIndex((s) => s.id === activeId);
  const active = found >= 0 ? found : Math.min(lastActive.current, scenarios.length - 1);
  lastActive.current = active;
  const setActive = useCallback((i: number, doc: Scenario[] = scenarios) => setActiveId(doc[i]?.id), [scenarios]);
  const line = scenarios[active].line;
  const [selection, setSelection] = useState<Selection>({ kind: "run" });
  const [examples, setExamples] = useState<Example[]>([]);
  const [result, setResult] = useState<Result | null>(null);
  // a server error belongs to the exact request that was sent
  const [failure, setFailure] = useState<{ err: ApiError; json: string; comparing: boolean } | null>(null);
  const [notice, setNotice] = useState<{
    text: string;
    error?: boolean;
    action?: { label: string; run: () => void };
  } | null>(null);
  const [running, setRunning] = useState<null | "single" | "compare">(null);
  const engineLoading = useEngineLoading();
  const [badFields, setBadFields] = useState(0);
  const abort = useRef<AbortController | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const comparing = scenarios.length > 1;
  const json = useMemo(() => JSON.stringify(scenarios), [scenarios]);
  useEffect(() => {
    localStorage.setItem(STORE, JSON.stringify({ scenarios, active }));
  }, [json, active]); // eslint-disable-line react-hooks/exhaustive-deps

  /** Edit the active scenario's line. Run settings are shared by all scenarios. */
  const setLine = useCallback(
    (next: Line, key?: string) => {
      let doc = scenarios.map((s, i) => (i === active ? { ...s, line: next } : s));
      if (next.run !== line.run) doc = syncRun(doc, next.run);
      h.set(doc, key && `${active}:${key}`);
    },
    [scenarios, active, line, h],
  );

  const allErrors = useMemo(() => scenarios.map((s) => validateLine(s.line)), [scenarios]);
  const sent = failure && failure.json === json ? failure : null;
  const serverErrors: FieldError[] = (sent?.err.errors ?? []).flatMap((e) => {
    const at = locate(e.field, sent!.comparing);
    if (at.scenario === null ? sent!.comparing : at.scenario !== active) return [];
    return [{ field: at.field, message: e.message }];
  });
  const clientErrors = allErrors[active];
  const errors = clientErrors.length ? clientErrors : serverErrors;
  const otherErrors = allErrors.reduce((n, e, i) => (i === active ? n : n + e.length), 0);
  const blocked = clientErrors.length + otherErrors + badFields;

  const runWith = useCallback(
    async (doc: Scenario[], at: number, keepNotice = false) => {
      if (doc.some((s) => validateLine(s.line).length) || badFields) return;
      abort.current?.abort();
      const ctl = new AbortController();
      abort.current = ctl;
      const many = doc.length > 1;
      setRunning(many ? "compare" : "single");
      setFailure(null);
      if (!keepNotice) setNotice(null);
      try {
        if (many) {
          const res = await compare(doc, ctl.signal);
          setResult({ kind: "compare", res, key: compareKey(doc), scenarios: doc });
        } else {
          const l = doc[at].line;
          const res = await simulate(l, ctl.signal);
          setResult({ kind: "single", res, key: modelKey(l), line: l });
        }
      } catch (e) {
        if ((e as Error).name === "AbortError") return;
        setFailure({
          err: e instanceof RequestFailed ? e.body : { error: "client", message: String(e) },
          json: JSON.stringify(doc),
          comparing: many,
        });
      } finally {
        if (abort.current === ctl) setRunning(null);
      }
    },
    [badFields],
  );
  const run = useCallback(() => runWith(scenarios, active), [runWith, scenarios, active]);

  /** Start over from one line (New, an example, an import). */
  const replace = useCallback(
    (doc: Scenario[], text?: string, autorun = false, action?: { label: string; run: () => void }) => {
      abort.current?.abort(); // a run of the old line must not land on the new one
      abort.current = null;
      setRunning(null);
      h.set(doc);
      setActive(0, doc);
      setResult(null);
      setFailure(null);
      setSelection({ kind: "run" });
      setNotice(text ? { text, action } : null);
      if (autorun) runWith(doc, 0, true);
    },
    [h, runWith, setActive],
  );

  // On load: a share link wins; saved work is re-run; a first visit opens the
  // four-station example already run. A link pasted later (hashchange) opens too.
  useEffect(() => {
    const ex = fetchExamples()
      .then((e) => (setExamples(e), e))
      .catch(() => (setExamples([]), [] as Example[]));
    const demo = async (text?: string) => {
      const first = (await ex).find((x) => x.id === "four_station");
      if (first) replace(single(structuredClone(first.line)), text, true);
      else if (text) setNotice({ text, error: true });
    };
    const open = async (hash: string, initial: boolean) => {
      // drop the fragment so a reload keeps later edits instead of reopening the link
      history.replaceState(null, "", window.location.pathname + window.location.search);
      const mine = initial ? (saved ? localStorage.getItem(STORE) : null) : localStorage.getItem(STORE);
      try {
        const r = await readShareHash(hash);
        if (!r) return;
        if (mine) localStorage.setItem(BACKUP, mine);
        const n = r.scenarios.length;
        const what = n > 1 ? `set of ${n} scenarios` : "line";
        replace(
          r.scenarios,
          mine ? `Opened a shared ${what}. Your own line is kept.` : `Opened a shared ${what}.`,
          true,
          mine ? { label: "Restore my line", run: restoreMine } : undefined,
        );
      } catch (e) {
        const why = `Can't open this link. ${(e as Error).message}`;
        if (initial && !saved) await demo(`${why} Showing the example line instead.`);
        else setNotice({ text: why, error: true });
      }
    };
    const hash = window.location.hash;
    if (hash.startsWith("#s=")) open(hash, true);
    else if (saved) runWith(saved.scenarios, saved.active, true);
    else demo();
    const onHash = () => {
      if (window.location.hash.startsWith("#s=")) open(window.location.hash, false);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  function restoreMine() {
    try {
      const t = localStorage.getItem(BACKUP);
      if (!t) return;
      replace(parseScenarios(t).scenarios, "Restored your line.", true);
      localStorage.removeItem(BACKUP);
    } catch {
      setNotice({ text: "Your earlier line could not be read back.", error: true });
    }
  }

  const onShare = async () => {
    let url = "";
    try {
      url = window.location.origin + window.location.pathname + (await shareHash(scenarios));
      await navigator.clipboard.writeText(url);
      setNotice({
        text: `Link copied. It opens ${comparing ? `these ${scenarios.length} scenarios` : "this line"} for anyone with the link; nothing is stored on a server.`,
      });
    } catch {
      setNotice(
        url
          ? { text: `Copy this link: ${url}` }
          : { text: "This browser can't make share links. Use Export instead.", error: true },
      );
    }
  };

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
      const { scenarios: doc, dropped, cut, synced } = parseScenarios(await file.text());
      const parts = [`Imported ${file.name}${doc.length > 1 ? ` with ${doc.length} scenarios` : ""}.`];
      if (cut) parts.push(`Kept the first ${MAX_SCENARIOS} scenarios and left out ${cut}.`);
      if (synced.length)
        parts.push(
          `${synced.join(", ")} now use${synced.length === 1 ? "s" : ""} the baseline's horizon, warm-up, replications and seed, so all scenarios run on the same random numbers.`,
        );
      if (dropped.length)
        parts.push(
          `Ignored ${dropped.length} unknown field${dropped.length > 1 ? "s" : ""}: ${dropped.slice(0, 4).join(", ")}${dropped.length > 4 ? ", …" : ""}.`,
        );
      replace(doc, parts.join(" "));
    } catch (e) {
      setNotice({ text: `Can't import ${file.name}. ${(e as Error).message}`, error: true });
    }
  };

  const add = () => {
    const s = newStation(line);
    setLine({ ...line, stations: [...line.stations, s] });
    setSelection({ kind: "station", index: line.stations.length });
  };

  // ---------------------------------------------------------------- scenarios

  const addScenario = (l: Line, name: string, autorun = false) => {
    if (scenarios.length >= MAX_SCENARIOS) return;
    const doc = withIds([...scenarios, { name: uniqueName(name, scenarios), line: l }]);
    h.set(doc);
    setActive(doc.length - 1, doc);
    setNotice(null);
    if (autorun) runWith(doc, doc.length - 1);
  };

  const whatIfs = (l: Line, bottleneck: string | null): WhatIf[] => {
    if (!bottleneck || scenarios.length >= MAX_SCENARIOS) return [];
    // a what-if built on another what-if says so in its name
    const parent = active > 0 ? `${scenarios[active].name} + ` : "";
    const st = l.stations.find((s) => s.id === bottleneck);
    if (!st) return [];
    const opts: [QuickChange, string, string][] = [
      ["machine", "+1 machine", `Add a parallel machine at ${label(st)}`],
      ["buffer", "Buffer ×2", `Double the buffer in front of ${label(st)}`],
      ["faster", "10% faster", `Cut ${label(st)}'s process time by 10%`],
    ];
    return opts.flatMap(([kind, text, title]) => {
      const q = quickChange(l, bottleneck, kind);
      return q
        ? [
            {
              label: text,
              title: `${title}${parent ? ` in "${scenarios[active].name}"` : ""}, then compare with the baseline`,
              run: () => addScenario(q.line, parent + q.name, true),
            },
          ]
        : [];
    });
  };

  // ---------------------------------------------------------------- results

  const compareRes = result?.kind === "compare" ? result : null;
  const compareStale = !!compareRes && compareRes.key !== compareKey(scenarios);
  // the detail panel shows the active scenario: from the comparison if it has
  // one by that name, else from a single run of an identical line
  const detail = (() => {
    if (compareRes) {
      const i = compareRes.scenarios.findIndex((s) => s.id === scenarios[active].id);
      if (i >= 0) {
        const r = compareRes.res.scenarios[i];
        return {
          res: { summary: r.summary, elapsed_s: compareRes.res.elapsed_s, estimated_visits: 0, version: compareRes.res.version },
          line: compareRes.scenarios[i].line,
          stale: modelKey(compareRes.scenarios[i].line) !== modelKey(line),
        };
      }
      return null;
    }
    if (result?.kind === "single") return { res: result.res, line: result.line, stale: result.key !== modelKey(line) };
    return null;
  })();
  const shownSummary = detail && !detail.stale ? detail.res.summary : undefined;

  const firstProblem = (): { scenario: number; e: FieldError } | null => {
    if (clientErrors.length) return { scenario: active, e: clientErrors[0] };
    const i = allErrors.findIndex((e) => e.length);
    return i >= 0 ? { scenario: i, e: allErrors[i][0] } : null;
  };
  const showProblem = (e: FieldError, scenario = active) => {
    setActive(scenario);
    const l = scenarios[scenario].line;
    const i = stationIndexOf(e.field);
    if (i !== null && l.stations[i]) setSelection({ kind: "station", index: i });
    else if (e.field.startsWith("source")) setSelection({ kind: "source" });
    else setSelection({ kind: "run" });
  };
  const problem = firstProblem();
  const err = sent?.err ?? null;
  const errAt = err?.errors?.[0] ? locate(err.errors[0].field, sent!.comparing) : null;
  const errLine = errAt?.scenario != null && scenarios[errAt.scenario] ? scenarios[errAt.scenario].line : line;

  const reps = line.run?.replications ?? 30;
  // a "too large" answer suggests a replication count that fits: offer it as one click
  const fitReps = (() => {
    if (err?.error !== "run_too_large") return null;
    const m = /use at most ([\d,]+) replications/.exec(err.message);
    const n = m ? Number(m[1].replace(/,/g, "")) : NaN;
    return Number.isFinite(n) && n >= 2 && n < reps ? n : null;
  })();
  const applyReps = (n: number) => {
    const next = { ...line, run: { ...(line.run ?? {}), replications: n } };
    let doc = scenarios.map((s, i) => (i === active ? { ...s, line: next } : s));
    doc = syncRun(doc, next.run);
    h.set(doc);
    runWith(doc, active);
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
                if (ex) replace(single(structuredClone(ex.line)), `Loaded "${ex.name}".`);
              }}
            >
              <option value="">Examples…</option>
              {examples.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
            <button onClick={() => replace(single(structuredClone(BLANK_LINE)), "Started a new line.")}>New</button>
            <button onClick={add}>+ Station</button>
            <button onClick={() => fileInput.current?.click()} title="A line or a set of scenarios (.json)">
              Import
            </button>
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
            <button
              onClick={() =>
                comparing
                  ? download(`${slug(scenarios[0].line.name, "line")}-scenarios.json`, scenariosJson(scenarios), "application/json")
                  : download(`${slug(line.name, "line")}.json`, exportLine(line), "application/json")
              }
              title={comparing ? "All scenarios, as one file" : "This line as JSON"}
            >
              Export
            </button>
            <button onClick={onShare} title="Copy a link that opens this line (and its scenarios)">
              Share
            </button>
            <button onClick={h.undo} disabled={!h.canUndo} aria-label="Undo" title="Undo (Ctrl+Z)">
              ↶
            </button>
            <button onClick={h.redo} disabled={!h.canRedo} aria-label="Redo" title="Redo (Ctrl+Shift+Z)">
              ↷
            </button>
            {blocked && !running ? (
              <button
                className="run is-blocked"
                onClick={() => problem && showProblem(problem.e, problem.scenario)}
                title={
                  problem
                    ? `${comparing ? `${scenarios[problem.scenario].name} › ` : ""}${fieldLabel(problem.e.field, scenarios[problem.scenario].line)}: ${problem.e.message}`
                    : "A field holds an invalid value"
                }
              >
                Fix {blocked} problem{blocked > 1 ? "s" : ""}
              </button>
            ) : (
              <button className="run" onClick={() => run()} disabled={!!running} title="Run (Ctrl+Enter)">
                {running ? (
                  <>
                    <span className="spinner" aria-hidden />{" "}
                    {engineLoading
                      ? "Loading the simulator"
                      : running === "compare"
                      ? `Comparing ${scenarios.length} × ${reps} replications`
                      : `Running ${reps} replications`}
                  </>
                ) : comparing ? (
                  <>▶ Compare {scenarios.length}</>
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
                <strong>{err.error === "run_too_large" ? (comparing ? "Comparison too large." : "Run too large.") : comparing ? "Can't compare these scenarios." : "Can't run this line."}</strong>{" "}
                {err.errors?.length && errAt ? (
                  <>
                    {errAt.scenario !== null && scenarios[errAt.scenario] ? `${scenarios[errAt.scenario].name} › ` : ""}
                    {errAt.field === "body" ? "" : `${fieldLabel(errAt.field, errLine)}: `}
                    {err.errors[0].message}
                    {err.errors.length > 1 && <span className="more"> (+{err.errors.length - 1} more)</span>}
                    {(errAt.field !== "body" || (errAt.scenario !== null && errAt.scenario !== active)) && (
                      <button
                        className="link"
                        onClick={() =>
                          showProblem({ field: errAt.field === "body" ? "run" : errAt.field, message: "" }, errAt.scenario ?? active)
                        }
                      >
                        Show
                      </button>
                    )}
                  </>
                ) : (
                  <>
                    {withReadmeLink(err.message)}{" "}
                    {fitReps && (
                      <button className="link" onClick={() => applyReps(fitReps)}>
                        Use {fitReps} replications
                      </button>
                    )}
                  </>
                )}
              </>
            ) : (
              <>
                {notice?.text}
                {notice?.action && (
                  <button className="link" onClick={notice.action.run}>
                    {notice.action.label}
                  </button>
                )}
              </>
            )}
            <button className="close" aria-label="Dismiss" onClick={() => (setFailure(null), setNotice(null))}>
              ×
            </button>
          </div>
        )}

        <Intro />

        <Scenarios
          scenarios={scenarios}
          active={active}
          errors={allErrors.map((e) => e.length)}
          onPick={(i) => {
            setActive(i);
            setSelection((s) => (s?.kind === "station" && !scenarios[i].line.stations[s.index] ? { kind: "run" } : s));
          }}
          onAdd={() => addScenario(structuredClone(line), nextName(scenarios))}
          onRename={(i, name) => h.set(scenarios.map((s, j) => (j === i ? { ...s, name } : s)))}
          onRemove={(i) => {
            const doc = scenarios.filter((_, j) => j !== i);
            h.set(doc);
            setActive(Math.max(0, active > i ? active - 1 : Math.min(active, doc.length - 1)), doc);
          }}
        />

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
                  setLine(moveStation(line, a, b));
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
            scenarios={scenarios.length}
            onChange={setLine}
            onSelect={setSelection}
            onRemove={(i) => {
              setLine({ ...line, stations: line.stations.filter((_, j) => j !== i) });
              setSelection(line.stations.length > 1 ? { kind: "station", index: Math.max(0, i - 1) } : { kind: "run" });
            }}
            onDuplicate={(i) => {
              const s = { ...structuredClone(line.stations[i]), id: newStation(line).id };
              s.name = `${line.stations[i].name || line.stations[i].id} copy`;
              const stations = [...line.stations];
              stations.splice(i + 1, 0, s);
              setLine({ ...line, stations });
              setSelection({ kind: "station", index: i + 1 });
            }}
            onMove={(a, b) => {
              setLine(moveStation(line, a, b));
              setSelection({ kind: "station", index: b });
            }}
          />
        </main>

        {compareRes && (
          <Comparison
            res={compareRes.res}
            lines={compareRes.scenarios.map((s) => s.line)}
            names={compareRes.scenarios.map((s, i) => scenarios.find((x) => x.id === s.id)?.name ?? compareRes.res.scenarios[i].name)}
            active={compareRes.scenarios.findIndex((s) => s.id === scenarios[active].id)}
            stale={compareStale}
            onPick={(i) => {
              const j = scenarios.findIndex((s) => s.id === compareRes.scenarios[i].id);
              if (j >= 0) setActive(j);
            }}
            onCsv={() =>
              download(`${slug(compareRes.scenarios[0].line.name, "line")}-comparison.csv`, compareCsv(compareRes.res), "text/csv")
            }
            onJson={() =>
              download(
                `${slug(compareRes.scenarios[0].line.name, "line")}-scenarios.json`,
                scenariosJson(compareRes.scenarios),
                "application/json",
              )
            }
          />
        )}
        {detail ? (
          <Results
            res={detail.res}
            line={detail.line}
            stale={detail.stale}
            title={comparing || compareRes ? `Results · ${scenarios[active].name}` : "Results"}
            whatIfs={detail.stale ? [] : whatIfs(detail.line, detail.res.summary.bottleneck)}
            whatIfNote={
              scenarios.length >= MAX_SCENARIOS ? `Up to ${MAX_SCENARIOS} scenarios: remove one to try another what-if.` : undefined
            }
          />
        ) : (
          <section className="results empty">
            <p>
              {running && engineLoading ? (
                <>
                  Loading the simulator. It runs in your browser, so the first visit downloads about 11 MB; later visits
                  start faster.
                </>
              ) : comparing ? (
                <>
                  Press <kbd>▶ Compare {scenarios.length}</kbd> to run every scenario on the same random numbers and see
                  what each change does to throughput, cycle time, WIP and the bottleneck.
                </>
              ) : (
                <>
                  Build the line above, then press <kbd>▶ Run</kbd>. OpenLine simulates it many times and reports
                  throughput, cycle time, WIP, OEE and the bottleneck, each with a 95% confidence interval.
                </>
              )}
            </p>
          </section>
        )}
        <footer className="foot">
          OpenLine · discrete-event simulation on SimPy, validated against queueing theory ·{" "}
          <a href="https://github.com/ms7ah/openline" target="_blank" rel="noreferrer">
            Source and README
          </a>{" "}
          ·{" "}
          <a href="https://github.com/ms7ah/openline/blob/main/VALIDATION.md" target="_blank" rel="noreferrer">
            Validation
          </a>{" "}
          ·{" "}
          <a
            href={LOCAL ? "https://github.com/ms7ah/openline#web-api" : "/api/docs"}
            target="_blank"
            rel="noreferrer"
          >
            API
          </a>
        </footer>
      </div>
    </ValidityProvider>
  );
}
