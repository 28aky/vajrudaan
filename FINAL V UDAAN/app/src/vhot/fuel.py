"""Helicopter endurance and refuelling.

Each helicopter may have an endurance: the minutes it can fly on one full tank (set by the
Heptr Management Officer, config/endurance.csv). Refuelling stations are places (bases or
forward helipads) where it can refuel, each with its refuel time (config/refuel.csv).

Rules used by both planners and the plan checker:

* every helicopter starts each operational day with a full tank;
* fuel is used while airborne: a repositioning flight, every leg of a sortie and the flight
  home at the end of the day (time on the ground - halts, turnaround - uses none);
* the airborne minutes since the last refuel may never exceed the endurance, so before it
  runs out the helicopter must be back on the ground at a refuelling station;
* a refuel is made on the ground at a station, before a sortie leaves (before any
  repositioning flight) or before the flight home, and takes that station's refuel time;
* a single sortie (with its repositioning flight) must fit in one tank.

A helicopter without an endurance has no fuel limit.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Iterable

from vhot.config import Config
from vhot.plan import Sortie


def burn(s: Sortie) -> int:
    """Airborne minutes of a sortie before any flight home: repositioning and its legs."""
    return s.transit_min + s.air_min


def fuel_problems(cfg: Config, aircraft_id: str, items: Iterable[Sortie]) -> list[tuple[str, str]]:
    """(code, message) for every endurance or refuelling rule one helicopter's day breaks.
    `items` are its sorties that day."""
    endurance = cfg.endurance_min(aircraft_id)
    out: list[tuple[str, str]] = []
    try:
        home = cfg.aircraft(aircraft_id).home
    except StopIteration:
        return out
    used, position = 0, home
    for s in sorted(items, key=lambda x: x.start):
        at = f"{s.aircraft} {s.day} sortie {s.takeoff // 60:02d}{s.takeoff % 60:02d}"
        for minutes, place, label in ((s.refuel_min, s.refuel_at, "before the sortie"),
                                      (s.home_refuel_min, s.land_base, "before the flight home")):
            if not minutes:
                continue
            station = cfg.refuel_min(place) if place else None
            expected_place = position if label == "before the sortie" else s.land_base
            if place != expected_place:
                out.append(("BAD_REFUEL", f"{at}: refuels at {place}, but is at {expected_place}"))
            elif station is None:
                out.append(("BAD_REFUEL", f"{at}: {place} is not a refuelling station"))
            elif minutes != station:
                out.append(("BAD_REFUEL", f"{at}: refuel of {minutes} min at {place}, "
                            f"the station takes {station} min"))
            if label == "before the sortie":
                used = 0
        used += burn(s)
        if endurance is not None and used > endurance:
            out.append(("ENDURANCE", f"{at}: {used} min airborne since the last refuel, "
                        f"endurance {endurance} min"))
        if s.return_to is not None:
            if s.home_refuel_min:
                used = 0
            used += s.return_min
            if endurance is not None and used > endurance:
                out.append(("ENDURANCE", f"{at}: the flight home makes {used} min airborne since "
                            f"the last refuel, endurance {endurance} min"))
        position = s.return_to or s.land_base
    return out


def refuel_pass(cfg: Config, aircraft_id: str, items: list[Sortie], earliest: int,
                latest: int, home_min: int = 0) -> tuple[list[Sortie], int] | None:
    """One helicopter's day (sorties in time order) with refuels put in where its tank
    would otherwise run dry, moving later sorties as needed to make room, and the airborne
    minutes since the last refuel at the end. `home_min` is a flight home still to be added
    after the last sortie (it must fit too). None if it cannot be done (no station where
    one is needed, a sortie longer than a tank, or the day would end too late). Sorties
    already carrying refuels keep them."""
    endurance = cfg.endurance_min(aircraft_id)
    if endurance is None or not items:
        return list(items), 0
    home = cfg.aircraft(aircraft_id).home
    out: list[Sortie] = []
    used, position, free = 0, home, earliest
    shift = 0
    for s in sorted(items, key=lambda x: x.start):
        if shift:
            from vhot.greedy import shift_sortie
            s = shift_sortie(s, shift)
        need = burn(s)
        if need > endurance:
            return None
        refuel = s.refuel_min
        if refuel:
            used = 0
        elif used + need > endurance:
            station = cfg.refuel_min(position)
            if station is None:
                return None
            refuel, used = station, 0
            s = replace(s, refuel_min=station, refuel_at=position)
        gap = s.start - refuel - free
        if gap < 0:
            from vhot.greedy import shift_sortie
            s = shift_sortie(s, -gap)
            shift += -gap
        used += need
        if s.return_to is not None:
            home_refuel = s.home_refuel_min
            if home_refuel:
                used = 0
            elif used + s.return_min > endurance:
                station = cfg.refuel_min(s.land_base)
                if station is None or s.return_min > endurance:
                    return None
                used = 0
                s = replace(s, home_refuel_min=station)
            used += s.return_min
        if s.end > latest:
            return None
        out.append(s)
        free = s.free_at
        position = s.return_to or s.land_base
    if home_min:
        if home_min > endurance:
            return None
        refuel = 0
        if used + home_min > endurance:
            station = cfg.refuel_min(position)
            if station is None:
                return None
            refuel = station
        if free + refuel + home_min > latest:
            return None
    return out, used
