"""CP-SAT day planner (OR-Tools).

Same day-by-day driver, carry-forward and budget bookkeeping as the greedy planner, but
each day's sorties are chosen and timed together by one constraint model:

* every aircraft gets an ordered list of sortie "slots"; slot j+1 can only be used if
  slot j is, and starts no earlier than slot j's landing plus turnaround;
* a slot flies one route for one demand item and carries passengers and cargo (grams),
  with each helicopter's own flight times and that day's halting time at the helipad;
* the shared aircraft pays a transit whenever consecutive slots use different bases, and
  a flight home after its last slot if that slot is away from its home base;
* daily aircraft limits, budget pools, the global ceiling, the optional hard daily
  allowance and the flying day all apply.

The objective is solved in strict order: Priority I load, then Priority II load (each
weighted so older demand counts more), and finally the fewest flying minutes. The greedy
day plan is given to the solver as a starting point, and if the solver does not beat it
on that same ordering, the greedy plan is kept: the result is never worse than greedy.
The solver uses a deterministic work limit, so the same input gives the same plan.

A day with any From -> To load (picked up away from a base, or taken to a base) is planned
by the greedy pick-up and set-down rules instead (counted as days_from_to); the solver
model covers loads from a base to the posts it serves.

After solving, consecutive sorties of a helicopter from the same base are joined into one
sortie with several stops wherever that flies fewer minutes and the load fits, and any
room left is filled the greedy way (extra stops or sorties); the day is then compared with
the greedy day (which builds such sorties as it goes) as above.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date
from itertools import groupby, permutations
from typing import Iterable

from ortools.sat.python import cp_model

from vhot.config import Config
from vhot.demand import DemandSet, Priority
from vhot.greedy import GreedyPlanner, _Aircraft, _Bucket, _Candidate, _group_key, retime_drops
from vhot.fuel import refuel_pass
from vhot.plan import Availability, Closures, Plan, Sortie, has_windows

TIERS = (Priority.I, Priority.II)
MAX_AGE_BONUS = 30


@dataclass(frozen=True)
class SolverSettings:
    work_limit: float = 1.0      # deterministic time per solve stage (roughly seconds)
    workers: int = 1             # 1 was faster and better than 8 on the busy sample
    max_items: int = 60          # demand items offered to the solver per day, oldest/most urgent first


@dataclass(frozen=True)
class _Pick:
    aircraft: _Aircraft
    bucket: _Bucket
    base: str
    start: int
    transit: int
    rt: int                      # take-off to landing, halt included
    fly: int                     # flying minutes of the round trip (halt excluded unless counted)
    passengers: int
    cargo_g: int


def _age_weight(demand_day: date, day: date) -> int:
    return 1 + min((day - demand_day).days, MAX_AGE_BONUS)


class CpSatPlanner(GreedyPlanner):
    def __init__(self, cfg: Config, settings: SolverSettings = SolverSettings()) -> None:
        super().__init__(cfg)
        self.settings = settings
        self.pax_g = round(self.pax_kg * 1000)

    def plan(self, demand: DemandSet, used_min: dict[str, int] | None = None,
             availability: Availability | None = None, closures: Closures | None = None) -> Plan:
        self._stats = {"days_solver_better": 0, "days_same_as_greedy": 0, "days_greedy_kept": 0,
                       "days_from_to": 0, "days_part_closed": 0, "days_endurance_greedy": 0}
        plan = super().plan(demand, used_min, availability, closures)
        plan.stats.update(self._stats)
        return plan

    # ---- scoring shared by both engines ----------------------------------------

    def _items(self, sorties: Iterable[Sortie]) -> list[tuple[Priority, date, int, int, int]]:
        out = []
        for s in sorties:
            for n, x in enumerate(s.drops):
                out.append((x.priority, x.demand_day, x.passengers, round(x.cargo_kg * 1000),
                            s.flying_min if n == 0 else 0))
        return out

    def _value(self, day: date, items: Iterable[tuple[Priority, date, int, int, int]]) -> tuple:
        """(Priority I, Priority II weighted grams, -flying minutes): bigger is better."""
        tiers = {t: 0 for t in TIERS}
        flying = 0
        for prio, demand_day, pax, cargo_g, fly in items:
            tiers[prio] += _age_weight(demand_day, day) * (pax * self.pax_g + cargo_g)
            flying += fly
        return (*(tiers[t] for t in TIERS), -flying)

    # ---- one day ---------------------------------------------------------------

    def _plan_day(self, day: date, fleet: list[_Aircraft], buckets: list[_Bucket],
                  plan: Plan) -> None:
        ordered = sorted((b for b in buckets if not b.empty), key=_group_key)
        if not ordered:
            return
        if any(b.origin for b in ordered):
            self._stats["days_from_to"] += 1
            GreedyPlanner._plan_day(self, day, fleet, buckets, plan)
            return
        if has_windows(self.closures, day):
            # A route closed for part of the day: the step-by-step planner keeps clear of it.
            self._stats["days_part_closed"] += 1
            GreedyPlanner._plan_day(self, day, fleet, buckets, plan)
            return

        snap = self._snapshot(fleet, buckets)
        trial = Plan()
        GreedyPlanner._plan_day(self, day, fleet, buckets, trial)
        homeward = sum(ac.pending_min for ac in fleet)      # flights home still owed
        greedy_value = self._value(day, [*self._items(trial.sorties),
                                         (Priority.II, day, 0, 0, homeward)])
        self._restore(snap, fleet, buckets)

        live = self._offered_items(ordered, fleet, trial)

        picks = self._solve(day, fleet, live, trial, greedy_value)
        if picks is not None:
            solved = Plan()
            for p in sorted(picks, key=lambda p: (p.aircraft.id, p.start)):
                takeoff = p.start + p.transit
                stop_times, landing = self._times(p.aircraft, p.base, (p.bucket.helipad,), takeoff)
                self._apply(day, _Candidate(
                    (), p.bucket, p.aircraft, p.base, takeoff, landing, p.transit,
                    p.transit + p.fly + self.charge_service, p.passengers,
                    min(p.cargo_g / 1000, p.bucket.cargo_kg), (p.bucket.helipad,),
                    tuple(stop_times)), solved)
            self._join_sorties(fleet, solved)
            # Use any room left (extra stops on these sorties, or new ones) greedily.
            GreedyPlanner._plan_day(self, day, fleet, buckets, solved)
            if not self._refuel(fleet, solved):
                # The solver does not know about fuel; where refuels cannot be fitted into its
                # day, the step-by-step planner (which refuels as it goes) plans the day.
                self._stats["days_endurance_greedy"] += 1
                self._restore(snap, fleet, buckets)
                GreedyPlanner._plan_day(self, day, fleet, buckets, plan)
                return
            homeward = sum(ac.pending_min for ac in fleet)
            value = self._value(day, [*self._items(solved.sorties),
                                      (Priority.II, day, 0, 0, homeward)])
            if value >= greedy_value:
                self._stats["days_solver_better" if value > greedy_value
                            else "days_same_as_greedy"] += 1
                offset = len(plan.sorties)
                plan.sorties.extend(solved.sorties)
                for ac in fleet:
                    ac.today = [k + offset for k in ac.today]
                return
            self._restore(snap, fleet, buckets)
        self._stats["days_greedy_kept"] += 1
        GreedyPlanner._plan_day(self, day, fleet, buckets, plan)

    def _refuel(self, fleet: list[_Aircraft], solved: Plan) -> bool:
        """Put refuels into each helicopter's solved day where its endurance needs them
        (moving later sorties if there is room). False if that cannot be done."""
        for ac in fleet:
            if ac.endurance is None or not ac.today:
                continue
            order = sorted(ac.today, key=lambda k: solved.sorties[k].start)
            done = refuel_pass(self.cfg, ac.id, [solved.sorties[k] for k in order], ac.earliest,
                               ac.latest, home_min=ac.pending_min)
            if done is None:
                return False
            items, used = done
            for k, s in zip(order, items):
                solved.sorties[k] = s
            ac.today = order
            ac.fuel_used = used
            ac.free_at = items[-1].free_at
        return True

    def _join_sorties(self, fleet: list[_Aircraft], plan: Plan) -> None:
        """Join consecutive sorties of a helicopter from the same base into one sortie with
        several stops when the load fits and it flies fewer minutes. Later sorties keep their
        times (they can only start later than needed, never too early)."""
        for ac in fleet:
            joined = True
            while joined:
                joined = False
                for a_i, b_i in zip(ac.today, ac.today[1:]):
                    a, b = plan.sorties[a_i], plan.sorties[b_i]
                    if a.base != b.base or b.transit_from is not None or a.return_to \
                            or a.is_route or b.is_route:
                        continue
                    pax, cargo = a.passengers + b.passengers, a.cargo_kg + b.cargo_kg
                    if pax > ac.max_pax or pax * self.pax_kg + cargo > ac.max_kg + 1e-9:
                        continue
                    pads = tuple(dict.fromkeys((*a.helipads, *b.helipads)))
                    orders = permutations(pads) if len(pads) <= 5 else [pads]
                    best = None
                    for seq in orders:
                        t = self._times(ac, a.base, seq, a.takeoff)
                        if t is not None and (best is None or t[1] < best[1][1]):
                            best = (seq, t)
                    if best is None:
                        continue
                    seq, (stop_times, landing) = best
                    before = (self._fly(ac, a.landing - a.takeoff, a.helipads)
                              + self._fly(ac, b.landing - b.takeoff, b.helipads)
                              + 2 * self.charge_service)
                    after = self._fly(ac, landing - a.takeoff, seq) + self.charge_service
                    saving = before - after
                    if saving <= 0:
                        continue
                    plan.sorties[a_i] = replace(
                        a, landing=landing, flying_min=a.flying_min + b.flying_min - saving,
                        drops=retime_drops(seq, stop_times, [*a.drops, *b.drops]),
                        halt_min=sum(d - t for t, d in stop_times))
                    del plan.sorties[b_i]
                    for other in fleet:
                        other.today = [k - (k > b_i) for k in other.today if k != b_i]
                    self._spend(ac, a.pool, -saving)
                    if ac.today[-1] == a_i:
                        ac.free_at = landing + self._turn(ac, a.base)
                    joined = True
                    break

    def _offered_items(self, ordered: list[_Bucket], fleet: list[_Aircraft],
                       greedy: Plan) -> list[_Bucket]:
        """Demand items the model may use today: whole priority/age groups, most urgent and
        oldest first, until they need about twice the sorties the fleet can fly, plus every
        item greedy flew (so the greedy plan stays a valid starting point)."""
        shortest = min((rt for ac in fleet for h, bases in self.serves.items() for base in bases
                        if base in ac.bases for rt in [self._rt(ac, base, h)] if rt), default=1)
        slots = sum(ac.limit_min // (shortest + self.charge_service) for ac in fleet)
        live: list[_Bucket] = []
        need = 0
        max_pax = max((ac.max_pax for ac in fleet), default=1) or 1
        max_g = max((round(ac.max_kg * 1000) for ac in fleet), default=1) or 1
        for _, group in groupby(ordered, key=_group_key):
            if need >= 2 * slots or len(live) >= self.settings.max_items:
                break
            for b in group:
                live.append(b)
                need += max(math.ceil(b.passengers / max_pax),
                            math.ceil((b.passengers * self.pax_g + round(b.cargo_kg * 1000))
                                      / max_g))
        used = {(x.demand_day, s.base, x.helipad, x.priority) for s in greedy.sorties for x in s.drops}
        chosen = {id(b) for b in live}
        live += [b for b in ordered if id(b) not in chosen
                 and (b.demand_day, b.base, b.helipad, b.priority) in used]
        return live

    def _snapshot(self, fleet: list[_Aircraft], buckets: list[_Bucket]) -> tuple:
        return ([(a.position, a.free_at, a.flown_min, a.pending_min, a.pending_pool, list(a.today),
                  a.fuel_used) for a in fleet],
                [(b.passengers, b.cargo_kg) for b in buckets],
                dict(self.pool_used), self.global_used, dict(self.pool_reserved),
                self.global_reserved)

    def _restore(self, snap: tuple, fleet: list[_Aircraft], buckets: list[_Bucket]) -> None:
        (ac_state, b_state, pool_used, self.global_used, pool_reserved,
         self.global_reserved) = snap
        self.pool_used, self.pool_reserved = dict(pool_used), dict(pool_reserved)
        for a, state in zip(fleet, ac_state):
            a.position, a.free_at, a.flown_min, a.pending_min, a.pending_pool, today, a.fuel_used = state
            a.today = list(today)
        for b, (pax, cargo) in zip(buckets, b_state):
            b.passengers, b.cargo_kg = pax, cargo

    # ---- the model -------------------------------------------------------------

    def _solve(self, day: date, fleet: list[_Aircraft], live: list[_Bucket],
               greedy: Plan, greedy_value: tuple) -> list[_Pick] | None:
        m = cp_model.CpModel()
        turn, charge = self.turnaround, self.charge_service
        cargo_g = [round(b.cargo_kg * 1000) for b in live]
        index = {(b.demand_day, b.base, b.helipad, b.priority): i for i, b in enumerate(live)}

        hints: list[tuple[cp_model.IntVar, int]] = []
        all_vars: list[cp_model.IntVar] = []
        total_fly: list = []
        pool_fly: dict[str, list] = {p: [] for p in self.pool_cap}
        tier_terms: dict[Priority, list] = {t: [] for t in TIERS}
        pax_by_item: dict[int, list] = {i: [] for i in range(len(live))}
        cargo_by_item: dict[int, list] = {i: [] for i in range(len(live))}
        slots_by_ac: dict[str, list[dict]] = {}

        def var(v):
            all_vars.append(v)
            return v

        for ac in fleet:
            max_g = round(ac.max_kg * 1000)      # this helicopter's load limit, in grams
            reach = [(i, base, rt) for i, b in enumerate(live)
                     for base in self.serves.get(b.helipad, [])
                     if base == b.base and base in ac.bases
                     for rt in [self._rt(ac, base, b.helipad)] if rt is not None]
            if not reach:
                continue
            E, L = ac.earliest, ac.latest
            if L <= E:
                continue
            bh = {base: self.cfg.halt_at(ac.id, base) for base in ac.bases}   # halt at base
            fly_of = {(i, base): self._fly(ac, rt, (live[i].helipad,)) for i, base, rt in reach}
            min_rt = min(rt for _, _, rt in reach)
            min_fly = max(1, min(fly_of.values()) + charge)
            n_slots = min((ac.limit_min - ac.flown_min) // min_fly,
                          (L - E + turn) // max(1, min_rt + turn + min(bh.values())))
            if n_slots <= 0:
                continue
            ac_fly = []
            slots: list[dict] = []
            for j in range(n_slots):
                a = var(m.NewBoolVar(f"a_{ac.id}_{j}"))
                x = {(i, base): var(m.NewBoolVar(f"x_{ac.id}_{j}_{i}_{base}"))
                     for i, base, _ in reach}
                m.Add(sum(x.values()) == a)
                if j:
                    m.AddImplication(a, slots[j - 1]["a"])
                at = {base: sum(v for (i, b2), v in x.items() if b2 == base) for base in ac.bases}
                rt_expr = sum(v * rt for (i, base, rt) in reach for v in [x[(i, base)]])
                fly_expr = sum(x[(i, base)] * fly_of[(i, base)] for (i, base, _) in reach)

                # Transit when this slot's base differs from where the aircraft is.
                transit_terms = []
                for alpha in ac.bases:
                    prev = (slots[j - 1]["at"][alpha] if j else int(ac.position == alpha))
                    for beta in ac.bases:
                        # Skip pairs that can never both hold (constant 0 on either side).
                        if alpha == beta or isinstance(at[beta], int) or (
                                isinstance(prev, int) and prev == 0):
                            continue
                        T = self._leg(ac.id, alpha, beta)
                        if T is None:
                            m.Add(prev + at[beta] <= 1)
                            continue
                        mv = var(m.NewBoolVar(f"mv_{ac.id}_{j}_{alpha}_{beta}"))
                        m.Add(mv <= prev)
                        m.Add(mv <= at[beta])
                        m.Add(mv >= prev + at[beta] - 1)
                        transit_terms.append((mv, T, beta))
                transit_expr = sum(mv * T for mv, T, _ in transit_terms)

                s = var(m.NewIntVar(E, L, f"s_{ac.id}_{j}"))
                land = s + transit_expr + rt_expr
                m.Add(land <= L)
                if j:
                    prev_halt = sum(slots[j - 1]["at"][b2] * bh[b2] for b2 in ac.bases)
                    m.Add(s >= slots[j - 1]["land"] + turn + prev_halt).OnlyEnforceIf(a)

                fly = transit_expr + fly_expr + charge * a
                ac_fly.append(fly)
                total_fly.append(fly)
                for (i, base, rt) in reach:
                    pool_fly[self.cfg.pool_of(base)].append(x[(i, base)] * (fly_of[(i, base)] + charge))
                for mv, T, beta in transit_terms:
                    pool_fly[self.cfg.pool_of(beta)].append(mv * T)

                # Load carried in this slot.
                load_terms = []
                p_vars, c_vars = {}, {}
                for i in {i for i, _, _ in reach}:
                    y = sum(v for (k, _), v in x.items() if k == i)
                    b = live[i]
                    p = var(m.NewIntVar(0, min(ac.max_pax, b.passengers), f"p_{ac.id}_{j}_{i}"))
                    c = var(m.NewIntVar(0, min(max_g, cargo_g[i]), f"c_{ac.id}_{j}_{i}"))
                    m.Add(p <= ac.max_pax * y)
                    m.Add(c <= max_g * y)
                    load_terms.append(p * self.pax_g + c)
                    pax_by_item[i].append(p)
                    cargo_by_item[i].append(c)
                    tier_terms[b.priority].append(
                        _age_weight(b.demand_day, day) * (p * self.pax_g + c))
                    p_vars[i], c_vars[i] = p, c
                m.Add(sum(load_terms) <= max_g)
                m.Add(sum(load_terms) >= a)          # no empty sorties

                slots.append({"a": a, "x": x, "at": at, "s": s, "land": land, "p": p_vars,
                              "c": c_vars, "transit": transit_terms, "rt": dict(
                                  ((i, base), rt) for i, base, rt in reach), "fly": fly_of})
            # Flight home after the last used slot, if that slot is away from home.
            for j, slot in enumerate(slots):
                nxt = slots[j + 1]["a"] if j + 1 < len(slots) else 0
                for beta, here in slot["at"].items():
                    if beta == ac.home or isinstance(here, int):
                        continue
                    T = self._back(ac, beta)
                    if T is None:              # cannot get home from beta: never end there
                        m.Add(here <= nxt)
                        continue
                    e = var(m.NewBoolVar(f"home_{ac.id}_{j}_{beta}"))
                    m.Add(e >= here - nxt)
                    m.Add(e <= here)
                    if not isinstance(nxt, int):
                        m.Add(e <= 1 - nxt)
                    m.Add(slot["land"] + turn + bh[beta] + T <= L).OnlyEnforceIf(e)
                    ac_fly.append(e * T)
                    total_fly.append(e * T)
                    pool_fly[self.cfg.pool_of(beta)].append(e * T)
            m.Add(sum(ac_fly) <= ac.limit_min - ac.flown_min)
            slots_by_ac[ac.id] = slots

            # Start from the greedy day plan.
            # Hints follow the greedy day up to its first sortie with several stops.
            mine = sorted((s for s in greedy.sorties if s.aircraft == ac.id), key=lambda s: s.start)
            for j, slot in enumerate(slots):
                srt = mine[j] if j < len(mine) and len(mine[j].drops) == 1 else None
                i = (index.get((srt.demand_day, srt.base, srt.helipad, srt.priority))
                     if srt else None)
                hints.append((slot["a"], int(i is not None)))
                for (k, base), v in slot["x"].items():
                    hints.append((v, int(i is not None and k == i and base == srt.base)))
                for k, p in slot["p"].items():
                    hints.append((p, srt.passengers if i is not None and k == i else 0))
                for k, c in slot["c"].items():
                    hints.append((c, round(srt.cargo_kg * 1000) if i is not None and k == i else 0))
                hints.append((slot["s"], srt.start if i is not None else E))
                if i is None:
                    break

        if not slots_by_ac:
            return None
        # Identical aircraft (same bases, limit, position and hours so far) are
        # interchangeable; order them by sortie count so swapped copies are not searched.
        twins: dict[tuple, list[str]] = {}
        for ac in fleet:
            if slots_by_ac.get(ac.id):
                twins.setdefault((ac.bases, ac.limit_min, ac.position, ac.flown_min,
                                  ac.earliest, ac.latest, ac.max_pax, ac.max_kg,
                                  tuple(ac.halt(p) for p in self.cfg.places_of(ac.id))),
                                 []).append(ac.id)
        for ids in twins.values():
            for first, second in zip(ids, ids[1:]):
                m.Add(sum(s["a"] for s in slots_by_ac[first])
                      >= sum(s["a"] for s in slots_by_ac[second]))
        for i, b in enumerate(live):
            if pax_by_item[i]:
                m.Add(sum(pax_by_item[i]) <= b.passengers)
                m.Add(sum(cargo_by_item[i]) <= cargo_g[i])
        for pool, terms in pool_fly.items():
            if terms:
                m.Add(sum(terms) <= self.pool_cap[pool] - self.pool_used[pool])
        m.Add(sum(total_fly) <= self.global_cap - self.global_used)
        if self.hard_daily:
            m.Add(sum(total_fly) * self.cal.operational_days <= self.global_cap)
        for v, val in hints:
            m.AddHint(v, val)

        solver = cp_model.CpSolver()
        solver.parameters.max_deterministic_time = self.settings.work_limit
        solver.parameters.num_workers = self.settings.workers
        solver.parameters.interleave_search = True
        solver.parameters.random_seed = 0

        def solve() -> bool:
            status = solver.Solve(m)
            if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                return False
            m.ClearHints()
            for v in all_vars:
                m.AddHint(v, solver.Value(v))
            return True

        for n, tier in enumerate(TIERS):
            if not tier_terms[tier]:
                continue
            objective = sum(tier_terms[tier])
            # If greedy already flew every item of this priority, its value is the maximum.
            ceiling = sum(_age_weight(b.demand_day, day) * (b.passengers * self.pax_g + cargo_g[i])
                          for i, b in enumerate(live) if b.priority is tier)
            if greedy_value[n] >= ceiling:
                m.Add(objective >= ceiling)
                continue
            m.Maximize(objective)
            if not solve():
                return None
            m.Add(objective >= round(solver.ObjectiveValue()))
        m.Minimize(sum(total_fly))
        if not solve():
            return None

        picks: list[_Pick] = []
        for ac in fleet:
            for slot in slots_by_ac.get(ac.id, []):
                if not solver.Value(slot["a"]):
                    break
                (i, base) = next(k for k, v in slot["x"].items() if solver.Value(v))
                transit = sum(T for mv, T, _ in slot["transit"] if solver.Value(mv))
                picks.append(_Pick(ac, live[i], base, solver.Value(slot["s"]), transit,
                                   slot["rt"][(i, base)], slot["fly"][(i, base)],
                                   solver.Value(slot["p"][i]), solver.Value(slot["c"][i])))
        return picks


def plan_cpsat(cfg: Config, demand: DemandSet, settings: SolverSettings = SolverSettings(),
               used_min: dict[str, int] | None = None,
               availability: Availability | None = None, closures: Closures | None = None,
               only_day: date | None = None) -> Plan:
    planner = CpSatPlanner(cfg, settings)
    planner.only_day = only_day
    return planner.plan(demand, used_min, availability, closures)
