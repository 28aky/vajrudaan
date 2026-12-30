"""Helicopter availability: the flying hours each helicopter can fly on a day, and its
flying timings that day (e.g. HEP-1 0900-1500: first take-off and last landing at home).

Set by the Heptr Management Officer (or the ADMIN) from maintenance, crew and weather.
No entry means the full daily limit (6 h) within the whole flying day; 0 hours means the
helicopter does not fly that day. A plan run keeps the availability it was requested with.
(A halting time for every helipad that day can still be stored, but the manager now sets
halting times per helipad and base under the flight times.)
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vhot.auth import audit
from vhot.config import Config
from vhot.db import Availability, NoFlyingDay, RouteClosure, WeekReport, utcnow
from vhot.plan import CLOSURES_KEY, NO_FLY_KEY


class AvailabilityError(Exception):
    pass


def _limit_h(cfg: Config, aircraft: str) -> float:
    ac = next((a for a in cfg.fleet.aircraft if a.id == aircraft), None)
    if ac is None:
        raise AvailabilityError(f"unknown helicopter {aircraft}")
    return ac.daily_flying_limit_h


MAX_HALT_MIN = 180


def set_availability(session: Session, cfg: Config, by: str, day: date, aircraft: str,
                     hours: float | None, note: str = "",
                     halt_min: int | None = None) -> Availability | None:
    """Set the hours available and the halting time. Both None clears the entry (full
    limit and the default halting time again); hours None alone keeps the full limit."""
    limit = _limit_h(cfg, aircraft)
    if not cfg.calendar.start <= day <= cfg.calendar.end:
        raise AvailabilityError(f"{day} is outside the planning period")
    if hours is not None:
        if not math.isfinite(hours) or not 0 <= hours <= limit:
            raise AvailabilityError(f"hours must be from 0 to {limit:g}")
        hours = round(hours, 2)
    if halt_min is not None and not 0 <= halt_min <= MAX_HALT_MIN:
        raise AvailabilityError(f"halting time must be from 0 to {MAX_HALT_MIN} minutes")
    row = session.scalar(select(Availability).where(Availability.day == day,
                                                    Availability.aircraft == aircraft))
    before = {"hours": row.hours, "halt_min": row.halt_min} if row else None
    clear = hours is None and halt_min is None
    if clear and row is not None and (row.start_min is not None or row.end_min is not None):
        clear = False                       # keep the flying timings, back to the full limit
    if clear:
        if row is not None:
            session.delete(row)
    else:
        hours = limit if hours is None else hours
        if row is None:
            row = Availability(day=day, aircraft=aircraft, hours=hours, halt_min=halt_min,
                               note=note, set_by=by)
            session.add(row)
        else:
            row.hours, row.halt_min, row.note = hours, halt_min, note
            row.set_by, row.set_at = by, utcnow()
    audit(session, by, "availability_change", f"{aircraft} {day}",
          {"before": before, "after": None if clear else {"hours": hours, "halt_min": halt_min},
           "note": note})
    session.commit()
    return None if clear else row


def _flying_day(cfg: Config) -> tuple[int, int]:
    rules = cfg.rules
    latest = rules.decisions.latest_landing.value
    return (rules.earliest_takeoff.hour * 60 + rules.earliest_takeoff.minute,
            latest.hour * 60 + latest.minute)


def hhmm(minutes: int | None) -> str | None:
    return None if minutes is None else f"{minutes // 60:02d}{minutes % 60:02d}"


def set_timing(session: Session, cfg: Config, by: str, day: date, aircraft: str,
               start_min: int | None, end_min: int | None, note: str | None = None) -> Availability | None:
    """Set a helicopter's flying timings for a day: first take-off and last landing back at
    home, minutes after midnight, within the flying day. Both None clears them."""
    limit = _limit_h(cfg, aircraft)
    if not cfg.calendar.start <= day <= cfg.calendar.end:
        raise AvailabilityError(f"{day} is outside the planning period")
    if (start_min is None) != (end_min is None):
        raise AvailabilityError("give both the start and the end of the flying timings")
    if start_min is not None and end_min is not None:
        first, last = _flying_day(cfg)
        if not first <= start_min < end_min <= last:
            raise AvailabilityError(
                f"flying timings must be within the flying day {hhmm(first)}-{hhmm(last)} hrs "
                "and end after they start")
    row = session.scalar(select(Availability).where(Availability.day == day,
                                                    Availability.aircraft == aircraft))
    before = {"start": hhmm(row.start_min), "end": hhmm(row.end_min)} if row else None
    if row is None:
        if start_min is None:
            return None
        row = Availability(day=day, aircraft=aircraft, hours=limit, note=note or "", set_by=by)
        session.add(row)
    row.start_min, row.end_min = start_min, end_min
    if note is not None:
        row.note = note
    row.set_by, row.set_at = by, utcnow()
    gone = start_min is None and row.hours == limit and row.halt_min is None
    if gone:
        session.delete(row)
    audit(session, by, "timing_change", f"{aircraft} {day}",
          {"before": before, "after": {"start": hhmm(start_min), "end": hhmm(end_min)}})
    session.commit()
    return None if gone else row


def availability_rows(session: Session, date_from: date | None = None,
                      date_to: date | None = None) -> list[Availability]:
    q = select(Availability).order_by(Availability.day, Availability.aircraft)
    if date_from:
        q = q.where(Availability.day >= date_from)
    if date_to:
        q = q.where(Availability.day <= date_to)
    return list(session.scalars(q))


def availability_snapshot(session: Session, date_from: date,
                          date_to: date) -> dict[str, Any]:
    """{"YYYY-MM-DD": {aircraft: {"hours", "halt_min", "start_min", "end_min"}}} for a plan run,
    with the routes and places not available in those dates under "_closures"."""
    out: dict[str, Any] = {}
    # Every day from the first one on, not only to `date_to`: demand not flown by then is
    # carried to later days, and a helicopter set to 0 h there (weekly report, daily
    # availability) must not be given it.
    for r in availability_rows(session, date_from):
        out.setdefault(r.day.isoformat(), {})[r.aircraft] = {
            "hours": r.hours, "halt_min": r.halt_min, "start_min": r.start_min, "end_min": r.end_min}
    # Every closure from the first day on: demand not flown by `date_to` is carried to later
    # days, which must respect their closures too.
    # No-flying days from the first day on (carried demand meets them too): the whole fleet's
    # under "_no_fly" (the plan treats them as non-operational days), one helicopter's as 0 h.
    fleet_days, heli_days = [], []
    for nf in no_flying_rows(session, date_from):
        (heli_days if nf.aircraft else fleet_days).append(nf)
    if fleet_days:
        out[NO_FLY_KEY] = [nf.day.isoformat() for nf in fleet_days]
    for nf in heli_days:
        cell = out.setdefault(nf.day.isoformat(), {}).setdefault(
            nf.aircraft, {"hours": 0, "halt_min": None, "start_min": None, "end_min": None})
        cell["hours"] = 0
    shut = closure_rows(session, date_from)
    if shut:
        out[CLOSURES_KEY] = [{"place": c.place, "to": c.to_place, "reason": c.reason,
                              "date_from": max(c.date_from, date_from).isoformat(),
                              "date_to": c.date_to.isoformat(),
                              "start": c.start_min, "end": c.end_min} for c in shut]
    return out


def hours_short(session: Session, cfg: Config, flown: dict[tuple[date, str], int]) -> list[dict[str, Any]]:
    """The helicopter-days where `flown` (flying minutes per (day, aircraft), e.g. a plan's
    sorties) is more than the helicopter may fly that day as things are NOW: its daily limit,
    less what the weekly report or daily availability gives, 0 on a no-flying day. A plan is
    made with the hours of its moment; the Heptr Management Officer may cut them later."""
    if not flown:
        return []
    days = {d for d, _ in flown}
    lo, hi = min(days), max(days)
    hours = {(r.day, r.aircraft): r for r in availability_rows(session, lo, hi)}
    nofly = {(nf.day, nf.aircraft): nf for nf in no_flying_rows(session, lo, hi)}
    full = {a.id: a.daily_flying_limit_h for a in cfg.fleet.aircraft}
    out = []
    for (d, ac), mins in sorted(flown.items()):
        nf = nofly.get((d, "")) or nofly.get((d, ac))
        r = hours.get((d, ac))
        if nf is not None:
            limit, why = 0, "no-flying day" + (f" ({nf.reason})" if nf.reason else "")
        elif r is not None:
            limit = max(0, min(round((full.get(ac) or 0) * 60), round(r.hours * 60)))
            why = (f"{r.hours:g} h available" if r.hours > 0 else "0 h, not flying") + \
                (f" ({r.note})" if r.note else "")
        else:
            continue                        # nothing set: its full daily limit
        if mins > limit:
            out.append({"day": d, "aircraft": ac, "flown_min": mins, "limit_min": limit, "why": why})
    return out


def short_text(x: dict[str, Any]) -> str:
    fl = f"{x['flown_min'] // 60} h {x['flown_min'] % 60:02d} min"
    return f"{x['aircraft']} on {x['day']:%d %b %Y}: {x['why']}, but {fl} planned"


# ---- no-flying days ---------------------------------------------------------------------

NO_FLYING_REASONS = ("Weather", "Maintenance / unserviceable", "Crew not available",
                     "Holiday / no task", "Other")


def no_flying_rows(session: Session, date_from: date | None = None,
                   date_to: date | None = None) -> list[NoFlyingDay]:
    q = select(NoFlyingDay).order_by(NoFlyingDay.day, NoFlyingDay.aircraft)
    if date_from:
        q = q.where(NoFlyingDay.day >= date_from)
    if date_to:
        q = q.where(NoFlyingDay.day <= date_to)
    return list(session.scalars(q))


def fleet_no_flying_days(session: Session) -> set[date]:
    """The whole-fleet no-flying days: they come off the season's flying days."""
    return {nf.day for nf in session.scalars(select(NoFlyingDay).where(NoFlyingDay.aircraft == ""))}


