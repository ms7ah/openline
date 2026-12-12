"""Build VALIDATION.md and its charts.

Needs the ``report`` extra (matplotlib). Run with ``openline validate``.
"""

from __future__ import annotations

import datetime as dt
import platform
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import __version__
from . import analytic as A
from .stats import run
from .validation import PROFILES, Check, _arrivals, _det, _exp, _line, run_suite

# Reference palette (dataviz skill, light mode): series slots 1-2, text inks, status red.
BLUE, ORANGE = "#257de0", "#f47230"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
MISS = "#d03b3b"

PENNY_T = [120.0, 300.0, 600.0, 180.0]
PENNY_C = [1, 2, 6, 2]


# --- studies --------------------------------------------------------------------


COVERAGE_CASES = {
    # key: (label, rho, K or None, horizon after warm-up, warm-up)
    "mm1": (
        "M/M/1 time in system, rho = 0.8, ~16,000 jobs per replication",
        0.8,
        None,
        20_000,
        500,
    ),
    "mm1k": (
        "M/M/1/5 loss probability, rho = 0.9, ~9,000 jobs per replication",
        0.9,
        5,
        10_000,
        500,
    ),
    "short": (
        "M/M/1 time in system, rho = 0.95, short run (~1,900 jobs, 50 min warm-up)",
        0.95,
        None,
        2_000,
        50,
    ),
}


def _coverage_one(args) -> dict[str, tuple[float, float]]:
    seed, reps = args
    out = {}
    for j, (key, (_, rho, K, h, wu)) in enumerate(COVERAGE_CASES.items()):
        st = {"process_time": _exp(1.0)} | ({"buffer": K - 1} if K else {})
        line = _line([st], _arrivals(1 / rho), h + wu, wu, reps, seed + 1_000_000 * j)
        s, _ = run(line)
        e = s.loss_probability if K else s.avg_cycle_time
        out[key] = (e.mean, e.half_width)
    return out


def coverage_study(n: int = 200, reps: int = 10) -> dict:
    with ProcessPoolExecutor() as ex:
        res = list(ex.map(_coverage_one, [(1000 + i, reps) for i in range(n)]))
    out: dict = {"n": n, "reps": reps}
    for key, (label, rho, K, _, _) in COVERAGE_CASES.items():
        true = A.mm1k(rho, 1.0, K).loss_probability if K else A.mm1(rho, 1.0).W
        out[key] = {
            "label": label,
            "true": true,
            "mean": np.array([r[key][0] for r in res]),
            "hw": np.array([r[key][1] for r in res]),
        }
    return out


def _fp_one(args):
    w, dist, reps = args
    mk = _exp if dist == "exp" else _det
    line = _line(
        [{"process_time": mk(t), "machines": c} for t, c in zip(PENNY_T, PENNY_C, strict=True)],
        {"type": "conwip", "wip": w},
        60_000 * 4 + 60_000,
        60_000,
        reps,
        7_000 + w,
    )
    s, _ = run(line)
    return (
        w,
        dist,
        s.throughput_per_hour.mean,
        s.throughput_per_hour.half_width,
        s.avg_cycle_time.mean,
        s.avg_cycle_time.half_width,
    )


def factory_physics_study(max_w: int = 20) -> dict:
    ws_exp = [1, 2, 3, 4, 6, 8, 10, 12, 14, 16, 18, 20]
    ws_det = [1, 2, 4, 6, 8, 10, 12, 16, 20]
    jobs = [(w, "exp", 10) for w in ws_exp] + [(w, "det", 1) for w in ws_det]
    with ProcessPoolExecutor() as ex:
        sims = list(ex.map(_fp_one, jobs))
    return {
        "fp": A.factory_physics(PENNY_T, PENNY_C),
        "mva": A.mva_closed_line(PENNY_T, PENNY_C, max_w),
        "sims": sims,
        "max_w": max_w,
    }


# --- charts ---------------------------------------------------------------------


