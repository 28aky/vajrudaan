"""ADMIN: add and remove bases and forward helipads (Settings -> Add or remove bases and
helipads), beside renaming them (vhot.places).

A change is made in the settings files only: fleet.yaml (bases, units' posts, helicopters'
bases, transits), budgets.yaml (the unit's flying-hour pool) and routes.csv (route times).
It goes through the Settings page's own check and save (settingsedit.admin_check /
save_settings), so it is checked as a whole first, nothing with errors is written, and a
removal takes the place's flight times, halting times and refuelling entries with it.

Stored records (demand lists, plans, sorties, users) are never changed. A base still named
by an active user account cannot be removed: the ADMIN changes that user's bases first.
"""

from __future__ import annotations

import csv
import io
import math
import re
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from vhot.auth import audit
from vhot.config import BUDGETS_FILE, FLEET_FILE, ROUTES_FILE, Config
from vhot.db import User
from vhot.places import NAME
from vhot.settingsedit import (SettingsError, _yaml, admin_check, read_settings,
                               save_settings)

MAX_ROUTE_H = 12.0
MAX_TRANSIT_H = 6.0


def network(cfg: Config) -> dict[str, Any]:
    """Units with their bases and helipads, and the helicopters, for the Add/Remove form."""
    return {
        "units": [{"id": u.id, "label": u.label, "bases": list(u.bases), "posts": list(u.posts)}
                  for u in cfg.fleet.units],
        "aircraft": [{"id": a.id, "bases": list(a.bases), "home": a.home}
                     for a in cfg.fleet.aircraft],
    }


# ---- helpers --------------------------------------------------------------------------

def _header(text: str) -> str:
    """The comment lines at the top of a YAML file, without their '# '."""
    out = []
    for line in text.splitlines():
        if line.startswith("#"):
            out.append(line[1:].removeprefix(" "))
        elif line.strip():
            break
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out)


def _hours(v: Any, what: str, hi: float) -> float:
    try:
        h = float(v)
    except (TypeError, ValueError):
        raise SettingsError(f"{what} must be a number of hours")
    if not math.isfinite(h) or not 0 < h <= hi:
        raise SettingsError(f"{what} must be more than 0 and at most {hi:g} h")
    return round(h, 2)


def _name(cfg: Config, name: Any) -> str:
    name = re.sub(r"\s+", " ", str(name or "").strip())
    if not NAME.fullmatch(name):
        raise SettingsError(f"{name or 'an empty name'} is not a valid name: use up to 40 letters, "
                            "digits, spaces and . ( ) ' _ -, starting with a letter or digit")
    taken = {p.lower() for p in [*cfg.base_ids, *cfg.helipads]}
    if name.lower() in taken:
        raise SettingsError(f"{name} is already a base or helipad")
    return name


def _unit(fleet: dict, unit_id: str) -> dict:
    for u in fleet.get("units") or []:
        if u.get("id") == unit_id:
            return u
    raise SettingsError(f"unknown unit {unit_id!r}")


def _route_lines(current: str, rows: list[tuple[str, str, float]], by: str) -> str:
    text = current if current.endswith("\n") or not current else current + "\n"
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for base, helipad, h in rows:
        w.writerow([base, helipad, f"{h:g}", "false", f"added by {by} on {date.today().isoformat()}"])
    return text + buf.getvalue()


def _files(current: dict[str, str], fleet: dict, budgets: dict | None = None,
           routes: str | None = None) -> dict[str, str]:
    out = {FLEET_FILE: _yaml(_header(current[FLEET_FILE]), fleet)}
    if budgets is not None:
        out[BUDGETS_FILE] = _yaml(_header(current[BUDGETS_FILE]), budgets)
    if routes is not None:
        out[ROUTES_FILE] = routes
    return out


# ---- add ------------------------------------------------------------------------------

