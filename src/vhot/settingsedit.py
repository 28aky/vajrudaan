"""ADMIN editing of the static values (the settings folder) from the web app, and the
Heptr Management Officer's flight times per helicopter.

A proposed change is checked as a whole, in a scratch copy of the folder, with the same
checks as `vhot validate`. Only a change with no errors is written; each file is replaced
atomically and the before/after text goes to the audit log. Plans queued before the
change fail and must be submitted again (the settings they asked for no longer exist).
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import shutil
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from vhot.auth import audit
from vhot.config import (BUDGETS_FILE, CAPACITY_COLUMNS, CAPACITY_FILE, ENDURANCE_COLUMNS,
                         ENDURANCE_FILE, FLEET_FILE, HALT_COLUMNS, HALTS_FILE, LEG_COLUMNS, LEGS_FILE,
                         REFUEL_COLUMNS, REFUEL_FILE, ROUTES_FILE, RULES_FILE,
                         Config, load_config)
from vhot.report import Report, Severity

# Files the ADMIN edits on the Settings page. capacity.csv, endurance.csv and refuel.csv
# are the manager's only.
EDITABLE = (FLEET_FILE, BUDGETS_FILE, RULES_FILE, ROUTES_FILE, LEGS_FILE, HALTS_FILE)
FUEL_FILES = (ENDURANCE_FILE, REFUEL_FILE)
ALL_FILES = EDITABLE + (CAPACITY_FILE,) + FUEL_FILES
MAX_FILE_BYTES = 1024 * 1024


class SettingsError(Exception):
    def __init__(self, message: str, report: Report | None = None):
        super().__init__(message)
        self.report = report


def read_settings(folder: Path, names: tuple[str, ...] = EDITABLE) -> dict[str, str]:
    return {name: (folder / name).read_text(encoding="utf-8") if (folder / name).is_file() else ""
            for name in names}


def _proposed(folder: Path, files: dict[str, str],
              allowed: tuple[str, ...] = EDITABLE) -> dict[str, str]:
    unknown = sorted(set(files) - set(allowed))
    if unknown:
        raise SettingsError(f"not a settings file: {', '.join(unknown)}")
    for name, text in files.items():
        if len(text.encode()) > MAX_FILE_BYTES:
            raise SettingsError(f"{name} is larger than 1 MB")
    current = read_settings(folder, allowed)
    return {name: text for name, text in files.items() if text != current[name]}


def _load_with(folder: Path, changed: dict[str, str]) -> tuple[Config | None, Report]:
    """The settings as they would be with these files in place (a scratch copy)."""
    with tempfile.TemporaryDirectory(prefix="vhot-settings-") as tmp:
        scratch = Path(tmp) / "config"
        shutil.copytree(folder, scratch)
        for name, text in changed.items():
            (scratch / name).write_text(text, encoding="utf-8")
        return load_config(scratch)


def check_settings(folder: Path, files: dict[str, str],
                   allowed: tuple[str, ...] = EDITABLE) -> Report:
    """Problems the settings would have with these files in place. Nothing is written."""
    return _load_with(folder, _proposed(folder, files, allowed))[1]


# ---- follow-ups of the ADMIN's network changes ---------------------------------------
# A helipad, base or helicopter is added or removed by the ADMIN in fleet.yaml (and its
# route times in routes.csv). Other files name it too: the Heptr Management Officer's flight
# times, halting times, capacity, endurance and refuelling stations, which the ADMIN cannot
# edit on the Settings page. When the ADMIN removes a place or helicopter (or takes a
# helipad away from a helicopter's bases), its rows in those files are removed with it, in
# the same save, so the change can be made at all.

def _csv_drop(text: str, drop) -> tuple[str, int]:
    """The CSV text without the rows `drop(row)` is true for (row: column -> value).
    Every other line is kept exactly as it was."""
    lines = text.splitlines(keepends=True)
    if not lines:
        return text, 0
    header = [h.strip() for h in next(csv.reader([lines[0]]))]
    kept, dropped = [lines[0]], 0
    for line in lines[1:]:
        if not line.strip():
            kept.append(line)
            continue
        values = next(csv.reader([line]), [])
        row = {h: (values[i].strip() if i < len(values) else "") for i, h in enumerate(header)}
        if drop(row):
            dropped += 1
        else:
            kept.append(line)
    return "".join(kept), dropped


def _places(cfg: Config) -> set[str]:
    return set(cfg.base_ids) | set(cfg.helipads)


def _follow_ups(folder: Path, changed: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """The changed files plus the rows of other settings files that name a place or
    helicopter this change removes; and a note of each removal."""
    if not ({FLEET_FILE, ROUTES_FILE} & set(changed)):
        return changed, []
    old, _ = load_config(folder)
    new, _ = _load_with(folder, changed)
    if old is None or new is None:
        return changed, []
    gone_places = _places(old) - _places(new)
    old_ac = {a.id for a in old.fleet.aircraft}
    new_ac = {a.id for a in new.fleet.aircraft}
    gone_ac = old_ac - new_ac
    out = dict(changed)
    current = read_settings(folder, ALL_FILES)
    text = lambda name: out.get(name, current[name])  # noqa: E731
    notes: list[str] = []

    def apply(name: str, drop, what: str) -> None:
        if not text(name):
            return
        new_text, n = _csv_drop(text(name), drop)
        if n:
            out[name] = new_text
            notes.append(f"{n} {what} in {name}")

    # route times to or from a place that is no longer in the network
    apply(ROUTES_FILE, lambda r: r.get("base") in gone_places or r.get("helipad") in gone_places,
          "route time(s)")
    new, _ = _load_with(folder, out)          # helicopters' places follow the routes
    if new is None:
        return changed, []

    def gone_for(ac: str, place: str) -> bool:
        """True when the helicopter flew to the place before this change and no longer does."""
        if ac in gone_ac:
            return True
        if ac not in new_ac or ac not in old_ac:
            return False
        return place in old.places_of(ac) and place not in new.places_of(ac)

    apply(LEGS_FILE, lambda r: gone_for(r.get("aircraft", ""), r.get("from", ""))
          or gone_for(r.get("aircraft", ""), r.get("to", "")), "flight time(s)")
    apply(HALTS_FILE, lambda r: gone_for(r.get("aircraft", ""), r.get("place", "")),
          "halting time(s)")
    apply(REFUEL_FILE, lambda r: r.get("place") in gone_places, "refuelling station(s)")
    apply(CAPACITY_FILE, lambda r: r.get("aircraft") in gone_ac, "load capacity row(s)")
    apply(ENDURANCE_FILE, lambda r: r.get("aircraft") in gone_ac, "endurance row(s)")
    if notes:
        names = sorted(gone_places | gone_ac)
        head = f"removed: {', '.join(names)}. " if names else ""
        notes = [f"{head}Also removed with it: {'; '.join(notes)}."]
    return out, notes


def _demand_note(session: Session | None, folder: Path, changed: dict[str, str]) -> list[str]:
    """Open demand that goes to or from a place this change removes (it can no longer be
    planned until the list is withdrawn and entered again)."""
    if session is None or FLEET_FILE not in changed:
        return []
    from sqlalchemy import func, or_, select
    from vhot.db import DemandLine, DemandList
    old, _ = load_config(folder)
    new, _ = _load_with(folder, changed)
    if old is None or new is None:
        return []
    gone = sorted(_places(old) - _places(new))
    if not gone:
        return []
    rows = session.execute(
        select(DemandList.base, func.count(DemandLine.id))
        .join(DemandLine, DemandLine.list_id == DemandList.id)
        .where(DemandList.status == "active", DemandLine.removed_at.is_(None),
               or_(DemandLine.helipad.in_(gone), DemandLine.from_place.in_(gone),
                   DemandList.base.in_(gone)))
        .group_by(DemandList.base)).all()
    if not rows:
        return []
    per = ", ".join(f"{b}: {n} line{'s' if n != 1 else ''}" for b, n in rows)
    return [f"open demand lists still name {', '.join(gone)} ({per}). Plans cannot include those "
            "lines: the DIV_AQ leaves them out when choosing the demand or removes them, or the BAQ "
            "withdraws the list and enters it again without them."]


def admin_check(session: Session | None, folder: Path, files: dict[str, str]) -> tuple[dict[str, str], Report]:
    """The ADMIN's Settings page: the files that would be written (with the follow-ups of a
    removal) and the report to show. Warnings the settings already had before this change are
    not repeated (they are counted in one INFO line), so the ones this change causes stand out;
    errors are always shown, first."""
    changed, follow = _follow_ups(folder, _proposed(folder, files))
    _, full = _load_with(folder, changed)
    _, before = load_config(folder)
    known = {(i.code, i.where) for i in before.warnings}
    report = Report()
    for i in full.errors:
        report.issues.append(i)
    for note in follow:
        report.warning("ALSO_REMOVED", note)
    for note in _demand_note(session, folder, changed):
        report.warning("OPEN_DEMAND", note)
    repeated = 0
    for i in full.issues:
        if i.severity is Severity.ERROR:
            continue
        if i.severity is Severity.WARNING and (i.code, i.where) in known:
            repeated += 1
            continue
        report.issues.append(i)
    if repeated:
        report.info("EARLIER_WARNINGS", f"{repeated} warning(s) the settings already had are not "
                    "repeated here (they do not stop a save)")
    return changed, report


def save_settings(session: Session, folder: Path, by: str, files: dict[str, str]) -> tuple[list[str], Report]:
    """Write the changed files if the result has no errors. Returns the changed file names."""
    changed, report = admin_check(session, folder, files)
    if not report.ok:
        raise SettingsError("the settings would have errors; nothing was saved", report)
    if not changed:
        return [], report
    before = read_settings(folder, ALL_FILES)
    _write(folder, changed)
    audit(session, by, "settings_change", ", ".join(sorted(changed)),
          {name: {"before": before[name], "after": text} for name, text in changed.items()})
    session.commit()
    return sorted(changed), report


def _write(folder: Path, changed: dict[str, str]) -> None:
    for name, text in changed.items():
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=f".{name}.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, folder / name)


# ---- flight times per helicopter (Heptr Management Officer) --------------------------

MAX_LEG_H = 6.0


def save_leg_times(session: Session, folder: Path, cfg: Config, by: str,
                   changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Set helicopters' flight times. Each change is {"aircraft", "from", "to", "time_h"} and
    optionally "verified"; a leg not yet in legs.csv is added. The settings are checked as a
    whole like any settings change; returns the legs that changed."""
    path = folder / LEGS_FILE
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    reader = csv.DictReader(io.StringIO(text))
    fields = list(reader.fieldnames or LEG_COLUMNS)
    fields += [c for c in LEG_COLUMNS if c not in fields]
    rows = list(reader)
    index = {(r["aircraft"].strip(), frozenset((r["from"].strip(), r["to"].strip()))): r for r in rows}
    done: list[dict[str, Any]] = []
    today = date.today().isoformat()
    for ch in changes:
        ac, a, b = (str(ch.get(k, "")).strip() for k in ("aircraft", "from", "to"))
        if ac not in {x.id for x in cfg.fleet.aircraft}:
            raise SettingsError(f"unknown helicopter {ac!r}")
        places = set(cfg.places_of(ac))
        if a == b or a not in places or b not in places:
            raise SettingsError(f"{ac} has no leg from {a} to {b}")
        try:
            hours = round(float(ch["time_h"]), 2)
        except (KeyError, TypeError, ValueError):
            raise SettingsError(f"{ac} {a}-{b}: flight time must be a number of hours")
        if not math.isfinite(hours) or not 0 < hours <= MAX_LEG_H:
            raise SettingsError(f"{ac} {a}-{b}: flight time must be more than 0 and at most "
                                f"{MAX_LEG_H:g} h")
        back = ch.get("back_h")
        if back not in (None, ""):
            try:
                back = round(float(back), 2)
            except (TypeError, ValueError):
                raise SettingsError(f"{ac} {b}-{a}: return time must be a number of hours")
            if not math.isfinite(back) or not 0 < back <= MAX_LEG_H:
                raise SettingsError(f"{ac} {b}-{a}: return time must be more than 0 and at most "
                                    f"{MAX_LEG_H:g} h")
        else:
            back = None
        verified, enabled = ch.get("verified"), ch.get("enabled")
        row = index.get((ac, frozenset((a, b))))
        if row is None:
            old_h, old_v, old_back, old_on = cfg.leg_min(ac, a, b), False, None, True
            old_h = None if old_h is None else round(old_h / 60, 2)
            row = {f: "" for f in fields} | {"aircraft": ac, "from": a, "to": b}
            rows.append(row)
            index[(ac, frozenset((a, b)))] = row
        else:
            if row["from"].strip() != a:            # stored the other way round
                hours, back = (back if back is not None else hours), (hours if back is not None else None)
                a, b = b, a
            old_h = float(row["time_h"])
            old_v = (row.get("verified") or "").strip().lower() == "true"
            old_back = float(row["back_h"]) if (row.get("back_h") or "").strip() else None
            old_on = (row.get("enabled") or "").strip().lower() != "false"
        new_back = None if back == hours else back
        new_on = old_on if enabled is None else bool(enabled)
        times_changed = hours != old_h or new_back != old_back
        # A time the Heptr Management Officer puts in is a confirmed time.
        new_v = (True if times_changed else old_v) if verified is None else bool(verified)
        if not times_changed and new_v == old_v and new_on == old_on and row.get("time_h"):
            continue
        row["time_h"] = f"{hours:g}"
        row["back_h"] = "" if new_back is None else f"{new_back:g}"
        row["verified"] = "true" if new_v else "false"
        row["enabled"] = "true" if new_on else "false"
        row["source"] = f"set by {by} on {today}"
        done.append({"aircraft": ac, "from": a, "to": b, "before_h": old_h, "after_h": hours,
                     "back_h": new_back, "verified": new_v, "enabled": new_on})
    if not done:
        return []
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    new_text = out.getvalue()
    report = check_settings(folder, {LEGS_FILE: new_text})
    if not report.ok:
        raise SettingsError("the flight times would make the settings invalid; nothing was saved",
                            report)
    _write(folder, {LEGS_FILE: new_text})
    audit(session, by, "flight_time_change",
          ", ".join(f"{d['aircraft']} {d['from']}-{d['to']}" for d in done)[:200], {"changes": done})
    session.commit()
    return done