def _style(ax):
    ax.spines[["top", "right"]].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color(INK2)
        ax.spines[sp].set_linewidth(0.8)
    ax.tick_params(colors=INK2, labelsize=9, length=3)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def chart_factory_physics(study: dict, path: Path) -> None:
    import matplotlib.pyplot as plt

    fp, mva, sims, W = study["fp"], study["mva"], study["sims"], study["max_w"]
    ws = np.arange(1, W + 1)
    fig, axes = plt.subplots(1, 2, figsize=(10, 4), dpi=110)
    for ax, k, ylabel, title in [
        (axes[0], 0, "throughput (jobs / hour)", "Throughput vs WIP"),
        (axes[1], 1, "cycle time (hours)", "Cycle time vs WIP"),
    ]:
        _style(ax)
        conv = 60 if k == 0 else 1 / 60
        best = [fp.best(w)[k] * conv for w in ws]
        pwc = [fp.pwc(w)[k] * conv for w in ws]
        worst = [fp.worst(w)[k] * conv for w in ws]
        exact = [m[k] * conv for m in mva]
        ax.plot(ws, best, color=INK2, lw=1.2, ls="--")
        ax.plot(ws, pwc, color=INK2, lw=1.2, ls=":")
        if k == 1:
            ax.plot(ws, worst, color=INK2, lw=1.2, ls="-.")
        ax.plot(ws, exact, color=BLUE, lw=2)
        for dist, color, label in (
            ("exp", BLUE, "simulated, exponential"),
            ("det", ORANGE, "simulated, deterministic"),
        ):
            pts = [s for s in sims if s[1] == dist]
            x = [s[0] for s in pts]
            y = [s[2 + 2 * k] * (1 if k == 0 else 1 / 60) for s in pts]
            e = [
                0 if np.isnan(s[3 + 2 * k]) else s[3 + 2 * k] * (1 if k == 0 else 1 / 60)
                for s in pts
            ]
            ax.errorbar(
                x,
                y,
                yerr=e,
                fmt="o",
                ms=5,
                color=color,
                mec="white",
                mew=1,
                elinewidth=1.2,
                capsize=0,
                label=label,
                zorder=3,
            )
        ax.set_xlabel("WIP (jobs in the line)", color=INK2, fontsize=9)
        ax.set_ylabel(ylabel, color=INK2, fontsize=9)
        ax.set_title(title, color=INK, fontsize=11, loc="left")
        ax.set_xlim(0, W + 0.5)
        # direct labels placed where each curve is clear of the others
        lbl = {"fontsize": 8, "textcoords": "offset points"}
        if k == 0:
            ax.set_ylim(0, fp.rb * 60 * 1.15)
            ax.annotate(
                "best case",
                (fp.W0 + 1, best[int(fp.W0)]),
                xytext=(0, 5),
                ha="left",
                color=INK2,
                **lbl,
            )
            ax.annotate(
                "practical worst case",
                (W, pwc[-1]),
                xytext=(-4, -12),
                ha="right",
                color=INK2,
                **lbl,
            )
            ax.annotate(
                "exact (MVA)",
                (W - 3, exact[W - 4]),
                xytext=(0, -14),
                ha="center",
                color=BLUE,
                **lbl,
            )
        else:
            ax.set_ylim(0, pwc[-1] * 1.25)
            ax.annotate("best case", (5, best[4]), xytext=(0, -13), ha="center", color=INK2, **lbl)
            ax.annotate(
                "practical worst case", (W, pwc[-1]), xytext=(-4, 6), ha="right", color=INK2, **lbl
            )
            ax.annotate(
                "exact (MVA)", (W - 3, exact[W - 4]), xytext=(-8, 6), ha="right", color=BLUE, **lbl
            )
            ax.annotate(
                "worst case (rises off scale)",
                (4.5, pwc[-1] * 1.18),
                ha="left",
                fontsize=8,
                color=INK2,
            )
        ax.legend(
            frameon=False,
            fontsize=8,
            loc="lower right",
            labelcolor=INK2,
        )
    fig.suptitle(
        "Penny Fab (Hopp & Spearman): simulation vs the laws of Factory Physics",
        x=0.01,
        ha="left",
        color=INK,
        fontsize=12,
    )
    fig.tight_layout()
    fig.savefig(path, format="svg")
    plt.close(fig)


