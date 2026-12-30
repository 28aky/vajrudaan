"""Logins, roles and the audit log.

Roles (section 7 of the V HOT 2.0 requirements):

* ADMIN     - changes everything except demand: settings (static values), user accounts
  and password resets, hours flown; produces unit reports. Allocates every user's duties
  (role, base, appointment) and is the only role that sees the audit log.
* DIVAQ     - DIV_AQ, the single highest appointment: sees every BAQ's demand lists
  separately, approves them, changes the priority of a line and may remove a list or a line (kept on
  record, left out of plans); runs and approves plans.
* BAQ       - submits demand lists for the base assigned to it. Two BAQs at the same base are
  different users: each sees only their own lists. Sees the approved sorties of its base.
* MANAGER   - Heptr Management Officer: sets each helicopter's available flying hours and
  flying timings per day, its route (flight) times and halting times; records hours flown.

Passwords are stored as scrypt hashes. A browser session is a random token in an
HttpOnly cookie; only its SHA-256 is stored. Five wrong passwords lock an account for
15 minutes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from vhot.config import Config
from vhot.db import AuditEntry, LoginSession, User, utcnow

ADMIN, DIVAQ, BAQ, MANAGER = "ADMIN", "DIVAQ", "BAQ", "MANAGER"
ROLES = (ADMIN, DIVAQ, MANAGER, BAQ)

PERMISSIONS: dict[str, frozenset[str]] = {
    "view_all": frozenset({ADMIN, DIVAQ, MANAGER}),   # every unit, plan and list
    "ledger": frozenset({ADMIN, MANAGER}),            # the Budget & ledger page (not DIV_AQ / BAQ)
    "demand_submit": frozenset({BAQ}),                # BAQ: own bases (the DIV_AQ approves, puts in none)
    "demand_approve": frozenset({DIVAQ}),             # approve every BAQ's lists
    "demand_priority": frozenset({DIVAQ}),            # change a line's priority
    "demand_remove": frozenset({DIVAQ}),              # remove a list or a line (kept on record)
    "plan_run": frozenset({DIVAQ}),
    "plan_approve": frozenset({DIVAQ}),               # approve and cancel
    "actuals": frozenset({ADMIN, DIVAQ, MANAGER}),
    "availability": frozenset({ADMIN, MANAGER}),     # helicopter hours available per day
    "routes": frozenset({ADMIN, MANAGER}),           # route (flight) times
    "capacity": frozenset({MANAGER}),                 # each helicopter's load carrying capacity
    "fuel": frozenset({MANAGER}),                     # endurance, refuelling stations and times
    "complete": frozenset({MANAGER}),                 # mark a flown sortie completed / not / amended
    "reports": frozenset({ADMIN, DIVAQ}),
    "airmaint": frozenset({ADMIN, DIVAQ, BAQ, MANAGER}),   # RW Air Maint report, each its own
    "projections": frozenset({ADMIN, DIVAQ}),        # month calendar: flown / can still fly
    "alerts": frozenset({ADMIN, DIVAQ}),             # changes by the Heptr Management Officer
    "settings": frozenset({ADMIN}),
    "unit_hours": frozenset({DIVAQ}),                 # the split of the season hours by unit
    "baq_hours": frozenset({DIVAQ}),                  # the split of the season hours among the BAQs
    "users": frozenset({ADMIN}),
    "audit": frozenset({ADMIN}),
}

SESSION_HOURS = 12
MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15
MIN_PASSWORD = 8
_USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,49}$")
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}


class AuthError(Exception):
    """A refused account or permission request (shown to the user)."""


def can(user: User, permission: str) -> bool:
    return user.active and user.role in PERMISSIONS[permission]


def may_submit_for(user: User, base: str) -> bool:
    """A BAQ submits demand for its own base(s). The DIV_AQ puts in no demand of its own:
    every hour flown is charged to a BAQ's share of the season hours."""
    return user.role == BAQ and base in (user.bases or [])


