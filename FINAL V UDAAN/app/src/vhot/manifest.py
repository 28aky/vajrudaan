"""Excel output: the sortie manifest of one plan run, and the season report of one unit."""

from __future__ import annotations

import io
from collections import defaultdict
from datetime import date
from typing import Any

import xlsxwriter
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vhot import APP_NAME, CREDIT
from vhot.config import Config
from vhot.db import LedgerEntry, PlanRun, SortieRow
from vhot.models import Unit
from vhot.plan import clock
from vhot.store import PoolBalance, balances

NAVY = "#1F3A5F"
PRIORITY_FILL = {"I": "#FDE2E1", "II": "#FFFFFF"}
DISCLAIMER = ("Planning aid only. Weather, airworthiness, crew duty, payload, helipad condition, "
              "airspace and command priorities must be confirmed by responsible personnel. "
              "Final authorization rests with the chain of command.")

SORTIE_HEADERS = ("Day", "Aircraft", "Base", "Forward post", "Reposition from", "Reposition dep",
                  "Take-off", "Landing", "Back home by", "Psg", "Cargo (kg)",
                  "Total load (Units)", "Total load (kg)", "Priority",
                  "Demand day", "Flying (h)", "Budget pool")
UNIT_KG = 100.0     # one load unit: 1 passenger, or 100 kg of cargo


def load_units(passengers: float, cargo_kg: float, unit_kg: float = UNIT_KG) -> float:
    """Total load in units: 1 per passenger, cargo kg / unit weight (0.5 unit = 50 kg)."""
    return round(passengers + cargo_kg / unit_kg, 2)


def load_kg(passengers: float, cargo_kg: float, unit_kg: float = UNIT_KG) -> float:
    return round(passengers * unit_kg + cargo_kg, 1)


def run_unit_kg(run: PlanRun) -> float:
    """The load unit weight the plan was made with."""
    try:
        return float(run.config_snapshot["rules"]["decisions"]["passenger_equivalent_kg"]["value"])
    except (KeyError, TypeError, ValueError):
        return UNIT_KG


def _formats(wb) -> dict[str, Any]:
    f = {
        "title": wb.add_format({"bold": True, "font_size": 16, "font_color": NAVY}),
        "head": wb.add_format({"bold": True, "font_color": "white", "bg_color": NAVY,
                               "border": 1, "text_wrap": True, "valign": "vcenter"}),
        "label": wb.add_format({"bold": True, "valign": "top"}),
        "value": wb.add_format({"align": "left", "valign": "top", "text_wrap": True}),
        "note": wb.add_format({"italic": True, "font_color": "#555555", "text_wrap": True}),
        "warn": wb.add_format({"bold": True, "font_color": "#9C0006"}),
        "num": wb.add_format({"num_format": "0.00"}),
        "cell": wb.add_format({"border": 1, "border_color": "#7F8B99"}),
        "cellnum": wb.add_format({"border": 1, "border_color": "#7F8B99", "num_format": "0.00"}),
        "total": wb.add_format({"border": 1, "border_color": "#7F8B99", "bold": True,
                                "bg_color": "#D6E0EE"}),
        "totalnum": wb.add_format({"border": 1, "border_color": "#7F8B99", "bold": True,
                                   "bg_color": "#D6E0EE", "num_format": "0.00"}),
    }
    for prio, fill in PRIORITY_FILL.items():
        f[prio] = wb.add_format({"bg_color": fill, "border": 1, "border_color": "#D0D7DE"})
        f[prio + "_num"] = wb.add_format({"bg_color": fill, "border": 1, "border_color": "#D0D7DE",
                                          "num_format": "0.00"})
    return f


def _print_all(wb) -> None:
    """Every sheet: A4, one page wide, the credit and page number in the printed footer."""
    from vhot.sheets import print_setup
    for ws in wb.worksheets():
        print_setup(ws, landscape=ws.name != "Summary")


def _fmt(f, priority: str, num: bool = False):
    key = priority if priority in PRIORITY_FILL else "II"
    return f[key + "_num" if num else key]


# ---- plan manifest -----------------------------------------------------------------

