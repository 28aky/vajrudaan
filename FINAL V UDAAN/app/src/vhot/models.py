"""Typed settings. Field-level rules live here; cross-file checks live in config.py."""

from __future__ import annotations

from datetime import date, time
from enum import Enum
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

T = TypeVar("T")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


# ---- fleet.yaml -------------------------------------------------------------

class Base(_Model):
    id: str = Field(min_length=1)


class Aircraft(_Model):
    id: str = Field(min_length=1)
    bases: tuple[str, ...] = Field(min_length=1)
    daily_flying_limit_h: float = Field(gt=0, le=24)
    home_base: str | None = None      # starts and ends every day here; default: first base
    # Minutes on the ground at each forward helipad (unloading/loading) unless the Heptr
    # Management Officer enters another halting time for a day.
    halt_min: int = Field(default=0, ge=0, le=180)

    @property
    def is_shared(self) -> bool:
        return len(self.bases) > 1

    @property
    def home(self) -> str:
        return self.home_base or self.bases[0]


class Unit(_Model):
    """A helicopter unit: its bases, its forward posts (helipads) and, by base, its aircraft."""

    id: str = Field(min_length=1)
    name: str = ""
    bases: tuple[str, ...] = Field(min_length=1)
    posts: tuple[str, ...] = Field(min_length=1)

    @property
    def label(self) -> str:
        return self.name or self.id


class Transit(_Model):
    from_base: str = Field(alias="from")
    to_base: str = Field(alias="to")
    time_h: float = Field(gt=0)
    verified: bool = False


class Fleet(_Model):
    bases: tuple[Base, ...] = Field(min_length=1)
    units: tuple[Unit, ...] = Field(min_length=1)
    aircraft: tuple[Aircraft, ...] = Field(min_length=1)
    transits: tuple[Transit, ...] = ()


# ---- routes.csv -------------------------------------------------------------

class Leg(_Model):
    """One helicopter's flying time between two places (bases or helipads): `time_h` from
    `from` to `to`, and `back_h` the other way (the same if not given). A disabled route is
    never flown direct; the helicopter goes round by other (enabled) routes instead."""

    aircraft: str
    from_place: str = Field(alias="from")
    to_place: str = Field(alias="to")
    time_h: float = Field(gt=0, le=6)
    verified: bool = False
    source: str = ""
    back_h: float | None = Field(default=None, gt=0, le=6)
    enabled: bool = True


class Payload(_Model):
    """How much one helicopter may carry on a sortie, in kg (load units x the unit weight).
    Set by the Heptr Management Officer."""

    aircraft: str
    payload_kg: float = Field(gt=0, le=10000)


class Halt(_Model):
    """Minutes one helicopter stays on the ground at one place: at a forward helipad, each
    time it calls there; at a base, after each landing before it flies again."""

    aircraft: str
    place: str
    halt_min: int = Field(ge=0, le=180)


class Endurance(_Model):
    """How long one helicopter can fly on one full tank of fuel, in hours. Set by the Heptr
    Management Officer. Within this time it must land at a refuelling station."""

    aircraft: str
    endurance_h: float = Field(gt=0, le=12)


class RefuelStation(_Model):
    """A place (base or forward helipad) where helicopters can refuel, and the minutes a
    refuel takes there. Set by the Heptr Management Officer."""

    place: str
    refuel_min: int = Field(ge=1, le=240)


class Route(_Model):
    base: str
    helipad: str
    round_trip_h: float = Field(gt=0)
    verified: bool = False
    source: str = ""


# ---- budgets.yaml -----------------------------------------------------------

class BudgetPool(_Model):
    id: str = Field(min_length=1)
    ceiling_h: float | None = Field(default=None, gt=0)   # None: limited by the global ceiling only
    bases: tuple[str, ...] = Field(min_length=1)


class Budgets(_Model):
    global_ceiling_h: float = Field(gt=0)
    pools: tuple[BudgetPool, ...] = Field(min_length=1)


# ---- rules.yaml -------------------------------------------------------------

class AllowanceMode(str, Enum):
    SOFT = "soft"
    HARD = "hard"


class EfficiencyNumerator(str, Enum):
    ACTUAL_LOAD = "actual_load"
    FULL_CAPACITY = "full_capacity"


class UnmetDemandPolicy(str, Enum):
    CARRY_FORWARD = "carry_forward"
    REPORT_ONLY = "report_only"


class Decision(_Model, Generic[T]):
    """A design choice the tool runs with until someone confirms it."""

    value: T
    confirmed: bool = False
    note: str = ""


class Decisions(_Model):
    service_time_counts_as_flying_hours: Decision[bool]
    service_time_delays_next_departure: Decision[bool]
    daily_fleet_allowance_mode: Decision[AllowanceMode]
    efficiency_numerator: Decision[EfficiencyNumerator]
    passenger_equivalent_kg: Decision[float]
    unmet_demand_policy: Decision[UnmetDemandPolicy]
    latest_landing: Decision[time]
    halt_counts_as_flying_hours: Decision[bool] = Decision[bool](
        value=False, note="Does the halting time at a helipad count against flying hours?")

    @model_validator(mode="after")
    def _positive_weight(self) -> Decisions:
        if self.passenger_equivalent_kg.value <= 0:
            raise ValueError("passenger_equivalent_kg must be greater than 0")
        return self


class PlanningPeriod(_Model):
    """The season. Its no-flying days are not set in the settings files: the Heptr Management
    Officer sets them (database), and a plan run is given them in `non_operational_dates`
    (the settings loader ignores the list in rules.yaml). The old assumed downtime_fraction
    is ignored."""
    start: date
    end: date
    non_operational_dates: tuple[date, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _drop_retired(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = {k: v for k, v in data.items() if k != "downtime_fraction"}
        return data

    @model_validator(mode="after")
    def _check(self) -> PlanningPeriod:
        if self.end < self.start:
            raise ValueError("planning_period.end is before planning_period.start")
        outside = [d for d in self.non_operational_dates if not self.start <= d <= self.end]
        if outside:
            raise ValueError(f"non_operational_dates outside the period: {outside}")
        if len(set(self.non_operational_dates)) != len(self.non_operational_dates):
            raise ValueError("non_operational_dates contains duplicates")
        return self


class Capacity(_Model):
    # Seat limit for every helicopter; None: passengers are limited by weight only
    # (1 passenger = 1 load unit).
    max_passengers: int | None = Field(default=None, gt=0)
    # Load a helicopter carries when capacity.csv gives none for it.
    max_payload_kg: float = Field(gt=0)


class Rules(_Model):
    planning_period: PlanningPeriod
    capacity: Capacity
    service_time_h: float = Field(ge=0)
    earliest_takeoff: time
    decisions: Decisions
    # Places a From -> To sortie may call at between take-off and landing.
    max_stops_per_sortie: int = Field(default=4, ge=1, le=10)

    @model_validator(mode="after")
    def _day_window(self) -> Rules:
        if self.decisions.latest_landing.value <= self.earliest_takeoff:
            raise ValueError("latest_landing must be after earliest_takeoff")
        return self

    @property
    def day_window_h(self) -> float:
        def hours(t: time) -> float:
            return t.hour + t.minute / 60 + t.second / 3600

        return hours(self.decisions.latest_landing.value) - hours(self.earliest_takeoff)
