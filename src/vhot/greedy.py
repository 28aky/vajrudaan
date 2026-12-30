"""Greedy sortie planner.

Each day, repeatedly pick the best feasible move until none is left. A move is either a
new sortie (base -> helipad -> base) or one more stop on a sortie the helicopter already
flies that day (base -> helipad -> next helipad -> ... -> base): a load for a helipad
already on the route costs no extra flying, and a new helipad goes in the cheapest place
(only when its whole remaining load fits, as a part load would still need its own sortie).
"Best" is, in order:

1. higher priority (Priority I, then Priority II);
2. older demand (carried-forward demand before new demand, so distant helipads are not
   starved day after day);
3. higher score = passenger-equivalents carried / minutes the move adds;
4. earlier landing, then aircraft id and base, so results are repeatable.

Flight times are each helicopter's own (Config.leg_min). It halts at each helipad for that
helicopter's halting time there, and after each landing at a base for its halting time at
that base (on top of the turnaround). The halts make a sortie longer, so a helipad with a
long halt scores lower: the score compares load with the minutes a move takes, halts
included. Every aircraft starts the day at its home base no earlier than its flying timings
allow and must be back there by the end of them (within the flying day): while it is away, the flight home is held in
reserve against the day window, its daily limit and the budgets, and it is added to its
last sortie at the end of the day. Feasibility covers the day window, per-aircraft
timelines (turnaround and repositioning between bases), daily aircraft limits, budget
pools, the global ceiling and, if set to hard, the daily fleet allowance.

From -> To loads (picked up at a forward post, or taken to a base) are planned the same
way: a new sortie from where the helicopter is (to the pick-up place, on to the set-down
place, landing at the nearest of its bases), or the load is fitted into a sortie it already
flies that day, picked up and set down in the cheapest places on its route. The load on
board stays within capacity on every leg, a sortie calls at most at the stop limit, and the
helicopter still ends the day at its home base. A load that starts at a base and goes to a
post that base serves is planned the classic way.

Round trips (From -> To, a halt there, then back To -> From the same day) are From -> To
loads both ways. The way there is planned like any From -> To load, sharing sorties with
other loads. Once it is set down, its way back becomes a load ready at the set-down time plus
the halt: it is picked up by the best move from then on - a sortie still at or passing that
place (the helicopter holds there until the load is ready, if that is cheapest) or a sortie
of its own flown just in time - so the halt can be used for other flying. A move is made only
if every round trip's way back can still be flown that day after it (checked by planning the
ways back at once, then undoing that), so no load is left at the far end.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import date
from itertools import groupby
from typing import Callable

from vhot.config import Config
from vhot.demand import DemandSet, Priority
from vhot.models import EfficiencyNumerator, UnmetDemandPolicy
from vhot.plan import (Availability, Closures, Drop, Plan, Sortie, Unmet, _check_round_trips,
                       closed, day_halt_min, day_limit_min, day_window, halt_of, has_windows,
                       place_closed, ready_at, route_positions, sortie_path, to_minutes,
                       trip_times, window_clash, expand_path)
from vhot.report import Report

PRIORITY_RANK = {Priority.I: 0, Priority.II: 1}


NO_RANK = 10**9


def _group_key(b: _Bucket) -> tuple[int, int, date]:
    # Manual plans: demand the DIV_AQ put first (rank 1, 2, ...) leads, before priority.
    return b.rank, PRIORITY_RANK[b.priority], b.demand_day


@dataclass
class _Bucket:
    demand_day: date
    base: str
    helipad: str
    priority: Priority
    passengers: int
    cargo_kg: float
    carried: bool = False
    origin: str = ""              # From -> To: the pick-up place ("" = classic, at `base`)
    rank: int = NO_RANK           # Manual plans: the DIV_AQ's order (1 = first)
    round_halt: int | None = None # a round trip's way there: minutes at `helipad` before back
    back_of: tuple[int, str] | None = None   # a round trip's way back: (sortie that set it
    halt: int = 0                 # down, the place) and its halt there

    @property
    def empty(self) -> bool:
        return self.passengers <= 0 and self.cargo_kg <= 1e-9


@dataclass
class _Aircraft:
    id: str
    bases: tuple[str, ...]
    limit_min: int
    home: str
    position: str = ""
    free_at: int = 0
    flown_min: int = 0
    pending_min: int = 0          # flight home still owed today (0 when at home)
    pending_pool: str = ""
    halt: Callable[[str], int] = lambda place: 0   # minutes halted at a helipad today
    earliest: int = 0             # its flying timings today: first take-off ...
    latest: int = 24 * 60         # ... and last landing at home
    today: list[int] = field(default_factory=list)   # its sorties today (indexes in plan)
    max_pax: int = 4              # its load carrying capacity: passengers ...
    max_kg: float = 400.0         # ... and kg (passengers at the unit weight + cargo)
    endurance: int | None = None  # minutes on one full tank (None: no limit)
    fuel_used: int = 0            # airborne minutes since the last refuel today

    def __post_init__(self) -> None:
        self.position = self.position or self.home


@dataclass(frozen=True)
class _Candidate:
    key: tuple
    bucket: _Bucket
    aircraft: _Aircraft
    base: str
    takeoff: int
    landing: int
    transit_min: int
    flying_min: int               # new sortie: its flying; extension: the flying it adds
    passengers: int
    cargo_kg: float
    stops: tuple[str, ...] = ()   # helipads in order
    times: tuple[tuple[int, int], ...] = ()   # (arrive, depart) per stop
    extend: int | None = None     # index of the sortie that gets this stop
    delta: int = 0                # minutes the extension makes the sortie longer
    route: bool = False           # a From -> To move: `stops` is the whole route
    end: str = ""                 # ... landing at this base
    refuel: int = 0               # minutes refuelling where the aircraft is, before it leaves
    fuel_after: int | None = None # airborne minutes since the last refuel once it has landed


class GreedyPlanner:
    def __init__(self, cfg: Config, first: dict[tuple, int] | None = None) -> None:
        self.cfg = cfg
        # Manual plans: {(day, base, pick-up place, post, priority): rank}, planned first in
        # rank order (each before any unranked demand); the rest follows the usual ranking.
        self.first = first or {}
        self.closures: Closures = {}
        self.today: date | None = None
        rules, d = cfg.rules, cfg.rules.decisions
        self.cal = cfg.calendar
        self.earliest = rules.earliest_takeoff.hour * 60 + rules.earliest_takeoff.minute
        self.latest = d.latest_landing.value.hour * 60 + d.latest_landing.value.minute
        self.service_min = to_minutes(rules.service_time_h)
        self.turnaround = self.service_min if d.service_time_delays_next_departure.value else 0
        self.charge_service = self.service_min if d.service_time_counts_as_flying_hours.value else 0
        self.halt_flies = bool(d.halt_counts_as_flying_hours.value)
        self.hard_daily = d.daily_fleet_allowance_mode.value.value == "hard"
        self.full_capacity = d.efficiency_numerator.value is EfficiencyNumerator.FULL_CAPACITY
        self.carry = d.unmet_demand_policy.value is UnmetDemandPolicy.CARRY_FORWARD
        self.pax_kg = d.passenger_equivalent_kg.value
        self.serves: dict[str, list[str]] = {}       # helipad -> bases with a route to it
        for r in cfg.routes:
            self.serves.setdefault(r.helipad, []).append(r.base)
        self.pool_cap = {p.id: cfg.pool_ceiling_min(p.id) for p in cfg.budgets.pools}
        self.global_cap = to_minutes(cfg.budgets.global_ceiling_h)
        self.max_stops = rules.max_stops_per_sortie

    # ---- flight times ---------------------------------------------------------

    def _leg(self, ac_id: str, a: str, b: str) -> int | None:
        # A route or place the Heptr Management Officer marked not available that day.
        if self.closures and a != b:
            hops = [a, *self.cfg.leg_via(ac_id, a, b), b]
            if any(closed(self.closures, self.today, x, y) is not None for x, y in zip(hops, hops[1:])):
                return None
        return self.cfg.leg_min(ac_id, a, b)

    def _waits(self) -> list[int]:
        """Take-off times to try for a new sortie: as soon as possible, and (on a day with a
        part-day closure) just after each closure ends."""
        ends = sorted({c.end for c in self.closures.get(self.today, ()) if not c.whole_day}) \
            if self.closures else []
        return [0, *ends]

    def _open(self, c: _Candidate, plan: Plan) -> bool:
        """False if the move flies along or into a place or route during hours it is closed
        that day (part-day closures), including later sorties it would make later."""
        if not has_windows(self.closures, self.today):
            return True
        path, times = expand_path(self.cfg, c.aircraft.id, [c.base, *c.stops, c.end or c.base],
                                  [(c.takeoff, c.takeoff), *c.times, (c.landing, c.landing)])
        if window_clash(self.closures, self.today, path, times) is not None:
            return False
        if c.extend is not None and c.delta:
            ac = c.aircraft
            for k in ac.today[ac.today.index(c.extend) + 1:]:
                p, t = expand_path(self.cfg, ac.id, *sortie_path(shift_sortie(plan.sorties[k], c.delta)))
                if window_clash(self.closures, self.today, p, t) is not None:
                    return False
        return True

    def _times(self, ac: _Aircraft, base: str, stops: tuple[str, ...], takeoff: int):
        return trip_times(lambda a, b: self._leg(ac.id, a, b), base, stops, ac.halt, takeoff)

    def _rt(self, ac: _Aircraft, base: str, helipad: str) -> int | None:
        """Minutes from take-off to landing for base -> helipad -> base, halt included."""
        t = self._times(ac, base, (helipad,), 0)
        return None if t is None else t[1]

    def _fly(self, ac: _Aircraft, duration: int, stops: tuple[str, ...]) -> int:
        """Flying minutes charged for a trip of `duration` minutes halting at `stops`."""
        return duration - (0 if self.halt_flies else sum(ac.halt(h) for h in stops))

    def _turn(self, ac: _Aircraft, base: str) -> int:
        """Minutes on the ground at `base` after landing: turnaround plus its halt there."""
        return self.turnaround + self.cfg.halt_at(ac.id, base)

    # ---- endurance and refuelling ------------------------------------------------

    def _refuel_before(self, ac: _Aircraft, burn: int) -> int | None:
        """Minutes to refuel where the aircraft is before flying `burn` airborne minutes:
        0 if the tank holds, the station's refuel time if it must refuel, None if it cannot
        (no station here, or more than a full tank)."""
        if ac.endurance is None:
            return 0
        if burn > ac.endurance:
            return None
        if ac.fuel_used + burn <= ac.endurance:
            return 0
        return self.cfg.refuel_min(ac.position)

    def _home_refuel(self, ac: _Aircraft, used: int, land: str, back: int) -> int | None:
        """Minutes to refuel at `land` before the flight home (`back` minutes) with `used`
        airborne minutes since the last refuel: 0, the refuel time, or None if impossible."""
        if ac.endurance is None or not back or used + back <= ac.endurance:
            return 0
        if back > ac.endurance:
            return None
        return self.cfg.refuel_min(land)

    def _fuel_today(self, ac: _Aircraft, plan: Plan, k: int, extra_air: int) -> int | None:
        """Airborne minutes since the last refuel at the end of the aircraft's sorties today
        if sortie `k` flies `extra_air` more minutes (refuels stay where they are); None if
        the tank would run dry on the way."""
        used = 0
        for i in ac.today:
            s = plan.sorties[i]
            if s.refuel_min:
                used = 0
            used += s.transit_min + s.air_min + (extra_air if i == k else 0)
            if used > ac.endurance:
                return None
        return used

    def _extension_fuel(self, ac: _Aircraft, plan: Plan, k: int, extra_air: int,
                        land: str) -> tuple[int, int] | None:
        """For a longer sortie `k`: (fuel used after the last sortie, minutes to refuel before
        the flight home), or None if the extension breaks the endurance."""
        if ac.endurance is None:
            return ac.fuel_used, 0
        used = self._fuel_today(ac, plan, k, extra_air)
        if used is None:
            return None
        home = self._home_refuel(ac, used, land, ac.pending_min)
        return None if home is None else (used, home)

    # ---- public ---------------------------------------------------------------

    def plan(self, demand: DemandSet, used_min: dict[str, int] | None = None,
             availability: Availability | None = None, closures: Closures | None = None) -> Plan:
        """Plan the demand. `used_min` is flying minutes already committed per budget pool;
        `availability` is the hours (and halting time) set for each helicopter on a day;
        `closures` the places and routes not available on a day."""
        self.closures = closures or {}
        plan = Plan()
        fleet = [_Aircraft(a.id, a.bases, to_minutes(a.daily_flying_limit_h), a.home,
                           max_pax=self.cfg.max_passengers(a.id),
                           max_kg=self.cfg.payload_kg(a.id),
                           endurance=self.cfg.endurance_min(a.id))
                 for a in self.cfg.fleet.aircraft]
        full = {ac.id: ac.limit_min for ac in fleet}
        used_min = used_min or {}
        self.pool_used = {p: int(used_min.get(p, 0)) for p in self.pool_cap}
        self.global_used = sum(self.pool_used.values())
        self.pool_reserved = {p: 0 for p in self.pool_cap}   # owed flights home, today
        self.global_reserved = 0
        incoming = demand.by_day()
        open_buckets: list[_Bucket] = []
        last_day = self.cal.end

        only = getattr(self, "only_day", None)   # a one-day plan: fly that day only
        for day in self.cal.dates():
            if only is not None and day > only:
                break
            self.today = day
            for rec in incoming.get(day, []):
                open_buckets.append(self._bucket(rec))
            if only is not None and day < only:
                # demand still waiting from earlier days: carried to the plan's day, where
                # it goes before that day's own demand (older demand first)
                for b in open_buckets:
                    if not b.carried:
                        b.carried = True
                        plan.carried_forward += 1
                continue
            if self.cal.is_operational(day):
                for ac in fleet:
                    ac.earliest, ac.latest = day_window(self.earliest, self.latest,
                                                        availability, day, ac.id)
                    ac.free_at, ac.flown_min, ac.position = ac.earliest, 0, ac.home
                    ac.fuel_used = 0          # a full tank at the start of every day
                    ac.limit_min = day_limit_min(full[ac.id], availability, day, ac.id)
                    if ac.latest <= ac.earliest:
                        ac.limit_min = 0
                    ac.halt = halt_of(self.cfg, ac.id, day_halt_min(availability, day, ac.id))
                    ac.today = []
                self._plan_day(day, fleet, open_buckets, plan)
                self._return_home(day, fleet, plan)
                # A round trip's way back is flown the same day (each move keeps it possible).
                for b in open_buckets:
                    if b.back_of is not None and not b.empty:
                        plan.unmet.append(self._unmet(b, "way back not flown that day"))
                open_buckets = [b for b in open_buckets if not b.empty and b.back_of is None]

            if open_buckets and (not self.carry or day == last_day or day == only):
                for b in open_buckets:
                    plan.unmet.append(self._unmet(b, self._reason(b, day, fleet)))
                open_buckets = []
            for b in open_buckets:
                if not b.carried:
                    b.carried = True
                    plan.carried_forward += 1
        return plan

    # ---- one day --------------------------------------------------------------

    def _plan_day(self, day: date, fleet: list[_Aircraft], buckets: list[_Bucket],
                  plan: Plan) -> None:
        self._plan, self._buckets = plan, buckets
        # Round trips today: every move is checked to leave each way back flyable.
        round_trips = any(b.round_halt is not None or b.back_of is not None
                          for b in buckets if not b.empty)
        day_used = 0
        banned: set[tuple] = set()
        while True:
            best = self._best(fleet, buckets, plan, day_used, banned)
            if best is None:
                return
            if round_trips and best.bucket.back_of is not None and best.extend is None:
                # A way back flown on its own sortie waits for the halt to end: fly other loads
                # first if the way back can still leave as planned after them.
                best = self._filler(day, buckets, plan, day_used, best, banned) or best
            if round_trips and not self._keeps_ways_back(day, fleet, buckets, plan, day_used, best):
                banned.add(_sig(best))
                continue
            banned.clear()
            day_used += best.flying_min
            self._do(day, best, plan)

    def _best(self, fleet: list[_Aircraft], buckets: list[_Bucket], plan: Plan, day_used: int,
              banned: set[tuple], only_back: bool = False) -> _Candidate | None:
        """The best feasible move (none of `banned`); with only_back, round trips' ways back
        only."""
        # Priority and demand day lead the ranking key, so the first group (in that order)
        # with any feasible move holds the best one; later groups are skipped.
        live = sorted((b for b in buckets if not b.empty and (not only_back or b.back_of)),
                      key=_group_key)
        best: _Candidate | None = None

        def consider(c: _Candidate | None) -> None:
            nonlocal best
            if c is not None and (best is None or c.key < best.key) and _sig(c) not in banned \
                    and self._open(c, plan):
                best = c

        for _, group in groupby(live, key=_group_key):
            for b in group:
                if b.origin:
                    for ac in fleet:
                        if self._pd_ok(ac, b):
                            for c in (*(self._pd_candidate(b, ac, day_used, w) for w in self._waits()),
                                      *self._pd_extensions(b, ac, plan, day_used)):
                                consider(c)
                    continue
                for base in self.serves.get(b.helipad, []):
                    if base != b.base:
                        continue
                    for ac in fleet:
                        if base not in ac.bases:
                            continue
                        for c in (*(self._candidate(b, ac, base, day_used, w) for w in self._waits()),
                                  *self._extensions(b, ac, plan, day_used),
                                  *self._pd_extensions(b, ac, plan, day_used, True)):
                            consider(c)
            if best is not None:
                break
        return best

    def _do(self, day: date, c: _Candidate, plan: Plan) -> None:
        if c.route:
            (self._apply_route if c.extend is None else self._apply_route_extension)(day, c, plan)
        elif c.extend is None:
            self._apply(day, c, plan)
        else:
            self._apply_extension(c, plan)

    # ---- round trips: every way back stays flyable ----------------------------------

    def _keeps_ways_back(self, day: date, fleet: list[_Aircraft], buckets: list[_Bucket],
                         plan: Plan, day_used: int, move: _Candidate) -> bool:
        """True if, after `move`, every round trip's way back can still be flown today and no
        way back leaves before its halt is over. Tried on the real state, then undone."""
        saved = self._save(fleet, buckets, plan)
        try:
            self._do(day, move, plan)
            used = day_used + move.flying_min
            while any(b.back_of is not None and not b.empty for b in buckets):
                c = self._best(fleet, buckets, plan, used, set(), only_back=True)
                if c is None:
                    return False
                used += c.flying_min
                self._do(day, c, plan)
            r = Report()
            _check_round_trips(Plan(sorties=[s for s in plan.sorties if s.day == day]), r)
            return r.ok
        finally:
            self._load_saved(saved, fleet, buckets, plan)

    def _filler(self, day: date, buckets: list[_Bucket], plan: Plan, day_used: int,
                back: _Candidate, banned: set[tuple]) -> _Candidate | None:
        """The best other move for the helicopter of way back `back` that leaves `back`
        landing no later than now (it fills the halt), or None."""
        ac = back.aircraft
        others = [b for b in buckets if b.back_of is None and not b.empty]
        if not others:
            return None
        move = self._best([ac], others, plan, day_used, banned)
        if move is None:
            return None
        fleet = [ac]
        saved = self._save(fleet, buckets, plan)
        try:
            self._do(day, move, plan)
            again = self._best(fleet, [back.bucket], plan, day_used + move.flying_min, set())
            return move if again is not None and again.landing <= back.landing else None
        finally:
            self._load_saved(saved, fleet, buckets, plan)

    def _save(self, fleet: list[_Aircraft], buckets: list[_Bucket], plan: Plan) -> tuple:
        return (list(plan.sorties), len(plan.unmet), list(buckets),
                [(b.passengers, b.cargo_kg) for b in buckets],
                [(dict(vars(ac)), list(ac.today)) for ac in fleet],
                dict(self.pool_used), self.global_used, dict(self.pool_reserved),
                self.global_reserved)

    def _load_saved(self, saved: tuple, fleet: list[_Aircraft], buckets: list[_Bucket],
                    plan: Plan) -> None:
        sorties, n_unmet, kept, loads, acs, pool_used, global_used, pool_res, global_res = saved
        plan.sorties[:] = sorties
        del plan.unmet[n_unmet:]
        buckets[:] = kept
        for b, (p, c) in zip(kept, loads):
            b.passengers, b.cargo_kg = p, c
        for ac, (state, today) in zip(fleet, acs):
            vars(ac).update(state)
            ac.today = today
        self.pool_used, self.global_used = pool_used, global_used
        self.pool_reserved, self.global_reserved = pool_res, global_res

    def _load(self, b: _Bucket, pax_room: int, kg_room: float) -> tuple[int, float]:
        pax = max(0, min(b.passengers, pax_room, math.floor(kg_room / self.pax_kg + 1e-9)))
        cargo = max(0.0, min(b.cargo_kg, kg_room - pax * self.pax_kg))
        return pax, cargo

    def _affordable(self, ac: _Aircraft, pool: str, flying: int, back: int, day_used: int) -> bool:
        """Spending `flying` now and owing `back` home instead of the aircraft's current debt."""
        owed = self.global_reserved - ac.pending_min + back
        owed_pool = (self.pool_reserved[pool] + back
                     - (ac.pending_min if ac.pending_pool == pool else 0))
        return not (ac.flown_min + flying + back > ac.limit_min
                    or self.pool_used[pool] + owed_pool + flying > self.pool_cap[pool]
                    or self.global_used + owed + flying > self.global_cap
                    or (self.hard_daily
                        and (day_used + owed + flying) * self.cal.operational_days > self.global_cap))

    def _candidate(self, b: _Bucket, ac: _Aircraft, base: str,
                   day_used: int, wait: int = 0) -> _Candidate | None:
        transit = 0 if ac.position == base else self._leg(ac.id, ac.position, base)
        if transit is None:
            return None
        back = self._back(ac, base)
        if back is None:
            return None
        probe = self._times(ac, base, (b.helipad,), 0)
        if probe is None:
            return None
        air = transit + probe[1] - sum(d - a for a, d in probe[0])
        refuel = self._refuel_before(ac, air)
        if refuel is None:
            return None
        used = (0 if refuel else ac.fuel_used) + air
        home_refuel = self._home_refuel(ac, used, base, back)
        if home_refuel is None:
            return None
        takeoff = max(max(ac.free_at, ac.earliest) + refuel + transit, wait)
        times = self._times(ac, base, (b.helipad,), takeoff)
        if times is None:
            return None
        stop_times, landing = times
        if (landing + self._turn(ac, base) + home_refuel + back if back else landing) > ac.latest:
            return None
        flying = transit + self._fly(ac, landing - takeoff, (b.helipad,)) + self.charge_service
        if not self._affordable(ac, self.cfg.pool_of(base), flying, back, day_used):
            return None
        pax, cargo = self._load(b, ac.max_pax, ac.max_kg)
        if pax <= 0 and cargo <= 1e-9:
            return None
        carried = ac.max_pax if self.full_capacity else pax + cargo / self.pax_kg
        # minutes the move takes, halts at the helipad and the base included
        score = carried / (refuel + transit + (landing - takeoff) + self.service_min
                           + self.cfg.halt_at(ac.id, base))
        key = (PRIORITY_RANK[b.priority], b.demand_day, -score, landing, ac.id, base)
        return _Candidate(key, b, ac, base, takeoff, landing, transit, flying, pax, cargo,
                          (b.helipad,), tuple(stop_times), refuel=refuel, fuel_after=used)

    def _extensions(self, b: _Bucket, ac: _Aircraft, plan: Plan, day_used: int) -> list[_Candidate]:
        """One more stop on each of the aircraft's sorties today from the demand's base."""
        out: list[_Candidate] = []
        last = plan.sorties[ac.today[-1]] if ac.today else None
        for k in ac.today:
            s = plan.sorties[k]
            if s.base != b.base or s.return_to is not None or s.is_route:
                continue
            pax, cargo = self._load(b, ac.max_pax - s.passengers,
                                    ac.max_kg - s.passengers * self.pax_kg - s.cargo_kg)
            if pax <= 0 and cargo <= 1e-9:
                continue
            stops = s.helipads
            if b.helipad in stops:
                options = [stops]
            elif pax < b.passengers or cargo < b.cargo_kg - 1e-9:
                # Part of a load would still need its own sortie: the detour saves nothing.
                continue
            else:
                options = [stops[:i] + (b.helipad,) + stops[i:] for i in range(len(stops) + 1)]
            best = None
            for seq in options:
                t = self._times(ac, s.base, seq, s.takeoff)
                if t is not None and (best is None or t[1] < best[1][1]):
                    best = (seq, t)
            if best is None:
                continue
            seq, (stop_times, landing) = best
            delta = landing - s.landing
            extra = self._fly(ac, landing - s.takeoff, seq) - self._fly(
                ac, s.landing - s.takeoff, stops)
            extra_air = (landing - s.takeoff - sum(d - a for a, d in stop_times)) - s.air_min
            fuel = self._extension_fuel(ac, plan, k, extra_air, last.land_base)
            if fuel is None:
                continue
            # Later sorties of the aircraft move `delta` minutes later.
            end = last.landing + delta + ((self._turn(ac, last.land_base) + fuel[1] + ac.pending_min)
                                          if ac.pending_min else 0)
            if end > ac.latest:
                continue
            if not self._affordable(ac, s.pool, extra, ac.pending_min, day_used):
                continue
            carried = ac.max_pax if self.full_capacity else pax + cargo / self.pax_kg
            score = carried / max(delta, 1)
            key = (PRIORITY_RANK[b.priority], b.demand_day, -score, landing, ac.id, s.base)
            out.append(_Candidate(key, b, ac, s.base, s.takeoff, landing, 0, extra, pax, cargo,
                                  seq, tuple(stop_times), k, delta, fuel_after=fuel[0]))
        return out

    def _apply(self, day: date, c: _Candidate, plan: Plan) -> None:
        ac, b = c.aircraft, c.bucket
        moved = ac.position != c.base
        (arrive, depart), = c.times
        plan.sorties.append(Sortie(
            day=day, aircraft=ac.id, base=c.base, takeoff=c.takeoff, landing=c.landing,
            pool=self.cfg.pool_of(c.base),
            drops=(Drop(b.helipad, arrive, depart, c.passengers, c.cargo_kg, b.priority,
                        b.demand_day),),
            transit_from=ac.position if moved else None,
            transit_depart=c.takeoff - c.transit_min if moved else None,
            transit_min=c.transit_min, service_min=self._turn(ac, c.base),
            flying_min=c.flying_min, halt_min=depart - arrive,
            refuel_min=c.refuel, refuel_at=ac.position if c.refuel else None,
        ))
        ac.today.append(len(plan.sorties) - 1)
        self._burn(ac, c)
        ac.position = c.base
        ac.free_at = c.landing + self._turn(ac, c.base)
        self._spend(ac, self.cfg.pool_of(c.base), c.flying_min)
        self._owe(ac, self._back(ac, c.base) or 0, self.cfg.pool_of(c.base))
        b.passengers -= c.passengers
        b.cargo_kg = max(0.0, b.cargo_kg - c.cargo_kg)

    def _apply_extension(self, c: _Candidate, plan: Plan) -> None:
        ac, b = c.aircraft, c.bucket
        s = plan.sorties[c.extend]
        loads = [*s.drops, Drop(b.helipad, 0, 0, c.passengers, c.cargo_kg, b.priority, b.demand_day)]
        plan.sorties[c.extend] = replace(s, landing=c.landing, flying_min=s.flying_min + c.flying_min,
                                         drops=retime_drops(c.stops, c.times, loads),
                                         halt_min=sum(d - a for a, d in c.times))
        if c.delta:
            for k in ac.today[ac.today.index(c.extend) + 1:]:
                plan.sorties[k] = shift_sortie(plan.sorties[k], c.delta)
            ac.free_at += c.delta
        self._burn(ac, c)
        self._spend(ac, s.pool, c.flying_min)
        b.passengers -= c.passengers
        b.cargo_kg = max(0.0, b.cargo_kg - c.cargo_kg)

    def _burn(self, ac: _Aircraft, c: _Candidate) -> None:
        """Track the aircraft's fuel after a move (refuel first if the move needs it)."""
        if c.fuel_after is not None:
            ac.fuel_used = c.fuel_after
        elif c.extend is None:
            # A move made without fuel bookkeeping (solver picks): count its airborne time.
            air = c.transit_min + (c.landing - c.takeoff) - sum(d - a for a, d in c.times)
            ac.fuel_used = (0 if c.refuel else ac.fuel_used) + air

    def _spend(self, ac: _Aircraft, pool: str, minutes: int) -> None:
        ac.flown_min += minutes
        self.pool_used[pool] += minutes
        self.global_used += minutes

    # ---- From -> To loads -----------------------------------------------------------

    def _bucket(self, rec) -> _Bucket:
        """A demand record as a bucket: classic if it starts at a base that serves its post."""
        pickup = rec.pickup
        rank = self.first.get((rec.day, rec.base, pickup, rec.helipad, rec.priority.value), NO_RANK)
        if rec.round_halt is not None:          # a round trip is always planned as a route
            return _Bucket(rec.day, rec.base, rec.helipad, rec.priority, rec.passengers,
                           rec.cargo_kg, origin=pickup, rank=rank, round_halt=rec.round_halt)
        if pickup in self.cfg.base_ids and pickup in self.serves.get(rec.helipad, []):
            return _Bucket(rec.day, pickup, rec.helipad, rec.priority, rec.passengers, rec.cargo_kg,
                           rank=rank)
        return _Bucket(rec.day, rec.base, rec.helipad, rec.priority, rec.passengers, rec.cargo_kg,
                       origin=pickup, rank=rank)

    def _release(self, b: _Bucket) -> int | None:
        """A round trip's way back: the earliest minute it may be picked up (the set-down
        there, as planned now, plus the halt). None for any other load."""
        if b.back_of is None:
            return None
        k, place = b.back_of
        s = self._plan.sorties[k]
        arrive = next((a for p, a, _ in s.route if p == place),
                      s.landing if place == s.land_base else s.landing)
        return arrive + b.halt

    def _drop(self, b: _Bucket, pax: int, cargo: float, origin: str) -> Drop:
        """The load as set down: a round trip's way there or back is marked as such."""
        if b.round_halt is not None:
            return Drop(b.helipad, 0, 0, pax, cargo, b.priority, b.demand_day, origin=origin,
                        trip="out", halt=b.round_halt)
        if b.back_of is not None:
            return Drop(b.helipad, 0, 0, pax, cargo, b.priority, b.demand_day, origin=origin,
                        trip="back", halt=b.halt, ready=self._release(b))
        return Drop(b.helipad, 0, 0, pax, cargo, b.priority, b.demand_day, origin=origin)

    def _way_back(self, b: _Bucket, pax: int, cargo: float, k: int) -> None:
        """A round trip's way there was flown on sortie `k`: its way back is now to fly."""
        if b.round_halt is None:
            return
        self._buckets.append(_Bucket(b.demand_day, b.base, b.origin, b.priority, pax, cargo,
                                     carried=True, origin=b.helipad, rank=b.rank,
                                     back_of=(k, b.helipad), halt=b.round_halt))

    def _pd_ok(self, ac: _Aircraft, b: _Bucket) -> bool:
        places = self.cfg.places_of(ac.id)
        return b.origin in places and b.helipad in places \
            and self._leg(ac.id, b.origin, b.helipad) is not None

    def _end_base(self, ac: _Aircraft, last: str) -> str | None:
        """The base to land at after `last`: the nearest of the helicopter's bases (where it is
        now, then home, on a tie)."""
        options = [(m, e != ac.position, e != ac.home, e) for e in ac.bases
                   for m in [self._leg(ac.id, last, e)] if m is not None]
        return min(options)[3] if options else None

    def _pd_candidate(self, b: _Bucket, ac: _Aircraft, day_used: int,
                      wait: int = 0) -> _Candidate | None:
        """A new sortie for a From -> To load: from where the helicopter is, via the pick-up
        place, to the set-down place, landing at a base."""
        start = ac.position
        places = [] if b.origin == start else [b.origin]
        if b.helipad in ac.bases:
            end = b.helipad
        else:
            places.append(b.helipad)
            end = self._end_base(ac, b.helipad)
            if end is None:
                return None
        probe = trip_times(lambda x, y: self._leg(ac.id, x, y), start, tuple(places), ac.halt, 0,
                           end=end)
        if probe is None:
            return None
        air = probe[1] - sum(d - a for a, d in probe[0])
        refuel = self._refuel_before(ac, air)
        if refuel is None:
            return None
        used = (0 if refuel else ac.fuel_used) + air
        takeoff = max(max(ac.free_at, ac.earliest) + refuel, wait)
        release = self._release(b)
        if release is not None:
            # A round trip's way back: take off just in time to pick it up when it is ready.
            takeoff = max(takeoff, release if b.origin == start else release - probe[0][0][1])
        t = trip_times(lambda x, y: self._leg(ac.id, x, y), start, tuple(places), ac.halt, takeoff,
                       end=end)
        if t is None:
            return None
        stop_times, landing = t
        back = self._back(ac, end)
        if back is None:
            return None
        home_refuel = self._home_refuel(ac, used, end, back)
        if home_refuel is None or (landing + self._turn(ac, end) + home_refuel + back
                                   if back else landing) > ac.latest:
            return None
        flying = self._fly(ac, landing - takeoff, tuple(places)) + self.charge_service
        if not self._affordable(ac, self.cfg.pool_of(start), flying, back, day_used):
            return None
        pax, cargo = self._load(b, ac.max_pax, ac.max_kg)
        if pax <= 0 and cargo <= 1e-9:
            return None
        carried = ac.max_pax if self.full_capacity else pax + cargo / self.pax_kg
        score = carried / (refuel + landing - takeoff + self._turn(ac, end))
        key = (PRIORITY_RANK[b.priority], b.demand_day, -score, landing, ac.id, start)
        return _Candidate(key, b, ac, start, takeoff, landing, 0, flying, pax, cargo,
                          tuple(places), tuple(stop_times), route=True, end=end,
                          refuel=refuel, fuel_after=used)

    def _pd_extensions(self, b: _Bucket, ac: _Aircraft, plan: Plan, day_used: int,
                       route_only: bool = False) -> list[_Candidate]:
        """The load picked up and set down on a sortie the helicopter already flies today."""
        out: list[_Candidate] = []
        last = plan.sorties[ac.today[-1]] if ac.today else None
        origin = b.origin or b.base
        leg = lambda x, y: self._leg(ac.id, x, y)
        release = self._release(b)
        for k in ac.today:
            s = plan.sorties[k]
            if s.return_to is not None or (route_only and not s.is_route):
                continue
            start, end, places = s.base, s.land_base, list(s.helipads)
            if release is not None and origin == start and release > s.takeoff:
                continue              # it leaves before the way back is ready
            ready = ready_at(s)
            if release is not None:
                ready[origin] = max(ready.get(origin, 0), release)
            best = None
            for seq, i, j in _insertions(places, start, end, origin, b.helipad):
                if len(seq) > self.max_stops:
                    continue
                probe = replace(s, end_base=end, route=tuple((p, 0, 0) for p in seq))
                board = [[0, 0.0] for _ in range(len(seq) + 1)]
                for x in s.drops:
                    xi, xj = route_positions(probe, x)
                    if xi is None or xj is None:
                        break
                    for n in range(xi + 1, xj + 1):
                        board[n][0] += x.passengers
                        board[n][1] += x.passengers * self.pax_kg + x.cargo_kg
                else:
                    room_p = min(ac.max_pax - board[n][0] for n in range(i + 1, j + 1))
                    room_kg = min(ac.max_kg - board[n][1] for n in range(i + 1, j + 1))
                    pax, cargo = self._load(b, room_p, room_kg)
                    if pax <= 0 and cargo <= 1e-9:
                        continue
                    if len(seq) > len(places) and (pax < b.passengers or cargo < b.cargo_kg - 1e-9):
                        continue          # a part load would still need its own sortie
                    t = trip_times(leg, start, tuple(seq), ac.halt, s.takeoff, end=end,
                                   ready=ready)
                    if t is not None and (best is None or t[1] < best[1][1]):
                        best = (seq, t, pax, cargo)
            if best is None:
                continue
            seq, (stop_times, landing), pax, cargo = best
            delta = landing - s.landing
            ground = 0 if self.halt_flies else sum(d - a for a, d in stop_times)
            extra = (landing - s.takeoff - ground) - (
                s.landing - s.takeoff - (0 if self.halt_flies else s.halts_min))
            probe_s = replace(s, end_base=end, route=tuple((p, a, d) for p, (a, d) in zip(seq, stop_times)),
                              landing=landing)
            extra_air = probe_s.air_min - s.air_min
            fuel = self._extension_fuel(ac, plan, k, extra_air, last.land_base if k != ac.today[-1] else end)
            if fuel is None:
                continue
            finish = last.landing + delta + ((self._turn(ac, last.land_base) + fuel[1] + ac.pending_min)
                                             if ac.pending_min else 0)
            if finish > ac.latest or not self._affordable(ac, s.pool, extra, ac.pending_min, day_used):
                continue
            carried = ac.max_pax if self.full_capacity else pax + cargo / self.pax_kg
            score = carried / max(delta, 1)
            key = (PRIORITY_RANK[b.priority], b.demand_day, -score, landing, ac.id, s.base)
            out.append(_Candidate(key, b, ac, s.base, s.takeoff, landing, 0, extra, pax, cargo,
                                  tuple(seq), tuple(stop_times), k, delta, route=True, end=end,
                                  fuel_after=fuel[0]))
        return out

    def _apply_route(self, day: date, c: _Candidate, plan: Plan) -> None:
        ac, b = c.aircraft, c.bucket
        route = tuple((p, a, d) for p, (a, d) in zip(c.stops, c.times))
        drop = self._drop(b, c.passengers, c.cargo_kg, "" if b.origin == c.base else b.origin)
        s = Sortie(day=day, aircraft=ac.id, base=c.base, takeoff=c.takeoff, landing=c.landing,
                   pool=self.cfg.pool_of(c.base), drops=(drop,), service_min=self._turn(ac, c.end),
                   flying_min=c.flying_min, halt_min=sum(d - a for _, a, d in route),
                   end_base=c.end, route=route,
                   refuel_min=c.refuel, refuel_at=ac.position if c.refuel else None)
        plan.sorties.append(replace(s, drops=_route_drops(s)))
        ac.today.append(len(plan.sorties) - 1)
        self._burn(ac, c)
        ac.position = c.end
        ac.free_at = c.landing + self._turn(ac, c.end)
        self._spend(ac, self.cfg.pool_of(c.base), c.flying_min)
        self._owe(ac, self._back(ac, c.end) or 0, self.cfg.pool_of(c.base))
        b.passengers -= c.passengers
        b.cargo_kg = max(0.0, b.cargo_kg - c.cargo_kg)
        self._way_back(b, c.passengers, c.cargo_kg, len(plan.sorties) - 1)

    def _apply_route_extension(self, day: date, c: _Candidate, plan: Plan) -> None:
        ac, b = c.aircraft, c.bucket
        s = plan.sorties[c.extend]
        origin = b.origin or b.base
        route = tuple((p, a, d) for p, (a, d) in zip(c.stops, c.times))
        new = self._drop(b, c.passengers, c.cargo_kg, "" if origin == s.base else origin)
        s2 = replace(s, end_base=c.end, route=route, landing=c.landing, drops=(*s.drops, new),
                     flying_min=s.flying_min + c.flying_min, halt_min=sum(d - a for _, a, d in route))
        plan.sorties[c.extend] = replace(s2, drops=_route_drops(s2))
        if c.delta:
            for k in ac.today[ac.today.index(c.extend) + 1:]:
                plan.sorties[k] = shift_sortie(plan.sorties[k], c.delta)
            ac.free_at += c.delta
        self._burn(ac, c)
        self._spend(ac, s.pool, c.flying_min)
        b.passengers -= c.passengers
        b.cargo_kg = max(0.0, b.cargo_kg - c.cargo_kg)
        self._way_back(b, c.passengers, c.cargo_kg, c.extend)

    # ---- flying home ------------------------------------------------------------

    def _back(self, ac: _Aircraft, base: str) -> int | None:
        """Minutes from `base` to the aircraft's home base (None if it cannot fly there)."""
        return 0 if base == ac.home else self._leg(ac.id, base, ac.home)

    def _owe(self, ac: _Aircraft, minutes: int, pool: str) -> None:
        if ac.pending_min:
            self.pool_reserved[ac.pending_pool] -= ac.pending_min
            self.global_reserved -= ac.pending_min
        ac.pending_min, ac.pending_pool = minutes, pool if minutes else ""
        if minutes:
            self.pool_reserved[pool] += minutes
            self.global_reserved += minutes

    def _return_home(self, day: date, fleet: list[_Aircraft], plan: Plan) -> None:
        """Add each away aircraft's flight home to its last sortie of the day."""
        for ac in fleet:
            if ac.position == ac.home:
                continue
            i = max(k for k, s in enumerate(plan.sorties) if s.aircraft == ac.id and s.day == day)
            last, back, pool = plan.sorties[i], ac.pending_min, ac.pending_pool
            refuel = self._home_refuel(ac, ac.fuel_used, last.land_base, back) or 0
            plan.sorties[i] = replace(last, return_to=ac.home, return_min=back,
                                      flying_min=last.flying_min + back, home_refuel_min=refuel)
            ac.fuel_used = (0 if refuel else ac.fuel_used) + back
            self._owe(ac, 0, "")
            self.pool_used[pool] += back
            self.global_used += back
            ac.flown_min += back
            ac.position = ac.home

    # ---- unmet demand ---------------------------------------------------------

    def _unmet(self, b: _Bucket, reason: str) -> Unmet:
        if b.round_halt is not None:
            return Unmet(b.demand_day, b.base, b.helipad, b.priority, b.passengers, b.cargo_kg,
                         reason, b.origin, trip="round", halt=b.round_halt)
        if b.back_of is not None:
            return Unmet(b.demand_day, b.base, b.helipad, b.priority, b.passengers, b.cargo_kg,
                         reason, b.origin, trip="back", halt=b.halt)
        return Unmet(b.demand_day, b.base, b.helipad, b.priority, b.passengers, b.cargo_kg, reason,
                     b.origin)

    def _reason(self, b: _Bucket, day: date, fleet: list[_Aircraft]) -> str:
        if not self.cal.is_operational(day):
            return "no-flying day"
        for place in (b.origin or b.base, b.helipad):
            if (c := place_closed(self.closures, day, place)) is not None:
                return c.label
        if b.origin:
            if not any(self._pd_ok(ac, b) for ac in fleet):
                return "no route"
            return "no aircraft time left that day"
        trips = [self._fly(ac, rt, (b.helipad,)) + self.charge_service for ac in fleet
                 if b.base in ac.bases and b.base in self.serves.get(b.helipad, [])
                 for rt in [self._rt(ac, b.base, b.helipad)] if rt is not None]
        if not trips:
            return "no route"
        shortest = min(trips)
        if self.global_used + shortest > self.global_cap:
            return "global budget exhausted"
        pool = self.cfg.pool_of(b.base)
        if self.pool_used[pool] + shortest > self.pool_cap[pool]:
            return "budget pool exhausted"
        return "no aircraft time left that day"


