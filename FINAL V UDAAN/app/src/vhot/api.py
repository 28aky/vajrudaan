"""VAJR UDAAN web API (FastAPI) and the web app's static files.

Run:  .venv/bin/vhot serve            (http://localhost:8000, API docs at /docs)

Everyone signs in (vhot.auth); what each role may do is in auth.PERMISSIONS. The first
ADMIN account is made on the server with `vhot user add`. Plans run inside the
server, or on `vhot worker` processes when VHOT_REDIS_URL is set (see vhot.jobs).
"""


import os
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from fastapi import (BackgroundTasks, Cookie, Depends, FastAPI, File, Form, HTTPException,
                     Response, UploadFile)
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from vhot import APP_NAME, __version__
from vhot.availability import (CLOSURE_REASONS, NO_FLYING_REASONS, AvailabilityError, add_closure,
                               availability_rows, availability_snapshot, closure_json,
                               fleet_no_flying_days, no_flying_json, no_flying_rows,
                               remove_no_flying, set_no_flying,
                               closure_rows, remove_closure, row_json, set_availability, update_closure,
                               set_timing, latest_week, save_week, week_json)
from vhot.auth import (AuthError, audit, can, change_own_password, create_user, login, logout, public,
                       managed_aircraft, managed_places, baq_aircraft,
                       reset_password, update_user, user_for_token)
from vhot.config import Config, load_config
from vhot.cpsat import SolverSettings
from vhot.db import (AuditEntry, LedgerEntry, PlanRun, RouteClosure, SortieRow, User, database_url,
                     make_engine, make_sessionmaker, prepare)
from vhot.demand import MAX_DEMAND_BYTES
from vhot.demandlists import (DemandError, active_demand_csv, approve_list, check_list, create_list,
                              get_list, lines_to_csv, list_json, set_priority, visible_lists,
                              withdraw_list)
from vhot.jobs import InProcessQueue, QueueUnavailable, RedisQueue, redis_url
from vhot.manifest import build_manifest, build_unit_report
from vhot.reportdata import unit_report_csv, unit_report_data, unit_report_pdf
from vhot.routes import attribute, for_baq, sortie_out
from vhot.sheets import heli_summary, sheet_tables, sheets_csv, sheets_pdf, sheets_xlsx
from vhot.plan import clock, to_minutes
from vhot.report import Report
from vhot.settingsedit import (SettingsError, check_settings, fuel_settings, overview_settings,
                               read_settings, save_fuel, save_halts, save_leg_times, save_payloads,
                               save_overview, save_settings)
from vhot.store import (UNFINISHED, StoreError, approve_run, balances, cancel_run, complete_sortie,
                        create_run,
                        execute_run, fail_interrupted, fail_run, record_actual)

ROOT = Path(__file__).resolve().parents[2]
WEB_DIST = ROOT / "web" / "dist"
COOKIE = "vhot_session"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ---- request bodies -------------------------------------------------------------------

