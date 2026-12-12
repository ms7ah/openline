"""Command line runner: ``openline run line.json``."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from pydantic import ValidationError

from .model import Line
from .stats import Estimate, Summary, run


def _fmt(e: Estimate, digits: int = 2, pct: bool = False) -> str:
    if math.isnan(e.mean):
        return "n/a"
    k = 100 if pct else 1
    unit = "%" if pct else ""
    if e.n < 2:
        return f"{e.mean * k:.{digits}f}{unit}"
    return f"{e.mean * k:.{digits}f} ± {e.half_width * k:.{digits}f}{unit}"


def _pct(x: float, digits: int = 1) -> str:
    return "n/a" if math.isnan(x) else f"{x:.{digits}%}"


def _table(cols: list[tuple[str, int, str]], rows: list[list[str]]) -> list[str]:
    hdr = "  " + "".join(f"{name:{al}{w}}" for name, w, al in cols)
    out = [hdr, "  " + "-" * (len(hdr) - 2)]
    for cells in rows:
        out.append(
            "  " + "".join(f"{c:{al}{w}}" for c, (_, w, al) in zip(cells, cols, strict=True))
        )
    return out


def render(s: Summary) -> str:
    n = s.replications
    working = 1.0 - s.stations[0].off_shift.mean  # share of the window inside working hours
    has_cal = working < 1 - 1e-9
    head = f"{s.line}  ({n} replication{'s' if n != 1 else ''}, {s.window_minutes:g} min each"
    head += " after warm-up"
    if has_cal:
        head += f"; {working:.0%} of that is working time"
    out = [head + ")", ""]
    th = f"  Throughput   {_fmt(s.throughput_per_hour)} units/h"
    if has_cal and working > 0:
        th += f"  ({s.throughput_per_hour.mean / working:.2f} per working hour)"
    out += [
        th,
        f"  Cycle time   {_fmt(s.avg_cycle_time)} min",
        f"  WIP          {_fmt(s.avg_wip)} units",
    ]
    if s.loss_probability.mean > 0:
        out.append(f"  Lost         {_fmt(s.loss_probability, 1, True)} of arrivals")
    if s.scrap_rate.n and s.scrap_rate.mean > 0:
        out.append(f"  Scrap        {_fmt(s.scrap_rate, 1, True)} of finished jobs")
    if s.bottleneck is None:
        out.append("  Bottleneck   none (no job completed or the line never ran)")
    elif n == 1:
        out.append(f"  Bottleneck   {s.bottleneck}")
    else:
        out.append(
            f"  Bottleneck   {s.bottleneck} "
            f"(main bottleneck in {s.bottleneck_share:.0%} of replications)"
        )
    for w in s.warnings:
        out.append(f"  WARNING      {w}")

    # Where the time goes, as shares of working time
    has_down = any(st.down.mean > 0 for st in s.stations)
    cols = [
        ("station", 12, "<"),
        ("cap/h", 7, ">"),
        ("busy", 9, ">"),
        ("blocked", 9, ">"),
        ("starved", 9, ">"),
    ]
    if has_down:
        cols.append(("down", 8, ">"))
    cols += [("queue", 8, ">"), ("bottleneck sole/shift", 23, ">")]
    rows = []
    for st in s.stations:
        w = working if working > 0 else math.nan
        cells = [
            st.id,
            f"{st.capacity_per_hour:.1f}",
            _pct(st.utilisation.mean / w),
            _pct(st.blocked.mean / w),
            _pct(st.starved.mean / w),
        ]
        if has_down:
            cells.append(_pct(st.down.mean / w))
        cells += [
            f"{st.avg_queue.mean:.2f}",
            f"{st.sole_bottleneck.mean:.0%} / {st.shifting_bottleneck.mean:.0%}"
            + (" ◀" if st.id == s.bottleneck else ""),
        ]
        rows.append(cells)
    out += ["", "  Where the time goes" + (" (share of working time)" if has_cal else "")]
    out += _table(cols, rows)

    # OEE
    cols = [
        ("station", 12, "<"),
        ("availability", 14, ">"),
        ("performance", 13, ">"),
        ("quality", 10, ">"),
        ("OEE", 16, ">"),
    ]
    rows = [
        [
            st.id,
            _pct(st.availability.mean),
            _pct(st.performance.mean),
            _pct(st.quality.mean),
            _fmt(st.oee, 1, True),
        ]
        for st in s.stations
    ]
    out += ["", "  OEE = availability x performance x quality (working hours)"]
    out += _table(cols, rows)
    if s.bottleneck is not None and any(st.predicted_wait is not None for st in s.stations):
        out.append("")
        out.append("  Queue time per station: simulated vs Kingman/VUT prediction (min)")
        for st in s.stations:
            out.append(f"    {st.id:<12}{_fmt(st.avg_wait):>16}   vs {st.predicted_wait:8.2f}")
    out.append("")
    out.append("  ± = 95% confidence half-width across replications; tables show means")
    out.append("  performance loss = time up but starved or blocked (speed losses not modelled)")
    out.append(
        "  bottleneck sole/shift = share of time the station limited the line alone / in a hand-over"
    )
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="openline", description="Simulate a production line.")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a line definition (JSON)")
    r.add_argument("file", type=Path)
    r.add_argument("--replications", "-n", type=int)
    r.add_argument("--seed", type=int)
    r.add_argument("--horizon", type=float, help="run length in minutes")
    r.add_argument("--warmup", type=float, help="warm-up in minutes")
    r.add_argument("--json", action="store_true", help="print the full result as JSON")
    v = sub.add_parser("validate", help="run the validation suite and write VALIDATION.md")
    v.add_argument("--profile", choices=["quick", "full"], default="full")
    v.add_argument("--out", type=Path, default=Path("VALIDATION.md"))
    v.add_argument("--charts", type=Path, default=Path("docs/validation"))
    a = p.parse_args(argv)

    if a.cmd == "validate":
        try:
            from .report import build
        except ImportError:  # pragma: no cover
            print("openline: install the report extra: pip install -e '.[report]'", file=sys.stderr)
            return 2
        passed, total = build(a.out.resolve(), a.charts.resolve(), a.profile)
        print(f"{passed}/{total} checks pass. Wrote {a.out}")
        return 0 if passed == total else 1

    try:
        data = json.loads(a.file.read_text())
        for key in ("replications", "seed", "horizon", "warmup"):
            v = getattr(a, key)
            if v is not None:
                data.setdefault("run", {})[key] = v
        line = Line.model_validate(data)
    except (OSError, json.JSONDecodeError, ValidationError) as e:
        print(f"openline: invalid line file: {e}", file=sys.stderr)
        return 2

    summary, _ = run(line, trace_points=200 if a.json else 0)
    print(summary.model_dump_json(indent=2) if a.json else render(summary))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
