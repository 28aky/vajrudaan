"""Plan results and an independent checker that re-tests every hard rule on a finished plan.

A sortie leaves a base, flies to one or more places in turn (halting at each) and lands at
a base. A classic sortie picks everything up at its base, sets it down at forward helipads
and lands back at the same base. A From -> To sortie has a `route` of places where loads are
picked up and set down (a load is picked up before it is set down) and may land at another
base of the helicopter. Each drop is one demand item's load, from its pick-up place to its
set-down place. All times are whole minutes after local midnight; durations are minutes.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from vhot.config import Config
from vhot.demand import DemandSet, Priority
from vhot.report import Report

@dataclass(frozen=True)
class DayAvailability:
    """What the Heptr Management Officer entered for one helicopter on one day."""
    hours: float | None = None       # flying hours available (None = full daily limit)
    halt_min: int | None = None      # ground time at every helipad that day (None = per helipad)
    start_min: int | None = None     # flying timings: first take-off, minutes after midnight
    end_min: int | None = None       # last landing back at home (None = the flying day)


# {(day, aircraft id): DayAvailability, or just the hours as a number}. A day or helicopter
# not listed has its full daily flying limit, its halting times and the whole flying day.
Availability = Mapping[tuple[date, str], "DayAvailability | float"]


def _entry(availability: Availability | None, day: date, aircraft: str) -> DayAvailability:
    v = (availability or {}).get((day, aircraft))
    if v is None:
        return DayAvailability()
    return v if isinstance(v, DayAvailability) else DayAvailability(hours=float(v))


@dataclass(frozen=True)
class Closure:
    """A place or a route not available on a day (weather, snow, landslide, security...).
    `to` empty: no helicopter may call at `place` at all; else the route place <-> to is shut.
    `start`/`end` (minutes after midnight) shut it for that part of the day only."""
    place: str
    to: str = ""
    reason: str = ""
    start: int | None = None
    end: int | None = None

    @property
    def whole_day(self) -> bool:
        return self.start is None or self.end is None

    def shuts(self, a: str, b: str) -> bool:
        if not self.to:
            return self.place in (a, b)
        return {a, b} == {self.place, self.to}

    @property
    def label(self) -> str:
        what = self.place if not self.to else f"{self.place} - {self.to}"
        when = "" if self.whole_day else f" {clock(self.start)}-{clock(self.end)}"
        return f"{what} not available{when}{': ' + self.reason if self.reason else ''}"


# {day: closures that day}
Closures = Mapping[date, tuple[Closure, ...]]
CLOSURES_KEY = "_closures"
NO_FLY_KEY = "_no_fly"          # the whole-fleet no-flying days stored with a run's availability


def no_fly_from_json(data: Mapping[str, Any] | None) -> list[date]:
    """The whole-fleet no-flying days stored with a plan run's availability."""
    return [date.fromisoformat(d) for d in (data or {}).get(NO_FLY_KEY, []) or []]


def closures_from_json(data: Mapping[str, Any] | None) -> dict[date, tuple[Closure, ...]]:
    """The closures stored with a plan run's availability ("_closures": [{"place", "to",
    "date_from", "date_to", "reason", "start", "end"}]) -> {day: closures}."""
    out: dict[date, list[Closure]] = defaultdict(list)
    for c in (data or {}).get(CLOSURES_KEY, []) or []:
        d, end = date.fromisoformat(c["date_from"]), date.fromisoformat(c["date_to"])
        while d <= end:
            out[d].append(Closure(c["place"], c.get("to") or "", c.get("reason") or "",
                                  c.get("start"), c.get("end")))
            d = date.fromordinal(d.toordinal() + 1)
    return {d: tuple(v) for d, v in out.items()}


def closed(closures: Closures | None, day: date, a: str, b: str) -> Closure | None:
    """The whole-day closure that shuts flying from a to b on that day, if any."""
    for c in (closures or {}).get(day, ()):
        if c.whole_day and c.shuts(a, b):
            return c
    return None


def place_closed(closures: Closures | None, day: date, place: str) -> Closure | None:
    """A closure of the place itself that day (a whole-day one first)."""
    found = [c for c in (closures or {}).get(day, ()) if not c.to and c.place == place]
    return next((c for c in found if c.whole_day), found[0] if found else None)


def has_windows(closures: Closures | None, day: date) -> bool:
    return any(not c.whole_day for c in (closures or {}).get(day, ()))


