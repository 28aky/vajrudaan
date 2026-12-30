"""Load the settings folder and check that the files agree with each other."""

from __future__ import annotations

import csv
import math
from collections import Counter
import heapq
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from vhot.calendar import PlanningCalendar
from vhot.models import (Aircraft, Budgets, Endurance, Fleet, Halt, Leg, Payload, RefuelStation,
                          Route, Rules, Unit)
from vhot.report import Report

FLEET_FILE = "fleet.yaml"
BUDGETS_FILE = "budgets.yaml"
RULES_FILE = "rules.yaml"
ROUTES_FILE = "routes.csv"
ROUTE_COLUMNS = ("base", "helipad", "round_trip_h", "verified", "source")
# Optional: each helicopter's own flying time between two places (either way). Where a
# helicopter has no leg of its own, base-helipad legs are half the route's round trip and
# base-base legs are the transit time; helipad-helipad legs exist only here.
LEGS_FILE = "legs.csv"
LEG_COLUMNS = ("aircraft", "from", "to", "time_h", "verified", "source", "back_h", "enabled")
# Optional: each helicopter's halting time (minutes on the ground) at each helipad and base.
# A helipad not listed uses the helicopter's `halt_min` from fleet.yaml; a base not listed, 0.
HALTS_FILE = "halts.csv"
HALT_COLUMNS = ("aircraft", "place", "halt_min")
# Optional: each helicopter's load carrying capacity in kg, set by the Heptr Management
# Officer. A helicopter not listed carries rules.yaml capacity.max_payload_kg.
CAPACITY_FILE = "capacity.csv"
CAPACITY_COLUMNS = ("aircraft", "payload_kg")
# Optional: each helicopter's endurance (flying hours on one full tank) and the refuelling
# stations with their refuel time, set by the Heptr Management Officer. A helicopter not in
# endurance.csv has no endurance limit.
ENDURANCE_FILE = "endurance.csv"
ENDURANCE_COLUMNS = ("aircraft", "endurance_h")
REFUEL_FILE = "refuel.csv"
REFUEL_COLUMNS = ("place", "refuel_min")