def chart_coverage(study: dict, path: Path, show: int = 100) -> None:
    import matplotlib.pyplot as plt

    panels = [
        ("mm1", "Long run, rho = 0.8: intervals are honest"),
        ("short", "Short run, rho = 0.95: the line never settles, intervals are biased low"),
    ]
    fig, axes = plt.subplots(2, 1, figsize=(10, 6), dpi=110)
    for ax, (key, title) in zip(axes, panels, strict=True):
        d = study[key]
        true, mean, hw = d["true"], d["mean"][:show], d["hw"][:show]
        covered = np.abs(mean - true) <= hw
        _style(ax)
        ax.grid(False)
        for i, (m, h, ok) in enumerate(zip(mean, hw, covered, strict=True)):
            ax.plot(
                [i, i],
                [m - h, m + h],
                color=BLUE if ok else MISS,
                lw=2 if ok else 2.4,
                solid_capstyle="round",
            )
        ax.axhline(true, color=INK, lw=1)
        cov_all = float(np.mean(np.abs(d["mean"] - true) <= d["hw"]))
        ax.set_title(
            f"{title}. {cov_all:.0%} of {study['n']} contain the true value.",
            color=INK,
            fontsize=10,
            loc="left",
        )
        ax.set_yticks(sorted(set(ax.get_yticks()) | {true}))
        ax.set_ylabel(f"W (min); line = exact {true:g}", color=INK2, fontsize=9)
        ax.set_xlim(-1, show)
    axes[-1].set_xlabel(
        f"independent experiment ({study['reps']} replications each); red = interval misses",
        color=INK2,
        fontsize=9,
    )
    fig.suptitle(
        "Do the 95% confidence intervals contain the true value 95% of the time?",
        x=0.01,
        ha="left",
        color=INK,
        fontsize=12,
    )
    fig.tight_layout()
    fig.savefig(path, format="svg")
    plt.close(fig)


# --- markdown -------------------------------------------------------------------


def _binom_range(n: int, p: float) -> tuple[int, int]:
    """Central 95% range of a Binomial(n, p) count."""
    from math import comb

    pmf = [comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(n + 1)]
    cdf = np.cumsum(pmf)
    lo = int(np.searchsorted(cdf, 0.025))
    hi = int(np.searchsorted(cdf, 0.975))
    return lo, hi


def _fmt(x: float) -> str:
    if x == 0:
        return "0"
    if abs(x) >= 100:
        return f"{x:,.1f}"
    if abs(x) >= 1:
        return f"{x:.3f}"
    if abs(x) < 1e-6:
        return f"{x:.1e}"
    return f"{x:.4f}"


