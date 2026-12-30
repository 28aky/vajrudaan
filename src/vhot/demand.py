"""Read and check a daily demand CSV.

Two layouts are accepted (see docs/data_formats.md):

* long: one row per date, base, helipad and priority:
      date,base,helipad,passengers,cargo_kg,priority
  or, From -> To between any places of the base's unit (bases and forward posts):
      date,base,from,to,passengers,cargo_kg,priority
  `to` is the same as `helipad`; `from` left empty means the base.
  Optional `trip` and `halt_min`: `trip` = round (or R) makes the line a round trip - the
  load flies From -> To, stays `halt_min` minutes there and flies back To -> From the same
  day; empty or one-way (O) is the one-way From -> To line.
* wide: one row per date, one passenger column per helipad (all Priority II):
      date,Y6,Y7,...,Y21

`base` is where the load is picked up. It may be left out only for a helipad that is
served from a single base. Priority is I (most important) or II.
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path

from vhot.config import Config
from vhot.report import Report

LONG_REQUIRED = ("date", "helipad", "passengers")
LONG_OPTIONAL = ("base", "cargo_kg", "priority", "from", "trip", "halt_min")
MAX_ROUND_HALT_MIN = 600
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y")
_INT = re.compile(r"^\d+$")


class Priority(str, Enum):
    I = "I"       # Priority I: flown first
    II = "II"     # Priority II

    @property
    def label(self) -> str:
        return f"Priority {self.value}"


def parse_priority(text: str | None) -> Priority | None:
    """Accepts I / II, 1 / 2, P1 / P2 and "Priority I" style, in any case."""
    t = (text or "").strip().upper().replace("PRIORITY", "").replace(" ", "").removeprefix("P")
    return {"I": Priority.I, "1": Priority.I, "II": Priority.II, "2": Priority.II}.get(t)


@dataclass(frozen=True)
class DemandRecord:
    day: date
    base: str
    helipad: str
    passengers: int
    cargo_kg: float
    priority: Priority = Priority.II
    origin: str = ""            # where the load is picked up, if not at `base`
    # Round trip: minutes the load stays at `helipad` before it is flown back to the pick-up
    # place the same day (None: a one-way From -> To line).
    round_halt: int | None = None

    @property
    def pickup(self) -> str:
        return self.origin or self.base

    @property
    def legs(self) -> int:
        """Times the load is flown: 2 for a round trip (there and back), else 1."""
        return 1 if self.round_halt is None else 2

    def load_kg(self, passenger_kg: float) -> float:
        return self.passengers * passenger_kg + self.cargo_kg

    def min_sorties(self, max_passengers: int | None, max_payload_kg: float,
                    passenger_kg: float) -> int:
        """Fewest sorties that can carry this demand: seats and weight both limit a sortie."""
        by_seats = math.ceil(self.passengers / max_passengers) if max_passengers else 0
        by_weight = math.ceil(self.load_kg(passenger_kg) / max_payload_kg)
        return max(by_seats, by_weight)


@dataclass(frozen=True)
class DemandSet:
    records: tuple[DemandRecord, ...]

    @property
    def total_passengers(self) -> int:
        """Passengers to fly; a round trip counts its load twice (there and back)."""
        return sum(r.passengers * r.legs for r in self.records)

    @property
    def total_cargo_kg(self) -> float:
        return sum(r.cargo_kg * r.legs for r in self.records)

    def min_sorties(self, cfg: Config) -> int:
        # The largest helicopter: a lower bound on the sorties needed.
        best = max(cfg.fleet.aircraft, key=lambda a: cfg.payload_kg(a.id))
        return sum(r.legs * r.min_sorties(cfg.max_passengers(best.id), cfg.payload_kg(best.id),
                                          cfg.unit_kg)
                   for r in self.records)

    def by_day(self) -> dict[date, list[DemandRecord]]:
        out: dict[date, list[DemandRecord]] = defaultdict(list)
        for r in self.records:
            out[r.day].append(r)
        return dict(sorted(out.items()))


def parse_date(text: str) -> date | None:
    text = text.strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _count(text: str | None, field: str, where: str, r: Report) -> int | None:
    text = (text or "").strip()
    if text == "":
        return 0
    if not _INT.match(text):
        r.error("BAD_NUMBER", f"{field} must be a whole number of 0 or more, got {text!r}", where)
        return None
    return int(text)


def _kg(text: str | None, where: str, r: Report) -> float | None:
    text = (text or "").strip()
    if text == "":
        return 0.0
    try:
        value = float(text)
    except ValueError:
        r.error("BAD_NUMBER", f"cargo_kg must be a number, got {text!r}", where)
        return None
    if not math.isfinite(value) or value < 0:
        r.error("BAD_NUMBER", f"cargo_kg must be 0 or more, got {text!r}", where)
        return None
    if abs(value * 1000 - round(value * 1000)) > 1e-6:
        r.error("BAD_NUMBER", f"cargo_kg allows at most 3 decimal places, got {text!r}", where)
        return None
    return value


MAX_DEMAND_BYTES = 20 * 1024 * 1024


def _read_rows(data: bytes, name: str,
               r: Report) -> tuple[list[str], list[dict[str, str]]] | None:
    if len(data) > MAX_DEMAND_BYTES:
        r.error("FILE_TOO_LARGE", f"demand file is over {MAX_DEMAND_BYTES // 2**20} MB", name)
        return None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        r.error("ENCODING", "demand file is not UTF-8 text; save it as CSV UTF-8", name)
        return None
    reader = csv.DictReader(io.StringIO(text, newline=""))
    try:
        header = [h.strip() for h in (reader.fieldnames or [])]
        reader.fieldnames = header
        rows = list(reader)
    except csv.Error as exc:
        r.error("BAD_CSV", f"not a readable CSV file: {exc}", name)
        return None
    if not header:
        r.error("EMPTY_FILE", "demand file has no header row", name)
        return None
    return header, rows


def load_demand(path: str | Path, cfg: Config) -> tuple[DemandSet, Report]:
    """Read a demand CSV from disk. Plan only if report.ok."""
    path = Path(path)
    if not path.is_file():
        r = Report()
        r.error("FILE_MISSING", "demand file not found", str(path))
        return DemandSet(()), r
    return load_demand_bytes(path.read_bytes(), path.name, cfg)


def load_demand_bytes(data: bytes, name: str, cfg: Config,
                      default_base: str | None = None) -> tuple[DemandSet, Report]:
    """Return every valid record and every problem found. Plan only if report.ok.
    `default_base` is used for rows that do not name a base (a base's demand list)."""
    r = Report()
    parsed = _read_rows(data, name, r)
    if parsed is None:
        return DemandSet(()), r
    header, rows = parsed
    blank = [h for h in header if not h]
    if blank:
        r.error("BAD_HEADER", "header has an empty column name", name)
        return DemandSet(()), r
    dup_cols = sorted({h for h in header if header.count(h) > 1})
    if dup_cols:
        r.error("BAD_HEADER", f"repeated columns: {dup_cols}", name)
        return DemandSet(()), r

    if "to" in header and "helipad" not in header:
        header = ["helipad" if h == "to" else h for h in header]
        rows = [{("helipad" if k == "to" else k): v for k, v in row.items()} for row in rows]
    if "helipad" in header:
        records = _long(name, header, rows, cfg, r, default_base)
    elif "date" in header:
        records = _wide(name, header, rows, cfg, r, default_base)
    else:
        r.error("BAD_HEADER", "no 'date' column; see docs/data_formats.md", name)
        return DemandSet(()), r

    demand = DemandSet(tuple(sorted(records, key=lambda x: (x.day, x.base, x.pickup, x.helipad,
                                                            x.priority.value,
                                                            -1 if x.round_halt is None else x.round_halt))))
    _check_coverage(demand, cfg, r)
    return demand, r


def _long(name: str, header: list[str], rows: list[dict[str, str]], cfg: Config,
          r: Report, default_base: str | None = None) -> list[DemandRecord]:
    missing = [c for c in LONG_REQUIRED if c not in header]
    if missing:
        r.error("BAD_HEADER", f"missing columns: {missing}", name)
        return []
    for extra in sorted(set(header) - set(LONG_REQUIRED) - set(LONG_OPTIONAL)):
        r.warning("IGNORED_COLUMN", f"column {extra!r} is not used", name)

    if "priority" not in header:
        r.error("BAD_HEADER", "missing column 'priority' (I or II)", name)
        return []

    records: list[DemandRecord] = []
    seen: dict[tuple, int] = {}
    for line, row in enumerate(rows, start=2):
        where = f"{name} line {line}"
        if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
            continue
        if None in row:
            r.error("BAD_ROW", "row has more values than the header", where)
            continue
        day = _day(row.get("date"), where, cfg, r)
        helipad = (row.get("helipad") or "").strip()
        origin = (row.get("from") or "").strip()
        given_base = (row.get("base") or "").strip() or default_base
        if origin and origin != given_base:
            # From -> To: any base or post of the base's unit, both ends.
            base = _from_to(given_base, origin, helipad, where, cfg, r)
        else:
            origin = ""
            if helipad not in cfg.helipads and helipad in cfg.base_ids and given_base:
                base = _from_to(given_base, given_base, helipad, where, cfg, r)  # base -> base
                origin = given_base
            else:
                if helipad not in cfg.helipads:
                    r.error("UNKNOWN_HELIPAD", f"unknown helipad {helipad!r}", where)
                    helipad = ""
                base = _base(given_base, helipad, where, cfg, r) if helipad else None
        pax = _count(row.get("passengers"), "passengers", where, r)
        cargo = _kg(row.get("cargo_kg"), where, r)
        prio = parse_priority(row.get("priority"))
        if prio is None:
            r.error("BAD_PRIORITY", f"priority must be I or II, got {row.get('priority')!r}", where)
            continue
        ok, round_halt = _trip(row, where, r)
        if day is None or not base or pax is None or cargo is None or not ok:
            continue
        if round_halt is not None:
            start = origin or base
            if not any(cfg.leg_min(a.id, helipad, start) is not None
                       for a in cfg.aircraft_of_unit(cfg.unit_of_base(base).id)):
                r.error("NO_ROUTE", f"round trip: no helicopter has a flight time {helipad} back "
                        f"to {start}", where)
                continue
        key = (day, base, origin or base, helipad, prio, round_halt)
        if key in seen:
            what = "one way" if round_halt is None else f"round trip, halt {round_halt} min"
            r.error("DUPLICATE_ROW", f"{origin or base} to {helipad} on {day} (Priority "
                    f"{prio.value}, {what}) already given on line {seen[key]}", where)
            continue
        seen[key] = line
        if pax or cargo:
            records.append(DemandRecord(day, base, helipad, pax, cargo, prio,
                                        origin if origin and origin != base else "", round_halt))
    return records


def _trip(row: dict[str, str], where: str, r: Report) -> tuple[bool, int | None]:
    """(row ok, round-trip halt in minutes or None for a one-way line)."""
    kind = (row.get("trip") or "").strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    text = (row.get("halt_min") or "").strip()
    if kind in ("", "oneway", "o", "fromto", "single"):
        if kind == "" and text:
            kind = "round"            # a halt given without the trip type: a round trip
        else:
            return True, None
    if kind not in ("round", "r", "roundtrip", "toandfro", "return"):
        r.error("BAD_TRIP", f"trip must be one-way or round, got {row.get('trip')!r}", where)
        return False, None
    if not _INT.match(text or "x"):
        r.error("BAD_HALT", f"a round trip needs halt_min: whole minutes from 0 to "
                f"{MAX_ROUND_HALT_MIN}, got {text!r}", where)
        return False, None
    halt = int(text)
    if halt > MAX_ROUND_HALT_MIN:
        r.error("BAD_HALT", f"halt_min may be at most {MAX_ROUND_HALT_MIN} minutes, got {halt}", where)
        return False, None
    return True, halt


def _from_to(base: str | None, origin: str, dest: str, where: str, cfg: Config,
             r: Report) -> str | None:
    """Check a From -> To row; returns the base it belongs to (its unit and budget)."""
    places = set(cfg.base_ids) | set(cfg.helipads)
    for what, p in (("from", origin), ("to", dest)):
        if p not in places:
            r.error("UNKNOWN_PLACE", f"unknown {what} place {p!r}", where)
            return None
    if not base:
        served = cfg.bases_for(origin) if origin in cfg.helipads else [origin]
        if len(served) != 1:
            r.error("BASE_NEEDED", f"{origin} is served from {served}; say which base", where)
            return None
        base = served[0]
    if base not in cfg.base_ids:
        r.error("UNKNOWN_BASE", f"unknown base {base!r}", where)
        return None
    if origin == dest:
        r.error("SAME_PLACE", f"from and to are both {origin}", where)
        return None
    unit = cfg.unit_of_base(base)
    outside = [p for p in (origin, dest) if p not in cfg.unit_places(base)]
    if outside:
        r.error("OUTSIDE_UNIT", f"{', '.join(outside)} is not a base or post of {unit.label}", where)
        return None
    if not any(cfg.leg_min(a.id, origin, dest) is not None for a in cfg.aircraft_of_unit(unit.id)):
        r.error("NO_ROUTE", f"no helicopter of {unit.label} has a flight time {origin} to {dest}",
                where)
        return None
    return base


def _base(text: str | None, helipad: str, where: str, cfg: Config, r: Report) -> str | None:
    """The base the load starts from: as given, or the only base serving the helipad."""
    served = cfg.bases_for(helipad)
    base = (text or "").strip()
    if not base:
        if len(served) == 1:
            return served[0]
        r.error("BASE_NEEDED", f"{helipad} is served from {served}; say which base", where)
        return None
    if base not in cfg.base_ids:
        r.error("UNKNOWN_BASE", f"unknown base {base!r}", where)
        return None
    if base not in served:
        r.error("NO_ROUTE", f"no route from {base} to {helipad}", where)
        return None
    return base


def _wide(name: str, header: list[str], rows: list[dict[str, str]], cfg: Config,
          r: Report, default_base: str | None = None) -> list[DemandRecord]:
    columns = [h for h in header if h != "date"]
    unknown = [c for c in columns if c not in cfg.helipads]
    if unknown:
        r.error("UNKNOWN_HELIPAD", f"columns are not known helipads: {unknown}", name)
        return []
    for h in cfg.helipads:
        if h not in columns:
            r.warning("HELIPAD_COLUMN_MISSING", f"no column for {h}; its demand is taken as 0", name)
    bases = {h: _base(default_base, h, f"{name} column {h}", cfg, r) for h in columns}
    if any(b is None for b in bases.values()):
        return []
    r.info("WIDE_PRIORITY", "wide layout has no priority column; all demand is Priority II", name)

    records: list[DemandRecord] = []
    seen: dict[date, int] = {}
    for line, row in enumerate(rows, start=2):
        where = f"{name} line {line}"
        if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
            continue
        if None in row:
            r.error("BAD_ROW", "row has more values than the header", where)
            continue
        day = _day(row.get("date"), where, cfg, r)
        if day is not None:
            if day in seen:
                r.error("DUPLICATE_ROW", f"{day} already given on line {seen[day]}", where)
                continue
            seen[day] = line
        for h in columns:
            pax = _count(row.get(h), f"{h} passengers", where, r)
            if day is not None and pax:
                records.append(DemandRecord(day, bases[h], h, pax, 0.0))
    return records


def _day(text: str | None, where: str, cfg: Config, r: Report) -> date | None:
    day = parse_date(text or "")
    if day is None:
        r.error("BAD_DATE", f"date {text!r} is not YYYY-MM-DD, DD-MM-YYYY or DD/MM/YYYY", where)
        return None
    if not cfg.calendar.contains(day):
        r.error("DATE_OUTSIDE_PERIOD",
                f"{day} is outside {cfg.calendar.start} to {cfg.calendar.end}", where)
        return None
    return day


def _check_coverage(demand: DemandSet, cfg: Config, r: Report) -> None:
    cal = cfg.calendar
    days = demand.by_day()
    for d in days:
        if not cal.is_operational(d):
            r.warning("DEMAND_ON_DOWN_DAY", f"demand given for non-operational date {d}")
    if days:
        first, last = min(days), max(days)
        gaps = sum(1 for d in cal.dates() if first <= d <= last and d not in days)
        if gaps:
            r.info("DAYS_WITHOUT_DEMAND",
                   f"{gaps} day(s) between {first} and {last} have no demand rows")
    else:
        r.warning("NO_DEMAND", "the file contains no passengers or cargo")
