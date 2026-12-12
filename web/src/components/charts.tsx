import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { num, pct } from "../format";
import { ACCENT, share, STATE_COLORS, STATE_LABELS, STATES } from "../palette";
import type { StationSummary } from "../types";

function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(600);
  useLayoutEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(240, e.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

function Tooltip({ x, y, children, width }: { x: number; y: number; width: number; children: ReactNode }) {
  const left = Math.min(Math.max(x + 12, 0), width - 190);
  return (
    <div className="tooltip" style={{ left, top: y }} role="status">
      {children}
    </div>
  );
}

export function Legend({ states = STATES }: { states?: readonly (typeof STATES)[number][] }) {
  return (
    <ul className="legend" aria-label="Legend">
      {states.map((k) => (
        <li key={k}>
          <span className="swatch" style={{ background: STATE_COLORS[k] }} />
          {STATE_LABELS[k]}
        </li>
      ))}
    </ul>
  );
}

/** Horizontal 100% stacked bars: where each station's time goes. */
export function UtilisationBars({
  stations,
  bottleneck,
  workingOnly = false,
}: {
  stations: StationSummary[];
  bottleneck: string | null;
  workingOnly?: boolean;
}) {
  const states = workingOnly ? STATES.filter((k) => k !== "off_shift") : STATES;
  // share of working time: renormalise without the off-shift part
  const val = (s: StationSummary, k: (typeof STATES)[number]) => {
    const v = share(s, k).mean ?? 0;
    if (!workingOnly) return v;
    const work = 1 - (s.off_shift.mean ?? 0);
    return work > 0 ? v / work : 0;
  };
  const hw = (s: StationSummary, k: (typeof STATES)[number]) => {
    const v = share(s, k).half_width;
    if (v === null) return null;
    const work = workingOnly ? 1 - (s.off_shift.mean ?? 0) : 1;
    return work > 0 ? v / work : null;
  };
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<{ i: number; k: (typeof STATES)[number]; x: number; y: number } | null>(null);
  const labelW = 120;
  const barH = 18;
  const rowH = 30;
  const plotW = width - labelW - 8;
  const h = stations.length * rowH + 8;
  return (
    <div className="chart" ref={ref} onMouseLeave={() => setHover(null)}>
      <Legend states={states} />
      <svg width={width} height={h} role="img" aria-label="Share of time per station: busy, blocked, starved, down, off shift">
        {stations.map((s, i) => {
          let x = labelW;
          const y = 4 + i * rowH;
          const isBn = s.id === bottleneck;
          return (
            <g key={s.id}>
              <text x={0} y={y + barH / 2 + 4} className={`axis-label${isBn ? " is-bn" : ""}`}>
                {s.name.length > 14 ? s.name.slice(0, 13) + "…" : s.name}
              </text>
              {isBn && <circle cx={labelW - 10} cy={y + barH / 2} r={3} fill={ACCENT} />}
              {states.map((k) => {
                const v = val(s, k);
                const w = v * plotW;
                const seg = { x, w };
                x += w;
                if (w < 0.5) return null;
                return (
                  <rect
                    key={k}
                    x={seg.x + 1}
                    y={y}
                    width={Math.max(0, seg.w - 2)}
                    height={barH}
                    rx={2}
                    fill={STATE_COLORS[k]}
                    opacity={hover && (hover.i !== i || hover.k !== k) ? 0.55 : 1}
                    onMouseMove={(e) => {
                      const r = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
                      setHover({ i, k, x: e.clientX - r.left, y: e.clientY - r.top + 40 });
                    }}
                  />
                );
              })}
            </g>
          );
        })}
      </svg>
      {hover && (
        <Tooltip x={hover.x} y={hover.y} width={width}>
          <strong>{stations[hover.i].name}</strong>
          <br />
          <span className="swatch" style={{ background: STATE_COLORS[hover.k] }} /> {STATE_LABELS[hover.k]}{" "}
          {pct(val(stations[hover.i], hover.k))}
          {hw(stations[hover.i], hover.k) !== null && <> ± {((hw(stations[hover.i], hover.k) ?? 0) * 100).toFixed(1)} pt</>}
          {workingOnly && <span className="muted"> of working time</span>}
        </Tooltip>
      )}
    </div>
  );
}

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

/** WIP over time for replication 1, warm-up shaded. Step line. */
export function WipChart({ trace, warmup, horizon }: { trace: [number, number][]; warmup: number; horizon: number }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hx, setHx] = useState<number | null>(null);
  const h = 200;
  const m = { l: 40, r: 12, t: 10, b: 26 };
  const pw = width - m.l - m.r;
  const ph = h - m.t - m.b;
  const peak = Math.max(1, ...trace.map((p) => p[1]));
  const step = Math.max(1, niceMax(peak / 4));
  const ymax = Math.max(step, Math.ceil(peak / step) * step);
  const ticks: number[] = [];
  for (let v = 0; v <= ymax + 1e-9; v += step) ticks.push(v);
  const sx = (t: number) => m.l + (t / horizon) * pw;
  const sy = (v: number) => m.t + ph - (v / ymax) * ph;
  let d = "";
  trace.forEach(([t, v], i) => {
    d += i === 0 ? `M${sx(t)},${sy(v)}` : `H${sx(t)}V${sy(v)}`;
  });
  if (trace.length) d += `H${sx(horizon)}`;
  const hoursTicks = 5;
  const at = hx === null ? null : ((hx - m.l) / pw) * horizon;
  let cur: [number, number] | null = null;
  if (at !== null) for (const p of trace) if (p[0] <= at) cur = p;
  return (
    <div className="chart" ref={ref} onMouseLeave={() => setHx(null)}>
      <svg
        width={width}
        height={h}
        role="img"
        aria-label="Jobs in the line over time, first replication"
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const x = e.clientX - r.left;
          setHx(x >= m.l && x <= m.l + pw ? x : null);
        }}
      >
        <rect x={m.l} y={m.t} width={sx(warmup) - m.l} height={ph} className="warmup" />
        {warmup > 0 && (
          <text x={m.l + 4} y={m.t + 12} className="axis-label small">
            warm-up
          </text>
        )}
        {ticks.map((v) => (
          <g key={v}>
            <line x1={m.l} x2={m.l + pw} y1={sy(v)} y2={sy(v)} className="grid" />
            <text x={m.l - 6} y={sy(v) + 4} textAnchor="end" className="axis-label">
              {num(v, Number.isInteger(step) ? 0 : 1)}
            </text>
          </g>
        ))}
        {Array.from({ length: hoursTicks + 1 }, (_, i) => (i / hoursTicks) * horizon).map((t) => (
          <text key={t} x={sx(t)} y={h - 8} textAnchor="middle" className="axis-label">
            {(t / 60).toFixed(0)} h
          </text>
        ))}
        <path d={d} fill="none" stroke={STATE_COLORS.busy} strokeWidth={1.5} />
        {hx !== null && cur && (
          <>
            <line x1={hx} x2={hx} y1={m.t} y2={m.t + ph} className="crosshair" />
            <circle cx={hx} cy={sy(cur[1])} r={4} fill={STATE_COLORS.busy} stroke="#111" strokeWidth={2} />
          </>
        )}
      </svg>
      {hx !== null && cur && at !== null && (
        <Tooltip x={hx} y={20} width={width}>
          {(at / 60).toFixed(1)} h: <strong>{cur[1]}</strong> jobs in the line
        </Tooltip>
      )}
    </div>
  );
}
