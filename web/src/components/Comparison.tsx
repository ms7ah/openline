import { useEffect, useRef } from "react";
import { autoDigits, num, pct } from "../format";
import type { CompareResponse, Estimate, Line, ScenarioResult } from "../types";

type Key = "throughput_per_hour" | "avg_cycle_time" | "avg_wip";

const MEASURES: { key: Key; label: string; unit: string; digits: (m: number | null) => number; higherIsBetter: boolean }[] = [
  { key: "throughput_per_hour", label: "Throughput", unit: "/ h", digits: (m) => autoDigits(m), higherIsBetter: true },
  { key: "avg_cycle_time", label: "Cycle time", unit: "min", digits: () => 1, higherIsBetter: false },
  { key: "avg_wip", label: "WIP", unit: "jobs", digits: () => 1, higherIsBetter: false },
];

function pm(e: Estimate, digits: number): string {
  if (e.mean === null) return "n/a";
  return e.half_width === null ? num(e.mean, digits) : `${num(e.mean, digits)} ± ${num(e.half_width, digits)}`;
}

function signed(x: number | null, digits: number): string {
  if (x === null || !Number.isFinite(x)) return "n/a";
  const t = num(Math.abs(x), digits);
  return x > 0 ? `+${t}` : x < 0 ? `−${t}` : num(0, digits);
}

/** "better" / "worse" / "no clear difference", in words, never colour alone. */
function verdict(d: Estimate, sig: boolean, higherIsBetter: boolean): { text: string; cls: string } {
  if (d.mean === null) return { text: "not comparable", cls: "is-ns" };
  if (!sig) return { text: d.half_width === 0 && d.mean === 0 ? "identical" : "no clear difference", cls: "is-ns" };
  const up = d.mean > 0;
  return up === higherIsBetter ? { text: "better", cls: "is-better" } : { text: "worse", cls: "is-worse" };
}

function bottleneckOf(s: ScenarioResult) {
  const st = s.summary.stations.find((x) => x.id === s.summary.bottleneck);
  return st ? { id: st.id, name: st.name, sole: st.sole_bottleneck.mean } : null;
}