def set_no_flying(session: Session, cfg: Config, by: str, date_from: date, date_to: date | None,
                  aircraft: str, reason: str, note: str, today: date) -> list[NoFlyingDay]:
    """Mark days as no-flying: the whole fleet (`aircraft` empty) or one helicopter. Only today
    and later days: a day gone is not marked (its sorties are simply not reported as flown).
    A whole-fleet day replaces that day's single-helicopter entries."""
    aircraft = (aircraft or "").strip()
    date_to = date_to or date_from
    if aircraft and aircraft not in {a.id for a in cfg.fleet.aircraft}:
        raise AvailabilityError(f"unknown helicopter {aircraft}")
    if date_to < date_from:
        raise AvailabilityError("the end date is before the start date")
    cal = cfg.calendar
    if not (cal.start <= date_from and date_to <= cal.end):
        raise AvailabilityError(f"dates must be inside the season ({cal.start:%d %b %Y} - "
                                f"{cal.end:%d %b %Y})")
    if date_from < today:
        raise AvailabilityError("a day already gone cannot be marked: only today and later days")
    reason = (reason or "").strip()
    if not reason:
        raise AvailabilityError("give the reason")
    text = reason + (f": {note.strip()}" if (note or "").strip() else "")
    days = [date_from + timedelta(n) for n in range((date_to - date_from).days + 1)]
    have = {(nf.day, nf.aircraft): nf for nf in no_flying_rows(session, date_from, date_to)}
    out = []
    for d in days:
        if aircraft and (d, "") in have:
            continue                                   # the whole fleet is already off
        if not aircraft:
            for (hd, ac), row in list(have.items()):
                if hd == d and ac:
                    session.delete(row)
        row = have.get((d, aircraft))
        if row is None:
            row = NoFlyingDay(day=d, aircraft=aircraft, reason=text, set_by=by)
            session.add(row)
        else:
            row.reason, row.set_by, row.set_at = text, by, utcnow()
        out.append(row)
    audit(session, by, "no_flying_set", f"{aircraft or 'whole fleet'} {date_from} - {date_to}",
          {"aircraft": aircraft or None, "date_from": date_from.isoformat(),
           "date_to": date_to.isoformat(), "reason": text, "days": len(out)})
    session.commit()
    return out