MAX_HALT_MIN = 180


def save_halts(session: Session, folder: Path, cfg: Config, by: str,
               changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Set helicopters' halting times. Each change is {"aircraft", "place", "halt_min"}
    (whole minutes). The settings are checked as a whole; returns the halts that changed."""
    path = folder / HALTS_FILE
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    reader = csv.DictReader(io.StringIO(text))
    fields = list(reader.fieldnames or HALT_COLUMNS)
    rows = list(reader)
    index = {(r["aircraft"].strip(), r["place"].strip()): r for r in rows}
    done: list[dict[str, Any]] = []
    for ch in changes:
        ac, place = (str(ch.get(k, "")).strip() for k in ("aircraft", "place"))
        if ac not in {x.id for x in cfg.fleet.aircraft}:
            raise SettingsError(f"unknown helicopter {ac!r}")
        if place not in cfg.places_of(ac):
            raise SettingsError(f"{ac} does not fly to {place}")
        m = ch.get("halt_min")
        if isinstance(m, bool) or not isinstance(m, (int, float)) or m != int(m) \
                or not 0 <= m <= MAX_HALT_MIN:
            raise SettingsError(f"{ac} {place}: halting time must be whole minutes from 0 to "
                                f"{MAX_HALT_MIN}")
        m = int(m)
        before = cfg.halt_at(ac, place)
        row = index.get((ac, place))
        if row is None:
            if m == before:
                continue
            row = {f: "" for f in fields} | {"aircraft": ac, "place": place}
            rows.append(row)
            index[(ac, place)] = row
        elif m == before and row.get("halt_min"):
            continue
        row["halt_min"] = str(m)
        done.append({"aircraft": ac, "place": place, "before_min": before, "after_min": m})
    if not done:
        return []
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    new_text = out.getvalue()
    report = check_settings(folder, {HALTS_FILE: new_text})
    if not report.ok:
        raise SettingsError("the halting times would make the settings invalid; nothing was saved",
                            report)
    _write(folder, {HALTS_FILE: new_text})
    audit(session, by, "halt_change",
          ", ".join(f"{d['aircraft']} {d['place']}" for d in done)[:200], {"changes": done})
    session.commit()
    return done


MAX_PAYLOAD_KG = 5000


def save_payloads(session: Session, folder: Path, cfg: Config, by: str,
                  changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Set helicopters' load carrying capacity. Each change is {"aircraft", "payload_kg"};
    kg are kept to 2 decimals (cargo units may be decimals). Returns the changes."""
    path = folder / CAPACITY_FILE
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    reader = csv.DictReader(io.StringIO(text))
    fields = list(reader.fieldnames or CAPACITY_COLUMNS)
    rows = list(reader)
    index = {r["aircraft"].strip(): r for r in rows}
    done: list[dict[str, Any]] = []
    for ch in changes:
        ac = str(ch.get("aircraft", "")).strip()
        if ac not in {x.id for x in cfg.fleet.aircraft}:
            raise SettingsError(f"unknown helicopter {ac!r}")
        kg = ch.get("payload_kg")
        if isinstance(kg, bool) or not isinstance(kg, (int, float)) or not math.isfinite(kg) \
                or not cfg.unit_kg <= kg <= MAX_PAYLOAD_KG:
            raise SettingsError(f"{ac}: load carrying capacity must be from {cfg.unit_kg:g} kg "
                                f"(1 unit) to {MAX_PAYLOAD_KG} kg")
        kg = round(float(kg), 2)
        before = cfg.payload_kg(ac)
        row = index.get(ac)
        if row is not None and kg == before and row.get("payload_kg"):
            continue
        if row is None:
            row = {f: "" for f in fields} | {"aircraft": ac}
            rows.append(row)
            index[ac] = row
        row["payload_kg"] = f"{kg:g}"
        if kg != before:
            done.append({"aircraft": ac, "before_kg": before, "after_kg": kg})
    if not done:
        return []
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    new_text = out.getvalue()
    report = check_settings(folder, {CAPACITY_FILE: new_text}, allowed=(CAPACITY_FILE,))
    if not report.ok:
        raise SettingsError("the capacity would make the settings invalid; nothing was saved",
                            report)
    _write(folder, {CAPACITY_FILE: new_text})
    audit(session, by, "capacity_change", ", ".join(
        f"{d['aircraft']} {d['before_kg']:g}->{d['after_kg']:g} kg" for d in done)[:200],
        {"changes": done})
    session.commit()
    return done


# ---- endurance and refuelling stations (Heptr Management Officer) ---------------------

MAX_ENDURANCE_H = 12.0
MAX_REFUEL_MIN = 240


def fuel_settings(cfg: Config) -> dict[str, Any]:
    """Each helicopter's endurance (None: not set) and every refuelling station."""
    return {
        "endurance": [{"aircraft": a.id, "unit": cfg.unit_of_base(a.home).label, "home": a.home,
                       "endurance_h": next((e.endurance_h for e in cfg.endurances if e.aircraft == a.id), None),
                       "places": list(cfg.places_of(a.id))}
                      for a in cfg.fleet.aircraft],
        "stations": [{"place": x.place, "refuel_min": x.refuel_min} for x in cfg.refuels],
        "places": [*cfg.base_ids, *cfg.helipads],
        "bases": list(cfg.base_ids),
    }


def save_fuel(session: Session, folder: Path, cfg: Config, by: str,
              endurance: list[dict[str, Any]], stations: list[dict[str, Any]]) -> list[str]:
    """Replace the helicopters' endurance (hours on a full tank; empty = no limit) and the
    refuelling stations with their refuel time in minutes. Returns what changed."""
    aircraft = {a.id for a in cfg.fleet.aircraft}
    places = set(cfg.base_ids) | set(cfg.helipads)
    end_rows: dict[str, float] = {}
    for e in endurance:
        ac = str(e.get("aircraft", "")).strip()
        if ac not in aircraft:
            raise SettingsError(f"unknown helicopter {ac!r}")
        h = e.get("endurance_h")
        if h is None or h == "":
            continue
        if isinstance(h, bool) or not isinstance(h, (int, float)) or not math.isfinite(h) \
                or not 0 < h <= MAX_ENDURANCE_H:
            raise SettingsError(f"{ac}: endurance must be more than 0 and at most {MAX_ENDURANCE_H:g} hours")
        end_rows[ac] = round(float(h), 2)
    st_rows: dict[str, int] = {}
    for x in stations:
        place = str(x.get("place", "")).strip()
        if place not in places:
            raise SettingsError(f"{place!r} is not a base or forward helipad")
        if place in st_rows:
            raise SettingsError(f"{place} is listed twice as a refuelling station")
        m = x.get("refuel_min")
        if isinstance(m, bool) or not isinstance(m, (int, float)) or m != int(m) \
                or not 1 <= m <= MAX_REFUEL_MIN:
            raise SettingsError(f"{place}: time to refuel must be whole minutes from 1 to {MAX_REFUEL_MIN}")
        st_rows[place] = int(m)

    def csv_text(columns: tuple[str, ...], rows: list[tuple[Any, ...]]) -> str:
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\n")
        w.writerow(columns)
        w.writerows(rows)
        return out.getvalue()

    order = [a.id for a in cfg.fleet.aircraft]
    files = {
        ENDURANCE_FILE: csv_text(ENDURANCE_COLUMNS, [(a, f"{end_rows[a]:g}") for a in order if a in end_rows]),
        REFUEL_FILE: csv_text(REFUEL_COLUMNS, [(p, st_rows[p]) for p in [*cfg.base_ids, *cfg.helipads]
                                               if p in st_rows]),
    }
    before = read_settings(folder, FUEL_FILES)
    changed = {n: t for n, t in files.items() if (before.get(n) or "") != t
               and not (not before.get(n) and t.count("\n") <= 1)}
    if not changed:
        return []
    report = check_settings(folder, changed, allowed=FUEL_FILES)
    if not report.ok:
        raise SettingsError("these values would make the settings invalid; nothing was saved", report)
    old_end = {e.aircraft: e.endurance_h for e in cfg.endurances}
    old_st = {x.place: x.refuel_min for x in cfg.refuels}
    done = [f"{a} endurance {old_end.get(a, '-')}->{end_rows.get(a, '-')} h" for a in order
            if old_end.get(a) != end_rows.get(a)]
    done += [f"{p} refuel {old_st.get(p, '-')}->{st_rows.get(p, '-')} min"
             for p in sorted(set(old_st) | set(st_rows)) if old_st.get(p) != st_rows.get(p)]
    _write(folder, changed)
    audit(session, by, "fuel_change", ", ".join(done)[:200], {"changes": done})
    session.commit()
    return done


# ---- overview settings (ADMIN) ------------------------------------------------------
#
# The values on the Overview page, edited in one form by the ADMIN: the season (period,
# flying day), the 940 h season total and each unit's share, the helicopters
# (added, changed or removed) with their daily flying hours. The load carrying capacity is
# the manager's (capacity.csv). They are
# written back into budgets.yaml, rules.yaml and fleet.yaml; a removed helicopter's flight
# times and halting times go with it.

_AIRCRAFT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,19}$")
_CLOCK = re.compile(r"^([01]\d|2[0-3]):?([0-5]\d)$")


