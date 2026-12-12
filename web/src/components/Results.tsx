import { useState, type ReactNode } from "react";
import { autoDigits, est, num, pct } from "../format";
import type { Line, SimulateResponse, StationSummary } from "../types";
import { UtilisationBars, WipChart } from "./charts";

function Tile(p: {
  label: string;
  value: string;
  unit?: string;
  ci?: string;
  accent?: boolean;
  foot?: string;
  children?: ReactNode;
}) {
  return (
    <div className={`tile${p.accent ? " is-accent" : ""}`}>
      <div className="tile-label">{p.label}</div>
      <div className="tile-value">
        <DotNumber text={p.value} />
        {p.unit && <span className="tile-unit">{p.unit}</span>}
      </div>
      {p.ci && <div className="tile-ci">{p.ci}</div>}
      {p.foot && <div className="tile-foot">{p.foot}</div>}
      {p.children}
    </div>
  );
}

/** Doto's "." reads as "+" at display size: set separators in the UI font. */
function DotNumber({ text }: { text: string }) {
  const parts = text.split(/([.,])/);
  return (
    <span className="dot">
      {parts.map((p, i) =>
        p === "." || p === "," ? (
          <span key={i} className="dot-sep">
            {p}
          </span>
        ) : (
          p
        ),
      )}
    </span>
  );
}

function ci(e: { half_width: number | null }, digits = 2, asPct = false): string | undefined {
  if (e.half_width === null) return undefined;
  return asPct
    ? `± ${(e.half_width * 100).toFixed(digits)} pt (95% CI)`
    : `± ${num(e.half_width, digits)} (95% CI)`;
}

export interface WhatIf {
  label: string;
  title: string;
  run: () => void;
}

