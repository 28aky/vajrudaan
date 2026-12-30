"""Plan runs, approvals and the flying-hour ledger.

Hours have three states:

* planned  - sorties in a plan run. Drafts are what-ifs and never touch the ledger.
* authorized - written to the ledger when a run is approved; reversed (negative rows)
  if the run is cancelled.
* actual   - written to the ledger when hours flown are recorded for a sortie.

Committed hours per pool = actual hours + authorized hours of sorties with no actual
recorded yet. New plans start from the committed hours, so they only spend what is left.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vhot.config import Config
from vhot.cpsat import SolverSettings, plan_cpsat
from vhot.db import LedgerEntry, PlanRun, SortieRow, UnmetRow, utcnow
from vhot.demand import Priority, load_demand_bytes
from vhot.greedy import plan_greedy
from vhot.plan import (Drop, Plan, Sortie, Unmet, availability_from_json, closures_from_json,
                       no_fly_from_json,
                       to_minutes, verify_plan)

ENGINES = ("greedy", "cpsat", "manual")


class StoreError(Exception):
    """A request that breaks a record-keeping rule (shown to the user)."""


# ---- settings snapshot ----------------------------------------------------------

def config_snapshot(cfg: Config) -> dict[str, Any]:
    return {
        "fleet": cfg.fleet.model_dump(mode="json", by_alias=True),
        "budgets": cfg.budgets.model_dump(mode="json"),
        "rules": cfg.rules.model_dump(mode="json"),
        "routes": [r.model_dump(mode="json") for r in cfg.routes],
        "capacity_kg": {a.id: cfg.payload_kg(a.id) for a in cfg.fleet.aircraft},
    } | ({
        # Only when set, so plans made before endurance existed keep their fingerprint.
        "endurance_h": {e.aircraft: e.endurance_h for e in cfg.endurances},
        "refuel_min": {x.place: x.refuel_min for x in cfg.refuels},
    } if cfg.endurances or cfg.refuels else {})


def sha256_json(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


# ---- budget balances --------------------------------------------------------------

@dataclass(frozen=True)
class PoolBalance:
    pool: str
    ceiling_min: int
    authorized_min: int
    actual_min: int
    committed_min: int

    @property
    def remaining_min(self) -> int:
        return self.ceiling_min - self.committed_min


def _sum(session: Session, kind: str) -> dict[str, int]:
    rows = session.execute(select(LedgerEntry.pool, func.coalesce(func.sum(LedgerEntry.minutes), 0))
                           .where(LedgerEntry.kind == kind).group_by(LedgerEntry.pool))
    return {pool: int(total) for pool, total in rows}


def committed_minutes(session: Session) -> dict[str, int]:
    """Actual minutes, plus net authorized minutes of sorties with no actual recorded."""
    actual = _sum(session, "actual")
    flown = select(LedgerEntry.sortie_id).where(LedgerEntry.kind == "actual",
                                                LedgerEntry.sortie_id.is_not(None))
    open_auth = session.execute(
        select(LedgerEntry.pool, func.coalesce(func.sum(LedgerEntry.minutes), 0))
        .where(LedgerEntry.kind == "authorized",
               (LedgerEntry.sortie_id.is_(None)) | (LedgerEntry.sortie_id.not_in(flown)))
        .group_by(LedgerEntry.pool))
    out = dict(actual)
    for pool, total in open_auth:
        out[pool] = out.get(pool, 0) + int(total)
    return out


def balances(session: Session, cfg: Config) -> list[PoolBalance]:
    auth, actual, committed = _sum(session, "authorized"), _sum(session, "actual"), \
        committed_minutes(session)
    return [PoolBalance(p.id, cfg.pool_ceiling_min(p.id), auth.get(p.id, 0), actual.get(p.id, 0),
                        committed.get(p.id, 0)) for p in cfg.budgets.pools]


# ---- plan runs ----------------------------------------------------------------------

def create_run(session: Session, cfg: Config, *, engine: str, demand_name: str,
               demand_bytes: bytes, user: str,
               availability: dict[str, dict[str, Any]] | None = None,
               demand_lines: list[dict[str, Any]] | None = None) -> PlanRun:
    """Queue a plan. `availability` ({"YYYY-MM-DD": {aircraft: hours}}) is kept with the
    run, so it is planned with the hours known when it was requested."""
    if engine not in ENGINES:
        raise StoreError(f"engine must be one of {ENGINES}")
    _, report = load_demand_bytes(demand_bytes, demand_name, cfg)
    if not report.ok:
        raise StoreError("demand file has errors: " + "; ".join(str(i) for i in report.errors[:5]))
    snapshot = config_snapshot(cfg)
    run = PlanRun(engine=engine, created_by=user, demand_name=demand_name,
                  demand_sha256=hashlib.sha256(demand_bytes).hexdigest(),
                  demand_csv=demand_bytes.decode("utf-8-sig"),
                  config_sha256=sha256_json(snapshot), config_snapshot=snapshot,
                  availability=availability or {}, demand_lines=demand_lines or [])
    session.add(run)
    session.commit()
    return run


def execute_run(session: Session, run_id: int, cfg: Config,
                settings: SolverSettings = SolverSettings()) -> PlanRun:
    """Plan a queued run and store the result. Failures are stored on the run, not raised."""
    run = session.get(PlanRun, run_id)
    if run is None:
        raise StoreError(f"plan run {run_id} not found")
    if run.status != "queued":
        raise StoreError(f"plan run {run_id} is {run.status}, not queued")
    run.status = "running"
    session.commit()
    try:
        if sha256_json(config_snapshot(cfg)) != run.config_sha256:
            raise StoreError("the settings changed after this plan was requested; submit it again")
        cfg = cfg.with_no_flying(no_fly_from_json(run.availability))   # nothing flies on them
        demand, report = load_demand_bytes(run.demand_csv.encode(), run.demand_name, cfg)
        if not report.ok:
            raise StoreError("demand file has errors")
        used = committed_minutes(session)
        avail = availability_from_json(run.availability)
        shut = closures_from_json(run.availability)
        only = plan_day(run)
        if run.engine == "cpsat":
            plan = plan_cpsat(cfg, demand, settings, used, avail, shut, only_day=only)
        else:
            plan = plan_greedy(cfg, demand, used, avail, manual_order(run.demand_lines), shut,
                               only_day=only)
        check = verify_plan(plan, cfg, demand, used, avail, shut)
        _store_results(run, plan, demand, cfg)
        run.budget_used_at_start = used
        run.check_errors = [str(i) for i in check.errors]
        run.stats = dict(plan.stats)
        run.status = "done" if check.ok else "failed"
        if not check.ok:
            run.error = "plan failed the hard-rule check"
    except Exception as exc:  # stored for the user; the run is marked failed
        session.rollback()
        run = session.get(PlanRun, run_id)
        run.status = "failed"
        run.error = str(exc) if isinstance(exc, StoreError) else f"{type(exc).__name__}: {exc}"
    run.finished_at = utcnow()
    session.commit()
    return run


def manual_order(lines: list[dict[str, Any]] | None) -> dict[tuple, int]:
    """A manual plan's chosen order: each picked line's (day, base, from, post, priority)
    with its rank (1 = planned first); lines on the same key keep the best rank."""
    out: dict[tuple, int] = {}
    for ln in lines or []:
        if ln.get("rank"):
            key = (date.fromisoformat(ln["day"]), ln["base"], ln.get("from") or ln["base"],
                   ln["helipad"], ln["priority"])
            out[key] = min(out.get(key, ln["rank"]), ln["rank"])
    return out


UNFINISHED = ("queued", "running")


def fail_run(session: Session, run_id: int, reason: str) -> bool:
    """Mark an unfinished run as failed (its job was lost). False if it had already finished."""
    run = session.get(PlanRun, run_id)
    if run is None or run.status not in UNFINISHED:
        return False
    run.status, run.error, run.finished_at = "failed", reason, utcnow()
    session.commit()
    return True


def fail_interrupted(session: Session, reason: str) -> list[int]:
    """Mark every unfinished run as failed; used when in-process jobs died with the server."""
    ids = list(session.scalars(select(PlanRun.id).where(PlanRun.status.in_(UNFINISHED))))
    for run_id in ids:
        fail_run(session, run_id, reason)
    return ids


def _via(cfg: Config | None, s, path: list[str]) -> list[list[str]]:
    """For each hop of the sortie's path, the places flown over (a disabled direct route is
    flown round by other routes)."""
    if cfg is None:
        return [[] for _ in path[1:]]
    return [list(cfg.leg_via(s.aircraft, a, b)) for a, b in zip(path, path[1:])]


def _store_results(run: PlanRun, plan: Plan, demand, cfg: Config | None = None) -> None:
    for s in sorted(plan.sorties, key=lambda s: (s.day, s.start, s.aircraft)):
        route = [{"place": p, "arrive": a, "depart": d} for p, a, d in s.route]
        stops = [{"helipad": x.helipad, "arrive": x.arrive, "depart": x.depart,
                  "passengers": x.passengers, "cargo_kg": x.cargo_kg,
                  "priority": x.priority.value, "demand_day": x.demand_day.isoformat(),
                  "from": s.pickup(x)}
                 | ({"trip": x.trip, "halt": x.halt} if x.trip else {})
                 | ({"ready": x.ready} if x.ready is not None else {})
                 for x in s.drops]
        if s.route:
            names = [r["place"] for r in route]
            hops = _via(cfg, s, [s.base, *names, s.end_base or s.base])
            for r, v in zip(route, hops):
                if v:
                    r["via"] = v
            if hops and hops[-1] and route:
                route[-1]["via_home"] = hops[-1]
        else:
            names = list(dict.fromkeys(x["helipad"] for x in stops))
            hops = _via(cfg, s, [s.base, *names, s.end_base or s.base])
            via_at = dict(zip(names, hops))
            for x in stops:
                if via_at.get(x["helipad"]):
                    x["via"] = via_at[x["helipad"]]
                if hops and hops[-1]:
                    x["via_home"] = hops[-1]
        run.sorties.append(SortieRow(
            day=s.day, aircraft=s.aircraft, base=s.base, helipad=s.helipad, takeoff=s.takeoff,
            landing=s.landing, transit_from=s.transit_from, transit_depart=s.transit_depart,
            transit_min=s.transit_min, service_min=s.service_min, flying_min=s.flying_min,
            passengers=s.passengers, cargo_kg=s.cargo_kg, priority=s.priority.value,
            demand_day=s.demand_day, pool=s.pool, return_to=s.return_to,
            return_min=s.return_min, halt_min=s.halt_min, end_base=s.end_base,
            route=route, stops=stops, refuel_min=s.refuel_min, refuel_at=s.refuel_at,
            home_refuel_min=s.home_refuel_min))
    for u in plan.unmet:
        run.unmet.append(UnmetRow(demand_day=u.demand_day, base=u.base, helipad=u.helipad,
                                  priority=u.priority.value, passengers=u.passengers,
                                  cargo_kg=u.cargo_kg, reason=u.reason, origin=u.origin,
                                  trip=u.trip, halt_min=u.halt))
    days = sorted({s.day for s in plan.sorties})
    run.totals = {
        "sorties": len(plan.sorties),
        "passengers_requested": demand.total_passengers,
        "passengers_flown": plan.passengers,
        "cargo_requested_kg": demand.total_cargo_kg,
        "cargo_flown_kg": plan.cargo_kg,
        "flying_min": plan.flying_min(),
        "flying_min_by_pool": {p: plan.flying_min(p) for p in {s.pool for s in plan.sorties}},
        "flying_min_by_aircraft": {a: sum(s.flying_min for s in plan.sorties if s.aircraft == a)
                                   for a in sorted({s.aircraft for s in plan.sorties})},
        "moves": sum(1 for s in plan.sorties if s.transit_from),
        "carried_forward": plan.carried_forward,
        "unmet_items": len(plan.unmet),
        "first_day": days[0].isoformat() if days else None,
        "last_day": days[-1].isoformat() if days else None,
    }


def row_drops(r: SortieRow) -> tuple[Drop, ...]:
    """A stored sortie's drops (rows from before multi-stop sorties have one stop)."""
    if r.stops:
        return tuple(Drop(x["helipad"], x["arrive"], x["depart"], x["passengers"], x["cargo_kg"],
                          Priority(x["priority"]), date.fromisoformat(x["demand_day"]),
                          "" if x.get("from", r.base) == r.base else x["from"],
                          trip=x.get("trip", ""), halt=x.get("halt", 0), ready=x.get("ready"))
                     for x in r.stops)
    mid = (r.takeoff + r.landing) // 2
    return (Drop(r.helipad, mid, mid, r.passengers, r.cargo_kg, Priority(r.priority),
                 r.demand_day),)


