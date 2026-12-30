"""Demand lists: each BAQ submits lists for its base(s). Two BAQs at the same base are
different people: each sees and withdraws only their own lists. The DIV_AQ sees every BAQ's
lists separately, approves them and may change only the priority of a line. Plans are built
from the approved lists.

A list is stored line by line. The priority the BAQ asked for is kept next to the
priority in force, and every change is in the audit log.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from vhot.auth import audit, can, may_submit_for
from vhot.config import Config
from vhot.db import DemandLine, DemandList, User, utcnow
from vhot.demand import Priority, load_demand_bytes, parse_priority
from vhot.report import Report

CSV_HEADER = ("date", "base", "from", "helipad", "passengers", "cargo_kg", "priority", "trip",
              "halt_min")


class DemandError(Exception):
    """A refused demand request; `issues` carries file problems, if any."""

    def __init__(self, message: str, report: Report | None = None):
        super().__init__(message)
        self.report = report


def lines_to_csv(lines: list[dict[str, Any]]) -> bytes:
    """Rows typed in the web app, as a demand CSV the normal reader checks."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(CSV_HEADER)
    for ln in lines:
        w.writerow([ln.get(k, "") if ln.get(k) is not None else "" for k in CSV_HEADER])
    return out.getvalue().encode()


def check_list(cfg: Config, base: str, data: bytes, name: str):
    """Read a list for `base`: rows may leave out the base, but may not name another."""
    if base not in cfg.base_ids:
        raise DemandError(f"unknown base {base!r}")
    demand, report = load_demand_bytes(data, name, cfg, default_base=base)
    for rec in demand.records:
        if rec.base != base:
            report.error("WRONG_BASE", f"this list is for {base}; a row names {rec.base}",
                         f"{rec.day} {rec.helipad}")
    return demand, report


def create_list(session: Session, cfg: Config, user: User, *, base: str, data: bytes,
                name: str, title: str = "") -> DemandList:
    if not may_submit_for(user, base):
        raise DemandError(f"{user.username} may not submit demand for {base}")
    demand, report = check_list(cfg, base, data, name)
    if not report.ok:
        raise DemandError("the demand list has errors", report)
    if not demand.records:
        raise DemandError("the demand list has no passengers or cargo")
    dl = DemandList(base=base, title=title.strip()[:200] or name, created_by=user.username,
                    created_role=user.role, source_name=name[:255])
    for rec in demand.records:
        dl.lines.append(DemandLine(day=rec.day, from_place=rec.origin, helipad=rec.helipad,
                                   round_halt_min=rec.round_halt, passengers=rec.passengers,
                                   cargo_kg=rec.cargo_kg, priority=rec.priority.value,
                                   requested_priority=rec.priority.value))
    session.add(dl)
    session.flush()
    audit(session, user.username, "demand_submit", f"list {dl.id} ({base})",
          {"lines": len(dl.lines), "passengers": sum(r.passengers for r in demand.records),
           "cargo_kg": sum(r.cargo_kg for r in demand.records)})
    session.commit()
    return dl


def visible_lists(session: Session, user: User, *, base: str | None = None,
                  include_withdrawn: bool = True) -> list[DemandList]:
    q = select(DemandList).order_by(DemandList.id.desc())
    if not can(user, "view_all"):
        q = q.where(DemandList.created_by == user.username)
    if base:
        q = q.where(DemandList.base == base)
    if not include_withdrawn:
        q = q.where(DemandList.status == "active")
    return list(session.scalars(q))


def get_list(session: Session, user: User, list_id: int) -> DemandList:
    dl = session.get(DemandList, list_id)
    if dl is None or not (can(user, "view_all") or dl.created_by == user.username):
        raise DemandError(f"demand list {list_id} not found")
    return dl


