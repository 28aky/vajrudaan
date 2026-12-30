"""Unit reports as tables: on screen (JSON), CSV and PDF, helicopter-wise.

The same figures as the Excel unit report (manifest.build_unit_report): approved sorties of
one unit, planned and actual hours, passengers, cargo and total load, by helicopter.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vhot import APP_NAME, CREDIT
from vhot.config import Config
from vhot.db import LedgerEntry, PlanRun, SortieRow
from vhot.manifest import load_kg, load_units
from vhot.models import Unit
from vhot.pdfsheet import PdfDoc, fit, text_width
from vhot.routes import route_text, sortie_out
from vhot.sheets import _show, draw_sheet_tables

NAVY = (0.12, 0.23, 0.37)
LIGHT = (0.92, 0.95, 0.98)
GREY = (0.4, 0.45, 0.5)
GRID = (0.55, 0.6, 0.66)
TOTALFILL = (0.84, 0.89, 0.95)

HELI_COLUMNS = (("aircraft", "Helicopter"), ("sorties", "Sorties"), ("days", "Days flown"),
                ("planned_h", "Planned h"), ("actual_h", "Actual h"),
                ("passengers", "Psg"), ("cargo_kg", "Cargo kg"),
                ("load_units", "Total load (Units)"), ("load_kg", "Total load (kg)"),
                ("flights_home", "Flights home"))
SORTIE_COLUMNS = (("aircraft", "Helicopter"), ("day", "Date"), ("takeoff", "Take-off"),
                  ("landing", "Landing"), ("route", "Route"), ("priority", "Priority"),
                  ("passengers", "Psg"), ("cargo_kg", "Cargo kg"),
                  ("load_units", "Total load (Units)"), ("load_kg", "Total load (kg)"),
                  ("planned_h", "Planned h"), ("actual_h", "Actual h"), ("plan", "Plan"))


def unit_report_data(session: Session, cfg: Config, unit: Unit,
                     date_from: date | None = None, date_to: date | None = None) -> dict[str, Any]:
    q = (select(SortieRow).join(PlanRun).where(PlanRun.approval == "approved",
                                               SortieRow.base.in_(unit.bases))
         .order_by(SortieRow.aircraft, SortieRow.day, SortieRow.takeoff))
    if date_from:
        q = q.where(SortieRow.day >= date_from)
    if date_to:
        q = q.where(SortieRow.day <= date_to)
    rows = list(session.scalars(q))
    actual = dict(session.execute(
        select(LedgerEntry.sortie_id, func.sum(LedgerEntry.minutes))
        .where(LedgerEntry.kind == "actual", LedgerEntry.sortie_id.in_([s.id for s in rows]))
        .group_by(LedgerEntry.sortie_id)).all()) if rows else {}
    u = cfg.unit_kg

    sorties = []
    for s in rows:
        out = sortie_out(s)
        sorties.append({
            "id": s.id, "aircraft": s.aircraft, "day": s.day.isoformat(),
            "takeoff": out["takeoff_hhmm"], "landing": out["landing_hhmm"],
            "route": route_text(out), "priority": s.priority,
            "passengers": s.passengers, "cargo_kg": round(s.cargo_kg, 2),
            "load_units": load_units(s.passengers, s.cargo_kg, u),
            "load_kg": load_kg(s.passengers, s.cargo_kg, u),
            "planned_h": round(s.flying_min / 60, 2),
            "actual_h": round(actual[s.id] / 60, 2) if s.id in actual else None,
            "plan": s.run_id})

    def totals(items: list[dict[str, Any]], aircraft: str) -> dict[str, Any]:
        pax = sum(x["passengers"] for x in items)
        cargo = round(sum(x["cargo_kg"] for x in items), 2)
        return {"aircraft": aircraft, "sorties": len(items), "days": len({x["day"] for x in items}),
                "planned_h": round(sum(x["planned_h"] for x in items), 2),
                "actual_h": round(sum(x["actual_h"] or 0 for x in items), 2),
                "passengers": pax, "cargo_kg": cargo,
                "load_units": load_units(pax, cargo, u), "load_kg": load_kg(pax, cargo, u),
                "flights_home": sum(1 for s in rows if s.return_to
                                    and (aircraft == "All" or s.aircraft == aircraft))}

    aircraft = [a.id for a in cfg.aircraft_of_unit(unit.id)]
    by_heli = [totals([x for x in sorties if x["aircraft"] == ac], ac) for ac in aircraft]
    return {"unit": {"id": unit.id, "name": unit.label, "bases": unit.bases,
                     "posts": unit.posts, "aircraft": aircraft},
            "period": {"start": (date_from or cfg.calendar.start).isoformat(),
                       "end": (date_to or cfg.calendar.end).isoformat()},
            "unit_kg": u, "total": totals(sorties, "All"), "by_helicopter": by_heli,
            "sorties": sorties}


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:g}" if v != int(v) else f"{int(v)}"
    return str(v)


def unit_report_csv(data: dict[str, Any], tables: list[Any] | None = None) -> bytes:
    """Two tables in one CSV: helicopter-wise totals, then every sortie (helicopter-wise)."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([f"{APP_NAME} unit report", data["unit"]["name"],
                f"{data['period']['start']} to {data['period']['end']}"])
    w.writerow([])
    w.writerow(["By helicopter"])
    w.writerow([h for _, h in HELI_COLUMNS])
    for r in [*data["by_helicopter"], data["total"]]:
        w.writerow([_cell(r[k]) for k, _ in HELI_COLUMNS])
    if tables is not None:
        # helicopter-wise: DIV-wise, then BAQ-wise, (BAQ) the second column
        for t in tables:
            w.writerow([])
            w.writerow([t.title])
            w.writerow([name for _, name, _, _, _ in t.columns])
            for row in t.rows:
                w.writerow([_show(row.cells.get(k)) for k, _, _, _, _ in t.columns])
        return ("﻿" + out.getvalue()).encode()
    w.writerow([])
    w.writerow(["Sorties"])
    w.writerow([h for _, h in SORTIE_COLUMNS])
    for r in data["sorties"]:
        w.writerow([_cell(r[k]) for k, _ in SORTIE_COLUMNS])
    return ("﻿" + out.getvalue()).encode()