def build_manifest(run: PlanRun, pool_balances: list[PoolBalance], unit: Unit | None = None) -> bytes:
    """The whole plan, or only one unit's sorties, unmet demand and budget."""
    bases = set(unit.bases) if unit else None
    sorties = [s for s in run.sorties if bases is None or s.base in bases]
    unmet = [u for u in run.unmet if bases is None or u.base in bases]
    pools = {s.pool for s in sorties} if unit else None
    shown = [b for b in pool_balances if pools is None or b.pool in pools or not sorties]

    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    f = _formats(wb)
    _summary(wb.add_worksheet("Summary"), run, sorties, unmet, unit, f)
    unit_kg = run_unit_kg(run)
    _sorties(wb.add_worksheet("Manifest"), sorties, f, unit_kg)
    _stops(wb.add_worksheet("Stops"), sorties, f, unit_kg)
    by_ac = defaultdict(list)
    for s in sorties:
        by_ac[s.aircraft].append(s)
    for ac in sorted(by_ac):
        _sorties(wb.add_worksheet(ac[:31]), by_ac[ac], f, unit_kg)
    _unmet(wb.add_worksheet("Unmet demand"), unmet, f)
    _budget(wb.add_worksheet("Budget"), shown, f)
    _print_all(wb)
    wb.close()
    return buf.getvalue()


def _summary(ws, run: PlanRun, sorties, unmet, unit: Unit | None, f) -> None:
    t = run.totals or {}
    ws.set_column(0, 0, 34)
    ws.set_column(1, 1, 52)
    ws.write(0, 0, f"{APP_NAME} Sortie Manifest" + (f" - {unit.label}" if unit else ""), f["title"])
    flying = sum(s.flying_min for s in sorties)
    rows = [
        ("Plan run", run.id),
        ("Unit", unit.label if unit else "All units"),
        ("Status", f"{run.approval}" + (f" by {run.approved_by}" if run.approved_by else "")),
        ("Engine", run.engine),
        ("Created", f"{run.created_at:%Y-%m-%d %H:%M} UTC by {run.created_by or 'unknown'}"),
        ("Days covered", f"{t.get('first_day')} to {t.get('last_day')}"),
        ("Sorties", len(sorties)),
        ("Passengers flown", sum(s.passengers for s in sorties)),
        ("Cargo flown (kg)", f"{sum(s.cargo_kg for s in sorties):g}"),
        ("Total load", _total(sorties, run_unit_kg(run))),
        ("Flying hours", round(flying / 60, 2)),
        ("Flights home to base", sum(1 for s in sorties if s.return_to)),
        ("Unmet demand items", len(unmet)),
        ("Demand", f"{run.demand_name} (SHA-256 {run.demand_sha256[:12]}...)"),
        ("Settings snapshot", f"SHA-256 {run.config_sha256[:12]}..."),
    ]
    for i, (k, v) in enumerate(rows, start=2):
        ws.write(i, 0, k, f["label"])
        ws.write(i, 1, v, f["value"])
    row = len(rows) + 3
    ws.merge_range(row, 0, row + 2, 1, DISCLAIMER, f["note"])
    ws.merge_range(row + 3, 0, row + 3, 1, CREDIT, f["note"])


def _total(sorties, unit_kg: float) -> str:
    pax, cargo = sum(s.passengers for s in sorties), sum(s.cargo_kg for s in sorties)
    return f"{load_units(pax, cargo, unit_kg):g} Units ({load_kg(pax, cargo, unit_kg):g} kg)"


def _sorties(ws, sorties, f, unit_kg: float = UNIT_KG) -> None:
    widths = (11, 9, 11, 11, 14, 13, 9, 9, 11, 10, 10, 11, 11, 8, 11, 10, 16)
    for c, (h, w) in enumerate(zip(SORTIE_HEADERS, widths)):
        ws.write(0, c, h, f["head"])
        ws.set_column(c, c, w)
    ws.set_row(0, 30)
    ws.freeze_panes(1, 0)
    for r, s in enumerate(sorted(sorties, key=lambda s: (s.day, s.takeoff, s.aircraft)), start=1):
        fmt = _fmt(f, s.priority)
        home = clock(s.landing + s.service_min + (s.home_refuel_min or 0) + s.return_min) if s.return_to else ""
        values = (s.day.isoformat(), s.aircraft, s.base, s.helipad, s.transit_from or "",
                  clock(s.transit_depart) if s.transit_depart is not None else "",
                  clock(s.takeoff), clock(s.landing), home, s.passengers, s.cargo_kg,
                  load_units(s.passengers, s.cargo_kg, unit_kg),
                  load_kg(s.passengers, s.cargo_kg, unit_kg),
                  s.priority, s.demand_day.isoformat())
        for c, v in enumerate(values):
            ws.write(r, c, v, fmt)
        ws.write_number(r, 15, round(s.flying_min / 60, 2), _fmt(f, s.priority, num=True))
        ws.write(r, 16, s.pool, fmt)
    if sorties:
        ws.autofilter(0, 0, len(sorties), len(SORTIE_HEADERS) - 1)