@dataclass(frozen=True)
class Config:
    fleet: Fleet
    budgets: Budgets
    rules: Rules
    routes: tuple[Route, ...]
    legs: tuple[Leg, ...] = ()
    halts: tuple[Halt, ...] = ()
    payloads: tuple[Payload, ...] = ()
    endurances: tuple[Endurance, ...] = ()
    refuels: tuple[RefuelStation, ...] = ()

    def with_no_flying(self, days: Iterable[date]) -> Config:
        """These settings with the season's no-flying days (whole fleet) set: the planners and
        the plan checker then fly nothing on them."""
        period = self.rules.planning_period
        keep = tuple(sorted({d for d in days if period.start <= d <= period.end}))
        if keep == period.non_operational_dates:
            return self
        rules = self.rules.model_copy(update={
            "planning_period": period.model_copy(update={"non_operational_dates": keep})})
        return replace(self, rules=rules)

    @property
    def calendar(self) -> PlanningCalendar:
        return PlanningCalendar.from_period(self.rules.planning_period)

    @property
    def base_ids(self) -> list[str]:
        return [b.id for b in self.fleet.bases]

    @property
    def helipads(self) -> tuple[str, ...]:
        """Every forward post (helipad), unit by unit."""
        return tuple(p for u in self.fleet.units for p in u.posts)

    def routes_to(self, helipad: str) -> list[Route]:
        return [r for r in self.routes if r.helipad == helipad]

    def bases_for(self, helipad: str) -> list[str]:
        return [r.base for r in self.routes if r.helipad == helipad]

    def pool_of(self, base: str) -> str:
        return next(p.id for p in self.budgets.pools if base in p.bases)

    def pool_ceiling_min(self, pool_id: str) -> int:
        """A pool's ceiling in minutes; a pool without its own ceiling is capped by the global one."""
        pool = next(p for p in self.budgets.pools if p.id == pool_id)
        return round((pool.ceiling_h if pool.ceiling_h is not None
                      else self.budgets.global_ceiling_h) * 60)

    def unit(self, unit_id: str) -> Unit:
        return next(u for u in self.fleet.units if u.id == unit_id)

    def unit_of_base(self, base: str) -> Unit:
        return next(u for u in self.fleet.units if base in u.bases)

    def unit_of_post(self, post: str) -> Unit:
        return next(u for u in self.fleet.units if post in u.posts)

    def aircraft_of_unit(self, unit_id: str) -> list[Aircraft]:
        bases = set(self.unit(unit_id).bases)
        return [a for a in self.fleet.aircraft if set(a.bases) <= bases]

    def aircraft(self, aircraft_id: str) -> Aircraft:
        return next(a for a in self.fleet.aircraft if a.id == aircraft_id)

    def unit_places(self, base: str) -> tuple[str, ...]:
        """Every base and forward post of the base's unit: where its loads may go from and to."""
        u = self.unit_of_base(base)
        return (*u.bases, *u.posts)

    def places_of(self, aircraft_id: str) -> tuple[str, ...]:
        """The aircraft's bases, then every helipad one of its bases serves."""
        ac = self.aircraft(aircraft_id)
        posts = [r.helipad for r in self.routes if r.base in ac.bases]
        return tuple(dict.fromkeys([*ac.bases, *posts]))

    @cached_property
    def _leg_table(self) -> dict[tuple[str, str, str], int]:
        table: dict[tuple[str, str, str], int] = {}
        for a in self.fleet.aircraft:
            for r in self.routes:
                if r.base in a.bases:
                    rt = round(r.round_trip_h * 60)
                    table[(a.id, r.base, r.helipad)] = rt // 2
                    table[(a.id, r.helipad, r.base)] = rt - rt // 2
            for t in self.fleet.transits:
                if t.from_base in a.bases and t.to_base in a.bases:
                    table[(a.id, t.from_base, t.to_base)] = round(t.time_h * 60)
                    table[(a.id, t.to_base, t.from_base)] = round(t.time_h * 60)
        for leg in self.legs:
            a, b = leg.from_place, leg.to_place
            if not leg.enabled:
                table.pop((leg.aircraft, a, b), None)
                table.pop((leg.aircraft, b, a), None)
                continue
            table[(leg.aircraft, a, b)] = round(leg.time_h * 60)
            table[(leg.aircraft, b, a)] = round((leg.back_h or leg.time_h) * 60)
        return table

    @cached_property
    def disabled_legs(self) -> frozenset[tuple[str, frozenset[str]]]:
        """(aircraft, {a, b}) of every route the Heptr Management Officer disabled."""
        return frozenset((g.aircraft, frozenset((g.from_place, g.to_place)))
                         for g in self.legs if not g.enabled)

    def _detour(self, aircraft_id: str, a: str, b: str) -> tuple[int, tuple[str, ...]] | None:
        """The quickest way from a to b round a disabled route, over enabled legs only:
        (minutes, places flown via)."""
        key = (aircraft_id, a, b)
        cache = self.__dict__.setdefault("_detours", {})
        if key in cache:
            return cache[key]
        places = set(self.places_of(aircraft_id))
        best: dict[str, int] = {a: 0}
        prev: dict[str, str] = {}
        heap = [(0, a)]
        while heap:
            d, p = heapq.heappop(heap)
            if p == b:
                break
            if d > best.get(p, 1 << 30):
                continue
            for q in places:
                m = self._leg_table.get((aircraft_id, p, q))
                if m is not None and d + m < best.get(q, 1 << 30):
                    best[q] = d + m
                    prev[q] = p
                    heapq.heappush(heap, (d + m, q))
        out = None
        if b in best:
            via, p = [], prev.get(b)
            while p is not None and p != a:
                via.append(p)
                p = prev.get(p)
            out = (best[b], tuple(reversed(via)))
        cache[key] = out
        return out

    def leg_min(self, aircraft_id: str, a: str, b: str) -> int | None:
        """Minutes the aircraft flies from place a to place b (None if it has no such leg).
        A disabled route is flown round by other routes (see leg_via)."""
        if a == b:
            return 0
        m = self._leg_table.get((aircraft_id, a, b))
        if m is None and (aircraft_id, frozenset((a, b))) in self.disabled_legs:
            d = self._detour(aircraft_id, a, b)
            return None if d is None else d[0]
        return m

    def leg_via(self, aircraft_id: str, a: str, b: str) -> tuple[str, ...]:
        """The places flown over going from a to b when the direct route is disabled."""
        if a == b or (aircraft_id, frozenset((a, b))) not in self.disabled_legs:
            return ()
        d = self._detour(aircraft_id, a, b)
        return () if d is None else d[1]

    @cached_property
    def _halt_table(self) -> dict[tuple[str, str], int]:
        return {(h.aircraft, h.place): h.halt_min for h in self.halts}

    def halt_at(self, aircraft_id: str, place: str) -> int:
        """Minutes the aircraft stays on the ground at `place`: at a helipad each time it
        calls there, at a base after each landing before it flies again."""
        m = self._halt_table.get((aircraft_id, place))
        if m is not None:
            return m
        ac = self.aircraft(aircraft_id)
        return 0 if place in ac.bases else ac.halt_min

    @property
    def unit_kg(self) -> float:
        """Weight of one load unit: one passenger, or 1 unit of cargo (default 100 kg)."""
        return self.rules.decisions.passenger_equivalent_kg.value

    def payload_kg(self, aircraft_id: str) -> float:
        """The load the helicopter may carry on a sortie, in kg."""
        own = next((p.payload_kg for p in self.payloads if p.aircraft == aircraft_id), None)
        return own if own is not None else self.rules.capacity.max_payload_kg

    def endurance_min(self, aircraft_id: str) -> int | None:
        """Minutes the helicopter can fly on a full tank (None: no endurance limit set)."""
        own = next((e.endurance_h for e in self.endurances if e.aircraft == aircraft_id), None)
        return None if own is None else round(own * 60)

    def refuel_min(self, place: str) -> int | None:
        """Minutes a refuel takes at `place`, or None if it is not a refuelling station."""
        return next((x.refuel_min for x in self.refuels if x.place == place), None)

    def max_passengers(self, aircraft_id: str) -> int:
        """Passengers the helicopter may carry: its load in units, and the seat limit if set."""
        by_weight = math.floor(self.payload_kg(aircraft_id) / self.unit_kg + 1e-9)
        seats = self.rules.capacity.max_passengers
        return by_weight if seats is None else min(seats, by_weight)

    def transit_h(self, a: str, b: str) -> float | None:
        if a == b:
            return 0.0
        return next((t.time_h for t in self.fleet.transits
                     if {t.from_base, t.to_base} == {a, b}), None)


