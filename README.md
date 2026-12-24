# OpenLine

Discrete-event simulation of production lines, built on [SimPy](https://simpy.readthedocs.io).
Build a serial line (stations, buffers, parallel machines), run it, and get throughput,
bottleneck, WIP, cycle time, OEE and a busy / blocked / starved / down / off-shift breakdown for
every station, with 95% confidence intervals across replications. Stations can break down, the
line can follow a shift calendar, and stations can scrap a share of their jobs.

**Live demo:** [ms7ah.github.io/openline](https://ms7ah.github.io/openline/). The Python engine
runs in your browser, so there is no server and nothing you build leaves your machine. The first
visit downloads about 11 MB, then the demo runs a four-station line; press **+1 machine** on the bottleneck tile to see what
a second welder buys.

Why trust the numbers: the engine is checked against exact results from queueing theory and
Factory Physics in **[VALIDATION.md](VALIDATION.md)** (66 of 66 checks pass), and its 95%
confidence intervals are shown to contain the true value about 95% of the time.

![OpenLine in the browser: a four-station line with the weld station highlighted as the bottleneck](docs/screenshot.png)

![Comparing the line with a second welder: throughput rises from 11.85 to 13.30 jobs per hour and the bottleneck moves to assembly](docs/compare.png)

## Web app

Build the line on a canvas (add, drag to reorder, click a station or buffer to edit it), press
Run, and get throughput, cycle time and WIP with 95% intervals, the bottleneck highlighted on the
canvas, where each station's time goes, WIP over time and OEE per station. Lines import and export
as the same JSON the command line uses. Problems are flagged on the field before anything is sent.

**What-if scenarios.** "+ What-if" copies the line into a new tab; change anything and press
Compare. Up to four scenarios run on the same random numbers (common random numbers), and the
comparison shows each KPI with its 95% interval, the paired difference from the baseline, and
whether that difference is clear or could be noise. The bottleneck tile offers one-click
what-ifs (+1 machine, buffer ×2, 10% faster) that add a scenario and compare it straight away.
Results download as CSV (one row per scenario, station and measure) and the scenarios as JSON
that imports back. **Share** copies a link that opens the line and its scenarios; the line
travels in the link itself (after the #), so nothing is stored on a server.

```bash
pip install -e ".[dev]" uvicorn              # engine, API and test tools
cd web && npm ci && npm run build && cd ..   # builds web/dist (Node 20 or newer)
uvicorn app:app --reload                     # UI at http://127.0.0.1:8000, API at /api
```

For UI work, `cd web && npm run dev` serves the UI with hot reload and proxies `/api` to port 8000.

### The demo site

The demo is a static site: the UI plus the same Python engine, running on CPython compiled to
WebAssembly ([Pyodide](https://pyodide.org)) in a background thread of the page.

```bash
pip install -e . && (cd web && npm ci)
python scripts/build_pages.py                # builds web/dist-pages, for any static host
```

Every push to `main` publishes it to GitHub Pages. Before that, `scripts/check_pages.mjs` opens it
in Chromium and requires the browser's results to equal native Python's to within 1e-9.

## Quick start

```bash
pip install -e ".[dev]"
openline run src/openline/examples/four_station.json
```

```
Four-station assembly line  (30 replications, 9120 min each after warm-up)

  Throughput   11.85 ± 0.05 units/h
  Cycle time   43.55 ± 0.28 min
  WIP          8.60 ± 0.06 units
  Bottleneck   weld (main bottleneck in 100% of replications)

  Where the time goes
  station       cap/h     busy  blocked  starved   queue  bottleneck sole/shift
  -----------------------------------------------------------------------------
  cut            15.0    78.7%    21.3%     0.0%    0.00               5% / 12%
  weld           12.0    98.4%     0.0%     1.6%    3.84            77% / 17% ◀
  paint          20.0    59.2%     0.0%    40.8%    0.01                0% / 0%
  assemble       13.3    88.9%     0.0%    11.1%    0.69                1% / 6%

  OEE = availability x performance x quality (working hours)
  station       availability  performance   quality             OEE
  -----------------------------------------------------------------
  cut                 100.0%        78.7%    100.0%     78.7 ± 0.6%
  weld                100.0%        98.4%    100.0%     98.4 ± 0.2%
  paint               100.0%        59.2%    100.0%     59.2 ± 0.3%
  assemble            100.0%        88.9%    100.0%     88.9 ± 0.4%

  ± = 95% confidence half-width across replications; tables show means
  performance loss = time up but starved or blocked (speed losses not modelled)
  bottleneck sole/shift = share of time the station limited the line alone / in a hand-over
```

`--json` prints the full result, including per-station estimates and a WIP trace.

## How the bottleneck is found

Not by "highest utilisation". In a serial line every station passes the same flow, so
utilisation only ranks stations by capacity, and it cannot show two stations taking turns.
OpenLine uses the **active-period method** (Roser, Nakano & Tanaka): a station is *active* while
all its machines are working, and at each instant the bottleneck is the station with the longest
uninterrupted active period. When the role passes between two stations while both are active, the
overlap counts as a **shifting** bottleneck. Each station gets a *sole* and a *shifting* share
of time, which shows whether the line has one clear constraint or several that interact.

The model also warns when results would be meaningless, for example a station whose input
exceeds its capacity with an unlimited buffer (WIP grows for as long as the run lasts).

## Model

| Element | Options |
| -- | -- |
| Source | `saturated` (raw material always available), `arrivals` (random inter-arrival times; arrivals finding a full first buffer are lost), `conwip` (fixed WIP cap) |
| Station | process-time distribution, parallel machines, input buffer capacity (`null` = unlimited), scrap share |
| Breakdowns | per station: time to failure (counted in operating time) and time to repair, as distributions or `mtbf` / `mttr`; an interrupted job resumes after repair |
| Shift calendar | repeating periods, working or not (`[{"minutes": 480}, {"minutes": 960, "working": false}]`); jobs pause at shift end and resume next shift, repairs happen only in working time |
| Distributions | `deterministic`, `exponential`, `uniform`, `triangular`, `normal` (sd at most half the mean), `lognormal`; all given by their mean |
| Blocking | Blocking after service: a finished job waits on its machine until the next station has room |
| Run | horizon, warm-up (excluded from statistics), replications, seed |
| Event hook | `simulate_once(line, hook=...)` receives every release / start / finish / move / depart / scrap / breakdown / repaired event |

All times are in minutes. Each station draws from its own random stream keyed by its id, so
scenarios that share stations use common random numbers.

## OEE

For every station, over working time: **availability** = (planned time - downtime) / planned
time, **performance** = busy time / operating time (the loss is time up but starved or blocked;
speed losses are not modelled), **quality** = good jobs / processed jobs, and OEE is their
product. Try `openline run src/openline/examples/shifts_breakdowns_scrap.json`: weld's availability comes out
at 89%, matching MTBF / (MTBF + MTTR) = 120 / 135.

## Validation

| Group | What it is checked against | Checks |
| -- | -- | --: |
| V1 Deterministic line | Hand calculation: the slowest station sets the rate | 3 / 3 |
| V2 M/M/1 | Exact queue length, time in system, utilisation | 12 / 12 |
| V3 M/M/c and M/M/1/K | Erlang C; loss probability of a finite queue | 8 / 8 |
| V4 Jackson tandem network | Product-form solution | 4 / 4 |
| V5 Little's law | WIP = throughput × cycle time, in every run | 4 / 4 |
| V6 Factory Physics | Penny Fab under CONWIP: best case, practical worst case, exact mean-value analysis | 14 / 14 |
| V7 Breakdowns, shifts, scrap, OEE | Availability = MTBF / (MTBF + MTTR), calendar share, yield | 9 / 9 |
| V8 Finite buffer, blocking | Exact Markov-chain solution of a two-station line | 4 / 4 |
| V9 Reproducibility | Same seed gives the same result | 2 / 2 |
| V10 Conservation of jobs | Released = finished + scrapped + in the line | 6 / 6 |

The full report, with formulas, simulated means and intervals per check, is
[VALIDATION.md](VALIDATION.md). Regenerate it with:

```bash
pip install -e ".[report]"
openline validate              # full run, writes VALIDATION.md and docs/validation/*.svg
pytest -q tests/test_validation.py   # the same checks, shorter runs (CI)
```

For open lines with unlimited buffers, results also show a **Kingman/VUT prediction** of each
station's queue time next to the simulated value, so you can see where the textbook formula holds
and where it breaks down.

## Development

```bash
pytest -q                                   # engine, API and validation tests
ruff check . && ruff format --check .
cd web && npm run typecheck && npm test     # web app: types and unit tests
```

CI runs all of these on Python 3.12 and 3.13.

## License

MIT, see [LICENSE](LICENSE).

## Web API

The same engine runs behind a small FastAPI app (`src/openline/api.py`, deployed on Vercel at
[openline-six.vercel.app](https://openline-six.vercel.app)). Interactive docs live at
[`/api/docs`](https://openline-six.vercel.app/api/docs).

| Endpoint | What it does |
|---|---|
| `GET /api/examples` | Three example lines: a four-station line, the same line with a shift calendar, breakdowns and scrap, and the Factory Physics Penny Fab under CONWIP |
| `GET /api/examples/{id}/simulate` | Run an example from the address bar; `?horizon=`, `?warmup=`, `?replications=` and `?seed=` override its run settings |
| `POST /api/simulate` | Line JSON in, the full result out (same numbers as `openline run --json` for the same seed). `?trace_points=200` adds a WIP-over-time trace |
| `POST /api/compare` | 2 to 4 scenarios with the same run settings, run with common random numbers, so the reported differences (throughput, WIP, cycle time vs the first scenario) are paired, with 95% intervals and a significance flag. `?trace_points=` as above |

Runs are capped so a request never ends in a silent timeout. Before running, the work is
estimated from the line's own rates (jobs each station can start, arrivals, breakdowns, shift
changes) and a run over 600,000 station visits is refused with HTTP 413 and a run that fits.
There are also caps on total machines (500), CONWIP level and shift cycles. While running, the
engine checks every 1,024 events and stops a run that has used 15 s of CPU or has more than
100,000 jobs piled up. Invalid lines get HTTP 422 with the field and the reason, for example
`stations.1.process_time.mean: Input should be greater than 0`. Every error is JSON:
`{"error": ..., "message": ...}`.

A comparison may use up to 1,500,000 station visits and 36 s of CPU in total, and each scenario
must also fit the single-run limit.

In `/api/compare`, random numbers are drawn per station id, so keep ids the same across
scenarios: a scenario that renames or adds stations gets a note saying the comparison is noisier.
The CLI's `--json` output includes a 200-point WIP trace; ask the API for the same with
`?trace_points=200`.

Run it locally:

```bash
pip install -e ".[dev]" uvicorn
uvicorn app:app --reload
```