def remove_no_flying(session: Session, by: str, row_id: int, today: date) -> None:
    """Take a no-flying day back (today or later only)."""
    row = session.get(NoFlyingDay, row_id)
    if row is None:
        raise AvailabilityError("no such no-flying day")
    if row.day < today:
        raise AvailabilityError("a day already gone cannot be changed")
    audit(session, by, "no_flying_removed", f"{row.aircraft or 'whole fleet'} {row.day}",
          {"aircraft": row.aircraft or None, "day": row.day.isoformat(), "reason": row.reason})
    session.delete(row)
    session.commit()


def no_flying_json(nf: NoFlyingDay) -> dict[str, Any]:
    return {"id": nf.id, "day": nf.day, "aircraft": nf.aircraft or None, "reason": nf.reason,
            "set_by": nf.set_by, "set_at": nf.set_at}


# ---- routes and places not available ---------------------------------------------------

CLOSURE_REASONS = ("Weather", "Snow", "Landslide / road cut-off", "Helipad unserviceable",
                   "Security", "Other")
MAX_CLOSURE_DAYS = 120


def closure_rows(session: Session, date_from: date | None = None,
                 date_to: date | None = None) -> list[RouteClosure]:
    q = select(RouteClosure).order_by(RouteClosure.date_from, RouteClosure.place, RouteClosure.id)
    if date_from:
        q = q.where(RouteClosure.date_to >= date_from)
    if date_to:
        q = q.where(RouteClosure.date_from <= date_to)
    return list(session.scalars(q))


