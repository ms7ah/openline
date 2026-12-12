"""Line definition schema.

A line is a source feeding a fixed sequence of stations (a serial line).
Each station has an input buffer and one or more identical parallel machines.
All times are in minutes.
"""

from __future__ import annotations

import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .distributions import Distribution


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


# --- Release policies -------------------------------------------------------


class ArrivalSource(_Strict):
    """Jobs arrive from outside with random inter-arrival times (open line).

    If the first station's buffer is full, the arriving job is lost (balks)
    and counted in ``lost``.
    """

    type: Literal["arrivals"] = "arrivals"
    interarrival: Distribution


class SaturatedSource(_Strict):
    """Unlimited raw material: the first station never starves (push line)."""

    type: Literal["saturated"] = "saturated"


class ConwipSource(_Strict):
    """Constant WIP: a new job is released only when one leaves the line."""

    type: Literal["conwip"] = "conwip"
    wip: int = Field(ge=1)


Source = Annotated[ArrivalSource | SaturatedSource | ConwipSource, Field(discriminator="type")]


# --- Breakdowns and shifts ---------------------------------------------------


class Failures(_Strict):
    """Machine breakdowns, counted in operating time: the clock to the next
    failure only runs while the machine is processing (an idle machine does
    not wear). Repair time runs on the wall clock.

    Give either ``mtbf`` and ``mttr`` (exponential, the common case) or full
    ``ttf`` / ``ttr`` distributions.
    """

    ttf: Distribution = Field(description="operating time to failure (min)")
    ttr: Distribution = Field(description="time to repair (min)")

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data):
        if isinstance(data, dict) and ("mtbf" in data or "mttr" in data):
            data = dict(data)
            mtbf, mttr = data.pop("mtbf", None), data.pop("mttr", None)
            if mtbf is None or mttr is None:
                raise ValueError("give both mtbf and mttr")
            data.setdefault("ttf", {"type": "exponential", "mean": mtbf})
            data.setdefault("ttr", {"type": "exponential", "mean": mttr})
        return data

    @model_validator(mode="after")
    def _positive(self) -> Failures:
        if self.ttf.mean < 0.01:
            raise ValueError("time to failure must have a mean of at least 0.01 min")
        return self

    @property
    def availability(self) -> float:
        """Long-run share of operating-plus-repair time spent operating."""
        return self.ttf.mean / (self.ttf.mean + self.ttr.mean)


class Period(_Strict):
    minutes: float = Field(ge=1, description="length in minutes (at least 1)")
    working: bool = True
    label: str | None = None