class LoginIn(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


class PasswordIn(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


class UserIn(BaseModel):
    username: str = Field(max_length=50)
    full_name: str = Field(default="", max_length=100)
    role: str
    bases: list[str] = []
    password: str = Field(max_length=200)


class UserPatch(BaseModel):
    username: str | None = Field(default=None, max_length=50)
    full_name: str | None = Field(default=None, max_length=100)
    role: str | None = None
    bases: list[str] | None = None
    active: bool | None = None


class ResetIn(BaseModel):
    password: str = Field(max_length=200)


class LineIn(BaseModel):
    date: str
    helipad: str                          # set down at (a forward post or a base)
    from_: str | None = Field(default=None, alias="from")   # picked up at; empty = the base
    trip: str | None = None               # one-way (default) | round
    halt_min: int | None = None           # round trip: minutes at `helipad` before flying back
    passengers: int | None = 0
    cargo_kg: float | None = 0
    priority: str


class ListIn(BaseModel):
    base: str
    title: str = Field(default="", max_length=200)
    lines: list[LineIn] = Field(min_length=1, max_length=5000)


class PriorityIn(BaseModel):
    priority: str


class PlanIn(BaseModel):
    engine: str = "greedy"
    date_from: date
    date_to: date
    list_ids: list[int] | None = Field(default=None, max_length=1000)   # None = every approved list
    line_ids: list[int] | None = Field(default=None, max_length=20000)  # None = every line of them
    first_ids: list[int] = Field(default_factory=list, max_length=500)  # manual: lines flown first, in order


class ClosureIn(BaseModel):
    place: str = Field(min_length=1, max_length=50)
    to: str | None = Field(default=None, max_length=50)   # empty: the whole place
    date_from: date
    date_to: date | None = None                           # None with permanent
    reason: str = Field(max_length=50)
    note: str = Field(default="", max_length=500)
    start: str | None = Field(default=None, max_length=5)   # "1200": closed from 1200 ...
    end: str | None = Field(default=None, max_length=5)     # ... to 1700; none = whole day
    permanent: bool = False                                 # till further orders


class CompletionIn(BaseModel):
    status: str = Field(max_length=20)               # completed | not_completed | amended
    flown_h: float | None = Field(default=None, ge=0, le=24)
    passengers: int | None = Field(default=None, ge=0, le=1000)
    cargo_kg: float | None = Field(default=None, ge=0, le=100000)
    note: str = Field(default="", max_length=500)


class ActualIn(BaseModel):
    flown_h: float = Field(ge=0, le=24)
    note: str = Field(default="", max_length=500)


class NoteIn(BaseModel):
    note: str = Field(default="", max_length=500)


class SettingsIn(BaseModel):
    files: dict[str, str]


class AvailabilityIn(BaseModel):
    day: date
    aircraft: str = Field(max_length=20)
    hours: float | None = Field(default=None, ge=0, le=24)    # None = full limit
    halt_min: int | None = Field(default=None, ge=0, le=180)  # None = default halting time
    note: str = Field(default="", max_length=500)


class WeekCellIn(BaseModel):
    day: date
    aircraft: str = Field(max_length=20)
    hours: float = Field(ge=0, le=24)                       # 0 = not flying that day
    start: str | None = Field(default=None, max_length=5)   # None = the whole flying day
    end: str | None = Field(default=None, max_length=5)
    note: str = Field(default="", max_length=500)


class WeekIn(BaseModel):
    start: date
    remarks: str = Field(default="", max_length=2000)
    cells: list[WeekCellIn] = Field(max_length=500)


class TimingIn(BaseModel):
    day: date
    aircraft: str = Field(max_length=20)
    start: str | None = Field(default=None, max_length=5)   # "0900" or "09:00"; None clears
    end: str | None = Field(default=None, max_length=5)
    note: str | None = Field(default=None, max_length=500)


class HaltIn(BaseModel):
    aircraft: str = Field(max_length=20)
    place: str = Field(max_length=50)
    halt_min: int = Field(ge=0, le=180)


class HaltsIn(BaseModel):
    halts: list[HaltIn] = Field(max_length=500)


class PayloadIn(BaseModel):
    aircraft: str = Field(max_length=20)
    payload_kg: float = Field(gt=0, le=10000)


class PayloadsIn(BaseModel):
    payloads: list[PayloadIn] = Field(max_length=50)


class EnduranceIn(BaseModel):
    aircraft: str = Field(max_length=20)
    endurance_h: float | None = Field(default=None, gt=0, le=12)


class StationIn(BaseModel):
    place: str = Field(max_length=50)
    refuel_min: int = Field(ge=1, le=240)


class FuelIn(BaseModel):
    endurance: list[EnduranceIn] = Field(max_length=50)
    stations: list[StationIn] = Field(max_length=100)


def _clock_min(text: str | None) -> int | None:
    """"0900" or "09:00" -> 540."""
    if text is None or not text.strip():
        return None
    t = text.strip().replace(":", "")
    if len(t) != 4 or not t.isdigit() or int(t[:2]) > 24 or int(t[2:]) > 59 \
            or (int(t[:2]) == 24 and t[2:] != "00"):
        raise HTTPException(400, f"{text!r} is not a time like 0900")
    return int(t[:2]) * 60 + int(t[2:])


class LegIn(BaseModel):
    aircraft: str = Field(max_length=20)
    from_place: str = Field(alias="from", max_length=50)
    to_place: str = Field(alias="to", max_length=50)
    time_h: float
    back_h: float | None = None
    verified: bool | None = None
    enabled: bool | None = None


class LegsIn(BaseModel):
    legs: list[LegIn] = Field(min_length=1, max_length=2000)


def _issues(report: Report) -> list[dict[str, str]]:
    return [{"severity": i.severity.value, "code": i.code, "message": i.message, "where": i.where}
            for i in report.issues]


def create_app(config_dir: Path | str | None = None, db_url: str | None = None,
               solver: SolverSettings = SolverSettings(), web_dist: Path | None = WEB_DIST,
               queue_url: str | None = None, secure_cookie: bool | None = None) -> FastAPI:
    """``queue_url`` (default: VHOT_REDIS_URL) sends plan runs to Redis for `vhot worker`;
    without one, runs are planned inside this server. ``secure_cookie`` (default:
    VHOT_SECURE_COOKIE=1) sends the sign-in cookie over HTTPS only."""
    cfg_dir = Path(config_dir) if config_dir else ROOT / "config"
    url = db_url or database_url()
    queue_url = queue_url or redis_url()
    if secure_cookie is None:
        secure_cookie = os.environ.get("VHOT_SECURE_COOKIE") == "1"
    if queue_url and url in ("sqlite://", "sqlite:///:memory:"):
        raise ValueError("an in-memory database cannot be shared with queue workers")
    engine = make_engine(url)
    Session_: sessionmaker[Session] = make_sessionmaker(engine)

    def _execute(run_id: int) -> None:
        cfg, report = load_config(cfg_dir)
        with Session_() as s:
            if cfg is None or not report.ok:
                fail_run(s, run_id, "the settings folder has errors")
            else:
                execute_run(s, run_id, cfg, solver)

    queue = RedisQueue(queue_url) if queue_url else InProcessQueue(_execute)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        prepare(engine, url)
        if queue.mode == "in-process":   # their background tasks died with the last server
            with Session_() as s:
                fail_interrupted(s, "the server stopped before this plan finished; submit it again")
        yield
        engine.dispose()

    app = FastAPI(title=APP_NAME, version=__version__, lifespan=lifespan,
                  description="Helicopter sortie planning decision support. Planning aid only.")
    app.state.sessionmaker = Session_
    app.state.config_dir = cfg_dir

    def load() -> tuple[Config, Report]:
        cfg, report = load_config(cfg_dir)
        if cfg is None or not report.ok:
            raise HTTPException(500, {"message": "settings have errors", "issues": _issues(report)})
        return cfg, report

    def db():
        with Session_() as s:
            yield s

    DB = Annotated[Session, Depends(db)]

    def current(session: DB, vhot_session: Annotated[str | None, Cookie()] = None) -> User:
        user = user_for_token(session, vhot_session)
        if user is None:
            raise HTTPException(401, "sign in first")
        return user

    Me = Annotated[User, Depends(current)]

    def need(user: User, permission: str) -> None:
        if not can(user, permission):
            raise HTTPException(403, f"your role ({user.role}) may not do this")
        if user.must_change_password:
            raise HTTPException(403, "change your temporary password first")

    def _base_note(user: User) -> str:
        bases = ", ".join(user.bases or [])
        return f"your base ({bases})" if bases else "your account (no base assigned yet: ask the ADMIN)"

    def own_aircraft(user: User, cfg: Config, *aircraft: str) -> None:
        """A base-wise Heptr Management Officer changes only his base's helicopters."""
        mine = managed_aircraft(user, cfg)
        if mine is None:
            return
        known = {a.id for a in cfg.fleet.aircraft}
        for ac in aircraft:
            if ac in known and ac not in mine:          # an unknown one is refused as unknown
                raise HTTPException(403, f"{ac} is not a helicopter of {_base_note(user)}; its own "
                                         "base's Heptr Management Officer sets it")

    def own_places(user: User, cfg: Config, *places: str) -> None:
        """A base-wise Heptr Management Officer changes only his base and its forward posts."""
        mine = managed_places(user, cfg)
        if mine is None:
            return
        known = set(cfg.base_ids) | set(cfg.helipads)
        for p in places:
            if p in known and p not in mine:
                raise HTTPException(403, f"{p} is not a place of {_base_note(user)}")

    def refuse(exc: Exception, code: int = 409):
        detail: Any = str(exc)
        report = getattr(exc, "report", None)
        if report is not None:
            detail = {"message": str(exc), "issues": _issues(report)}
        raise HTTPException(code, detail) from exc

    # ---- health and sign-in ---------------------------------------------------------

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        q = queue.health()
        return {"status": "ok" if q["ok"] else "degraded", "name": APP_NAME,
                "version": __version__, "queue": q}

    @app.post("/api/auth/login")
    def sign_in(body: LoginIn, response: Response, session: DB) -> dict[str, Any]:
        try:
            token, user = login(session, body.username, body.password)
        except AuthError as exc:
            raise HTTPException(401, str(exc)) from exc
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=secure_cookie,
                            max_age=12 * 3600, path="/")
        return public(user)

    @app.post("/api/auth/logout")
    def sign_out(response: Response, session: DB,
                 vhot_session: Annotated[str | None, Cookie()] = None) -> dict[str, bool]:
        logout(session, vhot_session)
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    @app.get("/api/auth/me")
    def me(user: Me) -> dict[str, Any]:
        return public(user)

    @app.post("/api/auth/password")
    def change_password(body: PasswordIn, user: Me, session: DB) -> dict[str, Any]:
        try:
            change_own_password(session, user, body.current, body.new)
        except AuthError as exc:
            refuse(exc, 400)
        return public(user)

    # ---- users and audit (ADMIN) ---------------------------------------------------

    @app.get("/api/users")
    def users(user: Me, session: DB) -> list[dict[str, Any]]:
        need(user, "users")
        return [public(u) for u in session.scalars(select(User).order_by(User.role, User.username))]

    @app.post("/api/users", status_code=201)
    def add_user(body: UserIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "users")
        cfg, _ = load()
        try:
            return public(create_user(session, cfg, user.username, username=body.username,
                                      full_name=body.full_name, role=body.role,
                                      password=body.password, bases=body.bases))
        except AuthError as exc:
            refuse(exc, 400)

    @app.patch("/api/users/{user_id}")
    def edit_user(user_id: int, body: UserPatch, user: Me, session: DB) -> dict[str, Any]:
        need(user, "users")
        cfg, _ = load()
        try:
            return public(update_user(session, cfg, user.username, user_id,
                                      **body.model_dump(exclude_none=True)))
        except AuthError as exc:
            refuse(exc, 400)

    @app.post("/api/users/{user_id}/reset-password")
    def reset(user_id: int, body: ResetIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "users")
        try:
            return public(reset_password(session, user.username, user_id, body.password))
        except AuthError as exc:
            refuse(exc, 400)

    @app.get("/api/audit")
    def audit_log(user: Me, session: DB, limit: int = 300,
                  action: str | None = None) -> list[dict[str, Any]]:
        need(user, "audit")
        q = select(AuditEntry).order_by(AuditEntry.id.desc()).limit(min(limit, 2000))
        if action:
            q = q.where(AuditEntry.action == action)
        show_files = can(user, "settings")     # settings file text for ADMIN only
        return [{"id": a.id, "at": a.at, "user": a.user, "action": a.action, "target": a.target,
                 "detail": a.detail if show_files or a.action != "settings_change" else {}}
                for a in session.scalars(q)]

    # ---- settings (ADMIN) --------------------------------------------------------

    @app.get("/api/settings/files")
    def settings_files(user: Me) -> dict[str, Any]:
        need(user, "settings")
        return {"files": read_settings(cfg_dir)}

    @app.post("/api/settings/check")
    def settings_check(body: SettingsIn, user: Me) -> dict[str, Any]:
        need(user, "settings")
        try:
            report = check_settings(cfg_dir, body.files)
        except SettingsError as exc:
            refuse(exc, 400)
        return {"ok": report.ok, "issues": _issues(report)}

    @app.put("/api/settings/files")
    def settings_save(body: SettingsIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "settings")
        try:
            changed, report = save_settings(session, cfg_dir, user.username, body.files)
        except SettingsError as exc:
            refuse(exc, 400)
        return {"changed": changed, "issues": _issues(report)}

    class RenameIn(BaseModel):
        renames: list[dict[str, str]]          # [{"old": "Y6", "new": "Tutmari Gali"}]

    @app.get("/api/places")
    def places_list(user: Me) -> dict[str, Any]:
        """ADMIN: the bases and forward helipads, to rename them."""
        need(user, "settings")
        from vhot.places import places
        cfg, _ = load()
        return {"places": places(cfg)}

    @app.put("/api/places")
    def places_rename(body: RenameIn, user: Me, session: DB) -> dict[str, Any]:
        """ADMIN: rename bases and helipads everywhere (settings and stored records)."""
        need(user, "settings")
        from vhot.places import places, rename_places
        cfg, _ = load()
        renames: dict[str, str] = {}
        for x in body.renames:
            old = str(x.get("old", ""))
            if old in renames:
                raise HTTPException(400, f"{old} is given twice")
            renames[old] = str(x.get("new", ""))
        try:
            out = rename_places(session, cfg_dir, cfg, user.username, renames)
        except SettingsError as exc:
            refuse(exc, 400)
        return out | {"places": places(load()[0])}

    # ---- Heptr Management Officer: availability and route times -------------------------

    @app.get("/api/availability")
    def availability(user: Me, session: DB, date_from: date | None = None,
                     date_to: date | None = None) -> dict[str, Any]:
        need(user, "view_all")
        cfg, _ = load()
        rules = cfg.rules
        latest = rules.decisions.latest_landing.value
        return {"aircraft": [{"id": a.id, "home": a.home, "daily_limit_h": a.daily_flying_limit_h,
                              "halt_min": a.halt_min, "unit": cfg.unit_of_base(a.bases[0]).label}
                             for a in cfg.fleet.aircraft],
                "flying_day": {"start_min": rules.earliest_takeoff.hour * 60
                               + rules.earliest_takeoff.minute,
                               "end_min": latest.hour * 60 + latest.minute},
                "entries": [row_json(r) for r in availability_rows(session, date_from, date_to)]}

    @app.put("/api/availability")
    def availability_set(body: AvailabilityIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "availability")
        cfg, _ = load()
        own_aircraft(user, cfg, body.aircraft)
        try:
            row = set_availability(session, cfg, user.username, body.day, body.aircraft,
                                   body.hours, body.note, body.halt_min)
        except AvailabilityError as exc:
            refuse(exc, 400)
        return {"entry": row_json(row) if row else None}

    @app.get("/api/week")
    def week(user: Me, session: DB, start: date | None = None) -> dict[str, Any]:
        """The weekly Heptr report. The Heptr Management Officer (and the ADMIN) may open any
        week; everyone else sees only the latest week put in."""
        need(user, "view_all")
        cfg, _ = load()
        latest = latest_week(session)
        if not can(user, "availability"):
            if latest is None:
                return {"week": None}
            return week_json(session, cfg, latest.week_start)
        if start is None:
            today = date.today()
            start = latest.week_start if latest else (
                today if cfg.calendar.start <= today <= cfg.calendar.end else cfg.calendar.start)
        return week_json(session, cfg, start) | {
            "latest": latest.week_start if latest else None}

    @app.put("/api/week")
    def week_set(body: WeekIn, user: Me, session: DB) -> dict[str, Any]:
        """Put in one week's report: each helicopter's hours and flying timings day by day."""
        need(user, "availability")
        cfg, _ = load()
        mine = managed_aircraft(user, cfg)
        cells = [c for c in body.cells if mine is None or c.aircraft in mine]
        if mine is not None and body.cells and not cells:
            raise HTTPException(403, f"none of these helicopters is of {_base_note(user)}")
        # a base-wise manager puts in his own helicopters' rows; the others are left as they are
        rows = [{"day": c.day, "aircraft": c.aircraft, "hours": c.hours, "note": c.note,
                 "start_min": _clock_min(c.start), "end_min": _clock_min(c.end)} for c in cells]
        try:
            save_week(session, cfg, user.username, body.start, body.remarks, rows)
        except AvailabilityError as exc:
            refuse(exc, 400)
        return week_json(session, cfg, body.start)

    @app.get("/api/closures")
    def closures(user: Me, session: DB, date_from: date | None = None,
                 date_to: date | None = None) -> dict[str, Any]:
        """Routes and places not available (weather, snow...), for every role that plans."""
        need(user, "view_all")
        return {"reasons": list(CLOSURE_REASONS),
                "closures": [closure_json(c) for c in closure_rows(session, date_from, date_to)]}

    class NoFlyingIn(BaseModel):
        date_from: date
        date_to: date | None = None
        aircraft: str = ""            # empty: the whole fleet
        reason: str
        note: str = ""

    @app.get("/api/no-flying-days")
    def no_flying_list(user: Me, session: DB) -> dict[str, Any]:
        """The no-flying days the Heptr Management Officer has set (whole fleet or one
        helicopter), with the season's flying days."""
        need(user, "view_all")
        cfg, _ = load()
        cal = season_calendar(session, cfg)
        return {"reasons": list(NO_FLYING_REASONS), "today": today(),
                "aircraft": [a.id for a in cfg.fleet.aircraft],
                "start": cal.start, "end": cal.end, "calendar_days": cal.calendar_days,
                "flying_days": cal.operational_days, "no_flying_days": len(cal.non_operational),
                "days": [no_flying_json(nf) for nf in no_flying_rows(session)]}

    @app.post("/api/no-flying-days", status_code=201)
    def no_flying_add(body: NoFlyingIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "availability")
        cfg, _ = load()
        own_aircraft(user, cfg, body.aircraft)          # the whole fleet: any manager
        if not body.aircraft:
            # A whole-fleet no-flying day cannot fall on a day with approved sorties still to
            # fly or flown (those reported not completed are fine): their hours would count
            # on a day that is no longer a flying day.
            last = body.date_to or body.date_from
            busy = sorted({s.day for s in session.scalars(
                select(SortieRow).join(PlanRun, SortieRow.run_id == PlanRun.id)
                .where(PlanRun.approval == "approved", SortieRow.day >= body.date_from,
                       SortieRow.day <= last))
                if s.completion != "not_completed"})
            if busy:
                raise HTTPException(400, "approved sorties are planned on "
                                    + ", ".join(f"{d:%d %b %Y}" for d in busy)
                                    + ": report them as not completed (or cancel the plan) "
                                      "before making the whole fleet a no-flying day")
        try:
            rows = set_no_flying(session, cfg, user.username, body.date_from, body.date_to,
                                 body.aircraft, body.reason, body.note, today())
        except AvailabilityError as exc:
            refuse(exc, 400)
        return {"days": [no_flying_json(r) for r in rows]}

    @app.delete("/api/no-flying-days/{row_id}")
    def no_flying_remove(row_id: int, user: Me, session: DB) -> dict[str, Any]:
        need(user, "availability")
        from vhot.db import NoFlyingDay
        row = session.get(NoFlyingDay, row_id)
        if row is not None:
            own_aircraft(user, load()[0], row.aircraft)
        try:
            remove_no_flying(session, user.username, row_id, today())
        except AvailabilityError as exc:
            refuse(exc, 400)
        return {"removed": row_id}

    @app.post("/api/closures", status_code=201)
    def closure_add(body: ClosureIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "availability")
        cfg, _ = load()
        own_places(user, cfg, body.place, body.to or "")
        try:
            row = add_closure(session, cfg, user.username, body.place, body.to or "",
                              body.date_from, body.date_to, body.reason, body.note,
                              _clock_min(body.start), _clock_min(body.end), body.permanent)
        except AvailabilityError as exc:
            refuse(exc, 400)
        return closure_json(row)

    @app.put("/api/closures/{closure_id}")
    def closure_change(closure_id: int, body: ClosureIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "availability")
        cfg, _ = load()
        old = session.get(RouteClosure, closure_id)
        if old is not None:
            own_places(user, cfg, old.place, old.to_place)
        own_places(user, cfg, body.place, body.to or "")
        try:
            row = update_closure(session, cfg, user.username, closure_id, body.place,
                                 body.to or "", body.date_from, body.date_to, body.reason,
                                 body.note, _clock_min(body.start), _clock_min(body.end),
                                 body.permanent)
        except AvailabilityError as exc:
            refuse(exc, 404 if "not found" in str(exc) else 400)
        return closure_json(row)

    @app.delete("/api/closures/{closure_id}")
    def closure_remove(closure_id: int, user: Me, session: DB) -> dict[str, Any]:
        need(user, "availability")
        old = session.get(RouteClosure, closure_id)
        if old is not None:
            own_places(user, load()[0], old.place, old.to_place)
        try:
            remove_closure(session, user.username, closure_id)
        except AvailabilityError as exc:
            refuse(exc, 404)
        return {"removed": closure_id}

    @app.put("/api/availability/timing")
    def timing_set(body: TimingIn, user: Me, session: DB) -> dict[str, Any]:
        """A helicopter's flying timings for a day, e.g. HEP-1 0900-1500."""
        need(user, "availability")
        cfg, _ = load()
        own_aircraft(user, cfg, body.aircraft)
        try:
            row = set_timing(session, cfg, user.username, body.day, body.aircraft,
                             _clock_min(body.start), _clock_min(body.end), body.note)
        except AvailabilityError as exc:
            refuse(exc, 400)
        return {"entry": row_json(row) if row else None}

    @app.put("/api/halts")
    def halts_set(body: HaltsIn, user: Me, session: DB) -> dict[str, Any]:
        """Halting times in minutes, per helicopter, at each helipad and base."""
        need(user, "routes")
        cfg, _ = load()
        own_aircraft(user, cfg, *(h.aircraft for h in body.halts))
        try:
            changed = save_halts(session, cfg_dir, cfg, user.username,
                                 [h.model_dump() for h in body.halts])
        except SettingsError as exc:
            refuse(exc, 400)
        return {"changed": changed}

    @app.put("/api/capacity")
    def capacity_set(body: PayloadsIn, user: Me, session: DB) -> dict[str, Any]:
        """Each helicopter's load carrying capacity in kg. The Heptr Management Officer only."""
        need(user, "capacity")
        cfg, _ = load()
        own_aircraft(user, cfg, *(p.aircraft for p in body.payloads))
        try:
            changed = save_payloads(session, cfg_dir, cfg, user.username,
                                    [p.model_dump() for p in body.payloads])
        except SettingsError as exc:
            refuse(exc, 400)
        return {"changed": changed}

    @app.get("/api/fuel")
    def fuel_get(user: Me) -> dict[str, Any]:
        """Each helicopter's endurance and the refuelling stations with their refuel time."""
        need(user, "view_all")
        cfg, _ = load()
        return fuel_settings(cfg)

    @app.put("/api/fuel")
    def fuel_set(body: FuelIn, user: Me, session: DB) -> dict[str, Any]:
        """Set endurance and refuelling stations. The Heptr Management Officer only."""
        need(user, "fuel")
        cfg, _ = load()
        if managed_aircraft(user, cfg) is not None:
            # a base-wise manager changes only his helicopters' endurance and his places' stations
            now = fuel_settings(cfg)
            had = {e["aircraft"]: e["endurance_h"] for e in now["endurance"]}
            for e in body.endurance:
                d = e.model_dump()
                new = d.get("endurance_h")
                new = None if new in (None, "") else round(float(new), 2)
                if new != had.get(d["aircraft"]):
                    own_aircraft(user, cfg, d["aircraft"])
            st_now = {x["place"]: x["refuel_min"] for x in now["stations"]}
            st_new = {x.model_dump()["place"]: x.model_dump()["refuel_min"] for x in body.stations}
            own_places(user, cfg, *sorted(p for p in set(st_now) | set(st_new)
                                          if st_now.get(p) != st_new.get(p)))
        try:
            changed = save_fuel(session, cfg_dir, cfg, user.username,
                                [e.model_dump() for e in body.endurance],
                                [x.model_dump() for x in body.stations])
        except SettingsError as exc:
            refuse(exc, 400)
        return {"changed": changed, "settings": fuel_settings(load()[0])}

    @app.get("/api/flight-times")
    def flight_times(user: Me) -> dict[str, Any]:
        """Every helicopter's flight time between each pair of places it flies to."""
        need(user, "view_all")
        cfg, _ = load()
        own = {(g.aircraft, frozenset((g.from_place, g.to_place))): g for g in cfg.legs}
        out = []
        for a in cfg.fleet.aircraft:
            places = cfg.places_of(a.id)
            for i, p in enumerate(places):
                for q in places[i + 1:]:
                    g = own.get((a.id, frozenset((p, q))))
                    m = cfg.leg_min(a.id, p, q)
                    back = cfg.leg_min(a.id, q, p)
                    on = g.enabled if g else True
                    if g is not None:
                        there = g.time_h if g.from_place == p else (g.back_h or g.time_h)
                        home = (g.back_h or g.time_h) if g.from_place == p else g.time_h
                    else:
                        there = None if m is None else round(m / 60, 2)
                        home = None if back is None else round(back / 60, 2)
                    out.append({"aircraft": a.id, "from": p, "to": q,
                                "time_h": there, "back_h": home, "enabled": on,
                                "via": list(cfg.leg_via(a.id, p, q)) if not on else [],
                                "via_h": (round(m / 60, 2) if not on and m is not None else None),
                                # a route is confirmed by Route Enable / Route Disable
                                "verified": on,
                                "source": g.source if g else ("from the standard route / transit"
                                                              if m is not None else "not set"),
                                "kind": ("base" if p in a.bases and q in a.bases else
                                         "helipad" if p not in a.bases and q not in a.bases
                                         else "route")})
        own_halt = {(h.aircraft, h.place) for h in cfg.halts}
        halts = [{"aircraft": a.id, "place": p, "kind": "base" if p in a.bases else "helipad",
                  "halt_min": cfg.halt_at(a.id, p), "set": (a.id, p) in own_halt}
                 for a in cfg.fleet.aircraft for p in cfg.places_of(a.id)]
        return {"aircraft": [{"id": a.id, "home": a.home, "bases": list(a.bases),
                              "halt_min": a.halt_min, "unit": cfg.unit_of_base(a.bases[0]).label,
                              "payload_kg": cfg.payload_kg(a.id),
                              "max_passengers": cfg.max_passengers(a.id)}
                             for a in cfg.fleet.aircraft],
                "unit_kg": cfg.unit_kg,
                "legs": out, "halts": halts}

    @app.put("/api/flight-times")
    def flight_times_set(body: LegsIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "routes")
        cfg, _ = load()
        own_aircraft(user, cfg, *(g.aircraft for g in body.legs))
        try:
            changed = save_leg_times(session, cfg_dir, cfg, user.username,
                                     [g.model_dump(by_alias=True) for g in body.legs])
        except SettingsError as exc:
            refuse(exc, 400)
        return {"changed": changed}

    # ---- overview ----------------------------------------------------------------------

    def today() -> date:
        """The current date (tests may set app.state.today)."""
        fn = getattr(app.state, "today", None)
        return fn() if fn else date.today()

    def season_calendar(session: Session, cfg: Config):
        """The season with the Heptr Management Officer's whole-fleet no-flying days taken
        out: flying days = calendar days - no-flying days."""
        return cfg.with_no_flying(fleet_no_flying_days(session)).calendar

    @app.get("/api/summary")
    def summary(user: Me, session: DB) -> dict[str, Any]:
        cfg, report = load()
        cal = season_calendar(session, cfg)
        see_all = can(user, "view_all")
        units = [u for u in cfg.fleet.units if see_all or set(u.bases) & set(user.bases or [])]
        out: dict[str, Any] = {
            "name": APP_NAME,
            "period": {"start": cal.start, "end": cal.end, "calendar_days": cal.calendar_days,
                       "operational_days": cal.operational_days, "basis": cal.basis,
                       "no_flying_days": len(cal.non_operational)},
            "fleet_daily_limit_h": sum(a.daily_flying_limit_h for a in cfg.fleet.aircraft),
            "allowance_mode": cfg.rules.decisions.daily_fleet_allowance_mode.value.value,
            "day_window": [cfg.rules.earliest_takeoff.strftime("%H:%M"),
                           cfg.rules.decisions.latest_landing.value.strftime("%H:%M")],
            "units": [{"id": u.id, "name": u.label, "bases": list(u.bases), "posts": list(u.posts),
                       "aircraft": [a.id for a in cfg.aircraft_of_unit(u.id)],
                       "pools": sorted({cfg.pool_of(b) for b in u.bases})} for u in units],
            "aircraft": [{"id": a.id, "bases": list(a.bases), "home": a.home, "shared": a.is_shared,
                          "daily_limit_h": a.daily_flying_limit_h,
                          "payload_kg": cfg.payload_kg(a.id),
                          "endurance_h": (None if cfg.endurance_min(a.id) is None
                                          else round(cfg.endurance_min(a.id) / 60, 2)),
                          "unit": cfg.unit_of_base(a.bases[0]).id} for a in cfg.fleet.aircraft],
            "refuel_stations": [{"place": x.place, "refuel_min": x.refuel_min} for x in cfg.refuels],
            "unit_kg": cfg.unit_kg,
            "bases": cfg.base_ids,
            "helipads": list(cfg.helipads),
            "routes": [r.model_dump() for r in cfg.routes],
            "pool_ceiling_set": {p.id: p.ceiling_h is not None for p in cfg.budgets.pools},
        }
        if see_all:                  # a BAQ sees only its own share of the hours, not the season's
            bs = balances(session, cfg)
            out |= {
                "global_ceiling_h": cfg.budgets.global_ceiling_h,
                "daily_allowance_h": round(cal.daily_allowance_h(cfg.budgets.global_ceiling_h), 2),
                "budget": [asdict(b) | {"remaining_min": b.remaining_min} for b in bs],
                "global": _global(bs, cfg),
                "decisions": {k: {"value": getattr(d.value, "value", d.value)
                                  if not hasattr(d.value, "strftime") else d.value.strftime("%H:%M"),
                                  "confirmed": d.confirmed, "note": d.note}
                              for k, d in cfg.rules.decisions},
                "issues": _issues(report),
            }
        return out

    def _global(bs, cfg: Config) -> dict[str, int]:
        ceiling = to_minutes(cfg.budgets.global_ceiling_h)
        committed = sum(b.committed_min for b in bs)
        return {"ceiling_min": ceiling, "committed_min": committed,
                "actual_min": sum(b.actual_min for b in bs), "remaining_min": ceiling - committed}

    @app.get("/api/overview/settings")
    def overview_get(user: Me) -> dict[str, Any]:
        """The values on the Overview that the ADMIN may change."""
        need(user, "settings")
        cfg, _ = load()
        return overview_settings(cfg)

    @app.put("/api/overview/settings")
    def overview_put(body: dict[str, Any], user: Me, session: DB) -> dict[str, Any]:
        need(user, "settings")
        cfg, _ = load()
        body = {k: v for k, v in body.items() if k != "pools"}   # each unit's hours: DIV_AQ only
        try:
            changed = save_overview(session, cfg_dir, cfg, user.username, body)
        except SettingsError as exc:
            refuse(exc, 400)
        new_cfg, _ = load()
        return {"changed": changed, "settings": overview_settings(new_cfg)}

    @app.get("/api/overview/unit-hours")
    def unit_hours_get(user: Me) -> dict[str, Any]:
        """The season total and each unit's share of it (None: shares the total)."""
        need(user, "view_all")
        o = overview_settings(load()[0])
        return {"season_total_h": o["season_total_h"], "pools": o["pools"]}

    @app.put("/api/overview/unit-hours")
    def unit_hours_put(body: dict[str, Any], user: Me, session: DB) -> dict[str, Any]:
        """The DIV_AQ splits the season's flying hours between the units."""
        need(user, "unit_hours")
        cfg, _ = load()
        form = overview_settings(cfg) | {"pools": body.get("pools") or []}
        try:
            changed = save_overview(session, cfg_dir, cfg, user.username, form)
        except SettingsError as exc:
            refuse(exc, 400)
        o = overview_settings(load()[0])
        return {"changed": changed, "season_total_h": o["season_total_h"], "pools": o["pools"]}

    def _used_minutes(session: Session, user: User, upto: date | None,
                      reported_only: bool = False) -> tuple[float, dict[str, float]]:
        """Minutes flown by the approved sorties (up to and including `upto` if given): all of
        them, and each BAQ's share (a sortie's minutes shared among the BAQs it carries, by load
        units; flown minutes where reported, planned otherwise). `reported_only`: only the
        sorties the Heptr Management Officer has reported as flown (completed or amended),
        with the hours flown."""
        from vhot.sheets import _loads
        total = 0.0
        used: dict[str, float] = {}
        for row in _approved_sorties(session, user, None, upto, None, every_baq=True):
            if reported_only and (row.get("completion") not in ("completed", "amended")
                                  or row.get("actual_min") is None):
                continue
            loads = _loads(row)
            unit = row.get("unit_kg") or 100.0
            units = sum(x["passengers"] + x["cargo_kg"] / unit for x in loads)
            mins = row["actual_min"] if row.get("actual_min") is not None else row["flying_min"]
            total += mins
            for x in loads:
                if x["baq"] and units > 0:
                    used[x["baq"]] = used.get(x["baq"], 0.0) + \
                        mins * (x["passengers"] + x["cargo_kg"] / unit) / units
        return total, used

    def _baq_hours(session: Session, user: User) -> dict[str, Any]:
        """The season total, each BAQ's share of it and the hours its loads have used so far
        (a sortie's hours shared among the BAQs it carries, by load units; flown hours where
        reported, planned otherwise)."""
        from vhot.auth import _aware
        from vhot.db import BaqHours
        from vhot.names import formation
        cfg, _ = load()
        total = float(overview_settings(cfg)["season_total_h"])
        baqs = list(session.scalars(select(User).where(User.role == "BAQ", User.active.is_(True))
                                    .order_by(User.username)))
        set_ = {r.username: r for r in session.scalars(select(BaqHours))}
        used = _used_minutes(session, user, None)[1]
        out = [{"username": b.username, "name": formation(b.username), "full_name": b.full_name,
                "bases": list(b.bases or []),
                "hours": set_[b.username].hours if b.username in set_ else None,
                "set_by": set_[b.username].set_by if b.username in set_ else "",
                "set_at": _aware(set_[b.username].set_at) if b.username in set_ else None,
                "used_h": round(used.get(b.username, 0.0) / 60, 2)} for b in baqs]
        # rows read back from SQLite are naive, rows just saved are aware: compare both as UTC
        last = max(set_.values(), key=lambda r: _aware(r.set_at), default=None)
        allocated = round(sum(x["hours"] or 0 for x in out), 2)
        return {"season_total_h": total, "baqs": out, "allocated_h": allocated,
                "complete": bool(out) and all(x["hours"] is not None for x in out)
                and abs(allocated - total) < 0.005,
                "set_by": last.set_by if last else "", "set_at": _aware(last.set_at) if last else None}

    @app.get("/api/overview/baq-hours")
    def baq_hours_get(user: Me, session: DB) -> dict[str, Any]:
        need(user, "view_all")
        return _baq_hours(session, user)

    class BaqHoursIn(BaseModel):
        baqs: list[dict[str, Any]]

    @app.put("/api/overview/baq-hours")
    def baq_hours_put(body: BaqHoursIn, user: Me, session: DB) -> dict[str, Any]:
        """The DIV_AQ splits the season's flying hours among all the BAQs. Every BAQ gets a
        share and the shares must add up to the season total."""
        from vhot.db import BaqHours, utcnow
        need(user, "baq_hours")
        now = _baq_hours(session, user)
        total = now["season_total_h"]
        names = {b["username"] for b in now["baqs"]}
        given: dict[str, float] = {}
        for x in body.baqs:
            name = str(x.get("username", ""))
            if name not in names:
                raise HTTPException(400, f"{name or 'a line'} is not an active BAQ")
            try:
                h = float(x.get("hours"))
            except (TypeError, ValueError):
                raise HTTPException(400, f"give the hours for {name.upper()}")
            if not (h >= 0) or h != h:
                raise HTTPException(400, f"the hours for {name.upper()} must be 0 or more")
            given[name] = round(h, 2)
        missing = sorted(names - set(given))
        if missing:
            raise HTTPException(400, "give the hours for every BAQ: missing "
                                + ", ".join(m.upper() for m in missing))
        split = round(sum(given.values()), 2)
        if abs(split - total) >= 0.005:
            raise HTTPException(400, f"the hours split among the BAQs ({split:g} h) must add up to "
                                     f"the season total of {total:g} h "
                                     f"({'over' if split > total else 'short'} by {abs(split - total):g} h)")
        rows = {r.username: r for r in session.scalars(select(BaqHours))}
        changed = []
        for name, h in given.items():
            r = rows.get(name)
            if r is None:
                session.add(BaqHours(username=name, hours=h, set_by=user.username, set_at=utcnow()))
                changed.append(f"{name}: {h:g} h")
            elif r.hours != h:
                changed.append(f"{name}: {r.hours:g} -> {h:g} h")
                r.hours, r.set_by, r.set_at = h, user.username, utcnow()
        for name, r in rows.items():               # BAQs no longer active keep no share
            if name not in given:
                session.delete(r)
        if changed:
            audit(session, user.username, "baq_hours", "season hours split among the BAQs",
                  {"changed": changed, "season_total_h": total})
        session.commit()
        return _baq_hours(session, user) | {"changed": changed}

    @app.get("/api/my-baq-hours")
    def my_baq_hours(user: Me, session: DB) -> dict[str, Any]:
        """A BAQ's own share of the season hours, as the DIV_AQ set it, and what its loads
        have used so far. Only its own hours: not the season total or the other BAQs'."""
        if user.role != "BAQ":
            raise HTTPException(403, "only a BAQ has its own share of the season hours")
        d = _baq_hours(session, user)
        mine = next((b for b in d["baqs"] if b["username"] == user.username), None)
        hours = mine["hours"] if mine else None
        used = mine["used_h"] if mine else 0.0
        return {"username": user.username, "name": mine["name"] if mine else user.username.upper(),
                "full_name": user.full_name, "bases": list(user.bases or []),
                "hours": hours, "used_h": used,
                "left_h": round(hours - used, 2) if hours is not None else None,
                "set_by": mine["set_by"] if mine else "", "set_at": mine["set_at"] if mine else None}

    @app.get("/api/pace")
    def pace(user: Me, session: DB, on: date | None = None) -> dict[str, Any]:
        """Real-time season pace, in hours per flying day.

        Flying days = calendar days less the whole-fleet no-flying days the Heptr Management
        Officer has set. Hours consumed = only the sorties the manager has reported as flown
        (completed or amended), with the hours flown. Today is a flying day still to come until
        every approved sortie of today is reported. Required pace = hours not yet consumed over
        the flying days left; current pace = hours consumed over the flying days gone.
        The DIV_AQ sees the season total; a BAQ only its own allotted hours and its share of
        the hours consumed. `on` is the as-of date (default today)."""
        if user.role not in ("DIVAQ", "BAQ"):
            raise HTTPException(403, "the pace is shown to the DIV_AQ and the BAQs")
        cfg, _ = load()
        cal = season_calendar(session, cfg)
        now = on or today()
        total_min, per_baq = _used_minutes(session, user, None, reported_only=True)
        if user.role == "DIVAQ":
            budget: float | None = float(cfg.budgets.global_ceiling_h)
            used_min = total_min
        else:
            from vhot.db import BaqHours
            row = session.scalars(select(BaqHours).where(BaqHours.username == user.username)).first()
            budget = row.hours if row else None
            used_min = per_baq.get(user.username, 0.0)

        todays = [r for r in _approved_sorties(session, user, now, now, None, every_baq=True)]
        today_reported = bool(todays) and all(r.get("completion") for r in todays)
        flying = [d for d in cal.dates() if cal.is_operational(d)]
        left = [d for d in flying if d > now or (d == now and not today_reported)]
        gone = len(flying) - len(left)
        used_h = round(used_min / 60, 2)
        left_h = round(budget - used_h, 2) if budget is not None else None
        r2 = lambda x: round(x, 2)                                   # noqa: E731
        return {
            "scope": "div" if user.role == "DIVAQ" else "baq",
            "as_of": now, "start": cal.start, "end": cal.end,
            "state": "before" if now < cal.start else "after" if now > cal.end else "on",
            "calendar_days": cal.calendar_days, "no_flying_days": len(cal.non_operational),
            "flying_days": len(flying), "flying_days_gone": gone, "flying_days_left": len(left),
            "today_reported": today_reported, "today_no_flying": not cal.is_operational(now)
            and cal.contains(now),
            "budget_h": budget, "used_h": used_h, "left_h": left_h,
            "current_pace_h": r2(used_h / gone) if gone > 0 else None,
            "required_pace_h": (r2(max(left_h, 0) / len(left)) if budget is not None and left
                                else None),
            "season_pace_h": (r2(budget / len(flying)) if budget is not None and flying else None),
        }

    @app.get("/api/my-routes")
    def my_routes(user: Me, session: DB) -> dict[str, Any]:
        """A BAQ's overview: the routes from its base(s) as the Heptr Management Officer set
        them (flight times, enabled or disabled) and the routes and places not available."""
        cfg, _ = load()
        bases = [b for b in cfg.base_ids if b in (user.bases or [])] if user.role == "BAQ" \
            else list(cfg.base_ids)
        own = {(g.aircraft, frozenset((g.from_place, g.to_place))): g for g in cfg.legs}
        out = []
        for base in bases:
            unit = cfg.unit_of_base(base)
            for a in cfg.fleet.aircraft:
                if base not in a.bases:
                    continue
                for p in cfg.places_of(a.id):
                    if p == base or p in a.bases:
                        continue
                    m, back = cfg.leg_min(a.id, base, p), cfg.leg_min(a.id, p, base)
                    g = own.get((a.id, frozenset((base, p))))
                    if g is not None:            # the times the manager set, even if disabled
                        there = g.time_h if g.from_place == base else (g.back_h or g.time_h)
                        home = (g.back_h or g.time_h) if g.from_place == base else g.time_h
                        m, back = round(there * 60), round(home * 60)
                    if m is None and back is None:
                        continue
                    on = g.enabled if g else True
                    out.append({"base": base, "unit": unit.label, "aircraft": a.id, "to": p,
                                "out_min": m, "back_min": back, "enabled": on,
                                "via": list(cfg.leg_via(a.id, base, p)) if not on else []})
        today = date.today()
        places = {base for base in bases} | {r["to"] for r in out}
        shut = [closure_json(c) for c in closure_rows(session, today, None)
                if c.place in places or (c.to_place or "") in places]
        return {"bases": bases, "routes": out, "closures": shut,
                "aircraft": [{"id": a.id, "home": a.home, "bases": list(a.bases),
                              "payload_kg": cfg.payload_kg(a.id),
                              "endurance_h": next((e.endurance_h for e in cfg.endurances
                                                   if e.aircraft == a.id), None)}
                             for a in cfg.fleet.aircraft if any(b in a.bases for b in bases)]}

    @app.get("/api/ledger")
    def ledger(user: Me, session: DB, limit: int = 200) -> list[dict[str, Any]]:
        need(user, "ledger")
        rows = session.scalars(select(LedgerEntry).order_by(LedgerEntry.id.desc()).limit(min(limit, 2000)))
        return [{"id": e.id, "at": e.at, "kind": e.kind, "minutes": e.minutes, "pool": e.pool,
                 "aircraft": e.aircraft, "day": e.day, "run_id": e.run_id, "sortie_id": e.sortie_id,
                 "source": e.source, "user": e.user, "note": e.note} for e in rows]

    # ---- demand lists ----------------------------------------------------------------------

    async def read_upload(file: UploadFile) -> bytes:
        data = await file.read(MAX_DEMAND_BYTES + 1)
        if len(data) > MAX_DEMAND_BYTES:
            raise HTTPException(413, "demand file is too large")
        return data

    @app.post("/api/demand/check")
    async def demand_check(user: Me, base: Annotated[str, Form()],
                           file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        need(user, "demand_submit")
        cfg, _ = load()
        try:
            demand, report = check_list(cfg, base, await read_upload(file), file.filename or "list.csv")
        except DemandError as exc:
            refuse(exc, 400)
        return {"ok": report.ok, "issues": _issues(report), "rows": len(demand.records),
                # people and cargo on the list (a round trip's load once, as the list shows it)
                "passengers": sum(r.passengers for r in demand.records),
                "cargo_kg": sum(r.cargo_kg for r in demand.records),
                "days": sorted({r.day.isoformat() for r in demand.records})}

    @app.post("/api/demand/lists", status_code=201)
    async def demand_upload(user: Me, session: DB, base: Annotated[str, Form()],
                            file: Annotated[UploadFile, File()],
                            title: Annotated[str, Form()] = "") -> dict[str, Any]:
        need(user, "demand_submit")
        cfg, _ = load()
        try:
            dl = create_list(session, cfg, user, base=base, data=await read_upload(file),
                             name=file.filename or "list.csv", title=title)
        except DemandError as exc:
            refuse(exc, 422 if exc.report else 403)
        return list_json(dl, with_lines=True)

    @app.post("/api/demand/lists/entered", status_code=201)
    def demand_entered(body: ListIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "demand_submit")
        cfg, _ = load()
        try:
            dl = create_list(session, cfg, user, base=body.base,
                             data=lines_to_csv([ln.model_dump(by_alias=True) for ln in body.lines]),
                             name="entered in web app", title=body.title)
        except DemandError as exc:
            refuse(exc, 422 if exc.report else 403)
        return list_json(dl, with_lines=True)

    @app.get("/api/demand/lists")
    def demand_lists(user: Me, session: DB, base: str | None = None) -> list[dict[str, Any]]:
        if not (can(user, "view_all") or can(user, "demand_submit")):
            raise HTTPException(403, "your role may not see demand lists")
        names = {u.username: u.full_name for u in session.scalars(select(User))}
        return [list_json(dl) | {"created_name": names.get(dl.created_by, dl.created_by)}
                for dl in visible_lists(session, user, base=base)]

    @app.get("/api/demand/lists/{list_id}")
    def demand_list(list_id: int, user: Me, session: DB) -> dict[str, Any]:
        try:
            return list_json(get_list(session, user, list_id), with_lines=True)
        except DemandError as exc:
            refuse(exc, 404)

    @app.post("/api/demand/lists/{list_id}/withdraw")
    def demand_withdraw(list_id: int, body: NoteIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "demand_submit")
        try:
            return list_json(withdraw_list(session, user, list_id, body.note))
        except DemandError as exc:
            refuse(exc)

    @app.post("/api/demand/lists/{list_id}/approve")
    def demand_approve(list_id: int, user: Me, session: DB) -> dict[str, Any]:
        need(user, "demand_approve")
        try:
            return list_json(approve_list(session, user, list_id))
        except DemandError as exc:
            refuse(exc)

    @app.patch("/api/demand/lines/{line_id}")
    def demand_priority(line_id: int, body: PriorityIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "demand_priority")
        try:
            ln = set_priority(session, user, line_id, body.priority)
        except DemandError as exc:
            refuse(exc, 400)
        return {"id": ln.id, "priority": ln.priority, "requested_priority": ln.requested_priority}

    # ---- plans -------------------------------------------------------------------------

    @app.post("/api/plans", status_code=202)
    def new_plan(body: PlanIn, user: Me, session: DB, background: BackgroundTasks) -> dict[str, Any]:
        need(user, "plan_run")
        cfg, _ = load()
        if body.date_to < body.date_from:
            raise HTTPException(400, "the end date is before the start date")
        data, list_ids, n_lines, lines = active_demand_csv(
            session, body.date_from, body.date_to, list_ids=body.list_ids, line_ids=body.line_ids)
        avail = availability_snapshot(session, body.date_from, body.date_to)
        if not list_ids:
            raise HTTPException(400, "no approved demand lines in those dates (the DIV_AQ approves "
                                     "each demand list first)")
        if body.engine == "manual":
            if not body.first_ids:
                raise HTTPException(400, "manual approach: choose the demand to fly first")
            known = {ln["line_id"] for ln in lines}
            missing = [i for i in body.first_ids if i not in known]
            if missing:
                raise HTTPException(400, f"demand line(s) {missing} are not in this plan's demand")
            rank = {i: n for n, i in enumerate(dict.fromkeys(body.first_ids), start=1)}
            for ln in lines:
                if ln["line_id"] in rank:
                    ln["rank"] = rank[ln["line_id"]]
        elif body.first_ids:
            raise HTTPException(400, "only the manual approach takes a chosen order")
        picked = " (chosen)" if body.list_ids is not None or body.line_ids is not None else ""
        name = (f"{len(list_ids)} demand list(s){picked}, {n_lines} lines, "
                f"{body.date_from:%d %b %Y} to {body.date_to:%d %b %Y}")
        try:
            run = create_run(session, cfg, engine=body.engine, demand_name=name,
                             demand_bytes=data, user=user.username, availability=avail,
                             demand_lines=lines)
        except StoreError as exc:
            refuse(exc, 400)
        try:
            queue.submit(run.id, solver, background.add_task)
        except QueueUnavailable as exc:
            fail_run(session, run.id, f"could not be queued: {exc}")
            raise HTTPException(503, f"{exc}; the plan was not started") from exc
        audit(session, user.username, "plan_run", f"plan {run.id}",
              {"engine": body.engine, "first": body.first_ids, "date_from": str(body.date_from),
               "date_to": str(body.date_to), "lists": list_ids, "lines": n_lines})
        session.commit()
        return {"id": run.id, "status": run.status}

    def reconcile(session: Session, runs: list[PlanRun]) -> None:
        """Fail unfinished runs whose queue job is gone, so they do not wait forever."""
        for r in runs:
            if r.status in UNFINISHED and (why := queue.lost(r.id)):
                fail_run(session, r.id, f"Plan stopped: {why}. Submit it again.")
                session.refresh(r)

    @app.get("/api/plans")
    def list_plans(user: Me, session: DB) -> list[dict[str, Any]]:
        q = select(PlanRun).order_by(PlanRun.id.desc()).limit(200)
        if not can(user, "view_all"):
            q = q.where(PlanRun.approval == "approved")
        runs = list(session.scalars(q))
        reconcile(session, runs)
        return [_run_head(r) for r in runs]

    @app.get("/api/plans/{run_id}")
    def get_plan(run_id: int, user: Me, session: DB) -> dict[str, Any]:
        run = _run(session, run_id, user)
        reconcile(session, [run])
        mine = None if can(user, "view_all") else set(user.bases or [])
        actual_min: dict[int, int] = {}
        for e in session.scalars(select(LedgerEntry).where(LedgerEntry.kind == "actual",
                                                           LedgerEntry.run_id == run_id)):
            actual_min[e.sortie_id] = actual_min.get(e.sortie_id, 0) + e.minutes
        shares = attribute(run)
        return _run_head(run) | {
            "check_errors": run.check_errors, "stats": run.stats,
            "budget_used_at_start": run.budget_used_at_start,
            "only_bases": sorted(mine) if mine is not None else None,
            "sorties": [sortie_out(s, shares.get(s.id), actual_min.get(s.id))
                        for s in run.sorties if mine is None or s.base in mine],
            "unmet": [{"demand_day": u.demand_day, "base": u.base, "from": u.origin or u.base,
                       "helipad": u.helipad, "trip": u.trip or "", "halt_min": u.halt_min or 0,
                       "priority": u.priority, "passengers": u.passengers,
                       "cargo_kg": u.cargo_kg, "reason": u.reason}
                      for u in run.unmet if mine is None or u.base in mine],
        }

    @app.get("/api/plans/{run_id}/demand.csv")
    def plan_demand(run_id: int, user: Me, session: DB) -> Response:
        need(user, "view_all")
        run = _run(session, run_id, user)
        return Response(run.demand_csv, media_type="text/csv", headers={
            "Content-Disposition": f'attachment; filename="plan-{run_id}-demand.csv"'})

    @app.get("/api/plans/{run_id}/manifest.xlsx")
    def manifest(run_id: int, user: Me, session: DB, unit: str | None = None) -> Response:
        cfg, _ = load()
        run = _run(session, run_id, user)
        if run.status != "done":
            raise HTTPException(409, "the plan has not finished")
        chosen = None
        if unit:
            chosen = next((u for u in cfg.fleet.units if u.id == unit), None)
            if chosen is None:
                raise HTTPException(404, f"unknown unit {unit}")
        if not can(user, "view_all") and (
                chosen is None or not set(chosen.bases) & set(user.bases or [])):
            raise HTTPException(403, "download your own unit's manifest")
        data = build_manifest(run, balances(session, cfg), chosen)
        suffix = f"-{chosen.id}" if chosen else ""
        return Response(data, media_type=XLSX, headers={
            "Content-Disposition": f'attachment; filename="vhot-plan-{run_id}{suffix}.xlsx"'})

    def _actuals(session: Session, run_ids: list[int]) -> dict[int, int]:
        out: dict[int, int] = {}
        if run_ids:
            for e in session.scalars(select(LedgerEntry).where(LedgerEntry.kind == "actual",
                                                               LedgerEntry.run_id.in_(run_ids))):
                out[e.sortie_id] = out.get(e.sortie_id, 0) + e.minutes
        return out

    def _route_file(kind: str, title: str, subtitle: str, rows: list[dict[str, Any]],
                    name: str, baq: str | None = None) -> Response:
        """Sortie sheets: BAQ-wise tables, then the DIV-wise table (a BAQ: only its own)."""
        tables = sheet_tables(rows, baq)
        if kind == "pdf":
            return Response(sheets_pdf(title, subtitle, tables), media_type="application/pdf",
                            headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})
        if kind == "csv":
            return Response(sheets_csv(title, subtitle, tables), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
        return Response(sheets_xlsx(title, subtitle, tables, heli_summary(rows, tables)),
                        media_type=XLSX,
                        headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})

    @app.get("/api/plans/{run_id}/routes.{kind}")
    def plan_routes(run_id: int, kind: str, user: Me, session: DB,
                    aircraft: str | None = None) -> Response:
        """Route sheets of one plan, helicopter-wise (one helicopter, or all)."""
        need(user, "view_all")
        if kind not in ("pdf", "xlsx", "csv"):
            raise HTTPException(404, "route sheets are pdf, xlsx or csv")
        run = _run(session, run_id, user)
        if run.status != "done":
            raise HTTPException(409, "the plan has not finished")
        shares, actual = attribute(run), _actuals(session, [run.id])
        rows = [sortie_out(s, shares.get(s.id), actual.get(s.id)) for s in run.sorties
                if aircraft is None or s.aircraft == aircraft]
        title = f"Plan {run.id} ({run.approval}) - {aircraft or 'all helicopters'}"
        name = f"vhot-plan-{run.id}-routes{'-' + aircraft if aircraft else ''}"
        return _route_file(kind, title, run.demand_name, rows, name)

    def _approved_sorties(session: Session, user: User, date_from: date | None,
                          date_to: date | None, aircraft: str | None,
                          every_baq: bool = False) -> list[dict[str, Any]]:
        """Sorties of approved plans that the user may see: everyone sees all of them, a BAQ
        only those carrying its own demand (its share marked). `every_baq` gives every load
        whoever asks (for working out each BAQ's share of the hours, not for display)."""
        runs = list(session.scalars(select(PlanRun).where(PlanRun.approval == "approved")
                                    .order_by(PlanRun.id)))
        actual = _actuals(session, [r.id for r in runs])
        baq = None if every_baq or can(user, "view_all") else user.username
        # A BAQ sees only the sorties of its own helicopters (those flying from its bases).
        helis = None if every_baq else baq_aircraft(user, load()[0])
        out = []
        for run in runs:
            shares = attribute(run)
            for s in run.sorties:
                if (date_from and s.day < date_from) or (date_to and s.day > date_to) \
                        or (aircraft and s.aircraft != aircraft) \
                        or (helis is not None and s.aircraft not in helis):
                    continue
                row = sortie_out(s, shares.get(s.id), actual.get(s.id))
                if baq is not None:
                    if run.demand_lines:
                        row = for_baq(row, baq)
                    elif s.base not in (user.bases or []):    # plans made before tracing
                        row = None
                    if row is None:
                        continue
                out.append(row)
        out.sort(key=lambda r: (r["day"], r["aircraft"], r["takeoff"]))
        return out

    @app.get("/api/sorties")
    def sorties(user: Me, session: DB, date_from: date | None = None,
                date_to: date | None = None, aircraft: str | None = None) -> dict[str, Any]:
        """The approved sorties, helicopter-wise. Every role; a BAQ sees its own."""
        cfg, _ = load()
        rows = _approved_sorties(session, user, date_from, date_to, aircraft)
        helis = baq_aircraft(user, cfg)
        return {"sorties": rows,
                "aircraft": [{"id": a.id, "home": a.home, "unit": cfg.unit_of_base(a.bases[0]).label}
                             for a in cfg.fleet.aircraft if helis is None or a.id in helis],
                "baq": None if can(user, "view_all") else user.username}

    @app.get("/api/sorties/routes.{kind}")
    def sorties_routes(kind: str, user: Me, session: DB, date_from: date | None = None,
                       date_to: date | None = None, aircraft: str | None = None) -> Response:
        if kind not in ("pdf", "xlsx", "csv"):
            raise HTTPException(404, "route sheets are pdf, xlsx or csv")
        rows = _approved_sorties(session, user, date_from, date_to, aircraft)
        span = (f"{date_from:%d %b %Y}" if date_from else "start") + " to " + \
            (f"{date_to:%d %b %Y}" if date_to else "end")
        who = "" if can(user, "view_all") else f" for {user.username.upper()}"
        title = f"Approved Sorties{who} - {aircraft or 'all helicopters'}"
        name = f"vhot-sorties{'-' + aircraft if aircraft else ''}"
        return _route_file(kind, title, f"Approved plans, {span}", rows, name,
                           None if can(user, "view_all") else user.username)

    @app.post("/api/plans/{run_id}/approve")
    def approve(run_id: int, user: Me, session: DB) -> dict[str, Any]:
        need(user, "plan_approve")
        cfg, _ = load()
        try:
            run = approve_run(session, run_id, cfg, user.username)
        except StoreError as exc:
            refuse(exc)
        audit(session, user.username, "plan_approve", f"plan {run_id}")
        session.commit()
        return _run_head(run)

    @app.post("/api/plans/{run_id}/cancel")
    def cancel(run_id: int, body: NoteIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "plan_approve")
        try:
            run = cancel_run(session, run_id, user.username, body.note)
        except StoreError as exc:
            refuse(exc)
        audit(session, user.username, "plan_cancel", f"plan {run_id}", {"note": body.note})
        session.commit()
        return _run_head(run)

    @app.post("/api/sorties/{sortie_id}/completion")
    def completion(sortie_id: int, body: CompletionIn, user: Me, session: DB) -> dict[str, Any]:
        """After the sortie: the Heptr Management Officer marks it completed, not completed
        or amended. The DIV_AQ and the BAQs whose loads it carried see it in Sorties."""
        need(user, "complete")
        row = session.get(SortieRow, sortie_id)
        if row is not None:
            own_aircraft(user, load()[0], row.aircraft)
            _not_before_its_day(row)
        try:
            s = complete_sortie(session, sortie_id, body.status, user.username, body.flown_h,
                                body.passengers, body.cargo_kg, body.note)
        except StoreError as exc:
            refuse(exc)
        audit(session, user.username, "sortie_" + body.status, f"sortie {sortie_id}",
              {"flown_h": body.flown_h, "passengers": s.flown_passengers,
               "cargo_kg": s.flown_cargo_kg, "note": body.note})
        session.commit()
        return sortie_out(s)

    def _not_before_its_day(row: SortieRow) -> None:
        """A sortie is reported on its day or later, never before it is flown."""
        if row.day > today():
            raise HTTPException(400, f"the sortie of {row.day:%d %b %Y} cannot be reported before "
                                     "its day: report it on the day it is flown or later")

    @app.post("/api/sorties/{sortie_id}/actual")
    def actual(sortie_id: int, body: ActualIn, user: Me, session: DB) -> dict[str, Any]:
        need(user, "actuals")
        row = session.get(SortieRow, sortie_id)
        if row is not None:
            own_aircraft(user, load()[0], row.aircraft)
            _not_before_its_day(row)
        try:
            e = record_actual(session, sortie_id, body.flown_h, user.username, body.note)
        except StoreError as exc:
            refuse(exc)
        audit(session, user.username, "actual_hours", f"sortie {sortie_id}",
              {"flown_h": body.flown_h, "note": body.note})
        session.commit()
        return {"id": e.id, "minutes": e.minutes}

    # ---- reports -------------------------------------------------------------------------

    @app.get("/api/reports/units/{unit_id}.xlsx")
    def unit_report(unit_id: str, user: Me, session: DB, date_from: date | None = None,
                    date_to: date | None = None) -> Response:
        need(user, "reports")
        cfg, _ = load()
        unit = next((u for u in cfg.fleet.units if u.id == unit_id), None)
        if unit is None:
            raise HTTPException(404, f"unknown unit {unit_id}")
        data = build_unit_report(session, cfg, unit, date_from, date_to,
                                 _unit_tables(session, user, unit, date_from, date_to))
        return Response(data, media_type=XLSX, headers={
            "Content-Disposition": f'attachment; filename="vhot-unit-{unit.id}.xlsx"'})

    def _unit_tables(session: Session, user: User, unit, date_from: date | None,
                     date_to: date | None) -> list[Any]:
        """The unit's sorties as helicopter-wise tables: DIV-wise, then BAQ-wise."""
        rows = [r for r in _approved_sorties(session, user, date_from, date_to, None)
                if r["base"] in unit.bases]
        return sheet_tables(rows)

    def _unit(cfg: Config, unit_id: str):
        unit = next((u for u in cfg.fleet.units if u.id == unit_id), None)
        if unit is None:
            raise HTTPException(404, f"unknown unit {unit_id}")
        return unit

    @app.get("/api/reports/units/{unit_id}.csv")
    def unit_report_csv_file(unit_id: str, user: Me, session: DB, date_from: date | None = None,
                             date_to: date | None = None) -> Response:
        need(user, "reports")
        cfg, _ = load()
        unit = _unit(cfg, unit_id)
        data = unit_report_csv(unit_report_data(session, cfg, unit, date_from, date_to),
                               _unit_tables(session, user, unit, date_from, date_to))
        return Response(data, media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="vhot-unit-{unit.id}.csv"'})

    @app.get("/api/reports/units/{unit_id}.pdf")
    def unit_report_pdf_file(unit_id: str, user: Me, session: DB, date_from: date | None = None,
                             date_to: date | None = None) -> Response:
        need(user, "reports")
        cfg, _ = load()
        unit = _unit(cfg, unit_id)
        data = unit_report_pdf(unit_report_data(session, cfg, unit, date_from, date_to),
                               _unit_tables(session, user, unit, date_from, date_to))
        return Response(data, media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="vhot-unit-{unit.id}.pdf"'})

    @app.get("/api/reports/units/{unit_id}")
    def unit_report_json(unit_id: str, user: Me, session: DB, date_from: date | None = None,
                         date_to: date | None = None) -> dict[str, Any]:
        """The unit report on screen: helicopter-wise totals and sorties."""
        need(user, "reports")
        cfg, _ = load()
        return unit_report_data(session, cfg, _unit(cfg, unit_id), date_from, date_to)

    def _run(session: Session, run_id: int, user: User) -> PlanRun:
        run = session.get(PlanRun, run_id)
        if run is None or not (can(user, "view_all") or run.approval == "approved"):
            raise HTTPException(404, f"plan run {run_id} not found")
        return run

    def _run_head(r: PlanRun) -> dict[str, Any]:
        return {"id": r.id, "created_at": r.created_at, "created_by": r.created_by,
                "engine": r.engine, "status": r.status, "approval": r.approval,
                "approved_by": r.approved_by, "approved_at": r.approved_at,
                "demand_name": r.demand_name, "totals": r.totals, "error": r.error,
                "finished_at": r.finished_at, "availability": r.availability or {},
                "unverified_routes": any(not x.get("verified")
                                         for x in r.config_snapshot.get("routes", []))}

    # ---- web app -----------------------------------------------------------------------

    if web_dist is not None and (web_dist / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=web_dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(404, "no such API endpoint")
            target = (web_dist / path).resolve()
            if path and target.is_file() and web_dist.resolve() in target.parents:
                return FileResponse(target)
            # Always check for a new version of the page; the assets it names change with
            # every build, so browsers never keep showing an old app.
            return FileResponse(web_dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app