def _check_closure(cfg: Config, place: str, to: str, date_from: date, date_to: date | None,
                   reason: str, start_min: int | None, end_min: int | None,
                   permanent: bool) -> tuple[str, date]:
    """Check a closure; returns the cleaned `to` and the last day (the season's last day if
    permanent, i.e. till further orders)."""
    posts, bases = set(cfg.helipads), set(cfg.base_ids)
    to = (to or "").strip()
    if place not in posts | bases:
        raise AvailabilityError(f"unknown place {place}")
    if not to:
        if place in bases:
            raise AvailabilityError(f"{place} is a base: close the routes to its posts instead "
                                    "(or set its helicopters' hours to 0)")
    else:
        if to not in posts | bases:
            raise AvailabilityError(f"unknown place {to}")
        if to == place:
            raise AvailabilityError("choose two different places for a route")
        if place in bases and to in bases:
            raise AvailabilityError("a route between two bases cannot be closed here (set the "
                                    "helicopters' hours instead)")
    if permanent:
        date_to = cfg.calendar.end
    if date_to is None:
        raise AvailabilityError("give the last day, or mark it till further orders")
    if date_to < date_from:
        raise AvailabilityError("the end date is before the start date")
    if not (cfg.calendar.start <= date_from and date_to <= cfg.calendar.end):
        raise AvailabilityError("dates must be inside the planning period "
                                f"({cfg.calendar.start} to {cfg.calendar.end})")
    if not permanent and (date_to - date_from).days + 1 > MAX_CLOSURE_DAYS:
        raise AvailabilityError(f"at most {MAX_CLOSURE_DAYS} days at a time (or till further orders)")
    if reason not in CLOSURE_REASONS:
        raise AvailabilityError(f"reason must be one of: {', '.join(CLOSURE_REASONS)}")
    if (start_min is None) != (end_min is None):
        raise AvailabilityError("give both the start and the end time, or neither (whole day)")
    if start_min is not None and not 0 <= start_min < end_min <= 24 * 60:
        raise AvailabilityError("the closed hours must end after they start, within the day")
    return to, date_to


def _label(c: RouteClosure) -> str:
    return f"{c.place}{' - ' + c.to_place if c.to_place else ''}"