def _hhmm(t) -> str:
    return t.strftime("%H:%M")


def overview_settings(cfg: Config) -> dict[str, Any]:
    rules, period = cfg.rules, cfg.rules.planning_period
    return {
        "period": {"start": period.start, "end": period.end},
        "flying_day": {"start": _hhmm(rules.earliest_takeoff),
                       "end": _hhmm(rules.decisions.latest_landing.value)},
        "service_time_min": round(rules.service_time_h * 60),
        "season_total_h": cfg.budgets.global_ceiling_h,
        "pools": [{"id": p.id, "unit": cfg.unit_of_base(p.bases[0]).label, "bases": list(p.bases),
                   "ceiling_h": p.ceiling_h} for p in cfg.budgets.pools],
        "units": [{"id": u.id, "name": u.label, "bases": list(u.bases), "posts": list(u.posts)}
                  for u in cfg.fleet.units],
        "aircraft": [{"id": a.id, "unit": cfg.unit_of_base(a.bases[0]).id, "bases": list(a.bases),
                      "home": a.home, "daily_limit_h": a.daily_flying_limit_h}
                     for a in cfg.fleet.aircraft],
    }


class _Dumper(yaml.SafeDumper):
    """Quotes clock times ("07:00"): YAML 1.1 reads an unquoted 07:00 as a number."""