def withdraw_list(session: Session, user: User, list_id: int, note: str = "") -> DemandList:
    dl = get_list(session, user, list_id)
    if dl.created_by != user.username:
        raise DemandError("only the BAQ who submitted a list may withdraw it")
    if dl.status != "active":
        raise DemandError("the list is already withdrawn")
    if dl.approved_at is not None:
        raise DemandError("the DIV_AQ has approved this list; it can no longer be withdrawn")
    dl.status = "withdrawn"
    audit(session, user.username, "demand_withdraw", f"list {dl.id} ({dl.base})", {"note": note})
    session.commit()
    return dl


def remove_list(session: Session, user: User, list_id: int, note: str = "") -> DemandList:
    """The DIV_AQ removes any BAQ's list, approved or not. It stays on record as withdrawn
    and is left out of new plans; plans already made keep what they used."""
    if not can(user, "demand_remove"):
        raise DemandError("only the DIV_AQ may remove a demand list")
    dl = get_list(session, user, list_id)
    if dl.status != "active":
        raise DemandError("the list is already withdrawn")
    dl.status = "withdrawn"
    audit(session, user.username, "demand_remove",
          f"list {dl.id} ({dl.base}, {dl.created_by})",
          {"note": note, "was_approved": dl.approved_at is not None,
           "lines": sum(ln.removed_at is None for ln in dl.lines)})
    session.commit()
    return dl


def remove_line(session: Session, user: User, line_id: int, note: str = "") -> DemandLine:
    """The DIV_AQ removes one line of a list, approved or not. The line stays on record
    (marked removed) and is left out of new plans."""
    if not can(user, "demand_remove"):
        raise DemandError("only the DIV_AQ may remove a demand line")
    line = session.get(DemandLine, line_id)
    if line is None:
        raise DemandError(f"demand line {line_id} not found")
    if line.list.status != "active":
        raise DemandError("the list is withdrawn")
    if line.removed_at is not None:
        raise DemandError("the line is already removed")
    line.removed_by, line.removed_at = user.username, utcnow()
    audit(session, user.username, "demand_line_remove",
          f"list {line.list_id} line {line.id}: {line.from_place or line.list.base} to "
          f"{line.helipad} {line.day}",
          {"note": note, "passengers": line.passengers, "cargo_kg": line.cargo_kg,
           "priority": line.priority})
    session.commit()
    return line


def approve_list(session: Session, user: User, list_id: int) -> DemandList:
    """The DIV_AQ approves a list; from then on plans use it."""
    if not can(user, "demand_approve"):
        raise DemandError("only the DIV_AQ may approve demand lists")
    dl = get_list(session, user, list_id)
    if dl.status != "active":
        raise DemandError("the list is withdrawn")
    if dl.approved_at is not None:
        raise DemandError("the list is already approved")
    dl.approved_by, dl.approved_at = user.username, utcnow()
    audit(session, user.username, "demand_approve", f"list {dl.id} ({dl.base}, {dl.created_by})",
          {"lines": sum(ln.removed_at is None for ln in dl.lines)})
    session.commit()
    return dl


def set_priority(session: Session, user: User, line_id: int, priority: str) -> DemandLine:
    if not can(user, "demand_priority"):
        raise DemandError("only the DIV_AQ may change priorities")
    prio = parse_priority(priority)
    if prio is None:
        raise DemandError("priority must be I or II")
    line = session.get(DemandLine, line_id)
    if line is None:
        raise DemandError(f"demand line {line_id} not found")
    if line.list.status != "active":
        raise DemandError("the list is withdrawn")
    if line.removed_at is not None:
        raise DemandError("the line is removed")
    if line.priority != prio.value:
        audit(session, user.username, "priority_change",
              f"list {line.list_id} line {line.id}: {line.from_place or line.list.base} to "
              f"{line.helipad} {line.day}",
              {"from": line.priority, "to": prio.value, "requested": line.requested_priority})
        line.priority = prio.value
        session.commit()
    return line