def window_clash(closures: Closures | None, day: date, path: list[str],
                 times: list[tuple[int, int]]) -> Closure | None:
    """A part-day closure the flight clashes with. `path` is every place from take-off to
    landing, `times` (arrive, depart) at each (take-off: (t, t), landing: (t, t)). A leg is
    in the air from leaving one place to reaching the next; a closed place may not be
    flown to, from or stayed at during its closed hours."""
    shut = [c for c in (closures or {}).get(day, ()) if not c.whole_day]
    if not shut:
        return None
    for i in range(len(path) - 1):
        a, b, t0, t1 = path[i], path[i + 1], times[i][1], times[i + 1][0]
        for c in shut:
            if a != b and c.shuts(a, b) and t0 < c.end and t1 > c.start:
                return c
    for p, (arr, dep) in zip(path, times):
        for c in shut:
            if not c.to and c.place == p and arr < c.end and dep >= c.start:
                return c
    return None


def expand_path(cfg: Config, aircraft: str, path: list[str], times: list[tuple[int, int]]
                ) -> tuple[list[str], list[tuple[int, int]]]:
    """The path with the places flown over round each disabled route put in (timed evenly
    between the two ends), for the closure checks."""
    out_p, out_t = [path[0]], [times[0]]
    for i in range(1, len(path)):
        via = cfg.leg_via(aircraft, path[i - 1], path[i])
        t0, t1 = times[i - 1][1], times[i][0]
        for k, v in enumerate(via, start=1):
            t = t0 + (t1 - t0) * k // (len(via) + 1)
            out_p.append(v)
            out_t.append((t, t))
        out_p.append(path[i])
        out_t.append(times[i])
    return out_p, out_t


def sortie_path(s: "Sortie") -> tuple[list[str], list[tuple[int, int]]]:
    """A sortie's places from take-off to landing, with (arrive, depart) at each."""
    if s.is_route:
        mid = [(p, a, d) for p, a, d in s.route]
    else:
        first: dict[str, tuple[int, int]] = {}
        for d in s.drops:
            first.setdefault(d.helipad, (d.arrive, d.depart))
        mid = [(p, a, d) for p, (a, d) in first.items()]
    path = [s.base, *(p for p, _, _ in mid), s.land_base]
    times = [(s.takeoff, s.takeoff), *((a, d) for _, a, d in mid), (s.landing, s.landing)]
    return path, times


def availability_from_json(data: Mapping[str, Mapping[str, Any]] | None) -> dict[tuple[date, str], DayAvailability]:
    """{"2026-12-14": {"HEP-1": {"hours": 4, "halt_min": null, "start_min": 540, "end_min": 900}}}
    (stored on a plan run; a bare number is the hours) -> Availability."""
    out: dict[tuple[date, str], DayAvailability] = {}
    for d, per_ac in (data or {}).items():
        if d.startswith("_"):          # e.g. the route closures stored alongside
            continue
        for ac, v in per_ac.items():
            if isinstance(v, Mapping):
                h = v.get("hours")
                m, a, b = (None if v.get(k) is None else int(v[k])
                           for k in ("halt_min", "start_min", "end_min"))
                out[(date.fromisoformat(d), ac)] = DayAvailability(
                    None if h is None else float(h), m, a, b)
            else:
                out[(date.fromisoformat(d), ac)] = DayAvailability(hours=float(v))
    return out


def day_limit_min(full_min: int, availability: Availability | None, day: date, aircraft: str) -> int:
    """Flying minutes a helicopter may fly on a day: its limit, or less if not available."""
    hours = _entry(availability, day, aircraft).hours
    if hours is None:
        return full_min
    return max(0, min(full_min, to_minutes(hours)))


def day_halt_min(availability: Availability | None, day: date, aircraft: str) -> int | None:
    """Halting time set for every helipad that day, or None (each helipad's own)."""
    return _entry(availability, day, aircraft).halt_min


def halt_of(cfg: Config, aircraft: str, day_halt: int | None):
    """helipad -> minutes the aircraft halts there."""
    if day_halt is not None:
        return lambda place: day_halt
    return lambda place: cfg.halt_at(aircraft, place)


def day_window(earliest: int, latest: int, availability: Availability | None, day: date,
               aircraft: str) -> tuple[int, int]:
    """(first take-off, last landing) for the helicopter that day: its flying timings, within
    the flying day."""
    e = _entry(availability, day, aircraft)
    start = earliest if e.start_min is None else max(earliest, e.start_min)
    end = latest if e.end_min is None else min(latest, e.end_min)
    return start, end


