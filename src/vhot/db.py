"""Database models. SQLite for development, PostgreSQL in deployment (VHOT_DB_URL).

The hours ledger is append-only: rows are never updated or deleted. Corrections and
cancellations are new rows with negative minutes, so every change keeps its time,
source and user.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import (JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text,
                        create_engine, event, UniqueConstraint)
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "vhot.db"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class PlanRun(Base):
    """One planning run: its inputs (demand file and settings snapshot) and its results."""

    __tablename__ = "plan_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[str] = mapped_column(String(100), default="")
    engine: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="queued")      # queued|running|done|failed
    approval: Mapped[str] = mapped_column(String(20), default="draft")     # draft|approved|cancelled
    approved_by: Mapped[str] = mapped_column(String(100), default="")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    demand_name: Mapped[str] = mapped_column(String(255))
    demand_sha256: Mapped[str] = mapped_column(String(64))
    demand_csv: Mapped[str] = mapped_column(Text)
    config_sha256: Mapped[str] = mapped_column(String(64))
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    # Helicopter hours available per day when the plan was requested:
    # {"2026-12-14": {"HEL-1": 4.0}}. Days and helicopters not listed have the full limit.
    availability: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # The demand lines the plan was made from, as they stood then (BAQ, list, day, base,
    # helipad, priority, load): each sortie's load is traced back to the BAQs who asked.
    demand_lines: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    budget_used_at_start: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    totals: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    check_errors: Mapped[list[str]] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(Text, default="")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    sorties: Mapped[list[SortieRow]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="SortieRow.id")
    unmet: Mapped[list[UnmetRow]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="UnmetRow.id")


class SortieRow(Base):
    __tablename__ = "sorties"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("plan_runs.id"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    aircraft: Mapped[str] = mapped_column(String(50))
    base: Mapped[str] = mapped_column(String(50))
    helipad: Mapped[str] = mapped_column(String(200))     # "Y6", or the stops "Y6 > Y8"
    takeoff: Mapped[int] = mapped_column(Integer)
    landing: Mapped[int] = mapped_column(Integer)
    transit_from: Mapped[str | None] = mapped_column(String(50), nullable=True)
    transit_depart: Mapped[int | None] = mapped_column(Integer, nullable=True)
    transit_min: Mapped[int] = mapped_column(Integer, default=0)
    service_min: Mapped[int] = mapped_column(Integer, default=0)
    flying_min: Mapped[int] = mapped_column(Integer)
    passengers: Mapped[int] = mapped_column(Integer)
    cargo_kg: Mapped[float] = mapped_column(Float)
    priority: Mapped[str] = mapped_column(String(20))
    demand_day: Mapped[date] = mapped_column(Date)
    pool: Mapped[str] = mapped_column(String(50))
    return_to: Mapped[str | None] = mapped_column(String(50), nullable=True)
    return_min: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    halt_min: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Every drop in flying order: [{"helipad", "arrive", "depart", "passengers", "cargo_kg",
    # "priority", "demand_day"}]. passengers/cargo_kg above are the totals, priority the
    # highest on board and demand_day the oldest.
    stops: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    # From -> To sorties: the base it lands at (always set for them; None for a classic
    # sortie, which lands back at `base`) and every place called at:
    # [{"place", "arrive", "depart"}]. A stop's "from" is where its load was picked up.
    end_base: Mapped[str | None] = mapped_column(String(50), nullable=True)
    route: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, server_default="[]")
    # After the sortie, the Heptr Management Officer marks it: "" (not yet), "completed",
    # "not_completed" or "amended" (flown, but not as planned), with what was flown.
    completion: Mapped[str] = mapped_column(String(20), default="", server_default="")
    completion_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    completed_by: Mapped[str] = mapped_column(String(100), default="", server_default="")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    flown_passengers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    flown_cargo_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Refuelling (helicopter endurance): minutes refuelling at `refuel_at` before the sortie
    # leaves, and minutes refuelling at its landing base before the flight home.
    refuel_min: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    refuel_at: Mapped[str | None] = mapped_column(String(50), nullable=True)
    home_refuel_min: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    run: Mapped[PlanRun] = relationship(back_populates="sorties")


class UnmetRow(Base):
    __tablename__ = "unmet_demand"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("plan_runs.id"), index=True)
    demand_day: Mapped[date] = mapped_column(Date)
    base: Mapped[str] = mapped_column(String(50), default="", server_default="")
    helipad: Mapped[str] = mapped_column(String(50))
    priority: Mapped[str] = mapped_column(String(20))
    passengers: Mapped[int] = mapped_column(Integer)
    cargo_kg: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(String(200))
    origin: Mapped[str] = mapped_column(String(50), default="", server_default="")  # From -> To
    # Round trips: "round" = not flown either way, "back" = its way back not flown.
    trip: Mapped[str] = mapped_column(String(10), default="", server_default="")
    halt_min: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    run: Mapped[PlanRun] = relationship(back_populates="unmet")


class LedgerEntry(Base):
    """Append-only flying-hour record. kind: authorized | actual."""

    __tablename__ = "hours_ledger"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    minutes: Mapped[int] = mapped_column(Integer)                 # negative = reversal
    pool: Mapped[str] = mapped_column(String(50), index=True)
    aircraft: Mapped[str] = mapped_column(String(50))
    day: Mapped[date] = mapped_column(Date)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("plan_runs.id"), nullable=True)
    sortie_id: Mapped[int | None] = mapped_column(ForeignKey("sorties.id"), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(100))
    user: Mapped[str] = mapped_column(String(100))
    note: Mapped[str] = mapped_column(Text, default="")


class User(Base):
    """A login. role: ADMIN | DIVAQ | MANAGER | BAQ. A BAQ submits demand only for its bases."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    full_name: Mapped[str] = mapped_column(String(100), default="")
    role: Mapped[str] = mapped_column(String(20))
    bases: Mapped[list[str]] = mapped_column(JSON, default=list)
    password_hash: Mapped[str] = mapped_column(String(300))
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # the user's own order of the top-bar tabs (their links, "#/sorties"...); None = the default
    nav_order: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)