def to_plan(run: PlanRun) -> Plan:
    """Rebuild a Plan from stored rows (for checks and exports)."""
    return Plan(
        sorties=[Sortie(day=r.day, aircraft=r.aircraft, base=r.base,
                        takeoff=r.takeoff, landing=r.landing, pool=r.pool, drops=row_drops(r),
                        transit_from=r.transit_from,
                        transit_depart=r.transit_depart, transit_min=r.transit_min,
                        service_min=r.service_min, flying_min=r.flying_min,
                        return_to=r.return_to, return_min=r.return_min, halt_min=r.halt_min or 0,
                        end_base=r.end_base,
                        route=tuple((x["place"], x["arrive"], x["depart"]) for x in r.route or []),
                        refuel_min=r.refuel_min or 0, refuel_at=r.refuel_at,
                        home_refuel_min=r.home_refuel_min or 0)
                 for r in run.sorties],
        unmet=[Unmet(u.demand_day, u.base, u.helipad, Priority(u.priority), u.passengers,
                     u.cargo_kg, u.reason, u.origin or "", trip=u.trip or "",
                     halt=u.halt_min or 0) for u in run.unmet],
        carried_forward=run.totals.get("carried_forward", 0), stats=dict(run.stats or {}))


# ---- approval, cancellation, actual hours ---------------------------------------------

