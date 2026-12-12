# Validation report

OpenLine 0.1.0, generated 2026-12-12 (Python 3.13.18, profile `full`). Regenerate with `openline validate`.

**54 of 54 checks pass.** The engine is compared with exact results from queueing theory and Factory Physics. A stochastic check passes when the exact value lies inside the simulation's 95% confidence interval **and** the mean is within 2% of it. Deterministic checks must match exactly.

| Group | Checks | Passed |
| -- | --: | --: |
| V1 Deterministic line | 3 | 3 |
| V2 M/M/1 | 12 | 12 |
| V3 M/M/c and M/M/1/K | 8 | 8 |
| V4 Jackson tandem network | 4 | 4 |
| V5 Little's law | 4 | 4 |
| V6 Factory Physics (CONWIP, Penny Fab) | 14 | 14 |
| V8 Finite buffer, blocking | 4 | 4 |
| V9 Reproducibility | 2 | 2 |
| V10 Conservation of jobs | 3 | 3 |

V7 (breakdowns: availability = MTBF / (MTBF + MTTR)) arrives with breakdowns in M3.

## Are the confidence intervals honest?

A 95% confidence interval should contain the true value in 95% of independent experiments. If the engine's statistics were wrong (biased warm-up, too-small variance estimate), coverage would fall well below that.

![CI coverage](./docs/validation/ci_coverage.svg)

| Quantity | Experiments | Coverage |
| -- | --: | --: |
| M/M/1 time in system (rho = 0.8) | 200 | 97.5% |
| M/M/1/5 loss probability (rho = 0.9) | 200 | 95.5% |

Expected: 95%, give or take about 3 points with 200 experiments.

## The laws of Factory Physics

The Penny Fab line (Hopp & Spearman, *Factory Physics*, ch. 7) under CONWIP. Deterministic times sit exactly on the best case. Exponential times match exact mean-value analysis of the closed queueing network and fall between best case and practical worst case, as the theory says they must.

![Factory Physics](./docs/validation/factory_physics.svg)

## All checks

