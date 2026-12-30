"""Planning calendar: calendar days, flying (operational) days and the daily fleet allowance.

Flying days = calendar days - the no-flying days (whole fleet) the Heptr Management Officer
has set. There is no assumed downtime fraction: with no no-flying days set, every calendar day
of the season is a flying day."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta

from vhot.models import PlanningPeriod


@dataclass(frozen=True)
class PlanningCalendar:
    start: date
    end: date
    non_operational: frozenset[date] = frozenset()

    @classmethod
    def from_period(cls, period: PlanningPeriod) -> PlanningCalendar:
        return cls(period.start, period.end, frozenset(period.non_operational_dates))

    @property
    def calendar_days(self) -> int:
        """Days in the period, counting both the first and the last day."""
        return (self.end - self.start).days + 1

    @property
    def uses_explicit_downtime(self) -> bool:
        return bool(self.non_operational)

    @property
    def operational_days(self) -> int:
        """Flying days: calendar days less the no-flying days."""
        return self.calendar_days - len(self.non_operational)

    @property
    def basis(self) -> str:
        n = len(self.non_operational)
        if not n:
            return "no no-flying days set"
        return f"{self.calendar_days} calendar days less {n} no-flying day{'s' if n != 1 else ''}"

    def contains(self, d: date) -> bool:
        return self.start <= d <= self.end

    def is_operational(self, d: date) -> bool:
        """A day of the season that is not a no-flying day."""
        return self.contains(d) and d not in self.non_operational

    def dates(self) -> Iterator[date]:
        for n in range(self.calendar_days):
            yield self.start + timedelta(days=n)

    def daily_allowance_h(self, budget_h: float) -> float:
        if self.operational_days <= 0:
            raise ValueError("no operational days in the planning period")
        return budget_h / self.operational_days