def _str(dumper: yaml.SafeDumper, value: str):
    style = "'" if re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", value) else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _str)


def _yaml(header: str, data: dict[str, Any]) -> str:
    body = yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True,
                     default_flow_style=False, width=100)
    return "".join(f"# {line}\n" if line else "#\n" for line in header.splitlines()) + "\n" + body


def _num(v: Any, what: str, lo: float, hi: float, whole: bool = False) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise SettingsError(f"{what} must be a number")
    if whole and v != int(v):
        raise SettingsError(f"{what} must be a whole number")
    if not lo <= v <= hi:
        raise SettingsError(f"{what} must be from {lo:g} to {hi:g}")
    return int(v) if whole else round(float(v), 2)


def _clock(v: Any, what: str) -> str:
    m = _CLOCK.match(str(v or "").strip())
    if not m:
        raise SettingsError(f"{what} must be a time like 07:00")
    return f"{m.group(1)}:{m.group(2)}"


def save_overview(session: Session, folder: Path, cfg: Config, by: str,
                  body: dict[str, Any]) -> list[str]:
    """Apply the ADMIN's overview form. Returns the files changed."""
    raw_fleet = yaml.safe_load((folder / FLEET_FILE).read_text(encoding="utf-8")) or {}
    raw_budgets = yaml.safe_load((folder / BUDGETS_FILE).read_text(encoding="utf-8")) or {}
    raw_rules = yaml.safe_load((folder / RULES_FILE).read_text(encoding="utf-8")) or {}

    # season
    period, day = body.get("period") or {}, body.get("flying_day") or {}
    try:
        start, end = date.fromisoformat(str(period.get("start"))), date.fromisoformat(str(period.get("end")))
    except ValueError:
        raise SettingsError("the period needs a start and an end date")
    if end < start:
        raise SettingsError("the period ends before it starts")
    pp = raw_rules.setdefault("planning_period", {})
    pp["start"], pp["end"] = start, end
    # no assumed downtime any more; no-flying days are set by the Heptr Management Officer
    pp.pop("downtime_fraction", None)
    pp.pop("non_operational_dates", None)
    first, last = _clock(day.get("start"), "first take-off"), _clock(day.get("end"), "last landing")
    if last <= first:
        raise SettingsError("the last landing must be after the first take-off")
    raw_rules["earliest_takeoff"] = first
    raw_rules.setdefault("decisions", {}).setdefault("latest_landing", {})["value"] = last
    raw_rules["service_time_h"] = round(
        _num(body.get("service_time_min"), "service time", 0, 180, whole=True) / 60, 4)

    # flying hours: season total and each unit's share
    total = _num(body.get("season_total_h"), "season total", 1, 100000)
    raw_budgets["global_ceiling_h"] = total
    shares = {p.get("id"): p.get("ceiling_h") for p in body.get("pools") or []}
    allocated = 0.0
    for p in raw_budgets.get("pools") or []:
        h = shares.get(p["id"], p.get("ceiling_h"))
        if h is None or h == "":
            p.pop("ceiling_h", None)
        else:
            p["ceiling_h"] = _num(h, f"hours for {p['id']}", 0.1, total)
            allocated += p["ceiling_h"]
    if allocated > total + 1e-9:
        raise SettingsError(f"the units' hours add up to {allocated:g} h, more than the season "
                            f"total of {total:g} h")

    # helicopters
    units = {u.id: u for u in cfg.fleet.units}
    window_h = (int(last[:2]) * 60 + int(last[3:]) - int(first[:2]) * 60 - int(first[3:])) / 60
    old = {a["id"]: a for a in raw_fleet.get("aircraft") or []}
    new_aircraft: list[dict[str, Any]] = []
    seen: set[str] = set()
    for a in body.get("aircraft") or []:
        ac_id = str(a.get("id") or "").strip()
        if not _AIRCRAFT_ID.match(ac_id):
            raise SettingsError(f"{ac_id or 'a helicopter'}: the name may use letters, digits, - . _ "
                                "(up to 20)")
        if ac_id.lower() in seen:
            raise SettingsError(f"two helicopters are called {ac_id}")
        seen.add(ac_id.lower())
        unit = units.get(a.get("unit"))
        if unit is None:
            raise SettingsError(f"{ac_id}: choose its unit")
        home = a.get("home") or unit.bases[0]
        if home not in unit.bases:
            raise SettingsError(f"{ac_id}: the home base must be a base of {unit.label}")
        limit = _num(a.get("daily_limit_h"), f"{ac_id} daily flying hours", 0.1, window_h)
        entry = dict(old.get(ac_id, {}))
        entry.update({"id": ac_id, "bases": [home, *[b for b in unit.bases if b != home]],
                      "home_base": home, "daily_flying_limit_h": limit})
        entry.setdefault("halt_min", 0)
        new_aircraft.append(entry)
    if not new_aircraft:
        raise SettingsError("the fleet needs at least one helicopter")
    raw_fleet["aircraft"] = new_aircraft

    files = {
        FLEET_FILE: _yaml("Network, units and fleet. Helicopters, their unit, home base and daily flying\n"
                          "hours are edited on the Overview by the ADMIN; the rest under Settings.\n"
                          "Forward post names Y6..Y21 are placeholders until the real names are given.",
                          raw_fleet),
        BUDGETS_FILE: _yaml("Flying-hour ceilings, edited on the Overview by the ADMIN. global_ceiling_h is\n"
                            "the season total; a pool (unit) without ceiling_h shares the total.",
                            raw_budgets),
        RULES_FILE: _yaml("Planning rules. The period, flying day and service time\n"
                          "are edited on the Overview by the ADMIN; the open decisions under Settings.\n"
                          "Times are quoted (\"07:00\"): YAML reads an unquoted 07:00 as a number.",
                          raw_rules),
    }

    # drop flight times and halting times that no longer fit a helicopter's network
    places = {}
    for a in new_aircraft:
        posts = [r.helipad for r in cfg.routes if r.base in a["bases"]]
        places[a["id"]] = set(a["bases"]) | set(posts)
    for name, cols in ((LEGS_FILE, ("from", "to")), (HALTS_FILE, ("place",)), (CAPACITY_FILE, ()),
                       (ENDURANCE_FILE, ())):
        path = folder / name
        if not path.is_file():
            continue
        reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8")))
        rows = list(reader)
        keep = [r for r in rows if r.get("aircraft", "").strip() in places
                and all(r.get(c, "").strip() in places[r["aircraft"].strip()] for c in cols)]
        if len(keep) != len(rows):
            out = io.StringIO()
            w = csv.DictWriter(out, fieldnames=reader.fieldnames, lineterminator="\n")
            w.writeheader()
            w.writerows(keep)
            files[name] = out.getvalue()

    report = check_settings(folder, files, allowed=ALL_FILES)
    if not report.ok:
        raise SettingsError("the overview settings would have errors; nothing was saved", report)
    before = read_settings(folder, ALL_FILES)
    changed = {n: t for n, t in files.items() if before.get(n) != t}
    if not changed:
        return []
    before_view = overview_settings(cfg)
    _write(folder, changed)
    after_cfg, _ = load_config(folder)
    after_view = overview_settings(after_cfg) if after_cfg else {}
    audit(session, by, "overview_change", ", ".join(sorted(changed)),
          json.loads(json.dumps({k: {"before": before_view[k], "after": after_view.get(k)}
                                 for k in before_view if before_view[k] != after_view.get(k)},
                                default=str)))
    session.commit()
    return sorted(changed)
