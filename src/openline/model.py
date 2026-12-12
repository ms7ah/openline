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
    model_config = ConfigDict(extra="forbid")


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
                f"Station '{self.stations[0].id}': its buffer is ignored because the source "
                "is saturated (raw material is always available)."
            )
        if isinstance(src, ConwipSource):
            return out  # WIP is capped: the line is always stable
        if isinstance(src, ArrivalSource):
            inflow = 60 / src.interarrival.mean if src.interarrival.mean > 0 else math.inf
            first = 0
        else:
            inflow = caps[0]
            first = 1
        for j in range(first, len(self.stations)):
            s = self.stations[j]
            if s.buffer is None and inflow >= caps[j] * (1 - 1e-9):
                out.append(
                    f"Station '{s.id}' is unstable: work arrives at {inflow:.2f}/h but it can only "
                    f"process {caps[j]:.2f}/h and its buffer is unlimited, so WIP and cycle time "
                    "grow for as long as the run lasts. Add capacity, slow the source, or give "
                    "it a finite buffer."
                )
            inflow = min(inflow, caps[j])
        return out

    def capacity_per_hour(self) -> list[float]:
        """Deterministic capacity of each station: machines / mean process time."""
        return [
            (s.machines / s.process_time.mean) * 60 if s.process_time.mean > 0 else math.inf
            for s in self.stations
        ]
