"""Greedy vs CP-SAT benchmark on the same settings and demand."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from vhot.config import Config
from vhot.cpsat import SolverSettings, plan_cpsat
from vhot.demand import DemandSet, Priority
from vhot.greedy import plan_greedy
from vhot.plan import Plan, verify_plan


@dataclass
class Metrics:
    engine: str
    plan: Plan
    seconds: float
    valid: bool
    pax: dict[Priority, int] = field(default_factory=dict)

    @property
    def flying_h(self) -> float:
        return self.plan.flying_min() / 60

    @property
    def transits(self) -> int:
        return sum(1 for s in self.plan.sorties if s.transit_from)

    @property
    def unmet_pax(self) -> int:
        return sum(u.passengers for u in self.plan.unmet)

    @property
    def unmet_kg(self) -> float:
        return sum(u.cargo_kg for u in self.plan.unmet)

    @property
    def pax_per_hour(self) -> float:
        return self.plan.passengers / self.flying_h if self.flying_h else 0.0


def measure(engine: str, cfg: Config, demand: DemandSet,
            settings: SolverSettings = SolverSettings()) -> Metrics:
    start = time.perf_counter()
    plan = plan_greedy(cfg, demand) if engine == "greedy" else plan_cpsat(cfg, demand, settings)
    seconds = time.perf_counter() - start
    pax = {p: sum(s.passengers for s in plan.sorties if s.priority is p) for p in Priority}
    return Metrics(engine, plan, seconds, verify_plan(plan, cfg, demand).ok, pax)


def compare(cfg: Config, demand: DemandSet,
            settings: SolverSettings = SolverSettings()) -> list[Metrics]:
    return [measure("greedy", cfg, demand), measure("cpsat", cfg, demand, settings)]


def format_table(rows: list[Metrics]) -> str:
    lines = [("Measure", *(r.engine for r in rows))]
    lines.append(("Sorties", *(str(len(r.plan.sorties)) for r in rows)))
    for p in Priority:
        lines.append((f"Passengers flown ({p.value})", *(str(r.pax[p]) for r in rows)))
    lines.append(("Cargo flown (kg)", *(f"{r.plan.cargo_kg:g}" for r in rows)))
    lines.append(("Flying hours", *(f"{r.flying_h:.2f}" for r in rows)))
    lines.append(("Passengers per flying hour", *(f"{r.pax_per_hour:.2f}" for r in rows)))
    lines.append(("Base-to-base moves", *(str(r.transits) for r in rows)))
    lines.append(("Unmet passengers", *(str(r.unmet_pax) for r in rows)))
    lines.append(("Unmet cargo (kg)", *(f"{r.unmet_kg:g}" for r in rows)))
    lines.append(("Run time (s)", *(f"{r.seconds:.2f}" for r in rows)))
    lines.append(("All hard rules hold", *("yes" if r.valid else "NO" for r in rows)))
    width = [max(len(row[i]) for row in lines) for i in range(len(lines[0]))]
    out = ["  ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(row, width)))
           for row in lines]
    out.insert(1, "-" * len(out[0]))
    return "\n".join(out)