STOP_HEADERS = ("Day", "Aircraft", "Base", "Take-off", "Stop", "Picked up at", "Set down at",
                "Arrive",
                "Depart", "Psg", "Cargo (kg)", "Total load (Units)", "Total load (kg)",
                "Priority", "Demand day", "Halt (min)")


def _stops(ws, sorties, f, unit_kg: float = UNIT_KG) -> None:
    """One row per load set down: the crew's drop list for each sortie."""
    widths = (11, 9, 11, 9, 6, 12, 12, 8, 8, 11, 10, 11, 11, 8, 11, 9)
    for c, (h, w) in enumerate(zip(STOP_HEADERS, widths)):
        ws.write(0, c, h, f["head"])
        ws.set_column(c, c, w)
    ws.freeze_panes(1, 0)
    r = 0
    for s in sorted(sorties, key=lambda s: (s.day, s.takeoff, s.aircraft)):
        stops = s.stops or [{"helipad": s.helipad, "arrive": s.takeoff, "depart": s.takeoff,
                             "passengers": s.passengers, "cargo_kg": s.cargo_kg,
                             "priority": s.priority, "demand_day": s.demand_day.isoformat()}]
        order = list(dict.fromkeys(x["helipad"] for x in stops))
        for x in stops:
            r += 1
            fmt = _fmt(f, x["priority"])
            values = (s.day.isoformat(), s.aircraft, s.base, clock(s.takeoff),
                      order.index(x["helipad"]) + 1, x.get("from") or s.base, x["helipad"],
                      clock(x["arrive"]),
                      clock(x["depart"]), x["passengers"], x["cargo_kg"],
                      load_units(x["passengers"], x["cargo_kg"], unit_kg),
                      load_kg(x["passengers"], x["cargo_kg"], unit_kg), x["priority"],
                      x["demand_day"], x["depart"] - x["arrive"])
            for c, v in enumerate(values):
                ws.write(r, c, v, fmt)
    if r:
        ws.autofilter(0, 0, r, len(STOP_HEADERS) - 1)


def _unmet(ws, unmet, f) -> None:
    heads = ("Demand day", "Base", "Forward post", "Priority", "Psg", "Cargo (kg)", "Reason")
    for c, (h, w) in enumerate(zip(heads, (11, 11, 11, 9, 11, 10, 34))):
        ws.write(0, c, h, f["head"])
        ws.set_column(c, c, w)
    for r, u in enumerate(unmet, start=1):
        for c, v in enumerate((u.demand_day.isoformat(), u.base, u.helipad, u.priority,
                               u.passengers, u.cargo_kg, u.reason)):
            ws.write(r, c, v, _fmt(f, u.priority))
    if not unmet:
        ws.write(1, 0, "All demand in this run is planned.")


def _budget(ws, pool_balances: list[PoolBalance], f) -> None:
    heads = ("Budget pool", "Ceiling (h)", "Authorized (h)", "Actual flown (h)",
             "Committed (h)", "Remaining (h)")
    for c, h in enumerate(heads):
        ws.write(0, c, h, f["head"])
        ws.set_column(c, c, 17)
    for r, b in enumerate(pool_balances, start=1):
        ws.write(r, 0, b.pool)
        for c, v in enumerate((b.ceiling_min, b.authorized_min, b.actual_min, b.committed_min,
                               b.remaining_min), start=1):
            ws.write_number(r, c, v / 60, f["num"])
    note_row = len(pool_balances) + 2
    ws.write(note_row, 0, "Committed = actual flown + authorized sorties not yet flown. "
             "Position when this file was produced.", f["note"])