def trip_times(leg, base: str, helipads: tuple[str, ...], halt,
               takeoff: int, end: str | None = None,
               ready: Mapping[str, int] | None = None) -> tuple[list[tuple[int, int]], int] | None:
    """(arrive, depart) at each place in order and the landing at `end` (default: back at
    `base`), for a trip base -> places... -> end. `leg(a, b)` gives minutes or None; `halt` is
    minutes at each place, or a function place -> minutes. `ready` holds the helicopter at a
    place until a round trip's load is ready to fly back (place -> earliest departure).
    None if a leg is missing."""
    halt_at = halt if callable(halt) else (lambda h: halt)
    ready = ready or {}
    t, here, stops = takeoff, base, []
    for h in helipads:
        m = leg(here, h)
        if m is None:
            return None
        t += m
        dep = max(t + halt_at(h), ready.get(h, 0))
        stops.append((t, dep))
        t = dep
        here = h
    m = leg(here, base if end is None else end)
    if m is None:
        return None
    return stops, t + m


def to_minutes(hours: float) -> int:
    return round(hours * 60)


def clock(minutes: int) -> str:
    return f"{minutes // 60:02d}{minutes % 60:02d}"


@dataclass(frozen=True)
class Drop:
    """Load set down at one helipad from one demand item."""
    helipad: str
    arrive: int
    depart: int
    passengers: int
    cargo_kg: float
    priority: Priority
    demand_day: date             # day the demand was first due (earlier = carried forward)
    origin: str = ""             # where it was picked up ("" = the sortie's take-off base)
    # Round trips: "out" flies the load there, "back" flies it home again after `halt`
    # minutes at the far end ("" = a one-way load). `ready` (back only) is the earliest
    # minute it may be picked up: the outbound arrival plus the halt.
    trip: str = ""
    halt: int = 0
    ready: int | None = None


def ready_at(s: "Sortie") -> dict[str, int]:
    """Place -> earliest departure on a route, for the round-trip loads picked up there."""
    out: dict[str, int] = {}
    for x in s.drops:
        if x.ready is not None:
            p = x.origin or s.base
            out[p] = max(out.get(p, 0), x.ready)
    return out


Stop = tuple[str, int, int]      # (place, arrive, depart) on a From -> To route


@dataclass(frozen=True)
class Sortie:
    day: date
    aircraft: str
    base: str
    takeoff: int                 # minute of day the sortie leaves `base`
    landing: int                 # minute of day it is back at `base`
    pool: str
    drops: tuple[Drop, ...]      # in flying order; drops at the same helipad share its halt
    transit_from: str | None = None   # base the aircraft repositioned from, if any
    transit_depart: int | None = None
    transit_min: int = 0
    service_min: int = 0         # turnaround plus halt at the base after landing
    flying_min: int = 0          # minutes charged to budgets, including any return flight
    return_to: str | None = None # home base flown back to after the day's last sortie
    return_min: int = 0
    halt_min: int = 0            # minutes on the ground at the helipads, in all
    end_base: str | None = None  # base it lands at, if not `base` (From -> To sorties)
    route: tuple[Stop, ...] = () # From -> To: every place called at, in order
    # Refuelling (endurance): minutes on the ground refuelling at `refuel_at` (where the
    # helicopter was) before this sortie leaves - before any repositioning flight - and, on
    # the day's last sortie, before the flight home.
    refuel_min: int = 0
    refuel_at: str | None = None
    home_refuel_min: int = 0

    @property
    def land_base(self) -> str:
        return self.end_base or self.base

    @property
    def is_route(self) -> bool:
        """A From -> To sortie (its landing base is always set, even if it is `base`)."""
        return self.end_base is not None

    @property
    def helipads(self) -> tuple[str, ...]:
        """Places called at between take-off and landing, in flying order, each once."""
        if self.is_route:
            return tuple(p for p, _, _ in self.route)
        return tuple(dict.fromkeys(d.helipad for d in self.drops))

    @property
    def helipad(self) -> str:
        """The helipad, or the stops in order ("Y6 > Y8"); a From -> To sortie that lands
        elsewhere ends with its landing base."""
        stops = list(self.helipads)
        if self.land_base != self.base:
            stops.append(self.land_base)
        return " > ".join(stops)

    def pickup(self, d: Drop) -> str:
        return d.origin or self.base

    @property
    def passengers(self) -> int:
        return sum(d.passengers for d in self.drops)

    @property
    def cargo_kg(self) -> float:
        return sum(d.cargo_kg for d in self.drops)

    @property
    def priority(self) -> Priority:
        """The highest priority on board."""
        return min((d.priority for d in self.drops), key=lambda p: p is not Priority.I)

    @property
    def demand_day(self) -> date:
        return min(d.demand_day for d in self.drops)

    @property
    def halts_min(self) -> int:
        """Minutes on the ground at the helipads (each helipad once)."""
        if self.is_route:
            return sum(dep - arr for _, arr, dep in self.route)
        at: dict[str, int] = {}
        for d in self.drops:
            at.setdefault(d.helipad, d.depart - d.arrive)
        return sum(at.values())

    @property
    def air_min(self) -> int:
        """Minutes airborne between take-off and landing (halts excluded)."""
        return self.landing - self.takeoff - self.halts_min

    @property
    def start(self) -> int:
        """When the aircraft is first committed: transit departure or take-off."""
        return self.transit_depart if self.transit_depart is not None else self.takeoff

    @property
    def busy_from(self) -> int:
        """When the aircraft is first tied up by this sortie: refuelling, or its start."""
        return self.start - self.refuel_min

    @property
    def return_depart(self) -> int | None:
        return (self.landing + self.service_min + self.home_refuel_min
                if self.return_to is not None else None)

    @property
    def end(self) -> int:
        """When the aircraft is last airborne for this sortie: landing, or back home."""
        return (self.landing + self.service_min + self.home_refuel_min + self.return_min
                if self.return_to else self.landing)

    @property
    def free_at(self) -> int:
        return self.end if self.return_to else self.landing + self.service_min