def _days(run: PlanRun) -> set[date]:
    return {s.day for s in run.sorties}


PLAN_DAY_KEY, REPLACES_KEY = "_plan_day", "_replaces"


def plan_day(run: PlanRun) -> date | None:
    """The one day a plan flies (plans made since 1.9.0); None for an older plan."""
    d = (run.availability or {}).get(PLAN_DAY_KEY)
    return date.fromisoformat(d) if d else None


def replaces(run: PlanRun) -> int | None:
    """The approved plan this draft takes the place of, once approved."""
    r = (run.availability or {}).get(REPLACES_KEY)
    return int(r) if r else None


def reported(run: PlanRun) -> list[SortieRow]:
    return [s for s in run.sorties if s.completion]


def plan_days(run: PlanRun) -> set[date]:
    """The days a plan holds: its sorties' days, and its plan day."""
    d = plan_day(run)
    return _days(run) | ({d} if d else set())


def approve_run(session: Session, run_id: int, cfg: Config, user: str) -> PlanRun:
    run = _get(session, run_id)
    if run.status != "done":
        raise StoreError("only a finished plan that passed its check can be approved")
    if run.approval != "draft":
        raise StoreError(f"plan is already {run.approval}")
    # A plan made to take the place of an approved one: that one is cancelled now, in the
    # same step (unless the Heptr Management Officer has reported any of its sorties).
    old_id = replaces(run)
    if old_id is not None:
        old = session.get(PlanRun, old_id)
        if old is not None and old.approval == "approved":
            if reported(old):
                raise StoreError(f"plan {old.id}, which this plan replaces, already has "
                                 f"{len(reported(old))} sortie(s) reported by the Heptr "
                                 "Management Officer: it cannot be replaced")
            _cancel(session, old, user, f"replaced by plan {run.id}")
            session.flush()
    overlap = session.scalars(select(PlanRun).where(PlanRun.approval == "approved",
                                                    PlanRun.id != run.id)).all()
    for other in overlap:
        clash = plan_days(run) & plan_days(other)
        if clash:
            raise StoreError(f"plan {other.id} is already approved for {min(clash):%d %b %Y}"
                             f"{' and other days' if len(clash) > 1 else ''}: make the plan for "
                             "that day again and say yes to replacing it, or cancel it first")
    # The Heptr Management Officer may have cut a helicopter's hours (weekly report, daily
    # availability, no-flying day) after the plan was made: re-check against them now.
    from vhot.availability import hours_short, short_text
    flown: dict[tuple[date, str], int] = {}
    for s in run.sorties:
        flown[(s.day, s.aircraft)] = flown.get((s.day, s.aircraft), 0) + s.flying_min
    short = hours_short(session, cfg, flown)
    if short:
        raise StoreError("the Heptr Management Officer has changed the helicopters' hours since this "
                         "plan was made: " + "; ".join(short_text(x) for x in short[:5])
                         + (f" and {len(short) - 5} more" if len(short) > 5 else "")
                         + ". Make the plan again.")
    # Budgets may have moved since the plan was made: re-check against today's commitments.
    used = committed_minutes(session)
    for p in cfg.budgets.pools:
        need = sum(s.flying_min for s in run.sorties if s.pool == p.id)
        if used.get(p.id, 0) + need > cfg.pool_ceiling_min(p.id):
            raise StoreError(f"approving would take pool {p.id} over its "
                             f"{cfg.pool_ceiling_min(p.id) / 60:g} h ceiling")
    if sum(used.values()) + sum(s.flying_min for s in run.sorties) > \
            to_minutes(cfg.budgets.global_ceiling_h):
        raise StoreError("approving would exceed the global flying-hour ceiling")

    for s in run.sorties:
        session.add(LedgerEntry(kind="authorized", minutes=s.flying_min, pool=s.pool,
                                aircraft=s.aircraft, day=s.day, run_id=run.id, sortie_id=s.id,
                                source=f"approve plan {run.id}", user=user))
    run.approval, run.approved_by, run.approved_at = "approved", user, utcnow()
    session.commit()
    return run


