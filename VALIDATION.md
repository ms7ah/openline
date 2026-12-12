# Validation report

OpenLine 0.1.0, generated 2026-12-12 (Python 3.13.18, profile `full`). Regenerate with `openline validate`.

**66 of 66 checks pass.** The engine is compared with exact results from queueing theory and Factory Physics. Deterministic checks must match exactly. A stochastic check passes when the mean is within 2% of the exact value and the exact value lies inside the simulation's confidence interval, widened by a Bonferroni correction for 42 simultaneous checks (x1.65 the 95% half-width), so that a correct engine fails no check with 95% probability.

As a calibration check, **42 of 42** exact values fall inside the plain 95% intervals. For honest intervals that count should be about 40 (binomial 95% range 37 to 42).

| Group | Checks | Passed |
| -- | --: | --: |
| V1 Deterministic line | 3 | 3 |
| V2 M/M/1 | 12 | 12 |
| V3 M/M/c and M/M/1/K | 8 | 8 |
| V4 Jackson tandem network | 4 | 4 |
| V5 Little's law | 4 | 4 |
| V6 Factory Physics (CONWIP, Penny Fab) | 14 | 14 |
| V7 Breakdowns, shifts, scrap, OEE | 9 | 9 |
| V8 Finite buffer, blocking | 4 | 4 |
| V9 Reproducibility | 2 | 2 |
| V10 Conservation of jobs | 6 | 6 |

## Are the confidence intervals honest?

A 95% confidence interval should contain the true value in 95% of independent experiments. If the engine's statistics were wrong (biased warm-up, too-small variance estimate), coverage would fall well below that.

![CI coverage](./docs/validation/ci_coverage.svg)

| Experiment | Runs | Coverage | Bias of the mean |
| -- | --: | --: | --: |
| M/M/1 time in system, rho = 0.8, ~16,000 jobs per replication | 200 | 97.5% | +0.2% |
| M/M/1/5 loss probability, rho = 0.9, ~9,000 jobs per replication | 200 | 95.5% | -0.1% |
| M/M/1 time in system, rho = 0.95, short run (~1,900 jobs, 50 min warm-up) | 200 | 66.0% | -17.1% |

Expected coverage is 95%, give or take about 3 points with 200 runs. The first two rows show the intervals are honest when the run is long enough. The third row is there on purpose: at 95% utilisation a short run starts from an empty line and never reaches steady state, so the mean is biased low and the intervals miss far more often than 5%. No amount of replications fixes that; a longer run does. OpenLine flags this case: it warns when a run is short compared with the time the busiest queue needs to settle (its relaxation time).

## The laws of Factory Physics

The Penny Fab line (Hopp & Spearman, *Factory Physics*, ch. 7) under CONWIP. Deterministic times sit exactly on the best case. Exponential times match exact mean-value analysis of the closed queueing network and fall between best case and practical worst case, as the theory says they must.

![Factory Physics](./docs/validation/factory_physics.svg)

## All checks