def _audit_json(c: RouteClosure) -> dict[str, Any]:
    return {"date_from": str(c.date_from), "date_to": str(c.date_to), "reason": c.reason,
            "note": c.note, "hours": None if c.start_min is None
            else f"{hhmm(c.start_min)}-{hhmm(c.end_min)}", "permanent": c.permanent}


def add_closure(session: Session, cfg: Config, by: str, place: str, to: str, date_from: date,
                date_to: date | None, reason: str, note: str = "", start_min: int | None = None,
                end_min: int | None = None, permanent: bool = False) -> RouteClosure:
    """Mark a forward post / helipad (to empty) or the route place <-> to not available:
    whole days or some hours of each day, for a date range or till further orders."""
    to, date_to = _check_closure(cfg, place, to, date_from, date_to, reason, start_min,
                                 end_min, permanent)
    row = RouteClosure(place=place, to_place=to, date_from=date_from, date_to=date_to,
                       reason=reason, note=note.strip()[:500], set_by=by, set_at=utcnow(),
                       start_min=start_min, end_min=end_min, permanent=permanent)
    session.add(row)
    session.flush()
    audit(session, by, "route_closed", _label(row), _audit_json(row))
    session.commit()
    return row


def update_closure(session: Session, cfg: Config, by: str, closure_id: int, place: str,
                   to: str, date_from: date, date_to: date | None, reason: str, note: str = "",
                   start_min: int | None = None, end_min: int | None = None,
                   permanent: bool = False) -> RouteClosure:
    """Change a closure (dates, hours, reason, till further orders...)."""
    row = session.get(RouteClosure, closure_id)
    if row is None:
        raise AvailabilityError(f"closure {closure_id} not found")
    to, date_to = _check_closure(cfg, place, to, date_from, date_to, reason, start_min,
                                 end_min, permanent)
    before = _audit_json(row) | {"what": _label(row)}
    row.place, row.to_place, row.date_from, row.date_to = place, to, date_from, date_to
    row.reason, row.note, row.start_min, row.end_min = reason, note.strip()[:500], start_min, end_min
    row.permanent, row.set_by, row.set_at = permanent, by, utcnow()
    audit(session, by, "route_closure_changed", _label(row),
          {"before": before, "after": _audit_json(row)})
    session.commit()
    return row


def remove_closure(session: Session, by: str, closure_id: int) -> None:
    row = session.get(RouteClosure, closure_id)
    if row is None:
        raise AvailabilityError(f"closure {closure_id} not found")
    audit(session, by, "route_reopened", _label(row), _audit_json(row))
    session.delete(row)
    session.commit()


def closure_json(c: RouteClosure) -> dict[str, Any]:
    return {"id": c.id, "place": c.place, "to": c.to_place, "date_from": c.date_from,
            "date_to": c.date_to, "reason": c.reason, "note": c.note, "set_by": c.set_by,
            "set_at": c.set_at, "start": hhmm(c.start_min), "end": hhmm(c.end_min),
            "permanent": c.permanent}


def row_json(r: Availability) -> dict[str, Any]:
    return {"day": r.day, "aircraft": r.aircraft, "hours": r.hours, "halt_min": r.halt_min,
            "start_min": r.start_min, "end_min": r.end_min, "note": r.note, "set_by": r.set_by, "set_at": r.set_at}


# ---- the weekly Heptr report ------------------------------------------------------------

WEEK_DAYS = 7


def week_days(cfg: Config, start: date) -> list[date]:
    """The days of the week from `start` that are in the planning period."""
    return [d for d in (start + timedelta(days=k) for k in range(WEEK_DAYS))
            if cfg.calendar.start <= d <= cfg.calendar.end]


def latest_week(session: Session) -> WeekReport | None:
    """The week report put in last: the one the DIV_AQ sees."""
    return session.scalar(select(WeekReport).order_by(WeekReport.set_at.desc(),
                                                      WeekReport.id.desc()))


