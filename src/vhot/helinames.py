"""ADMIN: rename helicopters (e.g. HEP-1 -> ALH-1201).

A helicopter's name is its id: it is stored as text in the settings files and in the
database, so a rename is made everywhere at once, like a rename of bases and helipads
(vhot.places):

* settings: fleet.yaml (the helicopter), legs.csv (its flight times), capacity.csv,
  endurance.csv and halts.csv;
* stored records: sorties, daily availability and flying timings, no-flying days, plans'
  availability snapshots and their totals by helicopter.

The hours ledger is append-only: its hours move to the new name by transfer entries (a
reversal under the old name and the same minutes under the new one, for each kind, pool,
day, plan and sortie), so every sum stays exact; the old rows stay as history. The audit
log and saved plans' settings snapshots keep their history unchanged.

The new settings are checked as a whole first; the database rows are changed in the same
transaction and committed only once the files are written.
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
from vhot.config import CAPACITY_FILE, ENDURANCE_FILE, FLEET_FILE, HALTS_FILE, LEGS_FILE, Config
from vhot.db import Availability, LedgerEntry, NoFlyingDay, PlanRun, SortieRow
from vhot.places import places
from vhot.settingsedit import ALL_FILES, SettingsError, _write, check_settings, read_settings

# 20 characters at most: the availability and no-flying tables hold up to 20.
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,19}$")
CSV_AIRCRAFT_FILES = (LEGS_FILE, CAPACITY_FILE, ENDURANCE_FILE, HALTS_FILE)


def _check(cfg: Config, renames: dict[str, str]) -> dict[str, str]:
    """The renames that change something, checked: known helicopters, valid and unique names."""
    known = [a.id for a in cfg.fleet.aircraft]
    out: dict[str, str] = {}
    for old, new in renames.items():
        new = re.sub(r"\s+", " ", (new or "").strip())
        if old not in known:
            raise SettingsError(f"{old} is not a helicopter")
        if new == old:
            continue
        if not NAME.fullmatch(new):
            raise SettingsError(f"{new or 'an empty name'} is not a valid name for {old}: use up to 20 "
                                "letters, digits, spaces and . _ -, starting with a letter or digit")
        out[old] = new
    final = {old: out.get(old, old) for old in known}
    clash: dict[str, list[str]] = {}
    for old, name in final.items():
        clash.setdefault(name.casefold(), []).append(old)
    for olds in clash.values():
        if len(olds) > 1:
            raise SettingsError(f"two helicopters would be called {final[olds[0]]}: "
                                f"{', '.join(sorted(olds))}")
    taken = {p["name"].casefold() for p in places(cfg)}
    for old, new in out.items():
        if new.casefold() in taken:
            raise SettingsError(f"{new} is the name of a base or helipad")
    return out


def _settings_files(folder: Path, m: dict[str, str]) -> dict[str, str]:
    current = read_settings(folder, ALL_FILES)
    out: dict[str, str] = {}
    # fleet.yaml: change only the helicopters' "id:" lines, so the file keeps its comments
    # and layout. Each id line is matched exactly once.
    fleet_text = current[FLEET_FILE]
    fleet = yaml.safe_load(fleet_text) or {}
    ids = [a.get("id") for a in fleet.get("aircraft") or []]
    lines = fleet_text.splitlines(keepends=True)
    start = next((i for i, ln in enumerate(lines) if ln.rstrip() == "aircraft:"), None)
    if start is None:
        raise SettingsError("fleet.yaml has no aircraft list")
    for old, new in m.items():
        if old not in ids:
            raise SettingsError(f"{old} is not in fleet.yaml")
        pat = re.compile(rf"^(\s*-\s*id:\s*)['\"]?{re.escape(old)}['\"]?(\s*)$")
        hits = [i for i in range(start + 1, len(lines)) if pat.match(lines[i].rstrip("\n"))]
        if len(hits) != 1:
            raise SettingsError(f"fleet.yaml: the helicopter {old} could not be found exactly once")
        i = hits[0]
        lines[i] = pat.sub(lambda g: f"{g.group(1)}{yaml.safe_dump(new).splitlines()[0]}{g.group(2)}",
                           lines[i].rstrip("\n")) + ("\n" if lines[i].endswith("\n") else "")
    new_fleet = "".join(lines)
    check = yaml.safe_load(new_fleet) or {}
    if [a.get("id") for a in check.get("aircraft") or []] != [m.get(i, i) for i in ids]:
        raise SettingsError("fleet.yaml could not be renamed safely; nothing was saved")
    out[FLEET_FILE] = new_fleet
    for name in CSV_AIRCRAFT_FILES:
        if not current.get(name):
            continue
        reader = csv.DictReader(io.StringIO(current[name]))
        if not reader.fieldnames or "aircraft" not in reader.fieldnames:
            continue
        rows = list(reader)
        for r in rows:
            v = (r.get("aircraft") or "").strip()
            if v in m:
                r["aircraft"] = m[v]
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=reader.fieldnames, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        out[name] = buf.getvalue()
    return {n: t for n, t in out.items() if t != current.get(n)}


def _records(session: Session, m: dict[str, str], by: str) -> dict[str, int]:
    """Rename the helicopters in the stored records (not committed). Rows changed per kind."""
    n: dict[str, int] = {}

    def count(kind: str, k: int = 1) -> None:
        n[kind] = n.get(kind, 0) + k

    for s in session.scalars(select(SortieRow).where(SortieRow.aircraft.in_(list(m)))):
        s.aircraft = m[s.aircraft]
        count("sorties")
    for a in session.scalars(select(Availability).where(Availability.aircraft.in_(list(m)))):
        a.aircraft = m[a.aircraft]
        count("availability days")
    for d in session.scalars(select(NoFlyingDay).where(NoFlyingDay.aircraft.in_(list(m)))):
        d.aircraft = m[d.aircraft]
        count("no-flying days")
    for run in session.scalars(select(PlanRun)):
        changed = False
        av = run.availability or {}
        if any(k in m for day in av.values() if isinstance(day, dict) for k in day):
            run.availability = {d: ({m.get(k, k): v for k, v in day.items()}
                                    if isinstance(day, dict) else day) for d, day in av.items()}
            flag_modified(run, "availability")
            changed = True
        by_ac = (run.totals or {}).get("flying_min_by_aircraft")
        if isinstance(by_ac, dict) and any(k in m for k in by_ac):
            run.totals = {**run.totals,
                          "flying_min_by_aircraft": {m.get(k, k): v for k, v in by_ac.items()}}
            flag_modified(run, "totals")
            changed = True
        if changed:
            count("plans")
    # The hours ledger is append-only: move the hours by transfer entries.
    groups: dict[tuple, int] = {}
    for e in session.scalars(select(LedgerEntry).where(LedgerEntry.aircraft.in_(list(m)))):
        k = (e.kind, e.pool, e.aircraft, e.day, e.run_id, e.sortie_id)
        groups[k] = groups.get(k, 0) + e.minutes
    for (kind, pool, old, day, run_id, sortie_id), minutes in sorted(
            groups.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        if not minutes:
            continue
        note = f"helicopter renamed {old} -> {m[old]}"
        for aircraft, mins in ((old, -minutes), (m[old], minutes)):
            session.add(LedgerEntry(kind=kind, minutes=mins, pool=pool, aircraft=aircraft,
                                    day=day, run_id=run_id, sortie_id=sortie_id,
                                    source="helicopter renamed", user=by, note=note))
        count("hours ledger transfers")
    return n


def rename_aircraft(session: Session, folder: Path, cfg: Config, by: str,
                    renames: dict[str, str]) -> dict[str, Any]:
    """Rename helicopters everywhere. Returns {"renamed", "files", "records"}."""
    m = _check(cfg, renames)
    if not m:
        return {"renamed": {}, "files": [], "records": {}}
    files = _settings_files(folder, m)
    report = check_settings(folder, files, allowed=ALL_FILES)
    if not report.ok:
        raise SettingsError("the renamed settings would have errors; nothing was saved", report)
    try:
        records = _records(session, m, by)
        session.flush()
    except Exception:
        session.rollback()
        raise
    before = read_settings(folder, ALL_FILES)
    _write(folder, files)
    try:
        audit(session, by, "aircraft_renamed", ", ".join(f"{o} -> {n}" for o, n in m.items()),
              {"renamed": m, "files": sorted(files), "records": records})
        session.commit()
    except Exception:
        session.rollback()
        _write(folder, {name: before[name] for name in files})     # put the files back
        raise
    return {"renamed": m, "files": sorted(files), "records": records}