| # | Line | Metric | Exact | Simulated | ±95% CI | In 95% CI | Error | Result |
| -- | -- | -- | --: | --: | --: | :--: | --: | :--: |
| V1 | Deterministic 4 stations (2, 5, 3, 4 min), no buffers, saturated | throughput (/h) | 12.000 | 12.000 |  |  | 0.00% | pass |
| V1 | Deterministic 4 stations (2, 5, 3, 4 min), no buffers, saturated | bottleneck = s2 (1 = yes) | 1.000 | 1.000 |  |  | 0.00% | pass |
| V1 | Same line, one arrival every 6 min | cycle time (min) | 14.000 | 14.000 |  |  | 0.00% | pass |
| V2 | M/M/1, rho = 0.5 | time in system W (min) | 2.000 | 2.000 | 0.0038 | yes | 0.01% | pass |
| V2 | M/M/1, rho = 0.5 | number in system L | 1.000 | 1.000 | 0.0021 | yes | 0.02% | pass |
| V2 | M/M/1, rho = 0.5 | queue time Wq (min) | 1.000 | 1.001 | 0.0033 | yes | 0.06% | pass |
| V2 | M/M/1, rho = 0.5 | utilisation | 0.5000 | 0.4998 | 0.0004 | yes | 0.03% | pass |
| V2 | M/M/1, rho = 0.8 | time in system W (min) | 5.000 | 5.001 | 0.0264 | yes | 0.02% | pass |
| V2 | M/M/1, rho = 0.8 | number in system L | 4.000 | 4.001 | 0.0225 | yes | 0.03% | pass |
| V2 | M/M/1, rho = 0.8 | queue time Wq (min) | 4.000 | 4.001 | 0.0261 | yes | 0.04% | pass |
| V2 | M/M/1, rho = 0.8 | utilisation | 0.8000 | 0.7998 | 0.0007 | yes | 0.03% | pass |
| V2 | M/M/1, rho = 0.9 | time in system W (min) | 10.000 | 10.003 | 0.1064 | yes | 0.03% | pass |
| V2 | M/M/1, rho = 0.9 | number in system L | 9.000 | 9.004 | 0.0990 | yes | 0.04% | pass |
| V2 | M/M/1, rho = 0.9 | queue time Wq (min) | 9.000 | 9.004 | 0.1060 | yes | 0.04% | pass |
| V2 | M/M/1, rho = 0.9 | utilisation | 0.9000 | 0.8997 | 0.0008 | yes | 0.03% | pass |
| V3 | M/M/2, rho = 0.8 | queue time Wq (min) | 1.778 | 1.779 | 0.0130 | yes | 0.05% | pass |
| V3 | M/M/2, rho = 0.8 | number in system L | 4.444 | 4.446 | 0.0228 | yes | 0.03% | pass |
| V3 | M/M/3, rho = 0.9 | queue time Wq (min) | 2.724 | 2.724 | 0.0354 | yes | 0.03% | pass |
| V3 | M/M/3, rho = 0.9 | number in system L | 10.054 | 10.055 | 0.1001 | yes | 0.02% | pass |
| V3 | M/M/1/5, rho = 0.9 | loss probability | 0.1260 | 0.1261 | 0.0004 | yes | 0.07% | pass |
| V3 | M/M/1/5, rho = 0.9 | number in system L | 2.195 | 2.195 | 0.0028 | yes | 0.01% | pass |
| V3 | M/M/1/4, rho = 1.2 | loss probability | 0.2786 | 0.2786 | 0.0004 | yes | 0.00% | pass |
| V3 | M/M/1/4, rho = 1.2 | number in system L | 2.359 | 2.359 | 0.0020 | yes | 0.03% | pass |
| V4 | Jackson tandem, 3 x M/M/1, rho = 0.6 / 0.75 / 0.85 | total time in system (min) | 10.167 | 10.174 | 0.0483 | yes | 0.08% | pass |
| V4 | Jackson tandem, 3 x M/M/1, rho = 0.6 / 0.75 / 0.85 | time at station 1 (min) | 1.500 | 1.500 | 0.0036 | yes | 0.01% | pass |
| V4 | Jackson tandem, 3 x M/M/1, rho = 0.6 / 0.75 / 0.85 | time at station 2 (min) | 3.000 | 3.000 | 0.0147 | yes | 0.01% | pass |
| V4 | Jackson tandem, 3 x M/M/1, rho = 0.6 / 0.75 / 0.85 | time at station 3 (min) | 5.667 | 5.674 | 0.0401 | yes | 0.13% | pass |
| V5 | Open line, lognormal + triangular, finite buffers | line: |L - TH x W| / L (worst replication) | 0 | 0.0000 |  |  | 0.00% | pass |
| V5 | Open line, lognormal + triangular, finite buffers | each station: |L - TH x W| / L (worst) | 0 | 0.0000 |  |  | 0.00% | pass |
| V5 | Saturated example line (examples/four_station.json shape) | line: |L - TH x W| / L (worst replication) | 0 | 0.0000 |  |  | 0.00% | pass |
| V5 | Saturated example line (examples/four_station.json shape) | each station: |L - TH x W| / L (worst) | 0 | 0.0000 |  |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 2 | throughput (/h) | 0.1000 | 0.1000 |  |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 2 | cycle time (min) | 1,200.0 | 1,200.0 |  |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 8 | throughput (/h) | 0.4000 | 0.4000 |  |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 8 | cycle time (min) | 1,200.0 | 1,200.0 |  |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 12 | throughput (/h) | 0.4000 | 0.4000 |  |  | 0.00% | pass |
| V6 | Penny Fab, deterministic, CONWIP w = 12 | cycle time (min) | 1,800.0 | 1,800.0 |  |  | 0.00% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 4 | throughput (/h) | 0.1882 | 0.1882 | 0.0002 | yes | 0.02% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 4 | cycle time (min) | 1,275.4 | 1,275.2 | 1.293 | yes | 0.01% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 8 | throughput (/h) | 0.3102 | 0.3103 | 0.0003 | yes | 0.01% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 8 | cycle time (min) | 1,547.3 | 1,547.1 | 1.655 | yes | 0.01% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 16 | throughput (/h) | 0.3846 | 0.3847 | 0.0005 | yes | 0.01% | pass |
| V6 | Penny Fab, exponential, CONWIP w = 16 | cycle time (min) | 2,495.8 | 2,495.7 | 3.052 | yes | 0.00% | pass |
| V6 | Balanced 4 x exponential(10 min), CONWIP w = 2 | throughput (/h) | 2.400 | 2.400 | 0.0029 | yes | 0.00% | pass |
| V6 | Balanced 4 x exponential(10 min), CONWIP w = 6 | throughput (/h) | 4.000 | 4.000 | 0.0039 | yes | 0.00% | pass |
| V7 | 1 machine, 1-min jobs, failures MTBF 90 / MTTR 10 (operating time), saturated | throughput (/h) | 54.000 | 54.000 | 0.0419 | yes | 0.00% | pass |
| V7 | 1 machine, 1-min jobs, failures MTBF 90 / MTTR 10 (operating time), saturated | OEE availability | 0.9000 | 0.9000 | 0.0007 | yes | 0.00% | pass |
| V7 | M/M/1 with failures, lambda = 0.6/min, MTBF 90 / MTTR 10 | busy share | 0.6000 | 0.6000 | 0.0005 | yes | 0.01% | pass |
| V7 | M/M/1 with failures, lambda = 0.6/min, MTBF 90 / MTTR 10 | down share | 0.0667 | 0.0664 | 0.0007 | yes | 0.40% | pass |
| V7 | 2 machines, deterministic, one 8-hour shift a day | throughput per clock hour | 20.000 | 20.000 |  |  | 0.00% | pass |
| V7 | 2 machines, deterministic, one 8-hour shift a day | off-shift share | 0.6667 | 0.6667 |  |  | 0.00% | pass |
| V7 | 2 machines, deterministic, one 8-hour shift a day | OEE of the bottleneck | 1.000 | 1.0000 |  |  | 0.00% | pass |
| V7 | Failures as above + 10% scrap at station 1, saturated | good throughput (/h) | 48.600 | 48.608 | 0.0424 | yes | 0.02% | pass |
| V7 | Failures as above + 10% scrap at station 1, saturated | OEE at station 1 | 0.8100 | 0.8101 | 0.0007 | yes | 0.02% | pass |
| V8 | 2 stations, exp rates 1/1 per min, buffer 0, saturated | throughput (/h) | 40.000 | 39.994 | 0.0218 | yes | 0.01% | pass |
| V8 | 2 stations, exp rates 1/1 per min, buffer 3, saturated | throughput (/h) | 50.000 | 49.999 | 0.0236 | yes | 0.00% | pass |
| V8 | 2 stations, exp rates 1/0.8 per min, buffer 1, saturated | throughput (/h) | 39.675 | 39.673 | 0.0261 | yes | 0.00% | pass |
| V8 | 2 stations, exp rates 0.8/1 per min, buffer 2, saturated | throughput (/h) | 42.151 | 42.155 | 0.0229 | yes | 0.01% | pass |
| V9 | Same line, same seed, run twice | identical output (1 = yes) | 1.000 | 1.000 |  |  | 0.00% | pass |
| V9 | Same line, different seed | different output (1 = yes) | 1.000 | 1.000 |  |  | 0.00% | pass |
| V10 | 3 stations, finite buffers, failures, scrap, shifts, saturated source, 10 runs | runs where released - departed - scrapped != jobs found | 0 | 0 |  |  | 0.00% | pass |
| V10 | 3 stations, finite buffers, failures, scrap, shifts, saturated source, 10 runs | |sum of station WIP - line WIP| / line WIP | 0 | 5.9e-15 |  |  | 6e-15 | pass |
| V10 | 3 stations, finite buffers, failures, scrap, shifts, arrivals source, 10 runs | runs where released - departed - scrapped != jobs found | 0 | 0 |  |  | 0.00% | pass |
| V10 | 3 stations, finite buffers, failures, scrap, shifts, arrivals source, 10 runs | |sum of station WIP - line WIP| / line WIP | 0 | 7.4e-15 |  |  | 7e-15 | pass |
| V10 | 3 stations, finite buffers, failures, scrap, shifts, CONWIP 6 source, 10 runs | runs where released - departed - scrapped != jobs found | 0 | 0 |  |  | 0.00% | pass |
| V10 | 3 stations, finite buffers, failures, scrap, shifts, CONWIP 6 source, 10 runs | |sum of station WIP - line WIP| / line WIP | 0 | 8.3e-15 |  |  | 8e-15 | pass |

## Method notes

- **Sources of exact values.** M/M/1, M/M/c (Erlang C) and M/M/1/K are textbook closed forms. The Jackson tandem uses the product-form result that each station behaves as an independent M/M/1. The two-station finite-buffer line is solved exactly as a continuous-time Markov chain. The exponential Penny Fab is solved by exact load-dependent mean-value analysis. All of these live in `src/openline/analytic.py`, independent of the engine.
- **Little's law** is checked for the whole line and for every station. L (a time average of the WIP counter), TH (completions) and W (each job's own timestamps) are measured independently. The law holds up to end effects, so it gets a 1% tolerance.
- **Run lengths.** Open-queue checks simulate about 400,000 jobs per replication over 30 replications after a warm-up. CI runs a shorter `quick` profile on every push.
