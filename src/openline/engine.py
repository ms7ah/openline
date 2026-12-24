"""Discrete-event simulation of a serial line on SimPy (one replication).

Blocking rule: blocking after service (BAS). A machine that finishes a job
holds it, and stays blocked, until the next station has room. A station with
input buffer b and c machines can hold at most b + c jobs (waiting or on a
machine); room in the next station is modelled as one of those b + c slots.
"""

from __future__ import annotations

import math
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum

import numpy as np
import simpy

from .bottleneck import active_period_shares
from .model import ArrivalSource, ConwipSource, Line, SaturatedSource

EventHook = Callable[[float, str, int, str], None]
"""Called as hook(time, event, job_id, station_id) for every job event.
Events: "release", "start", "finish", "move", "depart"."""


class MachineState(str, Enum):
    STARVED = "starved"  # idle, nothing to work on
    BUSY = "busy"
    BLOCKED = "blocked"  # holding a finished job, next station full
    DOWN = "down"  # broken, under repair
    OFF_SHIFT = "off_shift"  # outside working hours (overrides everything else)


def stream(seed: int, replication: int, key: str) -> np.random.Generator:
    """Independent RNG stream per (seed, replication, element).

    Keyed by element id, not position, so two scenarios that share a station
    id draw the same random numbers for it (common random numbers).
    """
    return np.random.default_rng([seed, replication, zlib.crc32(key.encode())])


class TimeAverage:
    """Time-weighted average of a piecewise-constant quantity, over a window
    that starts when ``reset`` is called (end of warm-up)."""

    __slots__ = ("_area", "_last", "_start", "value")

    def __init__(self) -> None:
        self.value = 0.0
        self._last = 0.0
        self._area = 0.0
        self._start = 0.0

    def add(self, now: float, delta: float) -> None:
        self._area += self.value * (now - self._last)
        self._last = now
        self.value += delta

    def reset(self, now: float) -> None:
        self._area = 0.0
        self._last = now
        self._start = now

    def mean(self, now: float) -> float:
        area = self._area + self.value * (now - self._last)
        span = now - self._start
        return area / span if span > 0 else 0.0


@dataclass
class Job:
    id: int
    released: float
    arrived_at_station: float = 0.0
    slot: object | None = None  # (resource, request) holding a slot in the current station
    conwip: object | None = None


@dataclass
class StationStats:
    machines: int
    state: dict[MachineState, TimeAverage] = field(
        default_factory=lambda: {s: TimeAverage() for s in MachineState}
    )
    queue: TimeAverage = field(default_factory=TimeAverage)
    wip: TimeAverage = field(default_factory=TimeAverage)
    waits: list[float] = field(default_factory=list)
    sojourns: list[float] = field(default_factory=list)
    completed: int = 0  # jobs that left the station in the window (good + scrapped)
    scrapped: int = 0
    # Active periods (all machines busy or down) for the active-period bottleneck method.
    active_since: float | None = None
    active_periods: list[tuple[float, float]] = field(default_factory=list)

    @property
    def active_threshold(self) -> int:
        """Machines that must be busy or down for the station to count as active.
        All of them for small stations; 90% for big pools, where one machine
        briefly blocked by a burst of completions should not hide a station
        that is in fact limiting the line."""
        return math.ceil(0.9 * self.machines - 1e-9)

    def averages(self):
        return (*self.state.values(), self.queue, self.wip)


class Machine:
    """One machine of a station. Its reported state combines what it is doing
    (``activity``: starved, busy or blocked), whether it is broken, and the
    shift calendar: off-shift beats down beats activity. Every change goes
    through ``_apply``, so time in each state is accumulated explicitly."""

    __slots__ = ("activity", "broken", "calendar", "state", "stats")

    def __init__(self, stats: StationStats, now: float, calendar=None) -> None:
        self.stats = stats
        self.calendar = calendar
        self.activity = MachineState.STARVED
        self.broken = False
        self.state = self._effective(now)
        stats.state[self.state].add(now, +1)

    def _effective(self, now: float) -> MachineState:
        if self.calendar is not None and not self.calendar.is_open(now):
            return MachineState.OFF_SHIFT
        if self.broken:
            return MachineState.DOWN
        return self.activity

    def set(self, now: float, activity: MachineState) -> None:
        self.activity = activity
        self._apply(now)

    def set_broken(self, now: float, broken: bool) -> None:
        self.broken = broken
        self._apply(now)

    def refresh(self, now: float) -> None:
        """Re-evaluate after a shift boundary."""
        self._apply(now)

    def _apply(self, now: float) -> None:
        new = self._effective(now)
        st = self.stats
        if new != self.state:
            st.state[self.state].add(now, -1)
            st.state[new].add(now, +1)
            self.state = new
        busy = st.state[MachineState.BUSY].value + st.state[MachineState.DOWN].value
        active = busy >= st.active_threshold
        if active and st.active_since is None:
            # A zero-length gap (job done, next job taken at the same instant)
            # does not end an active period: merge with the period just closed.
            if st.active_periods and st.active_periods[-1][1] == now:
                st.active_since = st.active_periods.pop()[0]
            else:
                st.active_since = now
        elif not active and st.active_since is not None:
            if now > st.active_since:
                st.active_periods.append((st.active_since, now))
            st.active_since = None


