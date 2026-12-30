"""Alerts for the DIV_AQ (1.6.0).

When the Heptr Management Officer (or the ADMIN) changes something that touches sorties of
an approved plan, from today on, the DIV_AQ gets an alert: a helicopter's hours or flying
timings, a no-flying day, a route or place not available, the halting times, flight times,
load capacity or fuel, or a sortie's report. Each line says what changed and which approved
sorties it touches; a line the approved sorties can no longer be flown as planned with is
marked a conflict. The DIV_AQ marks the alert seen. Nothing here changes a plan.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from vhot.config import Config
from vhot.db import Alert, Availability, NoFlyingDay, PlanRun, SortieRow, utcnow
from vhot.plan import clock

# a heli-day's state: (hours or None = full limit, start_min, end_min, no-flying reason or None)
State = tuple[float | None, int | None, int | None, str | None]

REPORT_WORDS = {"completed": "Completed", "not_completed": "Not completed", "amended": "Amended",
                "": "not reported"}


def _approved(session: Session, t: date, date_to: date | None = None) -> list[SortieRow]:
    q = (select(SortieRow).join(PlanRun, SortieRow.run_id == PlanRun.id)
         .where(PlanRun.approval == "approved", SortieRow.day >= t)
         .order_by(SortieRow.day, SortieRow.aircraft, SortieRow.takeoff))
    if date_to is not None:
        q = q.where(SortieRow.day <= date_to)
    return [s for s in session.scalars(q) if s.completion != "not_completed"]


def _hm(m: int) -> str:
    return f"{m // 60} h {m % 60:02d} min"


def _window(s: SortieRow) -> tuple[int, int]:
    first = s.transit_depart if s.transit_depart is not None else s.takeoff
    last = s.landing + (s.service_min or 0) + (s.home_refuel_min or 0) + (s.return_min or 0)
    return first, last


def _places(s: SortieRow) -> set[str]:
    out = {s.base, s.end_base or s.base}
    out |= {p for p in (s.transit_from, s.return_to) if p}
    for st in s.stops or []:
        out |= {p for p in (st.get("helipad"), st.get("from")) if p}
    out |= {p.strip() for p in (s.helipad or "").split(">") if p.strip()}
    return out


def _label(s: SortieRow) -> str:
    return f"{s.aircraft} {s.day:%d %b} {clock(s.takeoff)} {s.base} > {s.helipad} (plan {s.run_id})"


def _add(session: Session, by: str, kind: str, title: str, lines: list[dict[str, Any]],
         plans: Iterable[int]) -> Alert | None:
    if not lines:
        return None
    a = Alert(created_at=utcnow(), by_user=by, kind=kind, title=title, lines=lines,
              plans=sorted(set(plans)), conflict=any(x["conflict"] for x in lines))
    session.add(a)
    session.commit()
    return a


# ---- helicopter hours, timings, no-flying days -----------------------------------------

def heli_state(session: Session, cfg: Config, cells: Iterable[tuple[date, str]]) -> dict[tuple, State]:
    """The state of each (day, aircraft) now; aircraft "" (the whole fleet) means every one."""
    keys = set()
    for d, ac in cells:
        keys |= {(d, a.id) for a in cfg.fleet.aircraft} if not ac else {(d, ac)}
    if not keys:
        return {}
    days = {d for d, _ in keys}
    lo, hi = min(days), max(days)
    av = {(r.day, r.aircraft): r for r in session.scalars(
        select(Availability).where(Availability.day >= lo, Availability.day <= hi))}
    nf = {(r.day, r.aircraft): r for r in session.scalars(
        select(NoFlyingDay).where(NoFlyingDay.day >= lo, NoFlyingDay.day <= hi))}
    out = {}
    for d, ac in keys:
        r, n = av.get((d, ac)), nf.get((d, "")) or nf.get((d, ac))
        out[(d, ac)] = (r.hours if r else None, r.start_min if r else None,
                        r.end_min if r else None, (n.reason or "no reason given") if n else None)
    return out


def _describe(st: State, limit_h: float) -> str:
    hours, s, e, nofly = st
    if nofly is not None:
        return f"no-flying day ({nofly})"
    if hours is not None and hours <= 0:
        return "0 h, not flying"
    text = f"{(hours if hours is not None else limit_h):g} h"
    if s is not None and e is not None:
        text += f", {clock(s)}-{clock(e)}"
    return text


def notify_heli(session: Session, cfg: Config, by: str, what: str, before: dict[tuple, State],
                t: date) -> Alert | None:
    """After a change of hours, timings or no-flying days: compare each (day, aircraft) with
    `before` (heli_state taken before the change) and alert on the changed ones that approved
    sorties fly, from today on."""
    keys = [k for k in before if k[0] >= t]
    if not keys:
        return None
    after = heli_state(session, cfg, keys)
    changed = {k for k in keys if before[k] != after.get(k)}
    if not changed:
        return None
    lo, hi = min(d for d, _ in changed), max(d for d, _ in changed)
    by_cell: dict[tuple, list[SortieRow]] = {}
    for s in _approved(session, max(lo, t), hi):
        if (s.day, s.aircraft) in changed:
            by_cell.setdefault((s.day, s.aircraft), []).append(s)
    limits = {a.id: a.daily_flying_limit_h for a in cfg.fleet.aircraft}
    lines, plans = [], set()
    for (d, ac), rows in sorted(by_cell.items()):
        full = limits.get(ac, 0)
        now, was = after[(d, ac)], before[(d, ac)]
        flown = sum(s.flying_min for s in rows)
        hours, start, end, nofly = now
        limit = 0 if nofly is not None else round(min(full, hours if hours is not None else full) * 60)
        first = min(_window(s)[0] for s in rows)
        last = max(_window(s)[1] for s in rows)
        problems = []
        if flown > limit:
            problems.append(f"{_hm(flown)} planned")
        elif start is not None and end is not None and (first < start or last > end):
            problems.append(f"sorties planned {clock(first)}-{clock(last)}")
        run_ids = sorted({s.run_id for s in rows})
        plans |= set(run_ids)
        text = (f"{ac} on {d:%a %d %b %Y}: now {_describe(now, full)} (was {_describe(was, full)}). "
                f"{len(rows)} approved sortie{'s' if len(rows) != 1 else ''}, {_hm(flown)}, "
                f"plan {', '.join(map(str, run_ids))}")
        if problems:
            text += f": cannot be flown as approved ({problems[0]})"
        lines.append({"text": text, "conflict": bool(problems)})
    return _add(session, by, "heli", what, lines, plans)


# ---- routes and places not available ---------------------------------------------------

def notify_closure(session: Session, by: str, what: str, place: str, to: str, d1: date,
                   d2: date, start: int | None, end: int | None, t: date,
                   opened: bool = False) -> Alert | None:
    """A route or place closed (or opened again): the approved sorties that go there."""
    lines, plans = [], set()
    for s in _approved(session, max(d1, t), d2):
        ps = _places(s)
        if place not in ps or (to and to not in ps):
            continue
        a, b = _window(s)
        if start is not None and end is not None and (b <= start or a >= end):
            continue
        plans.add(s.run_id)
        lines.append({"text": f"{_label(s)} goes to {place}{(' - ' + to) if to else ''}"
                              + (": open again" if opened else ": cannot be flown as approved"),
                      "conflict": not opened})
    return _add(session, by, "closure", what, lines, plans)


# ---- settings the Heptr Management Officer keeps ---------------------------------------

def change_text(c: dict[str, Any]) -> str:
    """One changed setting, e.g. {"aircraft": "HEP-1", "before_kg": 500, "after_kg": 450}
    -> "HEP-1: 500 -> 450 kg"."""
    who = " ".join(str(c[k]) for k in ("aircraft", "place", "from", "to") if c.get(k))
    for k in c:
        if k.startswith("before_"):
            unit = k.removeprefix("before_")
            a, b = c.get(k), c.get("after_" + unit)
            show = lambda v: "-" if v is None else f"{v:g}" if isinstance(v, float) else str(v)
            text = f"{who}: {show(a)} -> {show(b)} {unit}".strip()
            if c.get("enabled") is False:
                text += " (route disabled)"
            return text
    return who or ", ".join(f"{k} {v}" for k, v in c.items())


def notify_settings(session: Session, by: str, what: str, aircraft: Iterable[str] | None,
                    t: date, changes: list[str] | None = None) -> Alert | None:
    """Halting times, flight times, load capacity or fuel changed: the approved sorties from
    today on were planned with the earlier figures."""
    acs = set(aircraft) if aircraft is not None else None
    rows = [s for s in _approved(session, t) if acs is None or s.aircraft in acs]
    if not rows:
        return None
    plans = sorted({s.run_id for s in rows})
    helis = sorted({s.aircraft for s in rows})
    text = (f"{len(rows)} approved sortie{'s' if len(rows) != 1 else ''} from today on "
            f"({', '.join(helis)}; plan {', '.join(map(str, plans))}) were planned with the earlier "
            "figures. Check them, or cancel the plan and plan again.")
    lines = [{"text": "Changed: " + "; ".join(changes[:20]) + (f" and {len(changes) - 20} more" if len(changes) > 20 else ""),
              "conflict": False}] if changes else []
    return _add(session, by, "settings", what, lines + [{"text": text, "conflict": False}], plans)


# ---- sortie reports --------------------------------------------------------------------

def notify_report(session: Session, by: str, s: SortieRow, before: str, note: str) -> Alert | None:
    """A sortie reported Not completed or Amended, or a report changed."""
    after = s.completion or ""
    if after == before or (not before and after == "completed"):
        return None
    if before:
        text = f"{_label(s)}: report changed from {REPORT_WORDS.get(before, before)} to {REPORT_WORDS.get(after, after)}"
    else:
        text = f"{_label(s)}: reported {REPORT_WORDS.get(after, after)}"
    if note:
        text += f" ({note})"
    if after == "not_completed":
        text += ". Its loads come back to the Demand List for approval"
    return _add(session, by, "report", "Sortie report", [{"text": text, "conflict": after == "not_completed"}],
                [s.run_id])


def alert_json(a: Alert) -> dict[str, Any]:
    return {"id": a.id, "at": a.created_at, "by": a.by_user, "kind": a.kind, "title": a.title,
            "lines": a.lines or [], "plans": a.plans or [], "conflict": a.conflict,
            "seen": a.seen_at is not None, "seen_by": a.seen_by or None, "seen_at": a.seen_at}