def render_markdown(rows: list[Check], profile: str, cov: dict, chart_dir: str) -> str:
    passed = sum(r.passed(profile) for r in rows)
    groups: dict[str, list[Check]] = defaultdict(list)
    for r in rows:
        groups[r.id].append(r)
    titles = {
        "V1": "Deterministic line",
        "V2": "M/M/1",
        "V3": "M/M/c and M/M/1/K",
        "V4": "Jackson tandem network",
        "V5": "Little's law",
        "V6": "Factory Physics (CONWIP, Penny Fab)",
        "V8": "Finite buffer, blocking",
        "V9": "Reproducibility",
        "V10": "Conservation of jobs",
    }
    cov_lines = []
    for key in ("mm1", "mm1k", "short"):
        d = cov[key]
        c = float(np.mean(np.abs(d["mean"] - d["true"]) <= d["hw"]))
        bias = float(np.mean(d["mean"]) / d["true"] - 1)
        cov_lines.append(f"| {d['label']} | {cov['n']} | {c:.1%} | {bias:+.1%} |")
    stoch = [r for r in rows if r.stochastic]
    inside = sum(r.in_ci for r in stoch)
    lo, hi = _binom_range(len(stoch), 0.95)
    out = [
        "# Validation report",
        "",
        (
            f"OpenLine {__version__}, generated {dt.date.today().isoformat()} "
            f"(Python {platform.python_version()}, profile `{profile}`). "
            "Regenerate with `openline validate`."
        ),
        "",
        (
            f"**{passed} of {len(rows)} checks pass.** The engine is compared with exact results "
            "from queueing theory and Factory Physics. Deterministic checks must match exactly. "
            "A stochastic check passes when the mean is within 2% of the exact value and the exact "
            "value lies inside the simulation's confidence interval, widened by a Bonferroni "
            f"correction for {len(stoch)} simultaneous checks (x{stoch[0].widen:.2f} the 95% "
            "half-width), so that a correct engine fails no check with 95% probability."
        ),
        "",
        (
            f"As a calibration check, **{inside} of {len(stoch)}** exact values fall inside the "
            f"plain 95% intervals. For honest intervals that count should be about "
            f"{0.95 * len(stoch):.0f} (binomial 95% range {lo} to {hi})."
        ),
        "",
        "| Group | Checks | Passed |",
        "| -- | --: | --: |",
    ]
    for gid, rs in groups.items():
        out.append(
            f"| {gid} {titles.get(gid, '')} | {len(rs)} | {sum(r.passed(profile) for r in rs)} |"
        )
    out += [
        "",
        "V7 (breakdowns: availability = MTBF / (MTBF + MTTR)) arrives with breakdowns in M3.",
        "",
        "## Are the confidence intervals honest?",
        "",
        (
            "A 95% confidence interval should contain the true value in 95% of independent "
            "experiments. If the engine's statistics were wrong (biased warm-up, too-small variance "
            "estimate), coverage would fall well below that."
        ),
        "",
        f"![CI coverage](./{chart_dir}/ci_coverage.svg)",
        "",
        "| Experiment | Runs | Coverage | Bias of the mean |",
        "| -- | --: | --: | --: |",
        *cov_lines,
        "",
        (
            "Expected coverage is 95%, give or take about 3 points with 200 runs. The first two "
            "rows show the intervals are honest when the run is long enough. The third row is "
            "there on purpose: at 95% utilisation a short run starts from an empty line and "
            "never reaches steady state, so the mean is biased low and the intervals miss far "
            "more often than 5%. No amount of replications fixes that; a longer run does. "
            "OpenLine flags this case: it warns when a run is short compared with the time the "
            "busiest queue needs to settle (its relaxation time)."
        ),
        "",
        "## The laws of Factory Physics",
        "",
        (
            "The Penny Fab line (Hopp & Spearman, *Factory Physics*, ch. 7) under CONWIP. "
            "Deterministic times sit exactly on the best case. Exponential times match exact "
            "mean-value analysis of the closed queueing network and fall between best case and "
            "practical worst case, as the theory says they must."
        ),
        "",
        f"![Factory Physics](./{chart_dir}/factory_physics.svg)",
        "",
        "## All checks",
        "",
        "| # | Line | Metric | Exact | Simulated | ±95% CI | In 95% CI | Error | Result |",
        "| -- | -- | -- | --: | --: | --: | :--: | --: | :--: |",
    ]
    for r in rows:
        hw = (
            ""
            if r.deterministic or r.tolerance is not None or np.isnan(r.half_width)
            else _fmt(r.half_width)
        )
        res = "pass" if r.passed(profile) else "**FAIL**"
        err = (
            f"{r.rel_error:.2%}"
            if r.tolerance is None or r.rel_error > 1e-6
            else f"{r.rel_error:.0e}"
        )
        inci = ("yes" if r.in_ci else "no") if r.stochastic else ""
        out.append(
            f"| {r.id} | {r.case} | {r.metric} | {_fmt(r.exact)} | {_fmt(r.mean)} | {hw} | "
            f"{inci} | {err} | {res} |"
        )
    out += [
        "",
        "## Method notes",
        "",
        (
            "- **Sources of exact values.** M/M/1, M/M/c (Erlang C) and M/M/1/K are textbook closed "
            "forms. The Jackson tandem uses the product-form result that each station behaves as an "
            "independent M/M/1. The two-station finite-buffer line is solved exactly as a "
            "continuous-time Markov chain. The exponential Penny Fab is solved by exact "
            "load-dependent mean-value analysis. All of these live in `src/openline/analytic.py`, "
            "independent of the engine."
        ),
        (
            "- **Little's law** is checked for the whole line and for every station. L (a time "
            "average of the WIP counter), TH (completions) and W (each job's own timestamps) are "
            "measured independently. The law holds up to end effects, so it gets a 1% tolerance."
        ),
        (
            "- **Run lengths.** Open-queue checks simulate about "
            f"{PROFILES[profile].jobs:,.0f} jobs per replication over {PROFILES[profile].reps} "
            "replications after a warm-up. CI runs a shorter `quick` profile on every push."
        ),
        "",
    ]
    return "\n".join(out)


def build(out: Path, chart_dir: Path, profile: str = "full") -> tuple[int, int]:
    rows = run_suite(profile)
    cov = coverage_study()
    fp = factory_physics_study()
    chart_dir.mkdir(parents=True, exist_ok=True)
    chart_coverage(cov, chart_dir / "ci_coverage.svg")
    chart_factory_physics(fp, chart_dir / "factory_physics.svg")
    rel = chart_dir.relative_to(out.parent) if chart_dir.is_relative_to(out.parent) else chart_dir
    out.write_text(render_markdown(rows, profile, cov, rel.as_posix()))
    return sum(r.passed(profile) for r in rows), len(rows)