def _sig(c: _Candidate) -> tuple:
    """Identifies a move (to set aside one that would strand a round trip)."""
    return (id(c.bucket), c.aircraft.id, c.base, c.takeoff, c.landing, c.extend, c.stops,
            c.end, c.route)


def _insertions(places: list[str], start: str, end: str, o: str, d: str):
    """Every way to call at `o` (pick up) and then `d` (set down) on a route: (new places,
    pick-up position, set-down position), -1 the take-off base, len the landing base."""
    if o == start:
        picks = [(places, -1)]
    elif o in places:
        picks = [(places, places.index(o))]
    else:
        picks = [(places[:i] + [o] + places[i:], i) for i in range(len(places) + 1)]
    for seq, i in picks:
        later = [k for k in range(i + 1, len(seq)) if seq[k] == d]
        if later:
            yield seq, i, later[0]
        elif d == end:
            yield seq, i, len(seq)
        elif d not in seq:
            for j in range(i + 1, len(seq) + 1):
                yield seq[:j] + [d] + seq[j:], i, j


def _route_drops(s: Sortie) -> tuple[Drop, ...]:
    """The sortie's drops timed at their set-down place on its route, in flying order."""
    timed = []
    for x in s.drops:
        i, j = route_positions(s, x)
        a, d = (s.landing, s.landing) if j == len(s.route) else s.route[j][1:]
        timed.append((j, replace(x, arrive=a, depart=d)))
    return tuple(x for _, x in sorted(timed, key=lambda t: t[0]))