# ---- loading ----------------------------------------------------------------

def _read_yaml(path: Path, report: Report) -> dict[str, Any] | None:
    if not path.is_file():
        report.error("FILE_MISSING", "settings file not found", str(path))
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        report.error("YAML_INVALID", str(exc), path.name)
        return None
    if not isinstance(data, dict):
        report.error("YAML_INVALID", "top level must be a mapping", path.name)
        return None
    return data


def _build(model: type[BaseModel], data: dict[str, Any], where: str, report: Report) -> Any:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"])
            report.error("SETTING_INVALID", err["msg"], f"{where}: {loc}" if loc else where)
        return None


def _read_routes(path: Path, report: Report) -> tuple[Route, ...] | None:
    if not path.is_file():
        report.error("FILE_MISSING", "settings file not found", str(path))
        return None
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = set(ROUTE_COLUMNS[:3]) - set(reader.fieldnames or ())
        if missing:
            report.error("ROUTE_COLUMNS", f"missing columns: {sorted(missing)}", path.name)
            return None
        routes: list[Route] = []
        for line, row in enumerate(reader, start=2):
            where = f"{path.name} line {line}"
            verified = (row.get("verified") or "").strip().lower()
            if verified not in ("", "true", "false"):
                report.error("ROUTE_INVALID", f"verified must be true or false, got {verified!r}", where)
                continue
            route = _build(Route, {
                "base": (row.get("base") or "").strip(),
                "helipad": (row.get("helipad") or "").strip(),
                "round_trip_h": (row.get("round_trip_h") or "").strip(),
                "verified": verified == "true",
                "source": (row.get("source") or "").strip(),
            }, where, report)
            if route is not None:
                routes.append(route)
    return tuple(routes)