def add_files(folder: Path, cfg: Config, body: dict[str, Any], by: str) -> tuple[str, dict[str, str]]:
    """The new settings files for adding a helipad or base. body:
      {"kind": "helipad", "name", "unit", "routes": {base: round-trip h}}         (>= 1 route)
      {"kind": "base", "name", "unit", "aircraft": [ids],                         (>= 1)
       "transits": {other base: h}, "routes": {helipad: round-trip h}}            (routes optional)
    """
    kind = body.get("kind")
    name = _name(cfg, body.get("name"))
    current = read_settings(folder, (FLEET_FILE, BUDGETS_FILE, ROUTES_FILE))
    fleet = yaml.safe_load(current[FLEET_FILE]) or {}
    unit = _unit(fleet, str(body.get("unit", "")))
    unit_bases = list(unit.get("bases") or [])
    routes_in = body.get("routes") or {}

    if kind == "helipad":
        rows = []
        for base, h in routes_in.items():
            if h in (None, ""):
                continue
            if base not in unit_bases:
                raise SettingsError(f"{base} is not a base of unit {unit['id']}")
            rows.append((base, name, _hours(h, f"round trip {base}-{name}", MAX_ROUTE_H)))
        if not rows:
            raise SettingsError(f"give the round-trip time from at least one base of unit "
                                f"{unit['id']} ({', '.join(unit_bases)}) to {name}")
        unit.setdefault("posts", []).append(name)
        return f"helipad {name} ({unit['id']})", _files(
            current, fleet, routes=_route_lines(current[ROUTES_FILE], rows, by))

    if kind == "base":
        chosen = [str(a) for a in body.get("aircraft") or []]
        if not chosen:
            raise SettingsError(f"choose at least one helicopter that will fly from {name}")
        aircraft = {a["id"]: a for a in fleet.get("aircraft") or []}
        for ac in chosen:
            a = aircraft.get(ac)
            if a is None:
                raise SettingsError(f"unknown helicopter {ac!r}")
            if not set(a.get("bases") or []) & set(unit_bases):
                raise SettingsError(f"{ac} does not fly in unit {unit['id']}")
        # transit time to every other base of the chosen helicopters
        others = sorted({b for ac in chosen for b in aircraft[ac].get("bases") or []},
                        key=lambda b: unit_bases.index(b) if b in unit_bases else 99)
        transits_in = body.get("transits") or {}
        transits = []
        for b in others:
            if transits_in.get(b) in (None, ""):
                raise SettingsError(f"give the transit time between {name} and {b} "
                                    f"(flown by {', '.join(ac for ac in chosen if b in aircraft[ac]['bases'])})")
            transits.append({"from": name, "to": b,
                             "time_h": _hours(transits_in[b], f"transit {name}-{b}", MAX_TRANSIT_H),
                             "verified": False})
        rows = []
        for helipad, h in routes_in.items():
            if h in (None, ""):
                continue
            if helipad not in (unit.get("posts") or []):
                raise SettingsError(f"{helipad} is not a helipad of unit {unit['id']}")
            rows.append((name, helipad, _hours(h, f"round trip {name}-{helipad}", MAX_ROUTE_H)))
        fleet.setdefault("bases", []).append({"id": name})
        unit.setdefault("bases", []).append(name)
        for ac in chosen:
            aircraft[ac].setdefault("bases", []).append(name)
        fleet.setdefault("transits", []).extend(transits)
        budgets = yaml.safe_load(current[BUDGETS_FILE]) or {}
        pools = budgets.get("pools") or []
        pool = next((p for p in pools if set(p.get("bases") or []) & set(unit_bases)), None)
        if pool is None:
            raise SettingsError(f"no flying-hour pool holds the bases of unit {unit['id']}")
        pool.setdefault("bases", []).append(name)
        return f"base {name} ({unit['id']})", _files(
            current, fleet, budgets,
            routes=_route_lines(current[ROUTES_FILE], rows, by) if rows else None)

    raise SettingsError("kind must be 'helipad' or 'base'")