def _aware(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; they were stored as UTC."""
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


# ---- passwords ---------------------------------------------------------------------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    enc = lambda b: base64.b64encode(b).decode()
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${enc(salt)}${enc(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), dklen=32,
                             n=int(n), r=int(r), p=int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, base64.b64decode(digest))


def check_password_rules(password: str, username: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise AuthError(f"password must be at least {MIN_PASSWORD} characters")
    if password.lower() == username.lower():
        raise AuthError("password must not be the user name")


# ---- audit -------------------------------------------------------------------------

def audit(session: Session, user: str, action: str, target: str = "",
          detail: dict[str, Any] | None = None) -> None:
    """Add an audit row; the caller commits it with the change it describes."""
    session.add(AuditEntry(user=user, action=action, target=target, detail=detail or {}))


# ---- accounts ----------------------------------------------------------------------

def _check_role_and_bases(cfg: Config, role: str, bases: list[str]) -> list[str]:
    if role not in ROLES:
        raise AuthError(f"role must be one of {', '.join(ROLES)}")
    if role not in (BAQ, MANAGER):
        return []
    unknown = sorted(set(bases) - set(cfg.base_ids))
    if unknown:
        raise AuthError(f"unknown base(s): {', '.join(unknown)}")
    if not bases:
        raise AuthError("a BAQ needs at least one base" if role == BAQ
                        else "a Heptr Management Officer is assigned base-wise: choose the base")
    return sorted(set(bases), key=cfg.base_ids.index)


def _other_active_divaq(session: Session, user_id: int | None) -> User | None:
    q = select(User).where(User.role == DIVAQ, User.active.is_(True))
    if user_id is not None:
        q = q.where(User.id != user_id)
    return session.scalars(q).first()


def _active_admins(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(User).where(
        User.role == ADMIN, User.active.is_(True))) or 0


def create_user(session: Session, cfg: Config, by: str, *, username: str, full_name: str,
                role: str, password: str, bases: list[str] | None = None) -> User:
    username = username.strip().lower()
    if not _USERNAME.match(username):
        raise AuthError("user name: 3-50 characters, lower-case letters, digits, . _ -")
    if session.scalar(select(User).where(User.username == username)):
        raise AuthError(f"user name {username} is taken")
    bases = _check_role_and_bases(cfg, role, bases or [])
    if role == DIVAQ and _other_active_divaq(session, None):
        raise AuthError("there is already an active DIVAQ; deactivate that account first")
    check_password_rules(password, username)
    user = User(username=username, full_name=full_name.strip()[:100], role=role, bases=bases,
                password_hash=hash_password(password), must_change_password=True, active=True)
    session.add(user)
    audit(session, by, "user_create", username, {"role": role, "bases": bases})
    session.commit()
    return user


def _carry_username(session: Session, old: str, new: str) -> None:
    """A renamed user keeps what is his: his demand lists (a BAQ sees them by user name), his
    loads in plans (the BAQ of each demand line), his BAQ hours, and the "set by" / "approved by"
    of what he did. The audit log and the hours ledger are history and keep the old name."""
    from sqlalchemy.orm.attributes import flag_modified

    from vhot.db import (Availability, BaqHours, DemandList, NoFlyingDay, PlanRun, RouteClosure,
                         SortieRow, WeekReport)
    for model, cols in ((DemandList, ("created_by", "approved_by")),
                        (PlanRun, ("created_by", "approved_by")),
                        (BaqHours, ("username", "set_by")), (SortieRow, ("completed_by",)),
                        (Availability, ("set_by",)), (WeekReport, ("set_by",)),
                        (NoFlyingDay, ("set_by",)), (RouteClosure, ("set_by",))):
        for col in cols:
            session.execute(update(model).where(getattr(model, col) == old).values({col: new}))
    for run in session.scalars(select(PlanRun)):
        lines = run.demand_lines or []
        if any(ln.get("baq") == old for ln in lines):
            run.demand_lines = [ln | {"baq": new} if ln.get("baq") == old else ln for ln in lines]
            flag_modified(run, "demand_lines")


def update_user(session: Session, cfg: Config, by: str, user_id: int, *,
                full_name: str | None = None, role: str | None = None,
                bases: list[str] | None = None, active: bool | None = None,
                username: str | None = None) -> User:
    user = _user(session, user_id)
    before = {"username": user.username, "full_name": user.full_name, "role": user.role,
              "bases": list(user.bases or []), "active": user.active}
    if username is not None:
        username = username.strip().lower()
        if username != user.username:
            if not _USERNAME.match(username):
                raise AuthError("user name: 3-50 characters, lower-case letters, digits, . _ -")
            if session.scalar(select(User).where(User.username == username, User.id != user.id)):
                raise AuthError(f"user name {username} is taken")
            _carry_username(session, user.username, username)
            user.username = username
    new_role = role or user.role
    new_active = user.active if active is None else active
    new_bases = _check_role_and_bases(cfg, new_role,
                                      list(user.bases or []) if bases is None else bases)
    if new_role == DIVAQ and new_active and _other_active_divaq(session, user.id):
        raise AuthError("there is already an active DIVAQ; deactivate that account first")
    if user.role == ADMIN and user.active and (new_role != ADMIN or not new_active) \
            and _active_admins(session) <= 1:
        raise AuthError("this is the last active ADMIN account")
    if full_name is not None:
        user.full_name = full_name.strip()[:100]
    user.role, user.bases, user.active = new_role, new_bases, new_active
    if not new_active:
        session.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    after = {"username": user.username, "full_name": user.full_name, "role": user.role,
             "bases": user.bases, "active": user.active}
    audit(session, by, "user_update", user.username,
          {k: [before[k], after[k]] for k in after if before[k] != after[k]})
    session.commit()
    return user


def reset_password(session: Session, by: str, user_id: int, new_password: str) -> User:
    """Set a temporary password; the user must change it at the next sign-in."""
    user = _user(session, user_id)
    check_password_rules(new_password, user.username)
    user.password_hash = hash_password(new_password)
    user.must_change_password = True
    user.failed_logins, user.locked_until = 0, None
    session.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    audit(session, by, "password_reset", user.username)
    session.commit()
    return user


def change_own_password(session: Session, user: User, old: str, new: str) -> None:
    if not verify_password(old, user.password_hash):
        raise AuthError("current password is wrong")
    if old == new:
        raise AuthError("choose a new password, not the current one")
    check_password_rules(new, user.username)
    user.password_hash = hash_password(new)
    user.must_change_password = False
    audit(session, user.username, "password_change", user.username)
    session.commit()


def _user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise AuthError(f"user {user_id} not found")
    return user


# ---- sign-in sessions --------------------------------------------------------------

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def login(session: Session, username: str, password: str) -> tuple[str, User]:
    """Return a new session token. The same message for every failure, so it does not
    reveal which user names exist."""
    refused = AuthError("wrong user name or password")
    user = session.scalar(select(User).where(User.username == username.strip().lower()))
    now = utcnow()
    if user is None:
        hash_password(password)            # same work as a real check
        raise refused
    locked = _aware(user.locked_until)
    if locked and locked > now:
        raise AuthError(f"account locked after {MAX_FAILED_LOGINS} wrong passwords; "
                        f"try again after {LOCK_MINUTES} minutes or ask the ADMIN")
    if not verify_password(password, user.password_hash) or not user.active:
        user.failed_logins += 1
        if user.failed_logins >= MAX_FAILED_LOGINS:
            user.locked_until, user.failed_logins = now + timedelta(minutes=LOCK_MINUTES), 0
            audit(session, user.username, "login_locked", user.username)
        session.commit()
        raise refused
    user.failed_logins, user.locked_until = 0, None
    session.execute(delete(LoginSession).where(LoginSession.expires_at < now))
    token = secrets.token_urlsafe(32)
    session.add(LoginSession(token_sha256=_token_hash(token), user_id=user.id,
                             expires_at=now + timedelta(hours=SESSION_HOURS)))
    audit(session, user.username, "login", user.username)
    session.commit()
    return token, user


def user_for_token(session: Session, token: str | None) -> User | None:
    if not token:
        return None
    row = session.scalar(select(LoginSession).where(LoginSession.token_sha256 == _token_hash(token)))
    if row is None or _aware(row.expires_at) < utcnow() or not row.user.active:
        return None
    return row.user


def logout(session: Session, token: str | None) -> None:
    if token:
        session.execute(delete(LoginSession).where(LoginSession.token_sha256 == _token_hash(token)))
        session.commit()


def managed_aircraft(user: User, cfg: Config) -> set[str] | None:
    """The helicopters a base-wise Heptr Management Officer looks after: those whose home base
    is one of his bases. None: not limited (every other role)."""
    if user.role != MANAGER:
        return None
    bases = set(user.bases or [])
    return {a.id for a in cfg.fleet.aircraft if a.home in bases}


def baq_aircraft(user: User, cfg: Config) -> set[str] | None:
    """The helicopters a BAQ sees in Approved Sorties: those that fly from one of its bases.
    None: not limited (every other role)."""
    if user.role != "BAQ":
        return None
    bases = set(user.bases or [])
    return {a.id for a in cfg.fleet.aircraft if bases & set(a.bases)}


def managed_places(user: User, cfg: Config) -> set[str] | None:
    """The places a base-wise Heptr Management Officer looks after: his bases and the forward
    posts routed from them. None: not limited."""
    if user.role != MANAGER:
        return None
    bases = set(user.bases or [])
    return bases | {r.helipad for r in cfg.routes if r.base in bases}


def public(user: User) -> dict[str, Any]:
    return {"id": user.id, "username": user.username, "full_name": user.full_name,
            "role": user.role, "bases": list(user.bases or []), "active": user.active,
            "must_change_password": user.must_change_password,
            "permissions": sorted(p for p, roles in PERMISSIONS.items() if user.role in roles),
            "created_at": user.created_at, "nav_order": list(user.nav_order or [])}