class Calendar(_Strict):
    """A repeating pattern of working and non-working periods, starting at t = 0.

    Example, one 8-hour shift with a 30-minute break, then 16 hours off:
    ``[{"minutes": 240}, {"minutes": 30, "working": false, "label": "break"},
    {"minutes": 210}, {"minutes": 960, "working": false}]``.
    Off-shift, machines stop: work in progress pauses and resumes next shift.
    """

    periods: list[Period] = Field(min_length=1)

    @model_validator(mode="after")
    def _some_work(self) -> Calendar:
        if not any(p.working for p in self.periods):
            raise ValueError("the calendar needs at least one working period")
        return self

    @property
    def cycle(self) -> float:
        return sum(p.minutes for p in self.periods)

    @property
    def working_share(self) -> float:
        return sum(p.minutes for p in self.periods if p.working) / self.cycle

    def _locate(self, t: float) -> tuple[int, float]:
        """(period index, period end) for time t; periods are [start, end)."""
        cyc = self.cycle
        base = (t // cyc) * cyc
        start = base
        for k, p in enumerate(self.periods):
            end = start + p.minutes
            if t < end - 1e-9:
                return k, end
            start = end
        return 0, base + cyc + self.periods[0].minutes

    def is_open(self, t: float) -> bool:
        return self.periods[self._locate(t)[0]].working

    def period_end(self, t: float) -> float:
        return self._locate(t)[1]

    def next_open(self, t: float) -> float:
        """Start of the next working period at or after t."""
        k, end = self._locate(t)
        if self.periods[k].working:
            return t
        n = len(self.periods)
        while True:
            k = (k + 1) % n
            if self.periods[k].working:
                return end
            end += self.periods[k].minutes

    def open_minutes(self, t0: float, t1: float) -> float:
        """Working minutes inside [t0, t1]."""
        if t1 <= t0:
            return 0.0
        return self._open_before(t1) - self._open_before(t0)

    def _open_before(self, t: float) -> float:
        """Working minutes in [0, t]: whole cycles in closed form, then the rest."""
        cyc = self.cycle
        k, rest = divmod(t, cyc)
        total = k * sum(p.minutes for p in self.periods if p.working)
        a = 0.0
        for p in self.periods:
            if a >= rest:
                break
            if p.working:
                total += min(p.minutes, rest - a)
            a += p.minutes
        return total


# --- Stations ---------------------------------------------------------------


class Station(_Strict):
    id: str = Field(min_length=1, max_length=40)
    name: str | None = None
    process_time: Distribution
    machines: int = Field(default=1, ge=1, le=50)
    buffer: int | None = Field(
        default=None,
        ge=0,
        description="Capacity of the input buffer in front of this station, "
        "not counting jobs on its machines. None means unlimited.",
    )
    failures: Failures | None = None
    scrap: float = Field(default=0.0, ge=0, lt=1, description="share of jobs scrapped here")

    @property
    def label(self) -> str:
        return self.name or self.id


# --- Run control ------------------------------------------------------------


class RunSettings(_Strict):
    horizon: float = Field(
        default=480 * 20, gt=0, description="Run length (min), including warm-up"
    )
    warmup: float = Field(default=480, ge=0, description="Warm-up period (min), excluded from KPIs")
    replications: int = Field(default=30, ge=1, le=1000)
    seed: int = Field(default=12345, ge=0)

    @model_validator(mode="after")
    def _warmup_shorter_than_horizon(self) -> RunSettings:
        if self.warmup >= self.horizon:
            raise ValueError("warmup must be shorter than horizon")
        return self


class Line(_Strict):
    name: str = "Untitled line"
    source: Source = Field(default_factory=SaturatedSource)
    stations: list[Station] = Field(min_length=1, max_length=50)
    calendar: Calendar | None = None
    run: RunSettings = Field(default_factory=RunSettings)

    @model_validator(mode="after")
    def _checks(self) -> Line:
        ids = [s.id for s in self.stations]
        if len(set(ids)) != len(ids):
            raise ValueError("station ids must be unique")
        # Zero-time loops would make the simulation run forever at one instant.
        src = self.source
        if isinstance(src, ArrivalSource) and src.interarrival.mean <= 0:
            raise ValueError("interarrival time must have a mean above zero")
        if isinstance(src, SaturatedSource) and self.stations[0].process_time.mean <= 0:
            raise ValueError(
                "with a saturated source the first station's process time must be above zero"
            )
        if isinstance(src, ConwipSource) and all(s.process_time.mean <= 0 for s in self.stations):
            raise ValueError("with CONWIP at least one station needs a process time above zero")
        return self

    def warnings(self) -> list[str]:
        """Problems that make results misleading without making the model invalid."""
        out: list[str] = []
        caps = self.capacity_per_hour()
        src = self.source
        if isinstance(src, SaturatedSource) and self.stations[0].buffer is not None:
            out.append(
                f"Station '{self.stations[0].label}': its buffer is ignored because the source "
                "is saturated (raw material is always available)."
            )
        if isinstance(src, ConwipSource):
            return out  # WIP is capped: the line is always stable
        # Everything per hour of clock time: arrivals keep coming off-shift,
        # stations only work during the calendar's working share.
        share = self.calendar.working_share if self.calendar else 1.0
        caps = [c * share for c in caps]
        if isinstance(src, ArrivalSource):
            inflow = 60 / src.interarrival.mean if src.interarrival.mean > 0 else math.inf
            first = 0
        else:
            inflow = caps[0] * (1 - self.stations[0].scrap)
            first = 1
        for j in range(first, len(self.stations)):
            s = self.stations[j]
            if s.buffer is None and inflow >= caps[j] * (1 - 1e-9):
                why = (
                    " (after breakdowns and off-shift time)"
                    if (s.failures or self.calendar)
                    else ""
                )
                out.append(
                    f"Station '{s.label}' is unstable: work arrives at {inflow:.2f}/h but it can only "
                    f"process {caps[j]:.2f}/h{why} and its buffer is unlimited, so WIP and cycle "
                    "time grow for as long as the run lasts. Add capacity, slow the source, or "
                    "give it a finite buffer."
                )
            inflow = min(inflow, caps[j]) * (1 - s.scrap)
        return out

    def capacity_per_hour(self) -> list[float]:
        """Long-run capacity of each station per hour of working time, after
        breakdowns: machines x availability / mean process time. Scrap is not
        deducted: a scrapped job still used the station."""
        out = []
        for s in self.stations:
            a = s.failures.availability if s.failures else 1.0
            out.append(
                s.machines * a / s.process_time.mean * 60 if s.process_time.mean > 0 else math.inf
            )
        return out