export function Comparison(p: {
  res: CompareResponse;
  lines: Line[];
  /** Current scenario names (a scenario may be renamed after the run). */
  names: string[];
  active: number;
  stale: boolean;
  onPick: (index: number) => void;
  onCsv: () => void;
  onJson: () => void;
}) {
  const sc = p.res.scenarios;
  const reps = sc[0].summary.replications;
  const anyScrap = sc.some((s) => (s.summary.scrap_rate.mean ?? 0) > 0);
  const anyLoss = sc.some((s) => (s.summary.loss_probability.mean ?? 0) > 0);
  const name = (i: number) => p.names[i] ?? sc[i].name;
  const notes = sc.flatMap((s, i) => s.notes.map((n) => `${name(i)}: ${n}`));
  const saturated = p.lines.some((l) => !l.source || l.source.type === "saturated");
  const wrap = useRef<HTMLDivElement>(null);
  // keep the active scenario's column in view when the table scrolls sideways
  useEffect(() => {
    const w = wrap.current;
    const th = w?.querySelector<HTMLElement>("thead th.is-active");
    if (!w || !th) return;
    if (th.offsetLeft + th.offsetWidth > w.scrollLeft + w.clientWidth || th.offsetLeft < w.scrollLeft)
      w.scrollLeft = Math.max(0, th.offsetLeft + th.offsetWidth - w.clientWidth);
  }, [p.active]);
  const tpDigits = Math.max(...sc.map((s) => autoDigits(s.summary.throughput_per_hour.mean)));
  return (
    <section className={`results compare${p.stale ? " is-stale" : ""}`} aria-label="Comparison">
      <header className="results-head">
        <h2>Comparison</h2>
        <span className="meta">
          {sc.length} scenarios · {reps} paired replications each · common random numbers · {p.res.elapsed_s.toFixed(1)} s
        </span>
        {p.stale && <span className="stale-tag">Scenarios changed since this comparison</span>}
        <span className="grow" />
        <button onClick={p.onCsv} title="Every measure of every scenario and station, one per row">
          Download CSV
        </button>
        <button onClick={p.onJson} title="The scenarios themselves, to import later">
          Download scenarios
        </button>
      </header>

      <div className="card">
        <div className="table-wrap" ref={wrap}>
          <table className="compare-table">
            <thead>
              <tr>
                <th />
                {sc.map((_, i) => (
                  <th key={i} className={i === p.active ? "is-active" : ""}>
                    <button className="col-pick" onClick={() => p.onPick(i)} title="Show this scenario's details below">
                      <span className="col-kicker">{i === 0 ? "Baseline" : `vs baseline`}</span>
                      <span className="col-name">{name(i)}</span>
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {MEASURES.map((m) => {
                const digits = m.key === "throughput_per_hour" ? tpDigits : m.digits(null);
                return (
                  <tr key={m.key}>
                    <th scope="row">
                      {m.label} <span className="unit">{m.unit}</span>
                    </th>
                    {sc.map((s, i) => {
                      const d = s.vs_baseline?.[m.key];
                      const v = d && s.vs_baseline ? verdict(d, s.vs_baseline.significant[m.key], m.higherIsBetter) : null;
                      return (
                        <td key={i} className={i === p.active ? "is-active" : ""}>
                          <div className="cell-value">{pm(s.summary[m.key], digits)}</div>
                          {d && v && (
                            <div className={`cell-delta ${v.cls}`}>
                              Δ {signed(d.mean, digits)}
                              {d.half_width !== null && ` ± ${num(d.half_width, digits)}`} ·{" "}
                              {v.cls === "is-ns" ? v.text : <b>{v.text}</b>}
                            </div>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
              <tr>
                <th scope="row">Bottleneck</th>
                {sc.map((s, i) => {
                  const b = bottleneckOf(s);
                  const base = bottleneckOf(sc[0]);
                  return (
                    <td key={i} className={i === p.active ? "is-active" : ""}>
                      <div className="cell-value">{b ? b.name : "none"}</div>
                      <div className="cell-delta is-ns">
                        {b ? `alone ${pct(b.sole, 0)} of the time` : ""}
                        {i > 0 && b && base && b.id !== base.id ? " · moved" : ""}
                      </div>
                    </td>
                  );
                })}
              </tr>
              {anyScrap && (
                <tr>
                  <th scope="row">Scrap</th>
                  {sc.map((s, i) => (
                    <td key={i} className={i === p.active ? "is-active" : ""}>
                      <div className="cell-value">{pct(s.summary.scrap_rate.mean)}</div>
                    </td>
                  ))}
                </tr>
              )}
              {anyLoss && (
                <tr>
                  <th scope="row">Lost arrivals</th>
                  {sc.map((s, i) => (
                    <td key={i} className={i === p.active ? "is-active" : ""}>
                      <div className="cell-value">{pct(s.summary.loss_probability.mean)}</div>
                    </td>
                  ))}
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <p className="note">
          Values are means ± 95% confidence half-widths. Δ is the scenario minus the baseline, paired replication by
          replication with the same random numbers, so small real differences show up. "No clear difference" means the
          95% interval of Δ includes zero.
          {saturated &&
            " With an always-full release, a faster bottleneck lets more jobs into the line, so WIP and cycle time can rise with throughput (Little's Law: WIP = throughput × cycle time)."}
        </p>
      </div>

      {sc.length > 1 && <DeltaChart res={p.res} names={p.names} digits={tpDigits} active={p.active} />}

      {notes.length > 0 && (
        <div className="warnings" role="note">
          {notes.map((n, i) => (
            <p key={i}>
              <span className="warn-icon" aria-hidden>
                ▲
              </span>{" "}
              {n}
            </p>
          ))}
        </div>
      )}
    </section>
  );
}

/** Δ throughput with its 95% interval per scenario, around a zero line. */
function DeltaChart({
  res,
  names,
  digits,
  active,
}: {
  res: CompareResponse;
  names: string[];
  digits: number;
  active: number;
}) {
  const rows = res.scenarios.slice(1).map((s, i) => ({ s, i: i + 1, name: names[i + 1] ?? s.name, d: s.vs_baseline!.throughput_per_hour }));
  const raw = Math.max(0, ...rows.map((r) => Math.abs(r.d.mean ?? 0) + (r.d.half_width ?? 0)));
  // below half a display unit every change rounds to zero: label only the zero line
  const flat = raw < 0.5 * 10 ** -digits;
  const ext = flat ? 1 : raw;
  const W = 640;
  const L = 200;
  const R = 24;
  const ROW = 34;
  const H = rows.length * ROW + 34;
  const x = (v: number) => L + ((v + ext * 1.15) / (2 * ext * 1.15)) * (W - L - R);
  return (
    <div className="card">
      <h3>Throughput change vs baseline</h3>
      <svg viewBox={`0 0 ${W} ${H}`} className="delta-chart" role="img" aria-label="Change in throughput per scenario with 95% intervals">
        <line x1={x(0)} x2={x(0)} y1={6} y2={H - 26} className="zero" />
        <text x={x(0)} y={H - 8} className="axis" textAnchor="middle">
          0
        </text>
        {!flat && (
          <>
            <text x={x(-ext)} y={H - 8} className="axis" textAnchor="middle">
              {signed(-ext, digits)}
            </text>
            <text x={x(ext)} y={H - 8} className="axis" textAnchor="middle">
              {signed(ext, digits)} / h
            </text>
          </>
        )}
        {rows.map(({ s, i, name, d }, k) => {
          const y = 6 + k * ROW + ROW / 2;
          const m = d.mean ?? 0;
          const hw = d.half_width ?? 0;
          const sig = s.vs_baseline!.significant.throughput_per_hour;
          return (
            <g key={i} className={i === active ? "is-active" : ""}>
              <title>
                {name}: Δ {signed(d.mean, digits)} ± {num(hw, digits)} per hour ({sig ? "significant" : "not significant"})
              </title>
              <rect x={0} y={y - ROW / 2} width={W} height={ROW} className="hit" />
              <text x={L - 12} y={y + 4} textAnchor="end" className="label">
                {name.length > 20 ? name.slice(0, 19) + "…" : name}
              </text>
              <line x1={x(m - hw)} x2={x(m + hw)} y1={y} y2={y} className="whisker" />
              <line x1={x(m - hw)} x2={x(m - hw)} y1={y - 5} y2={y + 5} className="whisker" />
              <line x1={x(m + hw)} x2={x(m + hw)} y1={y - 5} y2={y + 5} className="whisker" />
              <circle cx={x(m)} cy={y} r={5} className={sig ? "dot-sig" : "dot-ns"} />
            </g>
          );
        })}
      </svg>
      <p className="note">Dot: mean change. Bar: 95% interval. A bar that crosses 0 is not a clear difference.</p>
    </div>
  );
}
