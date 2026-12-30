"""ADMIN: rename bases and forward helipads (posts).

A place name is stored as text in the settings files and in the database, so a rename is
made everywhere at once: the settings (bases, unit posts, helicopters' bases and home base,
transits, budget pools, routes, flight times, halting times, refuelling stations) and the
stored records (demand lists and lines, plans' sorties, stops, routes and unmet demand,
closures, users' bases). A unit's display name follows its bases. A unit or budget-pool id
made of base names ("Bandipura", "Chowkibal-Zangli") follows them too, with the stored
records that hold it (sorties' pool, plans' totals by pool). The hours ledger is
append-only, so its hours move to the new id by transfer entries (see _records) and its
old rows stay as they were. Users' display names and demand list titles follow, word
for word. The audit log
keeps its history unchanged, and so do saved plans' settings snapshots.

The new settings are checked as a whole first (as `vhot validate`); the database rows are
changed in the same transaction and committed only once the files are written.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from vhot.auth import audit
from vhot.config import (BUDGETS_FILE, FLEET_FILE, HALTS_FILE, LEGS_FILE, REFUEL_FILE, ROUTES_FILE,
                         Config)
from vhot.db import (DemandLine, DemandList, LedgerEntry, PlanRun, RouteClosure, SortieRow,
                     UnmetRow, User)
from vhot.settingsedit import (ALL_FILES, SettingsError, _write, _yaml, check_settings,
                               read_settings)

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .()'_-]{0,39}$")
CSV_PLACE_COLUMNS = {ROUTES_FILE: ("base", "helipad"), LEGS_FILE: ("from", "to"),
                     HALTS_FILE: ("place",), REFUEL_FILE: ("place",)}


def places(cfg: Config) -> list[dict[str, Any]]:
    """Every base and forward helipad, with its kind and unit."""
    out = []
    for u in cfg.fleet.units:
        out += [{"name": b, "kind": "base", "unit": u.label} for b in u.bases]
        out += [{"name": p, "kind": "helipad", "unit": u.label} for p in u.posts]
    seen: set[str] = set()
    return [p for p in out if not (p["name"] in seen or seen.add(p["name"]))]


def _check(cfg: Config, renames: dict[str, str]) -> dict[str, str]:
    """The renames that change something, checked: known places, valid and unique new names."""
    known = {p["name"] for p in places(cfg)}
    out: dict[str, str] = {}
    for old, new in renames.items():
        new = re.sub(r"\s+", " ", (new or "").strip())
        if old not in known:
            raise SettingsError(f"{old} is not a base or helipad")
        if new == old:
            continue
        if not NAME.fullmatch(new):
            raise SettingsError(f"{new or 'an empty name'} is not a valid name for {old}: use up to 40 "
                                "letters, digits, spaces and . ( ) ' _ -, starting with a letter or digit")
        out[old] = new
    final = {old: out.get(old, old) for old in known}
    clash: dict[str, list[str]] = {}
    for old, name in final.items():
        clash.setdefault(name.casefold(), []).append(old)
    for olds in clash.values():
        if len(olds) > 1:
            names = sorted({final[o] for o in olds})
            raise SettingsError(f"two places would be called {' / '.join(names)}: "
                                f"{', '.join(sorted(olds))}")
    taken = {a.id.casefold() for a in cfg.fleet.aircraft}
    for old, new in out.items():
        if new.casefold() in taken:
            raise SettingsError(f"{new} is a helicopter's name")
    return out


def _swap(v: Any, m: dict[str, str]) -> Any:
    """A value with every place name (a whole string) renamed; lists and dicts walked."""
    if isinstance(v, str):
        return m.get(v, v)
    if isinstance(v, list):
        return [_swap(x, m) for x in v]
    if isinstance(v, dict):
        return {k: _swap(x, m) for k, x in v.items()}
    return v


def _stops(text: str, m: dict[str, str]) -> str:
    """A sortie's helipad field: "Y6", or its stops "Y6 > Y8"."""
    return " > ".join(m.get(p, p) for p in text.split(" > "))


def _unit_name(name: str, m: dict[str, str]) -> str:
    """A unit's display name made of its bases ("Chowkibal / Zangli")."""
    return " / ".join(m.get(p.strip(), p.strip()) for p in name.split("/"))


def _id(old: str, m: dict[str, str]) -> str:
    """A unit or pool id made of place names joined by '-' ("Chowkibal-Zangli")."""
    return "-".join(m.get(p, p) for p in old.split("-"))