class LoginSession(Base):
    """A signed-in browser. Only a hash of the cookie token is stored."""

    __tablename__ = "login_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship()


class DemandList(Base):
    """One demand list for one base, submitted by one BAQ. Plans use it once the DIV_AQ has
    approved it."""

    __tablename__ = "demand_lists"

    id: Mapped[int] = mapped_column(primary_key=True)
    base: Mapped[str] = mapped_column(String(50), index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[str] = mapped_column(String(50))
    created_role: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(20), default="active")    # active | withdrawn
    approved_by: Mapped[str] = mapped_column(String(50), default="")      # DIV_AQ approval:
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_name: Mapped[str] = mapped_column(String(255), default="")
    # Demand given back by a sortie reported not completed: that sortie's id (else None).
    returned_from_sortie: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)

    lines: Mapped[list[DemandLine]] = relationship(
        back_populates="list", cascade="all, delete-orphan", order_by="DemandLine.id")


class DemandLine(Base):
    __tablename__ = "demand_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    list_id: Mapped[int] = mapped_column(ForeignKey("demand_lists.id"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    # From -> To: picked up at `from_place` ("" = the list's base), set down at `helipad`
    # (a forward post, or a base).
    from_place: Mapped[str] = mapped_column(String(50), default="", server_default="")
    helipad: Mapped[str] = mapped_column(String(50))
    # Round trip: minutes at `helipad` before the load flies back to the From place the same
    # day (None: one way).
    round_halt_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    passengers: Mapped[int] = mapped_column(Integer)
    cargo_kg: Mapped[float] = mapped_column(Float)
    priority: Mapped[str] = mapped_column(String(5))              # I | II, as set now
    requested_priority: Mapped[str] = mapped_column(String(5))    # as the BAQ asked
    # The DIV_AQ removed this line: kept on record, left out of plans (None: in force).
    removed_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    list: Mapped[DemandList] = relationship(back_populates="lines")