def _read_legs(path: Path, report: Report) -> tuple[Leg, ...] | None:
    if not path.is_file():
        return ()
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            return ()
        missing = set(LEG_COLUMNS[:4]) - set(reader.fieldnames)
        if missing:
            report.error("LEG_COLUMNS", f"missing columns: {sorted(missing)}", path.name)
            return None
        legs: list[Leg] = []
        for line, row in enumerate(reader, start=2):
            where = f"{path.name} line {line}"
            if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
                continue
            verified = (row.get("verified") or "").strip().lower()
            enabled = (row.get("enabled") or "").strip().lower()
            if verified not in ("", "true", "false") or enabled not in ("", "true", "false"):
                report.error("LEG_INVALID", "verified and enabled must be true or false", where)
                continue
            back = (row.get("back_h") or "").strip()
            leg = _build(Leg, {
                "aircraft": (row.get("aircraft") or "").strip(),
                "from": (row.get("from") or "").strip(),
                "to": (row.get("to") or "").strip(),
                "time_h": (row.get("time_h") or "").strip(),
                "verified": verified == "true",
                "source": (row.get("source") or "").strip(),
                "back_h": back or None,
                "enabled": enabled != "false",
            }, where, report)
            if leg is not None:
                legs.append(leg)
    return tuple(legs)


def _read_table(path: Path, model, columns: tuple[str, ...], code: str,
                report: Report) -> tuple | None:
    """Rows of an optional CSV file as `model` objects (None if it cannot be read)."""
    if not path.is_file():
        return ()
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            return ()
        missing = set(columns) - set(reader.fieldnames)
        if missing:
            report.error(code, f"missing columns: {sorted(missing)}", path.name)
            return None
        out = []
        for line, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
                continue
            item = _build(model, {k: (row.get(k) or "").strip() for k in columns},
                          f"{path.name} line {line}", report)
            if item is not None:
                out.append(item)
    return tuple(out)


def _read_halts(path: Path, report: Report) -> tuple[Halt, ...] | None:
    return _read_table(path, Halt, HALT_COLUMNS, "HALT_COLUMNS", report)


def _read_payloads(path: Path, report: Report) -> tuple[Payload, ...] | None:
    return _read_table(path, Payload, CAPACITY_COLUMNS, "CAPACITY_COLUMNS", report)


def _read_endurances(path: Path, report: Report) -> tuple[Endurance, ...] | None:
    return _read_table(path, Endurance, ENDURANCE_COLUMNS, "ENDURANCE_COLUMNS", report)


def _read_refuels(path: Path, report: Report) -> tuple[RefuelStation, ...] | None:
    return _read_table(path, RefuelStation, REFUEL_COLUMNS, "REFUEL_COLUMNS", report)