def retime_drops(stops: tuple[str, ...], times, loads) -> tuple[Drop, ...]:
    """The loads in flying order, each with its helipad's (arrive, depart) times."""
    at = dict(zip(stops, times))
    return tuple(replace(x, arrive=at[x.helipad][0], depart=at[x.helipad][1])
                 for h in stops for x in loads if x.helipad == h)


def shift_sortie(s: Sortie, delta: int) -> Sortie:
    """The same sortie `delta` minutes later."""
    return replace(
        s, takeoff=s.takeoff + delta, landing=s.landing + delta,
        transit_depart=None if s.transit_depart is None else s.transit_depart + delta,
        drops=tuple(replace(x, arrive=x.arrive + delta, depart=x.depart + delta,
                            ready=None if x.ready is None else x.ready + delta) for x in s.drops),
        route=tuple((p, a + delta, d + delta) for p, a, d in s.route))


def plan_greedy(cfg: Config, demand: DemandSet, used_min: dict[str, int] | None = None,
                availability: Availability | None = None,
                first: dict[tuple, int] | None = None, closures: Closures | None = None,
                only_day: date | None = None) -> Plan:
    planner = GreedyPlanner(cfg, first)
    planner.only_day = only_day
    return planner.plan(demand, used_min, availability, closures)