@dataclass
class StationResult:
    id: str
    utilisation: float  # busy share of machine time
    blocked: float  # share of machine time holding a finished job
    starved: float  # share of machine time idle with nothing to work on
    avg_queue: float
    avg_wip: float
    avg_wait: float  # minutes in buffer before starting service
    avg_time_in_station: float
    throughput_per_hour: float  # jobs leaving the station (good + scrapped)
    down: float = 0.0  # share of machine time broken (during working hours)
    off_shift: float = 0.0  # share of machine time outside working hours
    capacity_per_hour: float = 0.0
    scrapped: int = 0
    availability: float = 1.0  # OEE: (planned - down) / planned
    # OEE performance: busy / operating time. Speed losses are not modelled, so the
    # performance loss is the time the machine was up but starved or blocked
    # (Nakajima's "idling and minor stops"). NaN where undefined (no planned time).
    performance: float = 0.0
    quality: float = 1.0  # OEE: good / processed
    sole_bottleneck: float = 0.0  # share of time this station was the sole bottleneck
    shifting_bottleneck: float = 0.0  # share of time it shared the bottleneck role

    @property
    def oee(self) -> float:
        return self.availability * self.performance * self.quality


@dataclass
class ReplicationResult:
    replication: int
    throughput_per_hour: float
    avg_wip: float
    avg_cycle_time: float
    lost: int
    loss_probability: float
    released: int
    departed: int
    scrapped: int
    scrapped_in_window: int
    departed_in_window: int
    wip_at_end: int
    stations: list[StationResult]
    # Jobs counted where they physically are at the end (buffers + machines),
    # independently of the release/depart counters behind wip_at_end.
    jobs_present_at_end: int = 0
    wip_trace: list[tuple[float, int]] | None = None
    # Average WIP in the first and second half of the window. A large rise means
    # the line never reached steady state (unstable, or run far too short).
    wip_first_half: float = 0.0
    wip_second_half: float = 0.0

    @property
    def wip_growing(self) -> bool:
        return self.wip_second_half > 1.25 * self.wip_first_half + 2

    @property
    def bottleneck(self) -> int:
        """Station that was the bottleneck (sole + shifting) for the largest
        share of time, by the active-period method (Roser et al., 2001)."""
        return max(
            range(len(self.stations)),
            key=lambda i: (
                self.stations[i].sole_bottleneck + self.stations[i].shifting_bottleneck,
                self.stations[i].utilisation,
                -i,
            ),
        )