@dataclass(frozen=True)
class Unmet:
    demand_day: date
    base: str
    helipad: str
    priority: Priority
    passengers: int
    cargo_kg: float
    reason: str
    origin: str = ""              # pick-up place if not the base
    trip: str = ""                # "round": a round trip not flown; "back": its return not flown
    halt: int = 0                 # the round trip's halt, minutes


@dataclass
class Plan:
    sorties: list[Sortie] = field(default_factory=list)
    unmet: list[Unmet] = field(default_factory=list)
    carried_forward: int = 0      # number of demand items moved to a later day at least once
    stats: dict[str, int] = field(default_factory=dict)   # engine counters, e.g. solver days

    def flying_min(self, pool: str | None = None) -> int:
        return sum(s.flying_min for s in self.sorties if pool is None or s.pool == pool)

    @property
    def passengers(self) -> int:
        return sum(s.passengers for s in self.sorties)

    @property
    def cargo_kg(self) -> float:
        return sum(s.cargo_kg for s in self.sorties)

    def by_day(self) -> dict[date, list[Sortie]]:
        out: dict[date, list[Sortie]] = defaultdict(list)
        for s in sorted(self.sorties, key=lambda s: (s.day, s.start, s.aircraft)):
            out[s.day].append(s)
        return dict(out)


