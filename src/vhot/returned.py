"""Demand returned by a sortie the Heptr Management Officer reports as not completed.

Every load the sortie carried goes back to its BAQ as a new demand list (one per BAQ and
base), so the DIV_AQ sees it in the Demand List. Nothing in it is changed: each line keeps
its route, passengers, cargo, priority and its own demand date (since 1.9.0; it is not moved
to another date). The list awaits the DIV_AQ's approval, like any demand list; once approved,
the next day's plan takes it with the other demand still waiting, older demand first. The
DIV_AQ may also remove it. A round trip flown both ways on this sortie comes back as one round trip.

If the report is changed afterwards (to completed or amended), the returned lists are
withdrawn, unless a plan already approved uses them: then the change is refused.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vhot.auth import audit
from vhot.db import DemandLine, DemandList, PlanRun, SortieRow, utcnow
from vhot.plan import clock
from vhot.routes import attribute


class ReturnError(Exception):
    """A change to a sortie's report that would undo demand already planned again."""


def returned_lists(session: Session, sortie_id: int) -> list[DemandList]:
    return list(session.scalars(select(DemandList).where(
        DemandList.returned_from_sortie == sortie_id, DemandList.status == "active")))


def _approved_plan_using(session: Session, list_ids: set[int]) -> PlanRun | None:
    for run in session.scalars(select(PlanRun).where(PlanRun.approval == "approved")):
        if any(ln.get("list_id") in list_ids for ln in run.demand_lines or []):
            return run
    return None


def check_change(session: Session, sortie: SortieRow, new_status: str) -> None:
    """Refuse turning a not-completed sortie into a flown one when its returned demand is
    already in an approved plan (the loads would be flown twice)."""
    if sortie.completion != "not_completed" or new_status == "not_completed":
        return
    lists = returned_lists(session, sortie.id)
    run = _approved_plan_using(session, {dl.id for dl in lists})
    if run is not None:
        raise ReturnError(
            f"the loads of this sortie were returned to the demand (list "
            f"{', '.join(str(dl.id) for dl in lists)}) and are already in approved plan {run.id}. "
            "Cancel that plan first, or leave this sortie as not completed")


def first_free_day(session: Session, calendar: Any, after: date) -> date:
    """The first flying day after `after` and after the last day of every approved plan."""
    last = after
    for run in session.scalars(select(PlanRun).where(PlanRun.approval == "approved")):
        days = [s.day for s in run.sorties]
        if days:
            last = max(last, max(days))
    d = last + timedelta(days=1)
    for _ in range(400):
        if calendar.is_operational(d) or not calendar.contains(d):
            return d
        d += timedelta(days=1)
    return d


def _lines(sortie: SortieRow, shares: list[list[dict[str, Any]]]) -> dict[tuple[str, int], list[dict]]:
    """(baq, original list id) -> the loads to return, as demand lines."""
    out: dict[tuple[str, int], list[dict]] = {}
    stops = sortie.stops or []
    used_back: set[int] = set()
    for n, x in enumerate(stops):
        if n in used_back:
            continue
        trip, halt = x.get("trip", ""), x.get("halt", 0)
        origin = x.get("from") or sortie.base
        for share in (shares[n] if n < len(shares) else []):
            dd = x.get("demand_day") or sortie.demand_day
            line = {"from": origin, "to": x["helipad"], "priority": x["priority"],
                    "day": dd if isinstance(dd, date) else date.fromisoformat(dd),
                    "passengers": int(share["passengers"]), "cargo_kg": float(share["cargo_kg"]),
                    "round_halt_min": None}
            if trip == "out":
                # its way back on this sortie too: one round trip
                for m in range(n + 1, len(stops)):
                    y = stops[m]
                    if (m not in used_back and y.get("trip") == "back" and y["helipad"] == origin
                            and (y.get("from") or sortie.base) == x["helipad"]
                            and y["priority"] == x["priority"] and y.get("halt", 0) == halt):
                        used_back.add(m)
                        line["round_halt_min"] = int(halt or 0)
                        break
            out.setdefault((share["baq"], share["list_id"]), []).append(line)
    return out


def return_demand(session: Session, sortie: SortieRow, user: str, calendar: Any,
                  today: date) -> list[DemandList]:
    """The sortie was reported not completed: give its loads back as new demand lists."""
    if returned_lists(session, sortie.id):
        return []                                   # already returned (report edited again)
    run = sortie.run
    shares = attribute(run).get(sortie.id, [])
    per_list = _lines(sortie, shares)
    if not per_list:
        return []
    made: list[DemandList] = []
    groups: dict[tuple[str, str], list[dict]] = {}
    for (baq, list_id), lines in per_list.items():
        old = session.get(DemandList, list_id)
        base = old.base if old else sortie.base
        groups.setdefault((baq, base), []).extend(lines)
    what = (f"sortie {clock(sortie.takeoff)} {sortie.aircraft} of {sortie.day:%d %b %Y} "
            f"not completed")
    for (baq, base), lines in groups.items():
        dl = DemandList(base=base, created_by=baq, created_role="BAQ", status="active",
                        title=f"Returned: {what}"[:200], created_at=utcnow(),
                        source_name=f"returned by {user.upper()}: "
                                    f"{sortie.completion_note or 'not completed'}"[:255],
                        returned_from_sortie=sortie.id)
        for ln in lines:
            dl.lines.append(DemandLine(
                day=ln["day"], from_place="" if ln["from"] == base else ln["from"], helipad=ln["to"],
                round_halt_min=ln["round_halt_min"], passengers=ln["passengers"],
                cargo_kg=ln["cargo_kg"], priority=ln["priority"],
                requested_priority=ln["priority"]))
        session.add(dl)
        session.flush()
        audit(session, user, "demand_returned",
              f"list {dl.id} ({base}, {baq}) from sortie {sortie.id}",
              {"days": sorted({x["day"].isoformat() for x in lines}), "lines": len(lines),
               "passengers": sum(x["passengers"] for x in lines),
               "cargo_kg": sum(x["cargo_kg"] for x in lines)})
        made.append(dl)
    return made


def withdraw_returned(session: Session, sortie: SortieRow, user: str) -> list[DemandList]:
    """The sortie is no longer reported not completed: its returned lists are withdrawn."""
    lists = returned_lists(session, sortie.id)
    for dl in lists:
        dl.status = "withdrawn"
        audit(session, user, "demand_return_undone",
              f"list {dl.id} ({dl.base}, {dl.created_by}) from sortie {sortie.id}",
              {"now": sortie.completion})
    return lists