class Availability(Base):
    """Flying hours a helicopter is available for on one day, set by the Heptr Management
    Officer (maintenance, crew, weather). 0 = not flying that day. No row = full limit."""
    __tablename__ = "availability"
    __table_args__ = (UniqueConstraint("day", "aircraft"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    aircraft: Mapped[str] = mapped_column(String(20))
    hours: Mapped[float] = mapped_column(Float)
    halt_min: Mapped[int | None] = mapped_column(Integer, nullable=True)   # None = default
    start_min: Mapped[int | None] = mapped_column(Integer, nullable=True)  # flying timings:
    end_min: Mapped[int | None] = mapped_column(Integer, nullable=True)    # minutes after midnight
    note: Mapped[str] = mapped_column(Text, default="")
    set_by: Mapped[str] = mapped_column(String(100), default="")
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WeekReport(Base):
    """One week (7 days from `week_start`) the Heptr Management Officer has put in: each
    helicopter's hours and flying timings per day (kept in `availability`), with remarks.
    The DIV_AQ sees the latest one and plans those dates."""
    __tablename__ = "week_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    week_start: Mapped[date] = mapped_column(Date, unique=True)
    remarks: Mapped[str] = mapped_column(Text, default="")
    set_by: Mapped[str] = mapped_column(String(100), default="")
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BaqHours(Base):
    """The DIV_AQ's split of the season's flying hours: one BAQ's share. The shares of all
    BAQs add up to the season total."""
    __tablename__ = "baq_hours"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    hours: Mapped[float] = mapped_column(Float)
    set_by: Mapped[str] = mapped_column(String(100), default="")
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NoFlyingDay(Base):
    """A no-flying day set by the Heptr Management Officer: the whole fleet (`aircraft` empty),
    which takes the day out of the season's flying days, or one helicopter, which only takes
    that helicopter off that day. Plans fly nothing there."""
    __tablename__ = "no_flying_days"
    __table_args__ = (UniqueConstraint("day", "aircraft"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    aircraft: Mapped[str] = mapped_column(String(20), default="", server_default="")
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    set_by: Mapped[str] = mapped_column(String(100), default="")
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Alert(Base):
    """A change by the Heptr Management Officer that touches approved sorties (hours,
    timings, no-flying days, routes not available, settings, sortie reports): the DIV_AQ sees
    it until it is marked seen. `lines`: [{"text", "conflict"}]."""
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    by_user: Mapped[str] = mapped_column(String(100), default="")
    kind: Mapped[str] = mapped_column(String(30), default="")
    title: Mapped[str] = mapped_column(Text, default="")
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    plans: Mapped[list[int]] = mapped_column(JSON, default=list)
    conflict: Mapped[bool] = mapped_column(Boolean, default=False)
    seen_by: Mapped[str] = mapped_column(String(100), default="", server_default="")
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RouteClosure(Base):
    """A forward post or helipad (`to_place` empty), or one route between two places, not
    available from `date_from` to `date_to` (weather, snow, landslide, security...), set by the
    Heptr Management Officer. Plans do not fly there on those days."""
    __tablename__ = "route_closures"

    id: Mapped[int] = mapped_column(primary_key=True)
    place: Mapped[str] = mapped_column(String(50))
    to_place: Mapped[str] = mapped_column(String(50), default="")
    date_from: Mapped[date] = mapped_column(Date, index=True)
    date_to: Mapped[date] = mapped_column(Date, index=True)
    reason: Mapped[str] = mapped_column(String(50), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    set_by: Mapped[str] = mapped_column(String(100), default="")
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # part of the day only (minutes after midnight), else the whole day
    start_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    permanent: Mapped[bool] = mapped_column(Boolean, default=False)   # till further orders


class AuditEntry(Base):
    """Append-only record of who changed what: users, settings, demand priorities."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    user: Mapped[str] = mapped_column(String(50))
    action: Mapped[str] = mapped_column(String(50), index=True)
    target: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class LedgerIsAppendOnly(Exception):
    pass


@event.listens_for(LedgerEntry, "before_update")
@event.listens_for(LedgerEntry, "before_delete")
@event.listens_for(AuditEntry, "before_update")
@event.listens_for(AuditEntry, "before_delete")
def _refuse_ledger_change(mapper, connection, target) -> None:  # noqa: ARG001
    if isinstance(target, AuditEntry):
        raise LedgerIsAppendOnly("audit log rows cannot be changed or deleted")
    raise LedgerIsAppendOnly("hours ledger rows cannot be changed or deleted; add a reversal")


# ---- engine and sessions --------------------------------------------------------

def database_url() -> str:
    return os.environ.get("VHOT_DB_URL", f"sqlite:///{DEFAULT_DB}")


def make_engine(url: str | None = None) -> Engine:
    url = url or database_url()
    if url.startswith("sqlite"):
        in_memory = url in ("sqlite://", "sqlite:///:memory:")
        engine = create_engine(url, connect_args={"check_same_thread": False},
                               **({"poolclass": StaticPool} if in_memory else {}))

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record) -> None:
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        return engine
    return create_engine(url, pool_pre_ping=True)


def make_sessionmaker(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


def create_all(engine: Engine) -> None:
    """Create tables directly (tests and first run). Deployments use Alembic migrations."""
    Base.metadata.create_all(engine)


def migrate(url: str | None = None) -> None:
    """Bring the database to the latest schema with Alembic (creates it if new)."""
    from alembic import command
    from alembic.config import Config as AlembicConfig

    root = Path(__file__).resolve().parents[2]
    cfg = AlembicConfig(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    url = url or database_url()
    previous = os.environ.get("VHOT_DB_URL")
    os.environ["VHOT_DB_URL"] = url
    try:
        if url.startswith("sqlite:///") and url != "sqlite:///:memory:":
            Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        command.upgrade(cfg, "head")
    finally:
        if previous is None:
            os.environ.pop("VHOT_DB_URL", None)
        else:
            os.environ["VHOT_DB_URL"] = previous


def prepare(engine: Engine, url: str) -> None:
    """In-memory databases get tables directly; real databases are migrated."""
    if url in ("sqlite://", "sqlite:///:memory:"):
        create_all(engine)
    else:
        migrate(url)