def week_json(session: Session, cfg: Config, start: date) -> dict[str, Any]:
    """One week, day by day and helicopter by helicopter, in one table: the hours each can
    fly, its flying timings and remarks, with the places and routes not available."""
    days = week_days(cfg, start)
    end = start + timedelta(days=WEEK_DAYS - 1)
    rep = session.scalar(select(WeekReport).where(WeekReport.week_start == start))
    rows = {(r.day, r.aircraft): r for r in availability_rows(session, start, end)}
    first, last = _flying_day(cfg)
    cells = []
    for d in days:
        for a in cfg.fleet.aircraft:
            r = rows.get((d, a.id))
            cells.append({"day": d, "aircraft": a.id,
                          "hours": r.hours if r else a.daily_flying_limit_h,
                          "start": hhmm(r.start_min if r and r.start_min is not None else first),
                          "end": hhmm(r.end_min if r and r.end_min is not None else last),
                          "timed": bool(r and r.start_min is not None),
                          "note": r.note if r else "", "set": r is not None})
    return {"week": {"start": start, "end": end, "published": rep is not None,
                     "remarks": rep.remarks if rep else "",
                     "set_by": rep.set_by if rep else None, "set_at": rep.set_at if rep else None},
            "days": days,
            "aircraft": [{"id": a.id, "home": a.home, "unit": cfg.unit_of_base(a.bases[0]).label,
                          "daily_limit_h": a.daily_flying_limit_h} for a in cfg.fleet.aircraft],
            "flying_day": {"start": hhmm(first), "end": hhmm(last)},
            "cells": cells,
            "closures": [closure_json(c) for c in closure_rows(session, start, end)]}


def save_week(session: Session, cfg: Config, by: str, start: date, remarks: str,
              rows: list[dict[str, Any]]) -> WeekReport:
    """Put in one week: for each day and helicopter the hours it can fly (0 = not flying),
    its flying timings (start and end, minutes after midnight; None = the whole flying day)
    and a remark. Every row is checked before anything is saved."""
    days = set(week_days(cfg, start))
    if not days:
        raise AvailabilityError(f"the week from {start} is outside the planning period")
    first, last = _flying_day(cfg)
    seen = set()
    for r in rows:
        d, ac = r["day"], r["aircraft"]
        limit = _limit_h(cfg, ac)
        if d not in days:
            raise AvailabilityError(f"{d} is not in the week from {start:%d %b %Y}")
        if (d, ac) in seen:
            raise AvailabilityError(f"{ac} {d} is given twice")
        seen.add((d, ac))
        h = r["hours"]
        if h is None or not math.isfinite(h) or not 0 <= h <= limit:
            raise AvailabilityError(f"{ac} {d:%d %b}: hours must be from 0 to {limit:g}")
        s, e = r.get("start_min"), r.get("end_min")
        if (s is None) != (e is None):
            raise AvailabilityError(f"{ac} {d:%d %b}: give both the start and the end time")
        if s is not None and not first <= s < e <= last:
            raise AvailabilityError(
                f"{ac} {d:%d %b}: flying timings must be within {hhmm(first)}-{hhmm(last)} hrs "
                "and end after they start")
    for r in rows:
        d, ac = r["day"], r["aircraft"]
        s, e = r.get("start_min"), r.get("end_min")
        if (s, e) == (first, last):
            s = e = None                    # the whole flying day
        old = session.scalar(select(Availability).where(Availability.day == d,
                                                        Availability.aircraft == ac))
        set_availability(session, cfg, by, d, ac, round(r["hours"], 2), r.get("note") or "",
                         old.halt_min if old else None)
        set_timing(session, cfg, by, d, ac, s, e)
    rep = session.scalar(select(WeekReport).where(WeekReport.week_start == start))
    if rep is None:
        rep = WeekReport(week_start=start, remarks=remarks, set_by=by)
        session.add(rep)
    else:
        rep.remarks, rep.set_by, rep.set_at = remarks, by, utcnow()
    audit(session, by, "week_report", f"week from {start}", {"rows": len(rows), "remarks": remarks})
    session.commit()
    return rep
