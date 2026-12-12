"""Time distributions. Every distribution is parameterised by its mean where
possible, so users think in "average minutes" rather than rate parameters."""

from __future__ import annotations

import math
from statistics import NormalDist
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

_STD_NORMAL = NormalDist()


class _Dist(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, serialize_by_alias=True, allow_inf_nan=False
    )

    @property
    def mean(self) -> float:  # pragma: no cover - overridden
        raise NotImplementedError

    @property
    def scv(self) -> float:
        """Squared coefficient of variation, c^2 = Var / mean^2 (Factory Physics)."""
        raise NotImplementedError

    def sample(self, rng: np.random.Generator) -> float:  # pragma: no cover
        raise NotImplementedError


class Deterministic(_Dist):
    type: Literal["deterministic"] = "deterministic"
    value: float = Field(ge=0)

    @property
    def mean(self) -> float:
        return self.value

    @property
    def scv(self) -> float:
        return 0.0

    def sample(self, rng: np.random.Generator) -> float:
        return self.value


class Exponential(_Dist):
    type: Literal["exponential"] = "exponential"
    mean_: float = Field(gt=0, alias="mean")

    model_config = ConfigDict(
        extra="forbid", frozen=True, populate_by_name=True, serialize_by_alias=True
    )

    @property
    def mean(self) -> float:
        return self.mean_

    @property
    def scv(self) -> float:
        return 1.0

    def sample(self, rng: np.random.Generator) -> float:
        return float(rng.exponential(self.mean_))


class Uniform(_Dist):
    type: Literal["uniform"] = "uniform"
    low: float = Field(ge=0)
    high: float

    @model_validator(mode="after")
    def _order(self) -> Uniform:
        if self.high < self.low:
            raise ValueError("uniform: high must be >= low")
        return self

    @property
    def mean(self) -> float:
        return (self.low + self.high) / 2

    @property
    def scv(self) -> float:
        m = self.mean
        return ((self.high - self.low) ** 2 / 12) / m**2 if m > 0 else 0.0

    def sample(self, rng: np.random.Generator) -> float:
        return float(rng.uniform(self.low, self.high))


class Triangular(_Dist):
    type: Literal["triangular"] = "triangular"
    low: float = Field(ge=0)
    mode: float
    high: float

    @model_validator(mode="after")
    def _order(self) -> Triangular:
        if not (self.low <= self.mode <= self.high) or self.low == self.high:
            raise ValueError("triangular: need low <= mode <= high and low < high")
        return self

    @property
    def mean(self) -> float:
        return (self.low + self.mode + self.high) / 3

    @property
    def scv(self) -> float:
        a, c, b = self.low, self.mode, self.high
        var = (a * a + b * b + c * c - a * b - a * c - b * c) / 18
        return var / self.mean**2

    def sample(self, rng: np.random.Generator) -> float:
        return float(rng.triangular(self.low, self.mode, self.high))


class Lognormal(_Dist):
    """Lognormal given the mean and standard deviation of the time itself."""

    type: Literal["lognormal"] = "lognormal"
    mean_: float = Field(gt=0, alias="mean")
    sd: float = Field(gt=0)

    model_config = ConfigDict(
        extra="forbid", frozen=True, populate_by_name=True, serialize_by_alias=True
    )

    @property
    def mean(self) -> float:
        return self.mean_

    @property
    def scv(self) -> float:
        return (self.sd / self.mean_) ** 2

    def sample(self, rng: np.random.Generator) -> float:
        sigma2 = math.log(1 + (self.sd / self.mean_) ** 2)
        mu = math.log(self.mean_) - sigma2 / 2
        return float(rng.lognormal(mu, math.sqrt(sigma2)))


class Normal(_Dist):
    """Normal truncated at zero. Sampled by inverse CDF from exactly one uniform
    draw, so random streams stay in step across scenarios (common random
    numbers). sd <= mean/2 keeps the truncation effect on the mean below 0.3%."""

    type: Literal["normal"] = "normal"
    mean_: float = Field(gt=0, alias="mean")
    sd: float = Field(ge=0)

    model_config = ConfigDict(
        extra="forbid", frozen=True, populate_by_name=True, serialize_by_alias=True
    )

    @model_validator(mode="after")
    def _cv(self) -> Normal:
        if self.sd > self.mean_ / 2:
            raise ValueError("normal: sd must be <= mean/2; use lognormal for high variability")
        return self

    @property
    def mean(self) -> float:
        return self.mean_

    @property
    def scv(self) -> float:
        return (self.sd / self.mean_) ** 2

    def sample(self, rng: np.random.Generator) -> float:
        if self.sd == 0:
            return self.mean_
        lo = _STD_NORMAL.cdf(-self.mean_ / self.sd)  # mass below zero, cut off
        u = lo + (1 - lo) * rng.random()
        u = min(max(u, 1e-15), 1 - 1e-15)
        return max(0.0, self.mean_ + self.sd * _STD_NORMAL.inv_cdf(u))


Distribution = Annotated[
    Deterministic | Exponential | Uniform | Triangular | Lognormal | Normal,
    Field(discriminator="type"),
]