def active_demand_csv(session: Session, date_from: date, date_to: date,
                      units_bases: set[str] | None = None, list_ids: list[int] | None = None,
                      line_ids: list[int] | None = None
                      ) -> tuple[bytes, list[int], int, list[dict[str, Any]]]:
    """Every line of an approved, active list in the date range (only the chosen lists and
    the chosen lines, if given), summed per date, base, post and priority, as a demand CSV.
    Returns the CSV, the list ids used, the number of lines and a snapshot of each line."""
    q = (select(DemandLine).join(DemandList)
         .where(DemandList.status == "active", DemandList.approved_at.is_not(None),
                DemandLine.removed_at.is_(None),
                DemandLine.day >= date_from, DemandLine.day <= date_to)
         .order_by(DemandList.id, DemandLine.id))
    if units_bases is not None:
        q = q.where(DemandList.base.in_(units_bases))
    # Whole lists and single lines together: a line is in if either picks it.
    if list_ids is not None and line_ids is not None:
        q = q.where(or_(DemandList.id.in_(list_ids), DemandLine.id.in_(line_ids)))
    elif list_ids is not None:
        q = q.where(DemandList.id.in_(list_ids))
    elif line_ids is not None:
        q = q.where(DemandLine.id.in_(line_ids))
    lines = list(session.scalars(q))
    total: dict[tuple, list[float]] = defaultdict(lambda: [0, 0.0])
    for ln in lines:
        key = (ln.day, ln.list.base, ln.from_place or "", ln.helipad, ln.priority,
               ln.round_halt_min)
        total[key][0] += ln.passengers
        total[key][1] += ln.cargo_kg
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(CSV_HEADER)
    order = {Priority.I.value: 0, Priority.II.value: 1}
    for (d, base, origin, post, prio, halt), (pax, kg) in sorted(
            total.items(), key=lambda kv: (*kv[0][:4], order[kv[0][4]],
                                           -1 if kv[0][5] is None else kv[0][5])):
        w.writerow([d.isoformat(), base, origin, post, int(pax), f"{kg:g}", prio,
                    "" if halt is None else "round", "" if halt is None else halt])
    snapshot = [{"line_id": ln.id, "list_id": ln.list_id, "baq": ln.list.created_by,
                 "base": ln.list.base, "day": ln.day.isoformat(), "helipad": ln.helipad,
                 "from": ln.from_place or ln.list.base,
                 "priority": ln.priority, "passengers": ln.passengers, "cargo_kg": ln.cargo_kg}
                | ({"round_halt": ln.round_halt_min} if ln.round_halt_min is not None else {})
                for ln in lines]
    return out.getvalue().encode(), sorted({ln.list_id for ln in lines}), len(lines), snapshot


def list_json(dl: DemandList, with_lines: bool = False) -> dict[str, Any]:
    """A list with its totals. Lines the DIV_AQ removed are not counted and not in "items";
    they are in "removed_items"."""
    lines = [ln for ln in dl.lines if ln.removed_at is None]
    out = {"id": dl.id, "base": dl.base, "title": dl.title, "created_by": dl.created_by,
           "created_role": dl.created_role, "created_at": dl.created_at, "status": dl.status,
           "approved_by": dl.approved_by or None, "approved_at": dl.approved_at,
           "source_name": dl.source_name, "returned_from_sortie": dl.returned_from_sortie,
           "lines": len(lines), "removed_lines": len(dl.lines) - len(lines),
           "passengers": sum(ln.passengers for ln in lines),
           "round_trips": sum(ln.round_halt_min is not None for ln in lines),
           "cargo_kg": sum(ln.cargo_kg for ln in lines),
           "first_day": min((ln.day for ln in lines), default=None),
           "last_day": max((ln.day for ln in lines), default=None),
           "priority_changed": sum(ln.priority != ln.requested_priority for ln in lines)}
    if with_lines:
        def item(ln: DemandLine) -> dict[str, Any]:
            return {"id": ln.id, "day": ln.day, "from": ln.from_place or dl.base,
                    "helipad": ln.helipad,
                    "trip": "one-way" if ln.round_halt_min is None else "round",
                    "halt_min": ln.round_halt_min,
                    "passengers": ln.passengers, "cargo_kg": ln.cargo_kg,
                    "priority": ln.priority, "requested_priority": ln.requested_priority}
        out["items"] = [item(ln) for ln in lines]
        out["removed_items"] = [item(ln) | {"removed_by": ln.removed_by, "removed_at": ln.removed_at}
                                for ln in dl.lines if ln.removed_at is not None]
    return out