def verify_plan(plan: Plan, cfg: Config, demand: DemandSet | None = None,
                used_min: dict[str, int] | None = None,
                availability: Availability | None = None,
                closures: Closures | None = None) -> Report:
    """Re-check a plan against every hard rule. An empty error list means the plan is valid.
    `used_min` is flying minutes per pool already committed before this plan."""
    r = Report()
    used_min = used_min or {}
    rules, d = cfg.rules, cfg.rules.decisions
    pax_kg = d.passenger_equivalent_kg.value
    day_start = rules.earliest_takeoff.hour * 60 + rules.earliest_takeoff.minute
    day_end = d.latest_landing.value.hour * 60 + d.latest_landing.value.minute
    service = to_minutes(rules.service_time_h) if d.service_time_delays_next_departure.value else 0
    halt_flies = d.halt_counts_as_flying_hours.value
    aircraft = {a.id: a for a in cfg.fleet.aircraft}
    served = {(x.base, x.helipad) for x in cfg.routes}
    cal = cfg.calendar

    for s in plan.sorties:
        where = f"{s.day} {s.aircraft} {s.base}-{s.helipad} {clock(s.takeoff)}"
        ac = aircraft.get(s.aircraft)
        if ac is None or s.base not in ac.bases:
            r.error("WRONG_BASE", "aircraft does not serve this base", where)
        if not s.drops:
            r.error("EMPTY_SORTIE", "sortie has no stops", where)
            continue
        path, times = expand_path(cfg, s.aircraft, *sortie_path(s))
        for a, b in zip(path, path[1:]):
            if a != b and (c := closed(closures, s.day, a, b)) is not None:
                r.error("ROUTE_CLOSED", f"flies {a} -> {b}: {c.label}", where)
        if (c := window_clash(closures, s.day, path, times)) is not None:
            r.error("ROUTE_CLOSED", f"flies during the closed hours: {c.label}", where)
        if s.is_route:
            if ac is not None:
                _check_route(s, ac, cfg, availability, pax_kg, r, where)
        else:
            _check_classic(s, ac, cfg, availability, pax_kg, served, r, where)
        earliest, latest = day_window(day_start, day_end, availability, s.day, s.aircraft)
        if s.busy_from < earliest or s.end > latest:
            r.error("OUTSIDE_DAY", f"outside {clock(earliest)}-{clock(latest)}", where)
        if not cal.is_operational(s.day):
            r.error("DOWN_DAY", "sortie on a no-flying day", where)
        if s.passengers <= 0 and s.cargo_kg <= 0:
            r.error("EMPTY_SORTIE", "sortie carries nothing", where)
        if s.transit_from is not None:
            leg = cfg.leg_min(s.aircraft, s.transit_from, s.base) if ac else None
            if leg is None or s.transit_min != leg or s.transit_depart is None \
                    or s.transit_depart + leg > s.takeoff:
                r.error("BAD_TRANSIT", f"transit from {s.transit_from} is inconsistent", where)
        land = s.land_base
        if ac is not None and land not in ac.bases:
            r.error("WRONG_BASE", f"lands at {land}, not a base of {ac.id}", where)
        base_halt = cfg.halt_at(s.aircraft, land) if ac is not None else 0
        if s.service_min != service + base_halt:
            r.error("BAD_SERVICE", f"turnaround {s.service_min} min, should be {service} "
                    f"+ {base_halt} min halt at {land}", where)
        if s.return_to is not None:
            leg = cfg.leg_min(s.aircraft, land, s.return_to) if ac else None
            if ac is None or s.return_to != ac.home or land == ac.home or s.return_min != leg:
                r.error("BAD_RETURN", f"return from {land} to {s.return_to} is inconsistent", where)
        elif s.return_min:
            r.error("BAD_RETURN", "return minutes without a return base", where)
        expected = s.transit_min + s.air_min + s.return_min + (
            to_minutes(rules.service_time_h) if d.service_time_counts_as_flying_hours.value else 0) + (
            s.halts_min if halt_flies else 0)
        if s.flying_min != expected:
            r.error("BAD_HOURS", f"charged {s.flying_min} min, expected {expected}", where)
        if s.pool != cfg.pool_of(s.base):
            r.error("WRONG_POOL", f"charged to {s.pool}, base belongs to {cfg.pool_of(s.base)}", where)
        if s.demand_day > s.day:
            r.error("EARLY_DELIVERY", "demand flown before its day", where)
        if any(x.passengers < 0 or x.cargo_kg < 0 or (x.passengers <= 0 and x.cargo_kg <= 0)
               for x in s.drops):
            r.error("EMPTY_DROP", "a stop sets down nothing", where)

    # Per aircraft per day: starts and ends at its home base, no overlap, position
    # continuity, daily limit.
    per_ac: dict[tuple[str, date], list[Sortie]] = defaultdict(list)
    for s in plan.sorties:
        per_ac[(s.aircraft, s.day)].append(s)
    for (ac_id, day), items in sorted(per_ac.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if ac_id not in aircraft:
            continue
        items.sort(key=lambda s: s.start)
        where = f"{day} {ac_id}"
        home = aircraft[ac_id].home
        position = home
        for prev, nxt in zip(items, items[1:]):
            if nxt.busy_from < prev.free_at:
                r.error("OVERLAP", f"{clock(nxt.busy_from)} starts before {clock(prev.free_at)}", where)
            if prev.return_to is not None:
                r.error("RETURN_NOT_LAST", "flies again after returning home", where)
        for s in items:
            at = s.transit_from if s.transit_from is not None else s.base
            if at != position:
                r.error("TELEPORT", f"leaves {at} but aircraft is at {position}", where)
            position = s.return_to or s.land_base
        if position != home:
            r.error("NOT_HOME", f"ends the day at {position}, not at home base {home}", where)
        from vhot.fuel import fuel_problems
        for code, message in fuel_problems(cfg, ac_id, items):
            r.error(code, message, where)
        flown = sum(s.flying_min for s in items)
        full = to_minutes(next(a for a in cfg.fleet.aircraft if a.id == ac_id).daily_flying_limit_h)
        limit = day_limit_min(full, availability, day, ac_id)
        if flown > limit:
            r.error("DAILY_LIMIT", f"{flown} min flown, limit {limit}", where)

    # Budgets
    for p in cfg.budgets.pools:
        used = plan.flying_min(p.id) + used_min.get(p.id, 0)
        if used > cfg.pool_ceiling_min(p.id):
            r.error("POOL_EXCEEDED", f"{used / 60:.2f} h > {cfg.pool_ceiling_min(p.id) / 60:g} h", p.id)
    total = plan.flying_min() + sum(used_min.values())
    if total > to_minutes(cfg.budgets.global_ceiling_h):
        r.error("GLOBAL_EXCEEDED", f"{total / 60:.2f} h > {cfg.budgets.global_ceiling_h} h")
    if d.daily_fleet_allowance_mode.value.value == "hard":
        per_day: dict[date, int] = defaultdict(int)
        for s in plan.sorties:
            per_day[s.day] += s.flying_min
        cap_total = to_minutes(cfg.budgets.global_ceiling_h)
        for day, used in per_day.items():
            if used * cal.operational_days > cap_total:
                r.error("DAILY_ALLOWANCE", f"{used} min flown by the fleet", str(day))

    # Every passenger and kilogram is either flown or reported unmet.
    _check_round_trips(plan, r)

    # Every passenger and kilogram is either flown or reported unmet.
    if demand is not None:
        # keyed by (day, picked up at, set down at, priority, trip leg, round-trip halt); a
        # round trip is asked for twice: there ("out") and back ("back", the other way)
        Key = tuple[date, str, str, Priority, str, int]
        want: dict[Key, list[float]] = defaultdict(lambda: [0, 0.0])

        def add(into, key, pax, kg):
            into[key][0] += pax
            into[key][1] += kg

        for rec in demand.records:
            if rec.round_halt is None:
                add(want, (rec.day, rec.pickup, rec.helipad, rec.priority, "", 0),
                    rec.passengers, rec.cargo_kg)
            else:
                h = rec.round_halt
                add(want, (rec.day, rec.pickup, rec.helipad, rec.priority, "out", h),
                    rec.passengers, rec.cargo_kg)
                add(want, (rec.day, rec.helipad, rec.pickup, rec.priority, "back", h),
                    rec.passengers, rec.cargo_kg)
        got: dict[Key, list[float]] = defaultdict(lambda: [0, 0.0])
        for s in plan.sorties:
            for x in s.drops:
                add(got, (x.demand_day, s.pickup(x), x.helipad, x.priority, x.trip,
                          x.halt if x.trip else 0), x.passengers, x.cargo_kg)
        for u in plan.unmet:
            here = u.origin or u.base
            if u.trip == "round":        # neither way flown
                add(got, (u.demand_day, here, u.helipad, u.priority, "out", u.halt),
                    u.passengers, u.cargo_kg)
                add(got, (u.demand_day, u.helipad, here, u.priority, "back", u.halt),
                    u.passengers, u.cargo_kg)
            else:
                add(got, (u.demand_day, here, u.helipad, u.priority, u.trip,
                          u.halt if u.trip else 0), u.passengers, u.cargo_kg)
        for key in set(want) | set(got):
            w, g = want[key], got[key]
            if w[0] != g[0] or abs(w[1] - g[1]) > 1e-6:
                leg = {"out": " round trip", "back": " round trip back"}.get(key[4], "")
                r.error("DEMAND_MISMATCH",
                        f"asked {w[0]} pax/{w[1]:g} kg, flown+unmet {g[0]} pax/{g[1]:g} kg",
                        f"{key[0]} {key[1]}-{key[2]} Priority {key[3].value}{leg}")
    return r


def pickup_time(s: Sortie, x: Drop) -> int:
    """When the sortie leaves the place where load `x` was picked up."""
    o = x.origin or s.base
    if o == s.base:
        return s.takeoff
    return next((d for p, _, d in s.route if p == o), s.takeoff)


def _check_round_trips(plan: Plan, r: Report) -> None:
    """Every round trip's load flown out comes back the same day, and never before it has
    stayed its halt at the far end (each load in order: first there, first back)."""
    outs: dict[tuple, list[tuple[int, int, float]]] = defaultdict(list)
    backs: dict[tuple, list[tuple[int, int, float]]] = defaultdict(list)
    for s in plan.sorties:
        for x in s.drops:
            if x.trip == "out":
                key = (s.day, x.demand_day, s.pickup(x), x.helipad, x.priority, x.halt)
                outs[key].append((x.arrive + x.halt, x.passengers, x.cargo_kg))
            elif x.trip == "back":
                key = (s.day, x.demand_day, x.helipad, s.pickup(x), x.priority, x.halt)
                backs[key].append((pickup_time(s, x), x.passengers, x.cargo_kg))
    for key in set(outs) | set(backs):
        day, _, a, b, prio, h = key
        where = f"{day} {a}-{b} round trip Priority {prio.value}"
        o, k = sorted(outs.get(key, [])), sorted(backs.get(key, []))
        if sum(p for _, p, _ in o) != sum(p for _, p, _ in k) \
                or abs(sum(c for *_, c in o) - sum(c for *_, c in k)) > 1e-6:
            r.error("ROUND_TRIP", f"flown out {sum(p for _, p, _ in o)} pax/"
                    f"{sum(c for *_, c in o):g} kg, back {sum(p for _, p, _ in k)} pax/"
                    f"{sum(c for *_, c in k):g} kg the same day", where)
            continue
        for t, _, _ in k:
            ready_p = sum(p for rt, p, _ in o if rt <= t)
            ready_c = sum(c for rt, _, c in o if rt <= t)
            gone_p = sum(p for bt, p, _ in k if bt <= t)
            gone_c = sum(c for bt, _, c in k if bt <= t)
            if gone_p > ready_p or gone_c > ready_c + 1e-6:
                r.error("ROUND_TRIP", f"flies back from {b} at {clock(t)} before the {h} min "
                        "halt there is over", where)
                break


def _check_classic(s: Sortie, ac, cfg: Config, availability, pax_kg: float,
                   served: set[tuple[str, str]], r: Report, where: str) -> None:
    """Base -> helipads -> the same base, everything picked up at the base."""
    stops = s.helipads
    missing = [h for h in stops if (s.base, h) not in served]
    if missing:
        r.error("NO_ROUTE", f"{s.base} does not serve {', '.join(missing)}", where)
    seq = [x.helipad for x in s.drops]
    if [h for i, h in enumerate(seq) if i == 0 or h != seq[i - 1]] != list(stops):
        r.error("REVISIT", "a helipad is visited twice in one sortie", where)
    if any(x.origin not in ("", s.base) for x in s.drops):
        r.error("BAD_PICKUP", "a sortie without a route picks up only at its base and lands "
                "back there", where)
    if any(x.trip for x in s.drops):
        r.error("ROUND_TRIP", "a round trip's load is flown only on a From -> To route", where)
    if ac is None:
        return
    halt = halt_of(cfg, ac.id, day_halt_min(availability, s.day, ac.id))
    wrong = [f"{x.helipad} {x.depart - x.arrive} min (set {halt(x.helipad)})"
             for x in s.drops if x.depart - x.arrive != halt(x.helipad)]
    if wrong:
        r.error("BAD_HALT", f"halting time differs: {', '.join(dict.fromkeys(wrong))}", where)
    elif s.halt_min != s.halts_min:
        r.error("BAD_HALT", f"halts {s.halt_min} min in all, the stops add up to "
                f"{s.halts_min} min", where)
    times = trip_times(lambda a, b: cfg.leg_min(ac.id, a, b), s.base, stops, halt, s.takeoff)
    if times is None:
        r.error("NO_ROUTE", f"{ac.id} has no flight time for a leg of this sortie", where)
    else:
        at, landing = times
        by_pad = dict(zip(stops, at))
        if landing != s.landing or any((x.arrive, x.depart) != by_pad[x.helipad] for x in s.drops):
            r.error("WRONG_DURATION", f"times do not match {ac.id}'s flight times "
                    f"(lands {clock(s.landing)}, should be {clock(landing)})", where)
    if s.passengers > cfg.max_passengers(s.aircraft) \
            or s.passengers * pax_kg + s.cargo_kg > cfg.payload_kg(s.aircraft) + 1e-9:
        r.error("OVER_CAPACITY", f"{s.passengers} pax + {s.cargo_kg:g} kg is more than "
                f"{s.aircraft} carries ({cfg.payload_kg(s.aircraft):g} kg)", where)


def route_positions(s: Sortie, x: Drop) -> tuple[int | None, int | None]:
    """Where on a route a load is picked up and set down: -1 is the take-off base, 0.. the
    places in order, len(route) the landing base. None if it is not on the route."""
    places = s.helipads
    o = x.origin or s.base
    i = -1 if o == s.base else (places.index(o) if o in places else None)
    if i is None:
        return None, None
    later = [k for k in range(i + 1, len(places)) if places[k] == x.helipad]
    j = later[0] if later else (len(places) if x.helipad == s.land_base else None)
    return i, j


def on_board(s: Sortie, pax_kg: float) -> list[tuple[int, float]]:
    """(passengers, kg incl. passengers) on board on each leg of a route: leg k flies into
    place k (the last leg into the landing base)."""
    legs = [[0, 0.0] for _ in range(len(s.helipads) + 1)]
    for x in s.drops:
        i, j = route_positions(s, x)
        if i is None or j is None:
            continue
        for k in range(i + 1, j + 1):
            legs[k][0] += x.passengers
            legs[k][1] += x.passengers * pax_kg + x.cargo_kg
    return [(p, kg) for p, kg in legs]


def _check_route(s: Sortie, ac, cfg: Config, availability, pax_kg: float, r: Report,
                 where: str) -> None:
    """From -> To: pick-ups before set-downs, the load on board within capacity on every
    leg, the stops within the limit and the times from the helicopter's flight times."""
    places = s.helipads
    if len(set(places)) != len(places):
        r.error("REVISIT", "a place is called at twice in one sortie", where)
    limit = cfg.rules.max_stops_per_sortie
    if len(places) > limit:
        r.error("TOO_MANY_STOPS", f"{len(places)} stops, at most {limit}", where)
    outside = [p for p in places if p not in cfg.places_of(ac.id)]
    if outside:
        r.error("NO_ROUTE", f"{ac.id} does not fly to {', '.join(outside)}", where)
    halt = halt_of(cfg, ac.id, day_halt_min(availability, s.day, ac.id))
    ready = ready_at(s)
    wrong = [f"{p} {dep - arr} min (set {halt(p)})" for p, arr, dep in s.route
             if dep != max(arr + halt(p), ready.get(p, 0))]
    if wrong:
        r.error("BAD_HALT", f"halting time differs: {', '.join(wrong)}", where)
    elif s.halt_min != s.halts_min:
        r.error("BAD_HALT", f"halts {s.halt_min} min in all, the stops add up to "
                f"{s.halts_min} min", where)
    if ready.get(s.base, -1) > s.takeoff:
        r.error("ROUND_TRIP", f"takes off from {s.base} at {clock(s.takeoff)} with a round trip's "
                f"load ready only at {clock(ready[s.base])}", where)
    times = trip_times(lambda a, b: cfg.leg_min(ac.id, a, b), s.base, places, halt, s.takeoff,
                       end=s.land_base, ready=ready)
    if times is None:
        r.error("NO_ROUTE", f"{ac.id} has no flight time for a leg of this sortie", where)
    else:
        at, landing = times
        if landing != s.landing or [(a, d) for _, a, d in s.route] != list(at):
            r.error("WRONG_DURATION", f"times do not match {ac.id}'s flight times "
                    f"(lands {clock(s.landing)}, should be {clock(landing)})", where)
    for x in s.drops:
        i, j = route_positions(s, x)
        if i is None:
            r.error("BAD_PICKUP", f"{x.origin} is not on the route", where)
        elif j is None:
            r.error("BAD_DROP", f"{x.helipad} is not on the route after {x.origin or s.base}", where)
        else:
            want = (s.landing, s.landing) if j == len(places) else s.route[j][1:]
            if (x.arrive, x.depart) != tuple(want):
                r.error("WRONG_DURATION", f"set-down time at {x.helipad} does not match the route",
                        where)
    over = [k for k, (p, kg) in enumerate(on_board(s, pax_kg))
            if p > cfg.max_passengers(ac.id) or kg > cfg.payload_kg(ac.id) + 1e-9]
    if over:
        to = [*places, s.land_base][over[0]]
        p, kg = on_board(s, pax_kg)[over[0]]
        r.error("OVER_CAPACITY", f"{p} pax / {kg:g} kg on board flying to {to}, more than "
                f"{ac.id} carries ({cfg.payload_kg(ac.id):g} kg)", where)


SORTIE_COLUMNS = ("day", "aircraft", "base", "helipad", "transit_from", "transit_depart",
                  "takeoff", "landing", "return_to", "home_by", "passengers", "cargo_kg",
                  "priority", "demand_day", "flying_h", "pool")


def write_sorties_csv(plan: Plan, path) -> None:
    import csv

    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(SORTIE_COLUMNS)
        for day, items in plan.by_day().items():
            for s in items:
                w.writerow([day.isoformat(), s.aircraft, s.base, s.helipad, s.transit_from or "",
                            clock(s.transit_depart) if s.transit_depart is not None else "",
                            clock(s.takeoff), clock(s.landing), s.return_to or "",
                            clock(s.end) if s.return_to else "", s.passengers, f"{s.cargo_kg:g}",
                            s.priority.value, s.demand_day.isoformat(),
                            f"{s.flying_min / 60:.2f}", s.pool])