def load_config(folder: str | Path) -> tuple[Config | None, Report]:
    """Return the settings and every problem found. Config is None if anything is unreadable."""
    folder = Path(folder)
    report = Report()
    raw_fleet = _read_yaml(folder / FLEET_FILE, report)
    raw_budgets = _read_yaml(folder / BUDGETS_FILE, report)
    raw_rules = _read_yaml(folder / RULES_FILE, report)
    routes = _read_routes(folder / ROUTES_FILE, report)
    legs = _read_legs(folder / LEGS_FILE, report)
    halts = _read_halts(folder / HALTS_FILE, report)
    payloads = _read_payloads(folder / CAPACITY_FILE, report)
    endurances = _read_endurances(folder / ENDURANCE_FILE, report)
    refuels = _read_refuels(folder / REFUEL_FILE, report)

    fleet = raw_fleet and _build(Fleet, raw_fleet, FLEET_FILE, report)
    budgets = raw_budgets and _build(Budgets, raw_budgets, BUDGETS_FILE, report)
    if isinstance(raw_rules, dict) and isinstance(raw_rules.get("planning_period"), dict):
        # no-flying days are set by the Heptr Management Officer (database), not in rules.yaml
        raw_rules["planning_period"].pop("non_operational_dates", None)
    rules = raw_rules and _build(Rules, raw_rules, RULES_FILE, report)

    if not (fleet and budgets and rules) or routes is None or legs is None or halts is None \
            or payloads is None or endurances is None or refuels is None \
            or not report.ok:
        return None, report

    config = Config(fleet=fleet, budgets=budgets, rules=rules, routes=routes, legs=legs,
                    halts=halts, payloads=payloads, endurances=endurances, refuels=refuels)
    report.extend(check_config(config))
    return config, report


# ---- cross-file checks ------------------------------------------------------

def _duplicates(items: list[Any]) -> list[Any]:
    return sorted((k for k, n in Counter(items).items() if n > 1), key=str)