# ---- one-day plans: the demand still to fly ----------------------------------------------

def carried_by_plans(session: Session, skip_run: int | None = None) -> dict[int, list[float]]:
    """demand line id -> [passengers, cargo kg] already in approved plans (flown, or still
    to fly). A sortie reported not completed carries nothing, unless its loads were given
    back as a returned list (then the returned list's lines stand for them)."""
    from vhot.db import PlanRun, SortieRow
    from vhot.routes import line_carried
    returned = set(session.scalars(select(DemandList.returned_from_sortie).where(
        DemandList.returned_from_sortie.is_not(None))))
    out: dict[int, list[float]] = {}
    q = select(PlanRun).where(PlanRun.approval == "approved")
    if skip_run is not None:
        q = q.where(PlanRun.id != skip_run)
    for run in session.scalars(q):
        skip = {s.id for s in run.sorties
                if s.completion == "not_completed" and s.id not in returned}
        for line_id, (p, c) in line_carried(run, skip).items():
            got = out.setdefault(line_id, [0, 0.0])
            got[0] += p
            got[1] += c
    return out


def open_demand(session: Session, day: date, skip_run: int | None = None,
                ) -> list[dict[str, Any]]:
    """Every approved, active demand line dated on `day` or earlier, with what is still to
    fly (its loads less what approved plans carry; `skip_run` is a plan about to be
    replaced, whose loads count as still to fly). Oldest first."""
    carried = carried_by_plans(session, skip_run)
    q = (select(DemandLine).join(DemandList)
         .where(DemandList.status == "active", DemandList.approved_at.is_not(None),
                DemandLine.removed_at.is_(None), DemandLine.day <= day)
         .order_by(DemandLine.day, DemandList.id, DemandLine.id))
    out = []
    for ln in session.scalars(q):
        done_p, done_c = carried.get(ln.id, (0, 0.0))
        pax = max(0, ln.passengers - int(done_p))
        kg = round(max(0.0, ln.cargo_kg - done_c), 2)
        if pax <= 0 and kg < 0.01:
            continue
        dl = ln.list
        out.append({"line_id": ln.id, "list_id": dl.id, "list_title": dl.title,
                    "baq": dl.created_by, "base": dl.base, "day": ln.day.isoformat(),
                    "from": ln.from_place or dl.base, "helipad": ln.helipad,
                    "priority": ln.priority, "passengers": pax, "cargo_kg": kg,
                    "line_passengers": ln.passengers, "line_cargo_kg": ln.cargo_kg,
                    "returned": dl.returned_from_sortie is not None}
                   | ({"round_halt": ln.round_halt_min} if ln.round_halt_min is not None else {}))
    return out


def plan_demand_csv(lines: list[dict[str, Any]]) -> bytes:
    """The demand CSV for a plan from open_demand lines (what is still to fly), summed per
    date, base, post and priority."""
    total: dict[tuple, list[float]] = defaultdict(lambda: [0, 0.0])
    for ln in lines:
        origin = "" if ln["from"] == ln["base"] else ln["from"]
        key = (ln["day"], ln["base"], origin, ln["helipad"], ln["priority"], ln.get("round_halt"))
        total[key][0] += ln["passengers"]
        total[key][1] += ln["cargo_kg"]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(CSV_HEADER)
    order = {Priority.I.value: 0, Priority.II.value: 1}
    for (d, base, origin, post, prio, halt), (pax, kg) in sorted(
            total.items(), key=lambda kv: (*kv[0][:4], order[kv[0][4]],
                                           -1 if kv[0][5] is None else kv[0][5])):
        w.writerow([d, base, origin, post, int(pax), f"{kg:g}", prio,
                    "" if halt is None else "round", "" if halt is None else halt])
    return out.getvalue().encode()