def _id_maps(cfg: Config, m: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """The unit ids and the budget-pool ids that follow the renamed places. An id stays as
    it is when its new form is already taken."""
    def follow(ids: list[str]) -> dict[str, str]:
        out = {}
        for i in ids:
            new = _id(i, m)
            if new != i and new not in ids:
                out[i] = new
        return out
    return follow([u.id for u in cfg.fleet.units]), follow([p.id for p in cfg.budgets.pools])


def _full_name(name: str, m: dict[str, str]) -> str:
    """A user's display name with each renamed place (a whole word) renamed."""
    for old, new in m.items():
        name = re.sub(rf"(?<![\w-]){re.escape(old)}(?![\w-])", new, name)
    return name


def _settings_files(folder: Path, m: dict[str, str], unit_ids: dict[str, str] | None = None,
                    pool_ids: dict[str, str] | None = None) -> dict[str, str]:
    current = read_settings(folder, ALL_FILES)
    out: dict[str, str] = {}

    fleet = yaml.safe_load(current[FLEET_FILE]) or {}
    for b in fleet.get("bases") or []:
        b["id"] = m.get(b["id"], b["id"])
    for u in fleet.get("units") or []:
        u["id"] = (unit_ids or {}).get(u.get("id"), u.get("id"))
        u["bases"] = _swap(u.get("bases") or [], m)
        u["posts"] = _swap(u.get("posts") or [], m)
        if u.get("name"):
            u["name"] = _unit_name(u["name"], m)
    for a in fleet.get("aircraft") or []:
        a["bases"] = _swap(a.get("bases") or [], m)
        if a.get("home_base"):
            a["home_base"] = m.get(a["home_base"], a["home_base"])
    for t in fleet.get("transits") or []:
        t["from"], t["to"] = m.get(t["from"], t["from"]), m.get(t["to"], t["to"])
    out[FLEET_FILE] = _yaml("Network, units and fleet. Bases and forward helipads are renamed by the\n"
                            "ADMIN (Settings -> Rename bases and helipads); helicopters in Settings ->\n"
                            "Rename helicopters.",
                            fleet)

    budgets = yaml.safe_load(current[BUDGETS_FILE]) or {}
    for p in budgets.get("pools") or []:
        p["id"] = (pool_ids or {}).get(p.get("id"), p.get("id"))
        p["bases"] = _swap(p.get("bases") or [], m)
    out[BUDGETS_FILE] = _yaml("Flying-hour ceilings, edited on the Overview. global_ceiling_h is the season\n"
                              "total; a pool (unit) without ceiling_h shares the total.", budgets)

    for name, cols in CSV_PLACE_COLUMNS.items():
        if not current.get(name):
            continue
        reader = csv.DictReader(io.StringIO(current[name]))
        rows = list(reader)
        for r in rows:
            for c in cols:
                v = (r.get(c) or "").strip()
                if v in m:
                    r[c] = m[v]
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=reader.fieldnames, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        out[name] = buf.getvalue()
    return {n: t for n, t in out.items() if t != current.get(n)}


def _demand_csv(text: str, m: dict[str, str]) -> str:
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return text
    rows = list(reader)
    for r in rows:
        for c in ("base", "helipad", "from", "to"):
            v = (r.get(c) or "").strip()
            if v in m:
                r[c] = m[v]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=reader.fieldnames, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def _records(session: Session, m: dict[str, str], pool_ids: dict[str, str] | None = None,
             by: str = "") -> dict[str, int]:
    """Rename the places in the stored records (not committed). Returns rows changed per kind."""
    n: dict[str, int] = {}

    def count(kind: str, changed: bool) -> None:
        if changed:
            n[kind] = n.get(kind, 0) + 1

    def set_json(row: Any, attr: str) -> bool:
        before = getattr(row, attr)
        after = _swap(before, m)
        if after != before:
            setattr(row, attr, after)
            flag_modified(row, attr)
            return True
        return False

    pools = pool_ids or {}
    for s in session.scalars(select(SortieRow)):
        before = (s.base, s.helipad, s.transit_from, s.end_base, s.return_to, s.refuel_at, s.pool)
        s.base = m.get(s.base, s.base)
        s.pool = pools.get(s.pool, s.pool)
        s.helipad = _stops(s.helipad, m)
        for attr in ("transit_from", "end_base", "return_to", "refuel_at"):
            v = getattr(s, attr)
            if v:
                setattr(s, attr, m.get(v, v))
        moved = set_json(s, "stops") | set_json(s, "route")
        count("sorties", moved or before != (s.base, s.helipad, s.transit_from, s.end_base,
                                             s.return_to, s.refuel_at, s.pool))
    # The hours ledger is append-only: its rows are never changed. A renamed pool's hours
    # move by transfer entries instead, a reversal under the old id and the same minutes
    # under the new one, for each kind, helicopter, day, plan and sortie, so every sum
    # (by pool, by sortie, by day) stays exact. The old rows stay as history.
    if pools:
        groups: dict[tuple, int] = {}
        for e in session.scalars(select(LedgerEntry).where(LedgerEntry.pool.in_(list(pools)))):
            k = (e.kind, e.pool, e.aircraft, e.day, e.run_id, e.sortie_id)
            groups[k] = groups.get(k, 0) + e.minutes
        for (kind, old, aircraft, day, run_id, sortie_id), minutes in sorted(
                groups.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
            if not minutes:
                continue
            note = f"flying-hours pool renamed {old} -> {pools[old]}"
            for pool, mins in ((old, -minutes), (pools[old], minutes)):
                session.add(LedgerEntry(kind=kind, minutes=mins, pool=pool, aircraft=aircraft,
                                        day=day, run_id=run_id, sortie_id=sortie_id,
                                        source="pool renamed", user=by, note=note))
            n["hours ledger transfers"] = n.get("hours ledger transfers", 0) + 1
    for u in session.scalars(select(UnmetRow)):
        before = (u.base, u.helipad, u.origin)
        u.base, u.helipad, u.origin = m.get(u.base, u.base), m.get(u.helipad, u.helipad), \
            m.get(u.origin, u.origin)
        count("unmet demand", before != (u.base, u.helipad, u.origin))
    for run in session.scalars(select(PlanRun)):
        csv_after = _demand_csv(run.demand_csv or "", m)
        changed = csv_after != (run.demand_csv or "")
        run.demand_csv = csv_after
        changed = set_json(run, "demand_lines") | set_json(run, "availability") | changed
        by_pool = (run.totals or {}).get("flying_min_by_pool")
        if by_pool and any(k in pools for k in by_pool):
            run.totals = {**run.totals,
                          "flying_min_by_pool": {pools.get(k, k): v for k, v in by_pool.items()}}
            flag_modified(run, "totals")
            changed = True
        count("plans", changed)
    for dl in session.scalars(select(DemandList)):
        before = (dl.base, dl.title)
        dl.base = m.get(dl.base, dl.base)
        if dl.title:
            dl.title = _full_name(dl.title, m)          # a label: whole words follow
        count("demand lists", before != (dl.base, dl.title))
    for ln in session.scalars(select(DemandLine)):
        before = (ln.from_place, ln.helipad)
        ln.from_place, ln.helipad = m.get(ln.from_place, ln.from_place), m.get(ln.helipad, ln.helipad)
        count("demand lines", before != (ln.from_place, ln.helipad))
    for c in session.scalars(select(RouteClosure)):
        before = (c.place, c.to_place)
        c.place, c.to_place = m.get(c.place, c.place), m.get(c.to_place, c.to_place)
        count("closures", before != (c.place, c.to_place))
    for user in session.scalars(select(User)):
        name = _full_name(user.full_name or "", m)
        renamed = name != (user.full_name or "")
        if renamed:
            user.full_name = name
        count("users", set_json(user, "bases") | renamed)
    return n


def rename_places(session: Session, folder: Path, cfg: Config, by: str,
                  renames: dict[str, str]) -> dict[str, Any]:
    """Rename bases and helipads everywhere. Returns {"renamed": {old: new}, "files": [...],
    "records": {kind: rows}}."""
    m = _check(cfg, renames)
    if not m:
        return {"renamed": {}, "files": [], "records": {}}
    unit_ids, pool_ids = _id_maps(cfg, m)
    files = _settings_files(folder, m, unit_ids, pool_ids)
    report = check_settings(folder, files, allowed=ALL_FILES)
    if not report.ok:
        raise SettingsError("the renamed settings would have errors; nothing was saved", report)
    try:
        records = _records(session, m, pool_ids, by)
        session.flush()
    except Exception:
        session.rollback()
        raise
    before = read_settings(folder, ALL_FILES)
    _write(folder, files)
    try:
        audit(session, by, "places_renamed", ", ".join(f"{o} -> {n}" for o, n in m.items()),
              {"renamed": m, "units": unit_ids, "pools": pool_ids, "files": sorted(files),
               "records": records})
        session.commit()
    except Exception:
        session.rollback()
        _write(folder, {name: before[name] for name in files})     # put the files back
        raise
    return {"renamed": m, "files": sorted(files), "records": records}