def cancel_run(session: Session, run_id: int, user: str, note: str = "") -> PlanRun:
    run = _get(session, run_id)
    if run.approval == "cancelled":
        raise StoreError("plan is already cancelled")
    _cancel(session, run, user, note)
    session.commit()
    return run


def _cancel(session: Session, run: PlanRun, user: str, note: str = "") -> None:
    """Cancel a plan: authorized hours of its sorties not flown are released."""
    if run.approval == "approved":
        flown = set(session.scalars(select(LedgerEntry.sortie_id).where(
            LedgerEntry.kind == "actual", LedgerEntry.run_id == run.id)))
        for s in run.sorties:
            if s.id not in flown:
                session.add(LedgerEntry(kind="authorized", minutes=-s.flying_min, pool=s.pool,
                                        aircraft=s.aircraft, day=s.day, run_id=run.id,
                                        sortie_id=s.id, source=f"cancel plan {run.id}",
                                        user=user, note=note))
    run.approval = "cancelled"


def record_actual(session: Session, sortie_id: int, flown_h: float, user: str,
                  note: str = "") -> LedgerEntry:
    """Record hours actually flown for an authorized sortie. A second call corrects the first
    by adding a reversal and a new entry; nothing is overwritten."""
    s = session.get(SortieRow, sortie_id)
    if s is None:
        raise StoreError(f"sortie {sortie_id} not found")
    if s.run.approval != "approved":
        raise StoreError("actual hours can only be recorded for sorties in an approved plan")
    if not 0 <= flown_h <= 24:
        raise StoreError("flown hours must be between 0 and 24")
    previous = session.scalar(select(func.coalesce(func.sum(LedgerEntry.minutes), 0)).where(
        LedgerEntry.kind == "actual", LedgerEntry.sortie_id == s.id))
    has_previous = session.scalar(select(func.count()).select_from(LedgerEntry).where(
        LedgerEntry.kind == "actual", LedgerEntry.sortie_id == s.id))
    common = dict(kind="actual", pool=s.pool, aircraft=s.aircraft, day=s.day, run_id=s.run_id,
                  sortie_id=s.id, user=user)
    if has_previous and previous:
        session.add(LedgerEntry(minutes=-int(previous), source="correction reversal",
                                note=note, **common))
    entry = LedgerEntry(minutes=to_minutes(flown_h),
                        source="correction" if has_previous else "actual flown", note=note,
                        **common)
    session.add(entry)
    session.commit()
    return entry