def unit_report_pdf(data: dict[str, Any], tables: list[Any] | None = None) -> bytes:
    """A printable report: the helicopter-wise totals, then each helicopter's sorties."""
    unit = data["unit"]
    title = f"Unit report - {unit['name']}"
    subtitle = (f"{data['period']['start']} to {data['period']['end']} - bases "
                f"{', '.join(unit['bases'])} - 1 unit = {data['unit_kg']:g} kg")
    doc = PdfDoc(title=f"{APP_NAME} - {title}")
    W, H, M = doc.width, doc.height, 32.0
    size, lh = 8.0, 14.0
    page = 0

    def new_page() -> float:
        nonlocal page
        doc.new_page()
        page += 1
        doc.rect(0, 0, W, 46, fill=NAVY)
        doc.text(M, 20, f"{APP_NAME} - {title}", 13, True, (1, 1, 1))
        doc.text(M, 36, fit(subtitle, W - 2 * M - 80, 8.5), 8.5, False, (0.85, 0.9, 0.95))
        doc.text(W - M - 50, 20, f"Page {page}", 9, False, (1, 1, 1))
        made = f"Made {datetime.now():%d %b %Y %H:%M}"
        doc.text(M, H - 16, "Planning aid only. Weather, airworthiness, crew duty, payload, helipad "
                 "condition and airspace must be confirmed by responsible personnel.", 7, False, GREY)
        doc.text(W - M - text_width(made, 7), H - 16, made, 7, False, GREY)
        doc.text((W - text_width(CREDIT, 7)) / 2, H - 6, CREDIT, 7, False, GREY)
        return 66.0

    def table(y: float, heading: str, cols: list[tuple[str, str, float]],
              rows: list[dict[str, Any]], bold_last: bool = False) -> float:
        def head(y: float, cont: bool) -> float:
            doc.text(M, y + 12, heading + (" (continued)" if cont else ""), 12, True, NAVY)
            y += 20
            x = M
            for _, name, w in cols:
                doc.rect(x, y, w, 16, fill=NAVY, stroke=GRID, line=0.4)
                doc.text(x + 3, y + 11, fit(name, w - 6, 8, True), 8, True, (1, 1, 1))
                x += w
            return y + 16

        if y + 60 > H - 30:
            y = new_page()
        y = head(y, False)
        if not rows:
            doc.rect(M, y, sum(w for _, _, w in cols), lh, stroke=GRID, line=0.4)
            doc.text(M + 4, y + 10, "No approved sorties in this period.", size)
            return y + lh + 10
        for i, r in enumerate(rows):
            if y + lh > H - 30:
                y = head(new_page(), True)
            last = bold_last and i == len(rows) - 1
            x = M
            for key, _, w in cols:
                doc.rect(x, y, w, lh, fill=TOTALFILL if last else (LIGHT if i % 2 else None),
                         stroke=GRID, line=0.4)
                txt = fit(_cell(r[key]), w - 6, size, last)
                num = isinstance(r[key], (int, float)) and not isinstance(r[key], bool)
                tx = x + w - 4 - text_width(txt, size, last) if num else x + 3
                doc.text(tx, y + 10, txt, size, last)
                x += w
            y += lh
        return y + 14

    heli_w = [90, 60, 70, 70, 70, 75, 75, 90, 90, 78]
    y = new_page()
    y = table(y, "By helicopter", [(k, h, w) for (k, h), w in zip(HELI_COLUMNS, heli_w)],
              [*data["by_helicopter"], data["total"] | {"aircraft": "All helicopters"}], True)
    if tables is not None:
        # helicopter-wise: DIV-wise, then BAQ-wise, (BAQ) the second column
        draw_sheet_tables(doc, title, subtitle, tables, page)
        return doc.output()
    sortie_cols = [("day", "Date", 62), ("takeoff", "Take-off", 48), ("landing", "Landing", 48),
                   ("route", "Route", 230), ("priority", "Priority", 40), ("passengers", "Psg", 40),
                   ("cargo_kg", "Cargo kg", 52), ("load_units", "Load Units", 56),
                   ("load_kg", "Load kg", 52), ("planned_h", "Planned h", 54),
                   ("actual_h", "Actual h", 52), ("plan", "Plan", 34)]
    for ac in unit["aircraft"]:
        mine = [s for s in data["sorties"] if s["aircraft"] == ac]
        t = next(h for h in data["by_helicopter"] if h["aircraft"] == ac)
        heading = (f"{ac} - {t['sorties']} sortie(s), {t['planned_h']:g} h planned, "
                   f"{t['passengers']} Psg, {t['cargo_kg']:g} kg")
        y = table(y, heading, sortie_cols, mine)
    return doc.output()