# ---- remove ---------------------------------------------------------------------------

def remove_files(session: Session, folder: Path, cfg: Config, name: str) -> tuple[str, dict[str, str], list[str]]:
    """The new settings files for removing a helipad or base, and notes for the ADMIN.
    Route times, flight times, halting times and refuelling entries go with it in the save
    (settingsedit._follow_ups)."""
    current = read_settings(folder, (FLEET_FILE, BUDGETS_FILE, ROUTES_FILE))
    fleet = yaml.safe_load(current[FLEET_FILE]) or {}
    notes: list[str] = []

    if name in cfg.helipads:
        for u in fleet.get("units") or []:
            if name in (u.get("posts") or []):
                u["posts"] = [p for p in u["posts"] if p != name]
        return f"helipad {name}", _files(current, fleet), notes

    if name not in cfg.base_ids:
        raise SettingsError(f"{name} is not a base or helipad")

    unit = next(u for u in fleet.get("units") or [] if name in (u.get("bases") or []))
    if len(unit.get("bases") or []) == 1:
        raise SettingsError(f"{name} is the only base of unit {unit['id']}: a unit needs a base "
                            "for its helipads to be flown from")
    only = [a["id"] for a in fleet.get("aircraft") or [] if (a.get("bases") or []) == [name]]
    if only:
        raise SettingsError(f"{', '.join(only)} fl{'ies' if len(only) == 1 else 'y'} only from {name}: "
                            "give it another base first (Settings -> Units and helicopters)")
    users = session.scalars(select(User).where(User.active.is_(True))).all()
    named = sorted(u.username for u in users if name in (u.bases or []))
    if named:
        raise SettingsError(f"user account(s) {', '.join(named)} still have base {name}: change "
                            "their bases (Users) or deactivate them first")

    fleet["bases"] = [b for b in fleet.get("bases") or [] if b.get("id") != name]
    unit["bases"] = [b for b in unit["bases"] if b != name]
    for a in fleet.get("aircraft") or []:
        if name in (a.get("bases") or []):
            a["bases"] = [b for b in a["bases"] if b != name]
            if a.get("home_base") == name:
                a["home_base"] = a["bases"][0]
                notes.append(f"{a['id']} now starts its day at {a['bases'][0]} (its home base was {name})")
    fleet["transits"] = [t for t in fleet.get("transits") or []
                         if name not in (t.get("from"), t.get("to"))]
    budgets = yaml.safe_load(current[BUDGETS_FILE]) or {}
    for p in budgets.get("pools") or []:
        if name in (p.get("bases") or []):
            p["bases"] = [b for b in p["bases"] if b != name]
    return f"base {name}", _files(current, fleet, budgets), notes


# ---- check or save --------------------------------------------------------------------

def change_network(session: Session, folder: Path, cfg: Config, by: str, action: str,
                   body: dict[str, Any], save: bool) -> dict[str, Any]:
    """Check (save=False) or make (save=True) an addition or removal. Returns
    {"ok", "what", "files", "issues"}; a save with errors raises SettingsError."""
    notes: list[str] = []
    if action == "add":
        what, files = add_files(folder, cfg, body, by)
    elif action == "remove":
        what, files, notes = remove_files(session, folder, cfg, str(body.get("name", "")))
    else:
        raise SettingsError("unknown action")
    if not save:
        changed, report = admin_check(session, folder, files)
        for n in notes:
            report.warning("HOME_BASE_MOVED", n)
        return {"ok": report.ok, "what": what, "files": sorted(changed), "report": report}
    changed, report = save_settings(session, folder, by, files)
    for n in notes:
        report.warning("HOME_BASE_MOVED", n)
    audit(session, by, "place_added" if action == "add" else "place_removed", what,
          {"files": changed, "notes": notes})
    session.commit()
    return {"ok": True, "what": what, "files": changed, "report": report}