def check_config(cfg: Config) -> Report:
    r = Report()
    bases = set(cfg.base_ids)
    helipads = set(cfg.helipads)

    for name, ids in (("base", cfg.base_ids),
                      ("unit", [u.id for u in cfg.fleet.units]),
                      ("helipad", list(cfg.helipads)),
                      ("aircraft", [a.id for a in cfg.fleet.aircraft]),
                      ("budget pool", [p.id for p in cfg.budgets.pools]),
                      ("route", [(x.base, x.helipad) for x in cfg.routes])):
        for dup in _duplicates(ids):
            r.error("DUPLICATE_ID", f"{name} {dup} is defined more than once")
    for clash in sorted(bases & helipads):
        r.error("DUPLICATE_ID", f"{clash} is both a base and a helipad")

    # Units: every base in exactly one unit; posts are listed per unit, so a post that
    # appears twice is already a DUPLICATE_ID above.
    unit_count = Counter(b for u in cfg.fleet.units for b in u.bases)
    for u in cfg.fleet.units:
        for b in u.bases:
            if b not in bases:
                r.error("UNKNOWN_BASE", f"unit {u.id} uses unknown base {b}", FLEET_FILE)
    for b in sorted(bases):
        if unit_count[b] != 1:
            r.error("BASE_UNIT", f"base {b} is in {unit_count[b]} units; it must be in exactly one",
                    FLEET_FILE)
    unit_of = {b: u.id for u in cfg.fleet.units for b in u.bases}
    post_unit = {p: u.id for u in cfg.fleet.units for p in u.posts}

    # Aircraft
    served: set[str] = set()
    for ac in cfg.fleet.aircraft:
        for b in ac.bases:
            if b not in bases:
                r.error("UNKNOWN_BASE", f"aircraft {ac.id} uses unknown base {b}", FLEET_FILE)
        if ac.home not in ac.bases:
            r.error("BAD_HOME_BASE", f"aircraft {ac.id} home base {ac.home} is not one of its bases",
                    FLEET_FILE)
        if len({unit_of.get(b) for b in ac.bases}) > 1:
            r.error("AIRCRAFT_SPANS_UNITS", f"aircraft {ac.id} serves bases of more than one unit",
                    FLEET_FILE)
        served.update(ac.bases)
        if ac.daily_flying_limit_h > cfg.rules.day_window_h:
            r.warning("LIMIT_EXCEEDS_DAY",
                      f"aircraft {ac.id} daily limit {ac.daily_flying_limit_h} h is longer than "
                      f"the {cfg.rules.day_window_h:.2f} h flying day", FLEET_FILE)
    for b in sorted(bases - served):
        r.error("BASE_WITHOUT_AIRCRAFT", f"no aircraft is assigned to base {b}", FLEET_FILE)

    # Transits: needed between every pair of bases one aircraft serves.
    legs: dict[frozenset[str], float] = {}
    for t in cfg.fleet.transits:
        pair = frozenset((t.from_base, t.to_base))
        for b in pair - bases:
            r.error("UNKNOWN_BASE", f"transit uses unknown base {b}", FLEET_FILE)
        if len(pair) == 1:
            r.error("TRANSIT_INVALID", f"transit from {t.from_base} to itself", FLEET_FILE)
        elif pair in legs:
            r.error("DUPLICATE_ID", f"transit {'-'.join(sorted(pair))} is defined more than once",
                    FLEET_FILE)
        legs[pair] = t.time_h
        if not t.verified:
            r.warning("UNVERIFIED_TRANSIT",
                      f"{t.from_base}-{t.to_base} transit time {t.time_h} h is a placeholder",
                      FLEET_FILE)
    for ac in cfg.fleet.aircraft:
        for i, a in enumerate(ac.bases):
            for b in ac.bases[i + 1:]:
                if frozenset((a, b)) not in legs:
                    r.error("TRANSIT_MISSING",
                            f"aircraft {ac.id} serves {a} and {b} but no transit time is set",
                            FLEET_FILE)

    # Routes. Away from its home base an aircraft must also fly out and back the same day.
    def usable_h(a: Aircraft, b: str) -> float:
        leg = cfg.transit_h(a.home, b) or 0.0
        return a.daily_flying_limit_h - 2 * leg

    limit_at_base = {b: max((usable_h(a, b) for a in cfg.fleet.aircraft if b in a.bases),
                            default=0.0) for b in bases}
    counts_service = cfg.rules.decisions.service_time_counts_as_flying_hours.value
    unverified = 0
    for rt in cfg.routes:
        where = f"{ROUTES_FILE} {rt.base}-{rt.helipad}"
        if rt.base not in bases:
            r.error("UNKNOWN_BASE", f"route uses unknown base {rt.base}", where)
            continue
        if rt.helipad not in helipads:
            r.error("UNKNOWN_HELIPAD", f"route uses unknown helipad {rt.helipad}", where)
            continue
        if unit_of.get(rt.base) != post_unit.get(rt.helipad):
            r.error("ROUTE_OUTSIDE_UNIT",
                    f"{rt.helipad} belongs to unit {post_unit.get(rt.helipad)}, "
                    f"base {rt.base} to {unit_of.get(rt.base)}", where)
        flying = rt.round_trip_h + (cfg.rules.service_time_h if counts_service else 0)
        if flying > limit_at_base[rt.base]:
            r.error("ROUTE_TOO_LONG",
                    f"{flying:.2f} flying hours exceeds the {limit_at_base[rt.base]:g} h left of the "
                    f"daily limit of every aircraft at {rt.base} (after any flight from and back "
                    "to its home base)", where)
        if rt.round_trip_h > cfg.rules.day_window_h:
            r.error("ROUTE_TOO_LONG",
                    f"round trip {rt.round_trip_h} h does not fit in the "
                    f"{cfg.rules.day_window_h:.2f} h flying day", where)
        unverified += not rt.verified
    if unverified:
        r.warning("UNVERIFIED_ROUTES",
                  f"{unverified} of {len(cfg.routes)} route times are not verified", ROUTES_FILE)
    for h in cfg.helipads:
        if not any(x.helipad == h for x in cfg.routes):
            r.error("NO_ROUTE", f"helipad {h} has no route from any base", ROUTES_FILE)

    # Per-helicopter legs
    aircraft_ids = {a.id for a in cfg.fleet.aircraft}
    seen: dict[tuple[str, frozenset[str]], int] = {}
    unverified_legs = 0
    for n, leg in enumerate(cfg.legs):
        where = f"{LEGS_FILE} {leg.aircraft} {leg.from_place}-{leg.to_place}"
        if leg.aircraft not in aircraft_ids:
            r.error("UNKNOWN_AIRCRAFT", f"unknown helicopter {leg.aircraft}", where)
            continue
        if leg.from_place == leg.to_place:
            r.error("LEG_INVALID", "a leg must join two different places", where)
            continue
        places = set(cfg.places_of(leg.aircraft))
        outside = [p for p in (leg.from_place, leg.to_place) if p not in places]
        if outside:
            r.error("LEG_OUTSIDE_NETWORK",
                    f"{leg.aircraft} does not fly to {', '.join(outside)} (not its base or a "
                    "helipad its bases serve)", where)
            continue
        key = (leg.aircraft, frozenset((leg.from_place, leg.to_place)))
        if key in seen:
            r.error("DUPLICATE_LEG", "this leg is given twice (legs are the same either way)", where)
            continue
        seen[key] = n
        unverified_legs += not leg.verified
    for ac, pair in sorted(cfg.disabled_legs, key=lambda k: (k[0], sorted(k[1]))):
        a, b = sorted(pair)
        if cfg.leg_min(ac, a, b) is None:
            r.warning("ROUTE_UNREACHABLE", f"{ac} {a}-{b} is disabled and there is no other "
                      "enabled way between them", LEGS_FILE)
    if unverified_legs:
        r.warning("UNVERIFIED_LEGS",
                  f"{unverified_legs} of {len(cfg.legs)} helicopter flight times are not verified",
                  LEGS_FILE)

    # Halting times
    seen_halts: set[tuple[str, str]] = set()
    for h in cfg.halts:
        where = f"{HALTS_FILE} {h.aircraft} {h.place}"
        if h.aircraft not in aircraft_ids:
            r.error("UNKNOWN_AIRCRAFT", f"unknown helicopter {h.aircraft}", where)
            continue
        if h.place not in cfg.places_of(h.aircraft):
            r.error("HALT_OUTSIDE_NETWORK", f"{h.aircraft} does not fly to {h.place}", where)
            continue
        if (h.aircraft, h.place) in seen_halts:
            r.error("DUPLICATE_HALT", "this halting time is given twice", where)
            continue
        seen_halts.add((h.aircraft, h.place))

    # Load carrying capacity
    seen_ac: set[str] = set()
    for p in cfg.payloads:
        where = f"{CAPACITY_FILE} {p.aircraft}"
        if p.aircraft not in aircraft_ids:
            r.error("UNKNOWN_AIRCRAFT", f"unknown helicopter {p.aircraft}", where)
        elif p.aircraft in seen_ac:
            r.error("DUPLICATE_CAPACITY", "this helicopter's capacity is given twice", where)
        seen_ac.add(p.aircraft)
    for a in cfg.fleet.aircraft:
        if cfg.max_passengers(a.id) < 1:
            r.warning("CAPACITY_BELOW_ONE_UNIT",
                      f"{a.id} carries {cfg.payload_kg(a.id):g} kg, less than one passenger "
                      f"({cfg.unit_kg:g} kg)", CAPACITY_FILE)

    # Endurance and refuelling stations
    seen_end: set[str] = set()
    for e in cfg.endurances:
        where = f"{ENDURANCE_FILE} {e.aircraft}"
        if e.aircraft not in aircraft_ids:
            r.error("UNKNOWN_AIRCRAFT", f"unknown helicopter {e.aircraft}", where)
        elif e.aircraft in seen_end:
            r.error("DUPLICATE_ENDURANCE", "this helicopter's endurance is given twice", where)
        seen_end.add(e.aircraft)
    seen_st: set[str] = set()
    for x in cfg.refuels:
        where = f"{REFUEL_FILE} {x.place}"
        if x.place not in bases and x.place not in helipads:
            r.error("UNKNOWN_PLACE", f"{x.place} is not a base or forward helipad", where)
        elif x.place in seen_st:
            r.error("DUPLICATE_STATION", "this refuelling station is given twice", where)
        seen_st.add(x.place)
    for a in cfg.fleet.aircraft:
        e = cfg.endurance_min(a.id)
        if e is None:
            continue
        stations = [p for p in cfg.places_of(a.id) if cfg.refuel_min(p) is not None]
        if not stations:
            r.warning("NO_REFUEL_STATION",
                      f"{a.id} has an endurance of {e / 60:g} h but no refuelling station among "
                      "its bases and helipads: it can fly only one tank a day", ENDURANCE_FILE)
        for rt in cfg.routes:
            if rt.base not in a.bases:
                continue
            there, back = cfg.leg_min(a.id, rt.base, rt.helipad), cfg.leg_min(a.id, rt.helipad, rt.base)
            if there is not None and back is not None and there + back > e:
                r.warning("ROUTE_BEYOND_ENDURANCE",
                          f"{a.id} {rt.base}-{rt.helipad}-{rt.base} flies {(there + back) / 60:.2f} h, "
                          f"more than its {e / 60:g} h endurance", ENDURANCE_FILE)

    # Budget pools
    allocated = sum(p.ceiling_h for p in cfg.budgets.pools if p.ceiling_h is not None)
    if allocated > cfg.budgets.global_ceiling_h + 1e-9:
        r.error("POOLS_EXCEED_GLOBAL",
                f"the units' hours add up to {allocated:g} h, more than the season total of "
                f"{cfg.budgets.global_ceiling_h:g} h", BUDGETS_FILE)
    pool_count = Counter(b for p in cfg.budgets.pools for b in p.bases)
    for p in cfg.budgets.pools:
        for b in p.bases:
            if b not in bases:
                r.error("UNKNOWN_BASE", f"pool {p.id} uses unknown base {b}", BUDGETS_FILE)
        if len({unit_of.get(b) for b in p.bases}) > 1:
            r.error("POOL_SPANS_UNITS", f"pool {p.id} covers bases of more than one unit",
                    BUDGETS_FILE)
        if p.ceiling_h is None:
            r.warning("POOL_CEILING_NOT_SET",
                      f"pool {p.id} has no ceiling of its own yet; it is limited only by the "
                      f"{cfg.budgets.global_ceiling_h:g} h total", BUDGETS_FILE)
        elif p.ceiling_h > cfg.budgets.global_ceiling_h:
            r.error("POOL_EXCEEDS_GLOBAL",
                    f"pool {p.id} ceiling {p.ceiling_h} h is above the global "
                    f"{cfg.budgets.global_ceiling_h} h", BUDGETS_FILE)
    for b in sorted(bases):
        if pool_count[b] == 0:
            r.error("BASE_WITHOUT_POOL", f"base {b} is not in any budget pool", BUDGETS_FILE)
        elif pool_count[b] > 1:
            r.error("BASE_IN_MANY_POOLS", f"base {b} is in {pool_count[b]} budget pools",
                    BUDGETS_FILE)
    pool_total = sum(p.ceiling_h or 0 for p in cfg.budgets.pools)
    if all(p.ceiling_h is not None for p in cfg.budgets.pools) \
            and abs(pool_total - cfg.budgets.global_ceiling_h) > 1e-9:
        r.warning("POOL_SUM_MISMATCH",
                  f"pool ceilings add up to {pool_total} h but the global ceiling is "
                  f"{cfg.budgets.global_ceiling_h} h", BUDGETS_FILE)

    # Calendar
    cal = cfg.calendar
    if cal.operational_days <= 0:
        r.error("NO_OPERATIONAL_DAYS", "the planning period has no operational days", RULES_FILE)

    # Open decisions
    for name, decision in cfg.rules.decisions:
        if not decision.confirmed:
            value = getattr(decision.value, "value", decision.value)
            r.warning("UNCONFIRMED_DECISION", f"{name} = {value} ({decision.note})", RULES_FILE)
    return r