export function Results({
  res,
  line,
  stale,
  title = "Results",
  whatIfs = [],
  whatIfNote,
}: {
  res: SimulateResponse;
  line: Line;
  stale: boolean;
  title?: string;
  whatIfs?: WhatIf[];
  whatIfNote?: string;
}) {
  const s = res.summary;
  const [working, setWorking] = useState(true);
  const byWork = !!line.calendar && working;
  // share of working time when a calendar is set (and selected), else of the horizon
  const w = (r: StationSummary, v: number | null) => {
    if (v === null || !byWork) return v;
    const work = 1 - (r.off_shift.mean ?? 0);
    return work > 0 ? v / work : null;
  };
  const bn = s.stations.find((x) => x.id === s.bottleneck);
  const hasCal = !!line.calendar;
  const hasLoss = (s.loss_probability.mean ?? 0) > 0;
  const hasScrap = (s.scrap_rate.mean ?? 0) > 0;
  return (
    <section className={`results${stale ? " is-stale" : ""}`} aria-label="Results">
      <header className="results-head">
        <h2>{title}</h2>
        <span className="meta">
          {s.replications} replication{s.replications === 1 ? "" : "s"} · {num(s.window_minutes / 60, 0)} h each after
          warm-up · {res.elapsed_s.toFixed(1)} s
        </span>
        {stale && <span className="stale-tag">Line changed since this run</span>}
      </header>

      {s.warnings.length > 0 && (
        <div className="warnings" role="alert">
          {s.warnings.map((w, i) => (
            <p key={i}>
              <span className="warn-icon" aria-hidden>
                ▲
              </span>{" "}
              {w}
            </p>
          ))}
        </div>
      )}

      <div className="tiles">
        <Tile
          label="Throughput"
          value={num(s.throughput_per_hour.mean, autoDigits(s.throughput_per_hour.mean))}
          unit="/ h"
          ci={ci(s.throughput_per_hour, autoDigits(s.throughput_per_hour.mean))}
          foot={
            (s.throughput_per_hour.mean ?? 0) < 1 && (s.throughput_per_hour.mean ?? 0) > 0
              ? `${num((s.throughput_per_hour.mean ?? 0) * 24, 1)} per day`
              : undefined
          }
        />
        <Tile label="Cycle time" value={num(s.avg_cycle_time.mean, 1)} unit="min" ci={ci(s.avg_cycle_time, 1)} />
        <Tile label="WIP" value={num(s.avg_wip.mean, 1)} unit="jobs" ci={ci(s.avg_wip, 1)} />
        <Tile
          label="Bottleneck"
          value={bn ? bn.name : "none"}
          accent={!!bn}
          foot={
            bn
              ? `Limits the line alone ${pct(bn.sole_bottleneck.mean, 0)} of the time, shares it ${pct(bn.shifting_bottleneck.mean, 0)}`
              : "No job finished in the window"
          }
        >
          {bn && !stale && whatIfs.length > 0 && (
            <div className="whatifs" role="group" aria-label="Try a what-if">
              <span className="whatifs-label">Try</span>
              {whatIfs.map((w) => (
                <button key={w.label} onClick={w.run} title={w.title}>
                  {w.label}
                </button>
              ))}
            </div>
          )}
          {bn && !stale && whatIfs.length === 0 && whatIfNote && <div className="tile-foot">{whatIfNote}</div>}
        </Tile>
        {hasScrap && <Tile label="Scrap" value={pct(s.scrap_rate.mean)} ci={ci(s.scrap_rate, 1, true)} />}
        {hasLoss && (
          <Tile label="Lost arrivals" value={pct(s.loss_probability.mean)} ci={ci(s.loss_probability, 1, true)} />
        )}
      </div>
      {hasCal && (
        <p className="note">
          Throughput is per hour of the whole horizon, off-shift time included. Station shares below are of working
          time unless you switch.
        </p>
      )}

      <div className="grid-2">
        <div className="card">
          <div className="card-head">
            <h3>Where the time goes</h3>
            {hasCal && (
              <div className="seg" role="group" aria-label="Share of">
                <button className={working ? "on" : ""} onClick={() => setWorking(true)}>
                  Working time
                </button>
                <button className={!working ? "on" : ""} onClick={() => setWorking(false)}>
                  Whole horizon
                </button>
              </div>
            )}
          </div>
          <UtilisationBars stations={s.stations} bottleneck={s.bottleneck} workingOnly={hasCal && working} />
        </div>
        <div className="card">
          <h3>Jobs in the line</h3>
          {s.wip_trace && s.wip_trace.length > 1 ? (
            <WipChart trace={s.wip_trace} warmup={line.run?.warmup ?? 480} horizon={line.run?.horizon ?? 9600} />
          ) : (
            <p className="note">No trace.</p>
          )}
          <p className="note">First replication. A line that keeps climbing is not keeping up.</p>
        </div>
      </div>

      <div className="card">
        <h3>Stations</h3>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Station</th>
                <th title="Capacity after breakdowns, per working hour">Cap / h</th>
                <th title="Share of time processing a job">Busy</th>
                <th title="Finished a job but cannot pass it on: the next buffer is full">Blocked</th>
                <th title="Idle with nothing to work on: the buffer in front is empty">Starved</th>
                <th title="Average number of jobs waiting in front of the station">Queue</th>
                <th title="Average time a job waits in front of the station">Wait (min)</th>
                <th title="Share of time this station alone limited the line / shared it">Bottleneck</th>
                <th title="Availability">A</th>
                <th title="Performance: busy / operating time">P</th>
                <th title="Quality: good / processed">Q</th>
                <th title="Overall equipment effectiveness = availability × performance × quality">OEE</th>
              </tr>
            </thead>
            <tbody>
              {s.stations.map((r: StationSummary) => (
                <tr key={r.id} className={r.id === s.bottleneck ? "is-bn" : ""}>
                  <th scope="row">
                    {r.id === s.bottleneck && <span className="bn-dot" aria-label="bottleneck" />}
                    {r.name}
                  </th>
                  <td>{num(r.capacity_per_hour, autoDigits(r.capacity_per_hour, 1))}</td>
                  <td>{pct(w(r, r.utilisation.mean))}</td>
                  <td>{pct(w(r, r.blocked.mean))}</td>
                  <td>{pct(w(r, r.starved.mean))}</td>
                  <td>{num(r.avg_queue.mean)}</td>
                  <td>{num(r.avg_wait.mean, 1)}</td>
                  <td>
                    {pct(r.sole_bottleneck.mean, 0)} / {pct(r.shifting_bottleneck.mean, 0)}
                  </td>
                  <td>{pct(r.availability.mean)}</td>
                  <td>{pct(r.performance.mean)}</td>
                  <td>{pct(r.quality.mean)}</td>
                  <td className="oee">{est(r.oee, 1, true)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="note">
          Means over replications{byWork ? "; busy, blocked and starved as shares of working time" : ""}. Blocked: done
          but the next buffer is full. Starved: nothing to work on. OEE = availability × performance × quality, with
          its 95% interval. Bottleneck: share of time the station alone limited the
          line / shared that role during a hand-over (Roser's active-period method).
        </p>
      </div>
    </section>
  );
}