class RunAborted(Exception):
    """Raised by a ``Limits`` check to stop a replication early."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason
        self.message = message


# CPU time of this thread. WebAssembly has neither that clock nor other threads to
# exclude, so elapsed time stands in for it there.
cpu_clock = getattr(time, "thread_time", time.perf_counter)


@dataclass
class Limits:
    """Guards for untrusted runs (the web API). Checked every ``every`` events.

    cpu_deadline: stop once this thread's CPU time (``cpu_clock``) passes it.
        CPU rather than wall time, so concurrent requests don't eat each other's budget.
    wall_deadline: stop once ``time.perf_counter`` passes it (hard stop).
    max_wip: stop once more jobs than this are in the line at once.
    """

    cpu_deadline: float | None = None
    wall_deadline: float | None = None
    max_wip: int | None = None
    every: int = 1024

    def check(self, wip: int) -> None:
        if self.cpu_deadline is not None and cpu_clock() > self.cpu_deadline:
            raise RunAborted("time", "the run used up its time budget")
        if self.wall_deadline is not None and time.perf_counter() > self.wall_deadline:
            raise RunAborted("time", "the run used up its time budget")
        if self.max_wip is not None and wip > self.max_wip:
            raise RunAborted(
                "wip",
                f"more than {self.max_wip:,} jobs piled up in the line at once (it is "
                "unstable or a buffer is far too large)",
            )


class _Sim:
    def __init__(
        self,
        line: Line,
        replication: int,
        trace: bool,
        hook: EventHook | None = None,
        limits: Limits | None = None,
    ) -> None:
        self.line = line
        self.limits = limits
        self.run = line.run
        self.env = simpy.Environment()
        self.rep = replication
        n = len(line.stations)
        self.stats = [StationStats(s.machines) for s in line.stations]
        self.queues = [simpy.Store(self.env) for _ in range(n)]
        self.slots: list[simpy.Resource | None] = [
            None if s.buffer is None else simpy.Resource(self.env, capacity=s.buffer + s.machines)
            for s in line.stations
        ]
        self.rngs = [stream(self.run.seed, replication, "station:" + s.id) for s in line.stations]
        self.src_rng = stream(self.run.seed, replication, "source")
        self.fail_rngs = [
            stream(self.run.seed, replication, "failures:" + s.id) for s in line.stations
        ]
        self.scrap_rngs = [
            stream(self.run.seed, replication, "scrap:" + s.id) for s in line.stations
        ]
        self.calendar = line.calendar
        self.machines: list[Machine] = []
        self.scrapped = 0
        self.scrapped_in_window = 0
        self.system_wip = TimeAverage()
        self.wip_late = TimeAverage()  # reset at the middle of the window
        self.cycle_times: list[float] = []
        self.next_id = 0
        self.released = 0
        self.departed = 0
        self.departed_in_window = 0
        self.lost = 0
        self.on_machines = 0  # jobs physically on a machine (processing or blocked)
        self.admitted_in_window = 0
        self.hook = hook
        self.in_window = self.run.warmup == 0
        self.trace: list[tuple[float, int]] | None = [] if trace else None
        self.conwip = (
            simpy.Resource(self.env, capacity=line.source.wip)
            if isinstance(line.source, ConwipSource)
            else None
        )

    # -- bookkeeping ---------------------------------------------------------
    def _wip(self, delta: int) -> None:
        self.system_wip.add(self.env.now, delta)
        self.wip_late.add(self.env.now, delta)
        if self.trace is not None:
            self.trace.append((self.env.now, int(self.system_wip.value)))

    def _new_job(self) -> Job:
        self.next_id += 1
        self.released += 1
        self._wip(+1)
        if self.hook:
            self.hook(self.env.now, "release", self.next_id, self.line.stations[0].id)
        return Job(self.next_id, self.env.now)

    def _enter(self, i: int, job: Job, *, queued: bool = True) -> None:
        now = self.env.now
        job.arrived_at_station = now
        self.stats[i].wip.add(now, +1)
        if queued:
            self.stats[i].queue.add(now, +1)
            self.queues[i].put(job)

    # -- processes -----------------------------------------------------------
    def _warmup(self):
        yield self.env.timeout(self.run.warmup)
        now = self.env.now
        self.in_window = True
        self.system_wip.reset(now)
        for st in self.stats:
            for ta in st.averages():
                ta.reset(now)
            if st.active_since is not None:
                st.active_since = now
            st.active_periods.clear()

    def _midpoint(self):
        yield self.env.timeout((self.run.warmup + self.run.horizon) / 2)
        self.wip_late.reset(self.env.now)

    def _arrivals(self, src: ArrivalSource):
        slot0 = self.slots[0]
        while True:
            yield self.env.timeout(src.interarrival.sample(self.src_rng))
            if slot0 is not None and slot0.count >= slot0.capacity:
                if self.in_window:
                    self.lost += 1
                continue
            if self.in_window:
                self.admitted_in_window += 1
            job = self._new_job()
            if slot0 is not None:
                req = slot0.request()
                yield req  # immediate: room was checked above
                job.slot = (slot0, req)
            self._enter(0, job)

    def _conwip_release(self):
        slot0 = self.slots[0]
        while True:
            token = self.conwip.request()
            yield token
            # Release only when the first station has room, so a released job
            # is always physically at a station.
            req = None
            if slot0 is not None:
                req = slot0.request()
                yield req
            job = self._new_job()
            job.conwip = token
            if req is not None:
                job.slot = (slot0, req)
            self._enter(0, job)

    def _wait_for_shift(self, m: Machine):
        """Yield until the calendar is open (no-op without a calendar)."""
        cal = self.calendar
        while cal is not None and not cal.is_open(self.env.now):
            yield self.env.timeout(cal.next_open(self.env.now) - self.env.now)

    def _process(self, i: int, m: Machine, work: float, fail: list[float]):
        """Spend ``work`` minutes of processing on machine ``m``, pausing for
        shift ends and stopping for breakdowns (preempt-resume)."""
        env = self.env
        cal = self.calendar
        failures = self.line.stations[i].failures
        frng = self.fail_rngs[i]
        while work > 1e-12:
            if cal is not None and not cal.is_open(env.now):
                yield from self._wait_for_shift(m)
                continue
            chunk = work
            if cal is not None:
                chunk = min(chunk, cal.period_end(env.now) - env.now)
            if failures is not None:
                chunk = min(chunk, fail[0])
            yield env.timeout(chunk)
            work -= chunk
            if failures is not None:
                fail[0] -= chunk
                if fail[0] <= 1e-12:
                    m.set_broken(env.now, True)
                    if self.hook:
                        self.hook(env.now, "breakdown", 0, self.line.stations[i].id)
                    # Repairs happen in working hours only, like the work itself.
                    repair = failures.ttr.sample(frng)
                    while repair > 1e-12:
                        if cal is not None and not cal.is_open(env.now):
                            yield from self._wait_for_shift(m)
                            continue
                        step = repair
                        if cal is not None:
                            step = min(step, cal.period_end(env.now) - env.now)
                        yield env.timeout(step)
                        repair -= step
                    m.set_broken(env.now, False)
                    if self.hook:
                        self.hook(env.now, "repaired", 0, self.line.stations[i].id)
                    fail[0] = failures.ttf.sample(frng)

    def _machine(self, i: int):
        env = self.env
        station = self.line.stations[i]
        sid = station.id
        st = self.stats[i]
        rng = self.rngs[i]
        srng = self.scrap_rngs[i]
        hook = self.hook
        last = i == len(self.line.stations) - 1
        saturated = i == 0 and isinstance(self.line.source, SaturatedSource)
        m = Machine(st, env.now, self.calendar)
        self.machines.append(m)
        # operating time left until this machine's next failure (a list so the
        # processing helper can update it in place)
        fail = [station.failures.ttf.sample(self.fail_rngs[i])] if station.failures else [0.0]

        while True:
            yield from self._wait_for_shift(m)
            if saturated:
                job = self._new_job()
                self._enter(0, job, queued=False)
            else:
                job = yield self.queues[i].get()
                st.queue.add(env.now, -1)
            if self.in_window:
                st.waits.append(env.now - job.arrived_at_station)

            self.on_machines += 1
            m.set(env.now, MachineState.BUSY)
            if hook:
                hook(env.now, "start", job.id, sid)
            yield from self._process(i, m, station.process_time.sample(rng), fail)
            if hook:
                hook(env.now, "finish", job.id, sid)
            scrapped = station.scrap > 0 and srng.random() < station.scrap

            # Hand a good job on, blocking until the next station has room.
            nxt_slot = None if (last or scrapped) else self.slots[i + 1]
            if nxt_slot is not None:
                req = nxt_slot.request()
                if not req.triggered:
                    m.set(env.now, MachineState.BLOCKED)
                yield req

            if job.slot is not None:
                res, held = job.slot
                res.release(held)
                job.slot = None
            self.on_machines -= 1
            st.wip.add(env.now, -1)
            if self.in_window:
                st.sojourns.append(env.now - job.arrived_at_station)
                st.completed += 1
                st.scrapped += scrapped

            if last or scrapped:
                self._wip(-1)
                if job.conwip is not None:
                    self.conwip.release(job.conwip)
                if scrapped:
                    self.scrapped += 1
                    self.scrapped_in_window += self.in_window
                    if hook:
                        hook(env.now, "scrap", job.id, sid)
                else:
                    self.departed += 1
                    if self.in_window:
                        self.departed_in_window += 1
                        self.cycle_times.append(env.now - job.released)
                    if hook:
                        hook(env.now, "depart", job.id, sid)
            else:
                if nxt_slot is not None:
                    job.slot = (nxt_slot, req)
                if hook:
                    hook(env.now, "move", job.id, self.line.stations[i + 1].id)
                self._enter(i + 1, job)
            m.set(env.now, MachineState.STARVED)

    def _shift_changes(self):
        """Re-evaluate every machine's state at each calendar boundary."""
        cal = self.calendar
        while True:
            yield self.env.timeout(cal.period_end(self.env.now) - self.env.now)
            for m in self.machines:
                m.refresh(self.env.now)

    # -- run -----------------------------------------------------------------
    def _run_guarded(self) -> None:
        """Same events as ``env.run(until=horizon)``, with a limits check every
        few events. Events at exactly the horizon are left unprocessed, as in
        ``env.run``, so results are identical."""
        env, lim, horizon = self.env, self.limits, self.run.horizon
        assert lim is not None
        lim.check(0)
        step, peek, every = env.step, env.peek, lim.every
        n = 0
        while peek() < horizon:
            step()
            n += 1
            if n % every == 0:
                lim.check(self.released - self.departed - self.scrapped)
        env.run(until=horizon)

    def execute(self) -> ReplicationResult:
        env = self.env
        src = self.line.source
        if self.run.warmup > 0:
            env.process(self._warmup())
        env.process(self._midpoint())
        if isinstance(src, ArrivalSource):
            env.process(self._arrivals(src))
        elif isinstance(src, ConwipSource):
            env.process(self._conwip_release())
        for i, s in enumerate(self.line.stations):
            for _ in range(s.machines):
                env.process(self._machine(i))
        if self.calendar is not None:
            env.process(self._shift_changes())
        if self.limits is None:
            env.run(until=self.run.horizon)
        else:
            self._run_guarded()

        now = env.now
        window_h = (self.run.horizon - self.run.warmup) / 60.0
        for st in self.stats:
            if st.active_since is not None and now > st.active_since:
                st.active_periods.append((st.active_since, now))
                st.active_since = None
        sole, shifting = active_period_shares(
            [st.active_periods for st in self.stats],
            self.run.warmup,
            now,
            tie_break=self.line.capacity_per_hour(),
        )
        if self.calendar is not None:
            # A line has no bottleneck while it is closed: express the shares
            # as fractions of working time.
            open_min = self.calendar.open_minutes(self.run.warmup, now)
            scale = (now - self.run.warmup) / open_min if open_min > 0 else 0.0
            sole = [x * scale for x in sole]
            shifting = [x * scale for x in shifting]
        caps = self.line.capacity_per_hour()
        stations = []
        for k, (s, st) in enumerate(zip(self.line.stations, self.stats, strict=True)):
            c = s.machines
            share = {state: ta.mean(now) / c for state, ta in st.state.items()}
            util = share[MachineState.BUSY]
            blocked = share[MachineState.BLOCKED]
            starved = share[MachineState.STARVED]
            down = share[MachineState.DOWN]
            planned = 1.0 - share[MachineState.OFF_SHIFT]
            operating = planned - down
            stations.append(
                StationResult(
                    id=s.id,
                    utilisation=util,
                    blocked=blocked,
                    starved=starved,
                    avg_queue=st.queue.mean(now),
                    avg_wip=st.wip.mean(now),
                    avg_wait=float(np.mean(st.waits)) if st.waits else 0.0,
                    avg_time_in_station=float(np.mean(st.sojourns)) if st.sojourns else 0.0,
                    throughput_per_hour=st.completed / window_h,
                    down=down,
                    off_shift=share[MachineState.OFF_SHIFT],
                    capacity_per_hour=caps[k],
                    scrapped=st.scrapped,
                    availability=operating / planned if planned > 1e-12 else math.nan,
                    performance=util / operating if operating > 1e-12 else math.nan,
                    quality=(st.completed - st.scrapped) / st.completed
                    if st.completed
                    else math.nan,
                    sole_bottleneck=sole[k],
                    shifting_bottleneck=shifting[k],
                )
            )
        return ReplicationResult(
            replication=self.rep,
            throughput_per_hour=self.departed_in_window / window_h,
            avg_wip=self.system_wip.mean(now),
            avg_cycle_time=float(np.mean(self.cycle_times)) if self.cycle_times else float("nan"),
            lost=self.lost,
            loss_probability=self.lost / (self.lost + self.admitted_in_window)
            if self.lost + self.admitted_in_window
            else 0.0,
            released=self.released,
            departed=self.departed,
            scrapped=self.scrapped,
            scrapped_in_window=self.scrapped_in_window,
            departed_in_window=self.departed_in_window,
            wip_at_end=int(self.system_wip.value),
            jobs_present_at_end=sum(len(q.items) for q in self.queues) + self.on_machines,
            stations=stations,
            wip_trace=self.trace,
            wip_first_half=2 * self.system_wip.mean(now) - self.wip_late.mean(now),
            wip_second_half=self.wip_late.mean(now),
        )


def simulate_once(
    line: Line,
    replication: int = 0,
    *,
    trace: bool = False,
    hook: EventHook | None = None,
    limits: Limits | None = None,
) -> ReplicationResult:
    """Run one replication. ``hook`` receives every job event (for animation/logs).
    ``limits`` stops the run with ``RunAborted`` when it gets too slow or too big."""
    return _Sim(line, replication, trace, hook, limits).execute()
