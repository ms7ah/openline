"""Command line runner: ``openline run line.json``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .model import Line
from .stats import Estimate, Summary, run


def _fmt(e: Estimate, digits: int = 2, pct: bool = False) -> str:
    k = 100 if pct else 1
    unit = "%" if pct else ""
    if e.n < 2:
        return f"{e.mean * k:.{digits}f}{unit}"
    return f"{e.mean * k:.{digits}f} ± {e.half_width * k:.{digits}f}{unit}"


def render(s: Summary) -> str:
    out = [
        f"{s.line}  ({s.replications} replications, {s.window_minutes:g} min each after warm-up)",
        "",
        f"  Throughput   {_fmt(s.throughput_per_hour)} units/h",
        f"  Cycle time   {_fmt(s.avg_cycle_time)} min",
        f"  WIP          {_fmt(s.avg_wip)} units",
    ]
    if s.loss_probability.mean > 0:
        out.append(f"  Lost         {_fmt(s.loss_probability, 1, True)} of arrivals")
    if s.bottleneck is None:
        out.append("  Bottleneck   none (no job completed)")
    else:
        out.append(
            f"  Bottleneck   {s.bottleneck} "
            f"(main bottleneck in {s.bottleneck_share:.0%} of replications)"
        )
    for w in s.warnings:
        out.append(f"  WARNING      {w}")
    out.append("")
    has_down = any(st.down.mean > 0 for st in s.stations)
    has_off = any(st.off_shift.mean > 0 for st in s.stations)
    cols = [
        ("station", 12, "<"),
        ("cap/h", 7, ">"),
        ("busy", 9, ">"),
        ("blocked", 9, ">"),
        ("starved", 9, ">"),
    ]
    if has_down:
        cols.append(("down", 8, ">"))
    if has_off:
        cols.append(("off-shift", 10, ">"))
    cols += [("queue", 8, ">"), ("OEE", 7, ">"), ("bottleneck sole/shift", 23, ">")]
    hdr = "  " + "".join(f"{name:{al}{w}}" for name, w, al in cols)
    out += [hdr, "  " + "-" * (len(hdr) - 2)]
    pct = lambda e: f"{e.mean:.1%}"
    for st in s.stations:
        mark = " ◀" if st.id == s.bottleneck else ""
        cells = [
            st.id,
            f"{st.capacity_per_hour:.1f}",
            pct(st.utilisation),
            pct(st.blocked),
            pct(st.starved),
        ]
        if has_down:
            cells.append(pct(st.down))
        if has_off:
            cells.append(pct(st.off_shift))
        cells += [
            f"{st.avg_queue.mean:.2f}",
            f"{st.oee.mean:.0%}",
            f"{st.sole_bottleneck.mean:.0%} / {st.shifting_bottleneck.mean:.0%}",
        ]
        out.append(
            "  " + "".join(f"{c:{al}{w}}" for c, (_, w, al) in zip(cells, cols, strict=True)) + mark
        )
    if s.scrap_rate.mean > 0:
        out.append("")
        out.append(f"  Scrap: {_fmt(s.scrap_rate, 1, True)} of finished jobs")
    if s.bottleneck is not None and any(st.predicted_wait is not None for st in s.stations):
        out.append("")
        out.append("  Queue time per station: simulated vs Kingman/VUT prediction (min)")
        for st in s.stations:
            out.append(f"    {st.id:<12}{_fmt(st.avg_wait):>16}   vs {st.predicted_wait:8.2f}")
    out.append("")
    out.append("  ± = 95% confidence half-width across replications; table shows means")
    out.append("  OEE = availability x performance x quality, over working hours")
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