| # | Line | Metric | Exact | Simulated | ±95% CI | Error | Result |
| -- | -- | -- | --: | --: | --: | --: | :--: |
| V1 | Deterministic 4 stations (2, 5, 3, 4 min), no buffers, saturated | throughput (/h) | 12.000 | 12.000 |  | 0.00% | pass |
| V1 | Deterministic 4 stations (2, 5, 3, 4 min), no buffers, saturated | bottleneck = s2 (1 = yes) | 1.000 | 1.000 |  | 0.00% | pass |
| V1 | Same line, one arrival every 6 min | cycle time (min) | 14.000 | 14.000 |  | 0.00% | pass |
| V2 | M/M/1, rho = 0.5 | time in system W (min) | 2.000 | 2.000 | 0.0038 | 0.01% | pass |
| V2 | M/M/1, rho = 0.5 | number in system L | 1.000 | 1.000 | 0.0021 | 0.02% | pass |
| V2 | M/M/1, rho = 0.5 | queue time Wq (min) | 1.000 | 1.001 | 0.0033 | 0.06% | pass |
| V2 | M/M/1, rho = 0.5 | utilisation | 0.5000 | 0.4998 | 0.0004 | 0.03% | pass |
| V2 | M/M/1, rho = 0.8 | time in system W (min) | 5.000 | 5.001 | 0.0264 | 0.02% | pass |
| V2 | M/M/1, rho = 0.8 | number in system L | 4.000 | 4.001 | 0.0225 | 0.03% | pass |
| V2 | M/M/1, rho = 0.8 | queue time Wq (min) | 4.000 | 4.001 | 0.0261 | 0.04% | pass |
| V2 | M/M/1, rho = 0.8 | utilisation | 0.8000 | 0.7998 | 0.0007 | 0.03% | pass |
| V2 | M/M/1, rho = 0.9 | time in system W (min) | 10.000 | 10.003 | 0.1064 | 0.03% | pass |
| V2 | M/M/1, rho = 0.9 | number in system L | 9.000 | 9.004 | 0.0990 | 0.04% | pass |
| V2 | M/M/1, rho = 0.9 | queue time Wq (min) | 9.000 | 9.004 | 0.1060 | 0.04% | pass |
| V2 | M/M/1, rho = 0.9 | utilisation | 0.9000 | 0.8997 | 0.0008 | 0.03% | pass |
| V3 | M/M/2, rho = 0.8 | queue time Wq (min) | 1.778 | 1.779 | 0.0130 | 0.05% | pass |
| V3 | M/M/2, rho = 0.8 | number in system L | 4.444 | 4.446 | 0.0228 | 0.03% | pass |
| V3 | M/M/3, rho = 0.9 | queue time Wq (min) | 2.724 | 2.724 | 0.0354 | 0.03% | pass |
| V3 | M/M/3, rho = 0.9 | number in system L | 10.054 | 10.055 | 0.1001 | 0.02% | pass |
| V3 | M/M/1/5, rho = 0.9 | loss probability | 0.1260 | 0.1261 | 0.0004 | 0.07% | pass |
| V3 | M/M/1/5, rho = 0.9 | number in system L | 2.195 | 2.195 | 0.0028 | 0.01% | pass |
| V3 | M/M/1/4, rho = 1.2 | loss probability | 0.2786 | 0.2786 | 0.0004 | 0.00% | pass |
| V3 | M/M/1/4, rho = 1.2 | number in system L | 2.359 | 2.359 | 0.0020 | 0.03% | pass |
| V4 | Jackson tandem, 3 x M/M/1, rho = 0.6 / 0.75 / 0.85 | total time in system (min) | 10.167 | 10.174 | 0.0483 | 0.08% | pass |
| V4 | Jackson tandem, 3 x M/M/1, rho = 0.6 / 0.75 / 0.85 | time at station 1 (min) | 1.500 | 1.500 | 0.0036 | 0.01% | pass |
| V4 | Jackson tandem, 3 x M/M/1, rho = 0.6 / 0.75 / 0.85 | time at station 2 (min) | 3.000 | 3.000 | 0.0147 | 0.01% | pass |
| V4 | Jackson tandem, 3 x M/M/1, rho = 0.6 / 0.75 / 0.85 | time at station 3 (min) | 5.667 | 5.674 | 0.0401 | 0.13% | pass |
| V5 | Open line, lognormal + triangular, finite buffers | sample-path L vs job log (max rel. gap) | 0 | 3.1e-14 |  | 3e-14 | pass |
| V5 | Open line, lognormal + triangular, finite buffers | L vs TH x W | 5.671 | 5.671 |  | 0.00% | pass |
| V5 | Saturated example line (examples/four_station.json shape) | sample-path L vs job log (max rel. gap) | 0 | 1.1e-14 |  | 1e-14 | pass |
| V5 | Saturated example line (examples/four_station.json shape) | L vs TH x W | 8.570 | 8.570 |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 2 | throughput (/h) | 0.1000 | 0.1000 |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 2 | cycle time (min) | 1,200.0 | 1,200.0 |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 8 | throughput (/h) | 0.4000 | 0.4000 |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 8 | cycle time (min) | 1,200.0 | 1,200.0 |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 12 | throughput (/h) | 0.4000 | 0.4000 |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 12 | cycle time (min) | 1,800.0 | 1,800.0 |  | 0.00% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 4 | throughput (/h) | 0.1882 | 0.1882 | 0.0002 | 0.02% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 4 | cycle time (min) | 1,275.4 | 1,275.2 | 1.293 | 0.01% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 8 | throughput (/h) | 0.3102 | 0.3103 | 0.0003 | 0.01% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 8 | cycle time (min) | 1,547.3 | 1,547.1 | 1.655 | 0.01% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 16 | throughput (/h) | 0.3846 | 0.3847 | 0.0005 | 0.01% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 16 | cycle time (min) | 2,495.8 | 2,495.7 | 3.052 | 0.00% | pass |
| V6 | Balanced 4 x exponential(10 min), CONWIP w = 2 | throughput (/h) | 2.400 | 2.400 | 0.0029 | 0.00% | pass |
| V6 | Balanced 4 x exponential(10 min), CONWIP w = 6 | throughput (/h) | 4.000 | 4.000 | 0.0039 | 0.00% | pass |
| V8 | 2 stations, exp rates 1/1 per min, buffer 0, saturated | throughput (/h) | 40.000 | 39.994 | 0.0218 | 0.01% | pass |
| V8 | 2 stations, exp rates 1/1 per min, buffer 3, saturated | throughput (/h) | 50.000 | 49.999 | 0.0236 | 0.00% | pass |
| V8 | 2 stations, exp rates 1/0.8 per min, buffer 1, saturated | throughput (/h) | 39.675 | 39.673 | 0.0261 | 0.00% | pass |
| V8 | 2 stations, exp rates 0.8/1 per min, buffer 2, saturated | throughput (/h) | 42.151 | 42.155 | 0.0229 | 0.01% | pass |
| V9 | Same line, same seed, run twice | identical output (1 = yes) | 1.000 | 1.000 |  | 0.00% | pass |
| V9 | Same line, different seed | different output (1 = yes) | 1.000 | 1.000 |  | 0.00% | pass |
| V10 | 3 stations, finite buffers, saturated source, 10 runs | runs violating released = departed + WIP | 0 | 0 |  | 0.00% | pass |
| V10 | 3 stations, finite buffers, arrivals source, 10 runs | runs violating released = departed + WIP | 0 | 0 |  | 0.00% | pass |
| V10 | 3 stations, finite buffers, CONWIP 6 source, 10 runs | runs violating released = departed + WIP | 0 | 0 |  | 0.00% | pass |

## Method notes

- **Sources of exact values.** M/M/1, M/M/c (Erlang C) and M/M/1/K are textbook closed forms. The Jackson tandem uses the product-form result that each station behaves as an independent M/M/1. The two-station finite-buffer line is solved exactly as a continuous-time Markov chain. The exponential Penny Fab is solved by exact load-dependent mean-value analysis. All of these live in `src/openline/analytic.py`, independent of the engine.
- **Little's law** is checked twice: as an exact sample-path identity (the engine's time-averaged WIP against its own job log, to floating-point precision) and in the long-run form L = TH x W, which only holds up to end effects, so it gets a 1% tolerance.
- **Run lengths.** Open-queue checks simulate about 400,000 jobs per replication over 30 replications after a warm-up. CI runs a shorter `quick` profile on every push.
