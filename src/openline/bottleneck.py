"""Active-period bottleneck detection (Roser, Nakano & Tanaka, 2001/2002).

A station is *active* while it is working at full capacity (all of its
machines busy; later also while down or in setup). Blocked and starved time is
inactive. At any instant the bottleneck is the station whose current active
period is the longest, because that station is the one holding everybody else
up. When the bottleneck role passes from one station to another while both are
active, the overlap is a *shifting* bottleneck period; the rest is *sole*.

Unlike "highest utilisation", this separates a true bottleneck from stations
that are merely busy, and shows when two stations take turns limiting the line.
"""

from __future__ import annotations

import heapq
import itertools

Interval = tuple[float, float]


def active_period_shares(
    periods: list[list[Interval]],
    t0: float,
    t1: float,
    tie_break: list[float] | None = None,
) -> tuple[list[float], list[float]]:
    """Return (sole, shifting) bottleneck shares of the window [t0, t1] per station.

    ``periods[k]`` holds the active periods of station k. ``tie_break[k]`` ranks
    stations whose active periods are equally long (lower wins), e.g. capacity.
    """
    n = len(periods)
    span = t1 - t0
    sole = [0.0] * n
    shifting = [0.0] * n
    if span <= 0 or n == 0:
        return sole, shifting
    rank = tie_break or [0.0] * n

    # Clip to the window and flatten: (start, end, station)
    ivs = [
        (max(a, t0), min(b, t1), k)
        for k, ps in enumerate(periods)
        for a, b in ps
        if min(b, t1) > max(a, t0)
    ]
    if not ivs:
        return sole, shifting
    ivs.sort()

    # Sweep: the momentary bottleneck is the covering interval with the longest
    # length. Collect the sequence of distinct bottleneck intervals.
    sequence: list[int] = []  # indices into ivs
    heap: list[tuple[float, float, int, int]] = []
    bounds = sorted({t for a, b, _ in ivs for t in (a, b)})
    j = 0
    for x, nxt in itertools.pairwise(bounds):
        while j < len(ivs) and ivs[j][0] <= x:
            a, b, k = ivs[j]
            heapq.heappush(heap, (-(b - a), rank[k], k, j))
            j += 1
        while heap and ivs[heap[0][3]][1] <= x:
            heapq.heappop(heap)
        if heap and nxt > x:
            top = heap[0][3]
            if not sequence or sequence[-1] != top:
                sequence.append(top)

    def overlap(p: int, q: int) -> float:
        (a1, b1, k1), (a2, b2, k2) = ivs[p], ivs[q]
        if k1 == k2:
            return 0.0
        return max(0.0, min(b1, b2) - max(a1, a2))

    for pos, iv in enumerate(sequence):
        a, b, k = ivs[iv]
        shift = 0.0
        if pos > 0:
            shift += overlap(sequence[pos - 1], iv)
        if pos + 1 < len(sequence):
            shift += overlap(iv, sequence[pos + 1])
        shift = min(shift, b - a)
        shifting[k] += shift
        sole[k] += (b - a) - shift

    return [s / span for s in sole], [s / span for s in shifting]