COMPLETION = ("completed", "not_completed", "amended")


def complete_sortie(session: Session, sortie_id: int, status: str, user: str,
                    flown_h: float | None = None, passengers: int | None = None,
                    cargo_kg: float | None = None, note: str = "") -> SortieRow:
    """The Heptr Management Officer's word after the sortie: completed as planned, not
    completed (did not fly, or turned back), or amended (flown, but not as planned). The hours
    flown go to the ledger as actual hours (0 for one not flown, which frees its hours)."""
    s = session.get(SortieRow, sortie_id)
    if s is None:
        raise StoreError(f"sortie {sortie_id} not found")
    if s.run.approval != "approved":
        raise StoreError("only sorties of an approved plan can be completed")
    if status not in COMPLETION:
        raise StoreError(f"status must be one of {', '.join(COMPLETION)}")
    note = (note or "").strip()
    # the reason (remarks) is optional for every report
    if status == "completed":
        passengers, cargo_kg = s.passengers, s.cargo_kg
        flown_h = round(s.flying_min / 60, 2) if flown_h is None else flown_h
    elif status == "not_completed":
        flown_h = 0.0 if flown_h is None else flown_h
        passengers = 0 if passengers is None else passengers
        cargo_kg = 0.0 if cargo_kg is None else cargo_kg
    else:
        flown_h = round(s.flying_min / 60, 2) if flown_h is None else flown_h
        passengers = s.passengers if passengers is None else passengers
        cargo_kg = s.cargo_kg if cargo_kg is None else cargo_kg
    if passengers < 0 or cargo_kg < 0:
        raise StoreError("passengers and cargo flown cannot be negative")
    if passengers > s.passengers or cargo_kg > s.cargo_kg + 1e-9:
        raise StoreError(f"more than planned ({s.passengers} pax, {s.cargo_kg:g} kg): plan "
                         "extra loads as new demand")
    record_actual(session, sortie_id, flown_h, user, f"{status}: {note}".strip(": "))
    s.completion, s.completion_note, s.completed_by = status, note, user
    s.completed_at = utcnow()
    s.flown_passengers, s.flown_cargo_kg = int(passengers), round(float(cargo_kg), 2)
    session.commit()
    return s


def _get(session: Session, run_id: int) -> PlanRun:
    run = session.get(PlanRun, run_id)
    if run is None:
        raise StoreError(f"plan run {run_id} not found")
    return run