# ---- unit report -------------------------------------------------------------------

def build_unit_report(session: Session, cfg: Config, unit: Unit,
                      date_from: date | None = None, date_to: date | None = None,
                      tables: list[Any] | None = None) -> bytes:
    """Approved sorties of one unit with planned and actual hours, by helicopter and by day."""
    q = (select(SortieRow).join(PlanRun).where(PlanRun.approval == "approved",
                                               SortieRow.base.in_(unit.bases))
         .order_by(SortieRow.day, SortieRow.takeoff, SortieRow.aircraft))
    if date_from:
        q = q.where(SortieRow.day >= date_from)
    if date_to:
        q = q.where(SortieRow.day <= date_to)
    sorties = list(session.scalars(q))
    actual = dict(session.execute(
        select(LedgerEntry.sortie_id, func.sum(LedgerEntry.minutes))
        .where(LedgerEntry.kind == "actual", LedgerEntry.sortie_id.in_([s.id for s in sorties]))
        .group_by(LedgerEntry.sortie_id)).all()) if sorties else {}
    aircraft = [a.id for a in cfg.aircraft_of_unit(unit.id)]
    pools = {cfg.pool_of(b) for b in unit.bases}
    unit_balances = [b for b in balances(session, cfg) if b.pool in pools]

    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    f = _formats(wb)

    ws = wb.add_worksheet("Summary")
    ws.set_column(0, 0, 30)
    ws.set_column(1, 1, 50)
    ws.write(0, 0, f"{APP_NAME} Unit Report - {unit.label}", f["title"])
    period = f"{date_from or cfg.calendar.start} to {date_to or cfg.calendar.end}"
    rows = [("Unit", unit.label), ("Bases", ", ".join(unit.bases)),
            ("Forward posts", f"{len(unit.posts)}: {', '.join(unit.posts)}"),
            ("Helicopters", ", ".join(aircraft)), ("Period", period),
            ("Approved sorties", len(sorties)),
            ("Planned hours", round(sum(s.flying_min for s in sorties) / 60, 2)),
            ("Actual hours recorded", round(sum(actual.values()) / 60, 2)),
            ("Sorties with actual hours", f"{len(actual)} of {len(sorties)}"),
            ("Passengers planned", sum(s.passengers for s in sorties)),
            ("Cargo planned (kg)", f"{sum(s.cargo_kg for s in sorties):g}"),
            ("Total load planned", _total(sorties, cfg.unit_kg))]
    for i, (k, v) in enumerate(rows, start=2):
        ws.write(i, 0, k, f["label"])
        ws.write(i, 1, v, f["value"])
    r = len(rows) + 3
    ws.write(r, 0, "Budget (whole season, as of now)", f["label"])
    for i, b in enumerate(unit_balances, start=r + 1):
        ws.write(i, 0, b.pool, f["label"])
        ws.write(i, 1, f"ceiling {b.ceiling_min / 60:g} h, committed {b.committed_min / 60:.2f} h, "
                       f"flown {b.actual_min / 60:.2f} h, remaining {b.remaining_min / 60:.2f} h", f["value"])
    ws.merge_range(r + len(unit_balances) + 2, 0, r + len(unit_balances) + 4, 1, DISCLAIMER, f["note"])
    ws.merge_range(r + len(unit_balances) + 5, 0, r + len(unit_balances) + 5, 1, CREDIT, f["note"])

    ws = wb.add_worksheet("By helicopter")
    heads = ("Helicopter", "Sorties", "Days flown", "Planned (h)", "Actual (h)",
             "Psg", "Cargo (kg)", "Total load (Units)", "Total load (kg)", "Flights home")
    for c, h in enumerate(heads):
        ws.write(0, c, h, f["head"])
        ws.set_column(c, c, 13)

    def heli_row(i: int, name: str, mine: list, total: bool = False) -> None:
        cell, num = (f["total"], f["totalnum"]) if total else (f["cell"], f["cellnum"])
        pax, cargo = sum(s.passengers for s in mine), sum(s.cargo_kg for s in mine)
        ws.write(i, 0, name, cell)
        ws.write(i, 1, len(mine), cell)
        ws.write(i, 2, len({s.day for s in mine}), cell)
        ws.write_number(i, 3, sum(s.flying_min for s in mine) / 60, num)
        ws.write_number(i, 4, sum(actual.get(s.id, 0) for s in mine) / 60, num)
        ws.write(i, 5, pax, cell)
        ws.write(i, 6, cargo, cell)
        ws.write(i, 7, load_units(pax, cargo, cfg.unit_kg), cell)
        ws.write(i, 8, load_kg(pax, cargo, cfg.unit_kg), cell)
        ws.write(i, 9, sum(1 for s in mine if s.return_to), cell)

    for i, ac in enumerate(aircraft, start=1):
        heli_row(i, ac, [s for s in sorties if s.aircraft == ac])
    heli_row(len(aircraft) + 1, "Grand total", sorties, True)

    ws = wb.add_worksheet("Daily hours")
    ws.write(0, 0, "Day", f["head"])
    ws.set_column(0, 0, 11)
    for j, ac in enumerate(aircraft):
        ws.write(0, 1 + 2 * j, f"{ac} planned (h)", f["head"])
        ws.write(0, 2 + 2 * j, f"{ac} actual (h)", f["head"])
        ws.set_column(1 + 2 * j, 2 + 2 * j, 13)
    ws.write(0, 1 + 2 * len(aircraft), "Day total planned (h)", f["head"])
    ws.write(0, 2 + 2 * len(aircraft), "Day total actual (h)", f["head"])
    ws.set_column(1 + 2 * len(aircraft), 2 + 2 * len(aircraft), 15)
    ws.set_row(0, 30)
    days = sorted({s.day for s in sorties})
    for i, d in enumerate(days, start=1):
        ws.write(i, 0, d.isoformat(), f["cell"])
        today = [s for s in sorties if s.day == d]
        for j, ac in enumerate(aircraft):
            mine = [s for s in today if s.aircraft == ac]
            ws.write_number(i, 1 + 2 * j, sum(s.flying_min for s in mine) / 60, f["cellnum"])
            ws.write_number(i, 2 + 2 * j, sum(actual.get(s.id, 0) for s in mine) / 60, f["cellnum"])
        ws.write_number(i, 1 + 2 * len(aircraft), sum(s.flying_min for s in today) / 60, f["totalnum"])
        ws.write_number(i, 2 + 2 * len(aircraft), sum(actual.get(s.id, 0) for s in today) / 60,
                        f["totalnum"])
    if days:
        r = len(days) + 1
        ws.write(r, 0, "Grand total", f["total"])
        for j, ac in enumerate(aircraft):
            mine = [s for s in sorties if s.aircraft == ac]
            ws.write_number(r, 1 + 2 * j, sum(s.flying_min for s in mine) / 60, f["totalnum"])
            ws.write_number(r, 2 + 2 * j, sum(actual.get(s.id, 0) for s in mine) / 60, f["totalnum"])
        ws.write_number(r, 1 + 2 * len(aircraft), sum(s.flying_min for s in sorties) / 60, f["totalnum"])
        ws.write_number(r, 2 + 2 * len(aircraft), sum(actual.values()) / 60, f["totalnum"])
    else:
        ws.write(1, 0, "No approved sorties for this unit in the period.")

    ws = wb.add_worksheet("Sorties")
    _sorties(ws, sorties, f, cfg.unit_kg)
    ws.write(0, len(SORTIE_HEADERS), "Actual (h)", f["head"])
    ws.write(0, len(SORTIE_HEADERS) + 1, "Plan run", f["head"])
    for i, s in enumerate(sorted(sorties, key=lambda s: (s.day, s.takeoff, s.aircraft)), start=1):
        if s.id in actual:
            ws.write_number(i, len(SORTIE_HEADERS), actual[s.id] / 60, f["num"])
        ws.write(i, len(SORTIE_HEADERS) + 1, s.run_id)
    if tables:
        # one sheet per helicopter: DIV-wise, then BAQ-wise, (BAQ) the second column
        from vhot.sheets import add_sheet_tables
        add_sheet_tables(wb, f"Unit report - {unit.label}", period, tables)
    _print_all(wb)
    wb.close()
    return buf.getvalue()
