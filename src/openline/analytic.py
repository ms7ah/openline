"""Closed-form and exact numerical results used to validate the simulator.

Rates are per minute, times in minutes. Every function here is independent of
the simulation engine, so the two can be checked against each other.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

# --- Open single-station queues ----------------------------------------------


@dataclass(frozen=True)
class QueueMetrics:
    L: float  # mean number in system
    Lq: float  # mean number waiting
    W: float  # mean time in system
    Wq: float  # mean wait before service
    utilisation: float
    loss_probability: float = 0.0
    throughput: float = math.nan  # departures per minute


def mm1(lam: float, mu: float) -> QueueMetrics:
    rho = lam / mu
    if rho >= 1:
        raise ValueError("M/M/1 unstable: lambda >= mu")
    L = rho / (1 - rho)
    W = 1 / (mu - lam)
    return QueueMetrics(L=L, Lq=rho * L, W=W, Wq=rho / (mu - lam), utilisation=rho, throughput=lam)


def erlang_c(c: int, a: float) -> float:
    """Probability an arrival waits in M/M/c with offered load a = lambda/mu."""
    rho = a / c
    if rho >= 1:
        raise ValueError("M/M/c unstable")
    term = 1.0
    s = 1.0
    for k in range(1, c):
        term *= a / k
        s += term
    last = term * a / c / (1 - rho)  # a^c / c! / (1 - rho)
    return last / (s + last)


def mmc(lam: float, mu: float, c: int) -> QueueMetrics:
    a = lam / mu
    pw = erlang_c(c, a)
    Wq = pw / (c * mu - lam)
    W = Wq + 1 / mu
    return QueueMetrics(L=lam * W, Lq=lam * Wq, W=W, Wq=Wq, utilisation=a / c, throughput=lam)


def mm1k(lam: float, mu: float, K: int) -> QueueMetrics:
    """M/M/1/K: at most K in system (K-1 waiting + 1 in service)."""
    rho = lam / mu
    if math.isclose(rho, 1.0):
        p = np.full(K + 1, 1 / (K + 1))
    else:
        p = rho ** np.arange(K + 1)
        p /= p.sum()
    L = float(np.dot(np.arange(K + 1), p))
    ploss = float(p[K])
    lam_eff = lam * (1 - ploss)
    W = L / lam_eff
    Lq = L - (1 - float(p[0]))
    return QueueMetrics(
        L=L,
        Lq=Lq,
        W=W,
        Wq=Lq / lam_eff,
        utilisation=1 - float(p[0]),
        loss_probability=ploss,
        throughput=lam_eff,
    )


def jackson_tandem(lam: float, mus: list[float]) -> tuple[list[QueueMetrics], float]:
    """Open tandem of M/M/1 stations with unlimited buffers (Jackson's theorem):
    each station behaves as an independent M/M/1 at rate lambda.
    Returns per-station metrics and total mean time in system."""
    st = [mm1(lam, mu) for mu in mus]
    return st, sum(s.W for s in st)


# --- Two-station line with a finite buffer (blocking after service) ----------


def two_station_bas(mu1: float, mu2: float, b: int) -> float:
    """Exact throughput of a saturated two-station exponential line with b
    buffer places between the stations and blocking after service.

    Continuous-time Markov chain on n = jobs at station 2 (0 .. b+1) with
    station 1 working, plus one state where station 2 is full and station 1
    holds a finished job (blocked). Solved directly; no approximation.
    """
    n_work = b + 2  # n = 0..b+1, station 1 working
    B = n_work  # blocked state index
    size = n_work + 1
    Q = np.zeros((size, size))
    for n in range(n_work):
        # station 1 completes
        Q[n, n + 1 if n < b + 1 else B] += mu1
        # station 2 completes
        if n >= 1:
            Q[n, n - 1] += mu2
    Q[B, b + 1] += mu2  # station 2 completes; blocked job moves in, station 1 restarts
    np.fill_diagonal(Q, -Q.sum(axis=1))
    A = np.vstack([Q.T, np.ones(size)])
    rhs = np.zeros(size + 1)
    rhs[-1] = 1
    pi = np.linalg.lstsq(A, rhs, rcond=None)[0]
    busy2 = 1 - pi[0]
    return mu2 * busy2


# --- Closed serial line (CONWIP) ---------------------------------------------


def mva_closed_line(times: list[float], machines: list[int], wip: int) -> list[tuple[float, float]]:
    """Exact mean-value analysis of a closed serial line of exponential stations
    with parallel machines (load-dependent MVA, marginal-probability form).

    Returns [(throughput per minute, cycle time), ...] for w = 1..wip.
    """
    K = len(times)
    mu = [1 / t for t in times]
    # p[k][j] = P(j jobs at station k) for the current population
    p = [np.zeros(wip + 1) for _ in range(K)]
    for k in range(K):
        p[k][0] = 1.0
    out = []
    for n in range(1, wip + 1):
        R = []
        for k in range(K):
            r = sum(j / (min(j, machines[k]) * mu[k]) * p[k][j - 1] for j in range(1, n + 1))
            R.append(r)
        X = n / sum(R)
        for k in range(K):
            new = np.zeros(wip + 1)
            for j in range(1, n + 1):
                new[j] = X / (min(j, machines[k]) * mu[k]) * p[k][j - 1]
            new[0] = max(0.0, 1 - new[1:].sum())
            p[k] = new
        out.append((X, n / X))
    return out


@dataclass(frozen=True)
class FactoryPhysics:
    """Best-case, worst-case and practical-worst-case laws (Hopp & Spearman)."""

    rb: float  # bottleneck rate, jobs per minute
    T0: float  # raw process time, minutes

    @property
    def W0(self) -> float:
        return self.rb * self.T0

    def best(self, w: int) -> tuple[float, float]:
        return min(w / self.T0, self.rb), max(self.T0, w / self.rb)

    def worst(self, w: int) -> tuple[float, float]:
        return 1 / self.T0, w * self.T0

    def pwc(self, w: int) -> tuple[float, float]:
        return w / (self.W0 + w - 1) * self.rb, self.T0 + (w - 1) / self.rb


def factory_physics(times: list[float], machines: list[int]) -> FactoryPhysics:
    rb = min(c / t for t, c in zip(times, machines, strict=True))
    return FactoryPhysics(rb=rb, T0=sum(times))


# --- Kingman / VUT approximation ----------------------------------------------


def kingman_wait(ca2: float, ce2: float, u: float, te: float, c: int = 1) -> float:
    """Approximate mean queue time (Hopp & Spearman, Factory Physics eq. 8.25):
    Wq = ((ca^2 + ce^2) / 2) * (u^(sqrt(2(c+1)) - 1) / (c (1 - u))) * te."""
    if u >= 1:
        return math.inf
    return (ca2 + ce2) / 2 * (u ** (math.sqrt(2 * (c + 1)) - 1) / (c * (1 - u))) * te


def departure_scv(ca2: float, ce2: float, u: float, c: int = 1) -> float:
    """Linking equation for the SCV of departures (Factory Physics eq. 8.10)."""
    return 1 + (1 - u * u) * (ca2 - 1) + u * u / math.sqrt(c) * (ce2 - 1)


def kingman_line(line) -> list[float] | None:
    """Kingman/VUT queue-time prediction for every station of an open line.

    Uses the linking equation to pass variability down the line. Only defined
    for an arrival source, unlimited buffers (no blocking), no breakdowns,
    scrap or shift calendar, and every station below 100% utilisation;
    returns None otherwise. Exact for M/M/1, an
    approximation elsewhere, so it is shown next to the simulation, not in
    place of it.
    """
    from .model import ArrivalSource  # local import: model imports nothing from here

    src = line.source
    if not isinstance(src, ArrivalSource) or line.calendar is not None:
        return None
    if any(s.buffer is not None or s.failures or s.scrap for s in line.stations):
        return None
    ta = src.interarrival.mean
    if ta <= 0:
        return None
    ca2 = src.interarrival.scv
    out = []
    for s in line.stations:
        te, ce2, c = s.process_time.mean, s.process_time.scv, s.machines
        u = te / (c * ta)
        if u >= 1:
            return None
        out.append(kingman_wait(ca2, ce2, u, te, c))
        ca2 = departure_scv(ca2, ce2, u, c)
    return out
