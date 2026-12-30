"""Sortie sheets (route sheets): the same tables for PDF, Excel and CSV.

Helicopter-wise: for each helicopter, first the DIV-wise table (every load of every BAQ),
then one BAQ-wise table per BAQ with only that BAQ's loads. The columns follow the Sorties
page: Date, Sortie, Take-off, Route, then the stops (Dest, Drop, Load), Priority, Psg, Cargo,
Load Units, Landing, Flying h, Note and Status. Each load set down is one row; the sortie's
own cells (sortie, take-off, route, landing, hours, note, status) span its rows and the date
spans the day. A total row closes each day and a grand total ends each table. A BAQ is named
by its formation (BAQ_53 -> 53 Inf Bde). A BAQ's own download holds only its own tables.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import xlsxwriter

from vhot import APP_NAME, CREDIT
from vhot.pdfsheet import PdfDoc, fit, text_width
from vhot.plan import clock

NAVY = (0.12, 0.23, 0.37)
DAYFILL = (0.91, 0.94, 0.97)
TOTALFILL = (0.84, 0.89, 0.95)
GRANDFILL = (0.12, 0.23, 0.37)
P1FILL = (0.99, 0.89, 0.88)
GRID = (0.55, 0.6, 0.66)
GREY = (0.4, 0.45, 0.5)
DISCLAIMER = ("Planning aid only. Weather, airworthiness, crew duty, payload, helipad condition "
              "and airspace must be confirmed by responsible personnel.")

STATUS = {"": "Planned", "completed": "Completed", "not_completed": "NOT completed",
          "amended": "Amended"}

# key, heading, PDF width (pt), Excel width (chars), numeric
COLUMNS = (
    ("day", "Date", 46, 11, False),
    ("aircraft", "Heptr", 34, 8, False),
    ("no", "Sortie", 28, 7, False),
    ("takeoff", "Take-off", 40, 10, False),
    ("route", "Route", 70, 16, False),
    ("dest", "Dest", 48, 12, False),
    ("drop", "Drop", 96, 24, False),
    ("load", "Load", 44, 10, False),
    ("priority", "Priority", 32, 8, False),
    ("passengers", "Psg", 24, 6, True),
    ("cargo_kg", "Cargo kg", 34, 8, True),
    ("units", "Load Units", 34, 8, True),
    ("landing", "Landing", 40, 10, False),
    ("flying_h", "Flying h", 30, 8, True),
    ("then", "Note", 106, 30, False),
    ("status", "Status", 76, 20, False),
)
# The sortie's own cells: one per sortie, spanning the rows of its loads. The date spans the day.
SORTIE_KEYS = frozenset({"aircraft", "no", "takeoff", "route", "landing", "flying_h", "then", "status"})
NUMBERS = ("passengers", "cargo_kg", "units", "flying_h")


def _who(username: str) -> str:
    from vhot.names import formation
    return formation(username)


def _n(v: float) -> str:
    return f"{round(v, 2):g}"


def load_text(passengers: float, cargo_kg: float, unit_kg: float, sep: str = "\n") -> str:
    """'5 Psg' then '1 Units' (cargo in load units) below it."""
    parts = ([f"{_n(passengers)} Psg"] if passengers else []) + \
        ([f"{_n(cargo_kg / unit_kg)} Units"] if cargo_kg else [])
    return sep.join(parts) or "-"


def status_text(s: dict[str, Any]) -> str:
    st = s.get("completion") or ""
    text = STATUS.get(st, st)
    if st == "amended" and s.get("flown_passengers") is not None:
        text += f" ({s['flown_passengers']} Psg, {s.get('flown_cargo_kg') or 0:g} kg flown)"
    if st in ("not_completed", "amended") and s.get("completion_note"):
        text += f": {s['completion_note']}"
    return text


def roman(n: int) -> str:
    """1 -> I, 4 -> IV: a sortie's number within its day."""
    out = ""
    for v, r in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"),
                 (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out, n = out + r, n - v
    return out


def _then(s: dict[str, Any]) -> str:
    """The sortie's note: repositioning, refuelling, the flight home and the manager's remark."""
    out = []
    if s.get("transit_from"):
        out.append(f"from {s['transit_from']} {clock(s['transit_depart'])}")
    from vhot.routes import refuel_notes
    out.extend(refuel_notes(s))
    if s.get("return_to"):
        out.append(f"home to {s['return_to']} by {s['home_by_hhmm']}")
    if s.get("completion_note"):
        out.append(f"remark: {s['completion_note']}")
    return "; ".join(out)


def _route(s: dict[str, Any], sep: str = " - ") -> str:
    if s.get("visits"):
        return sep.join((f"(via {', '.join(pt['via'])}){sep}" if pt.get("via") else "") + pt["place"]
                        for pt in s["visits"])
    pads = list(dict.fromkeys(x["helipad"] for x in s["stops"]))
    return sep.join([s["base"], *pads, s.get("end_base") or s["base"]])


def _loads(s: dict[str, Any]) -> list[dict[str, Any]]:
    """Every load the sortie sets down, split per BAQ: {from, to, time, pax, cargo, prio, baq}."""
    out = []
    if s.get("from_to") and s.get("visits"):
        for pt in s["visits"]:
            for ld in pt["drop"]:
                shares = ld.get("for") or [{"baq": "", "passengers": ld["passengers"],
                                            "cargo_kg": ld["cargo_kg"]}]
                for f in shares:
                    from vhot.routes import trip_tag
                    out.append({"from": ld["from"], "to": ld["to"] + trip_tag(ld),
                                "time": pt["arrive_hhmm"],
                                "passengers": f["passengers"], "cargo_kg": f["cargo_kg"],
                                "priority": ld["priority"], "baq": f["baq"]})
        return out
    for st in s["stops"]:
        shares = st.get("for") or [{"baq": "", "passengers": st["passengers"],
                                    "cargo_kg": st["cargo_kg"]}]
        for f in shares:
            out.append({"from": st.get("from") or s["base"], "to": st["helipad"],
                        "time": st["arrive_hhmm"], "passengers": f["passengers"],
                        "cargo_kg": f["cargo_kg"], "priority": st["priority"], "baq": f["baq"]})
    return out


@dataclass
class Row:
    kind: str                     # "load", "day" (day total), "grand"
    cells: dict[str, Any]
    priority: str = ""
    sortie_rows: int = 0          # first load row of a sortie: how many rows its cells span
    day_rows: int = 0             # first load row of a day: how many rows the date spans


@dataclass
class Table:
    title: str
    baq: str | None               # None: the DIV-wise table (every BAQ)
    rows: list[Row] = field(default_factory=list)
    heli: str | None = None       # the helicopter the table is for

    @property
    def columns(self):
        return [c for c in COLUMNS if not (self.heli is not None and c[0] == "aircraft")]


def _day(d: Any) -> date:
    return d if isinstance(d, date) else date.fromisoformat(str(d))


def _table(title: str, sorties: list[dict[str, Any]], baq: str | None,
           heli: str | None = None) -> Table:
    t = Table(title, baq, heli=heli)
    order = sorted(sorties, key=lambda s: (_day(s["day"]), s["aircraft"], s["takeoff"]))
    numbers: dict[tuple[date, str], int] = {}
    days: dict[date, list[tuple[dict[str, Any], list[dict[str, Any]]]]] = {}
    for s in order:
        loads = [x for x in _loads(s) if baq is None or x["baq"] == baq]
        if baq is not None and not loads:
            continue
        key = (_day(s["day"]), s["aircraft"])
        numbers[key] = numbers.get(key, 0) + 1
        s = s | {"_no": numbers[key]}
        days.setdefault(_day(s["day"]), []).append((s, loads))

    def total(label: str, items: list[tuple[dict[str, Any], list[dict[str, Any]]]], kind: str) -> Row:
        loads = [x for _, ls in items for x in ls]
        unit = {id(s): s.get("unit_kg") or 100.0 for s, _ in items}
        units = sum(x["passengers"] + x["cargo_kg"] / unit[id(s)] for s, ls in items for x in ls)
        return Row(kind, {"day": label,
                          "passengers": sum(x["passengers"] for x in loads),
                          "cargo_kg": round(sum(x["cargo_kg"] for x in loads), 2),
                          "units": round(units, 2),
                          "flying_h": round(sum(s["flying_min"] for s, _ in items) / 60, 2)})

    everything = []
    for d, items in days.items():
        first_of_day = len(t.rows)
        for s, loads in items:
            unit = s.get("unit_kg") or 100.0
            sortie = {
                "aircraft": s["aircraft"], "no": roman(s["_no"]),
                "takeoff": f"{s['takeoff_hhmm']}\n{s['base']}",
                "route": _route(s, "\n"),
                "landing": f"{s['landing_hhmm']}\n{s.get('end_base') or s['base']}",
                "then": _then(s), "flying_h": round(s["flying_min"] / 60, 2),
                "status": status_text(s)}
            for k, x in enumerate(loads):
                cells = {
                    "day": "",
                    "dest": f"{x['to']}\n{x['time']}",
                    "drop": f"Drop (from {x['from']})\n{_who(x['baq'])}",
                    "load": load_text(x["passengers"], x["cargo_kg"], unit),
                    "passengers": x["passengers"], "cargo_kg": round(x["cargo_kg"], 2),
                    "units": round(x["passengers"] + x["cargo_kg"] / unit, 2),
                    "priority": x["priority"], "baq": _who(x["baq"])}
                cells |= sortie if k == 0 else {key: "" for key in SORTIE_KEYS}
                t.rows.append(Row("load", cells, x["priority"], sortie_rows=len(loads) if k == 0 else 0))
        t.rows[first_of_day].cells["day"] = f"{d:%d %b %Y}"
        t.rows[first_of_day].day_rows = len(t.rows) - first_of_day
        n = len(items)
        t.rows.append(total(f"Total {d:%d %b %Y} - {n} sortie{'s' if n != 1 else ''}", items, "day"))
        everything += items
    if everything:
        n = len(everything)
        t.rows.append(total(f"GRAND TOTAL {title} - {n} sortie{'s' if n != 1 else ''}, "
                            f"{len(days)} day{'s' if len(days) != 1 else ''}", everything, "grand"))
    return t


def sheet_tables(sorties: list[dict[str, Any]], baq_only: str | None = None) -> list[Table]:
    """Helicopter-wise: for each helicopter the DIV-wise table (every BAQ), then one table per
    BAQ. For a BAQ's own download (`baq_only`), only its own table for each helicopter."""
    by_heli: dict[str, list[dict[str, Any]]] = {}
    for s in sorted(sorties, key=lambda s: s["aircraft"]):
        by_heli.setdefault(s["aircraft"], []).append(s)
    out: list[Table] = []
    for heli, xs in by_heli.items():
        if baq_only is not None:
            t = _table(f"{heli} - {_who(baq_only)}", xs, baq_only, heli)
            if t.rows:
                out.append(t)
            continue
        out.append(_table(f"{heli} - DIV-wise (all BAQs)", xs, None, heli))
        for b in sorted({x["baq"] for s in xs for x in _loads(s)}):
            out.append(_table(f"{heli} - BAQ-wise - {_who(b)}", xs, b, heli))
    if not out:
        out.append(_table(_who(baq_only) if baq_only else "DIV-wise (all BAQs)", [], baq_only))
    return out


def _show(v: Any) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, float):
        return f"{v:.2f}".rstrip("0").rstrip(".") if v != int(v) else f"{int(v)}"
    return str(v)


# ---- PDF ---------------------------------------------------------------------------------

def _wrap(text: str, width: float, size: float, bold: bool = False) -> list[str]:
    """The text in lines that fit `width`: a new line at each newline, then by words."""
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for w in para.split(" "):
            trial = f"{cur} {w}".strip()
            if text_width(trial, size, bold) <= width or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return [fit(x, width, size, bold) for x in lines] or [""]


def sheets_pdf(title: str, subtitle: str, tables: list[Table]) -> bytes:
    doc = PdfDoc(title=f"{APP_NAME} - {title}")
    draw_sheet_tables(doc, title, subtitle, tables)
    return doc.output()


def draw_sheet_tables(doc: PdfDoc, title: str, subtitle: str, tables: list[Table],
                      page: int = 0) -> None:
    """Draw the tables into `doc`, each helicopter from a new page (numbered after `page`)."""
    W, H, M = doc.width, doc.height, 30.0
    size, lh, pad = 6.8, 8.6, 2.5

    def new_page() -> float:
        nonlocal page
        doc.new_page()
        page += 1
        doc.rect(0, 0, W, 40, fill=NAVY)
        doc.text(M, 18, fit(f"{APP_NAME} - {title}", W - 2 * M - 60, 12, True), 12, True, (1, 1, 1))
        doc.text(M, 32, fit(subtitle, W - 2 * M - 60, 8), 8, False, (0.85, 0.9, 0.95))
        doc.text(W - M - 40, 18, f"Page {page}", 9, False, (1, 1, 1))
        made = f"Made {datetime.now():%d %b %Y %H:%M}"
        doc.text(M, H - 14, DISCLAIMER, 6.5, False, GREY)
        doc.text(W - M - text_width(made, 6.5), H - 14, made, 6.5, False, GREY)
        doc.text((W - text_width(CREDIT, 6.5)) / 2, H - 5, CREDIT, 6.5, False, GREY)
        return 52.0

    def header(t: Table, y: float, cont: bool) -> float:
        doc.text(M, y + 11, t.title + (" (continued)" if cont else ""), 11, True, NAVY)
        y += 16
        x = M
        hh = 2 * lh + 2 * pad
        for _, name, w, _, _ in t.columns:
            doc.rect(x, y, w, hh, fill=NAVY, stroke=GRID, line=0.4)
            for k, ln in enumerate(_wrap(name, w - 2 * pad, size, True)[:2]):
                doc.text(x + pad, y + pad + lh * (k + 1) - 2, ln, size, True, (1, 1, 1))
            x += w
        return y + hh

    y = new_page()
    heli = tables[0].heli if tables else None
    for t in tables:
        if y + 80 > H - 24 or t.heli != heli:
            y = new_page()
            heli = t.heli
        y = header(t, y, False)
        if not t.rows:
            doc.rect(M, y, sum(c[2] for c in t.columns), lh + 2 * pad, stroke=GRID, line=0.4)
            doc.text(M + pad, y + pad + lh - 2, "No sorties.", size)
            y += lh + 2 * pad + 14
            continue
        cols = t.columns
        xs, x = {}, M
        for k, _, w, _, _ in cols:
            xs[k] = x
            x += w
        day_w = next(w for k, _, w, _, _ in cols if k == "day")
        bottom = H - 24
        block_day = ""
        i = 0
        while i < len(t.rows):
            row = t.rows[i]
            if row.kind == "load":
                block = t.rows[i:i + max(row.sortie_rows, 1)]
                wrapped = [{k: _wrap(_show(r.cells.get(k)), w - 2 * pad, size) for k, _, w, _, _ in cols
                            if k not in SORTIE_KEYS and k != "day"} for r in block]
                heights = [max(len(v) for v in wl.values()) * lh + 2 * pad for wl in wrapped]
                own = {k: _wrap(_show(row.cells.get(k)), w - 2 * pad, size) for k, _, w, _, _ in cols
                       if k in SORTIE_KEYS}
                need = max([len(v) for v in own.values()] or [1]) * lh + 2 * pad
                if sum(heights) < need:
                    heights[-1] += need - sum(heights)
                total_h = sum(heights)
                if y + total_h > bottom:
                    doc.line(M, y, M + day_w, y, 0.4, GRID)
                    y = header(t, new_page(), True)
                    if not row.cells.get("day"):         # the date again on the new page
                        row = Row(row.kind, row.cells | {"day": block_day}, row.priority, row.sortie_rows)
                if row.cells.get("day"):
                    block_day = row.cells["day"]
                    doc.line(M, y, M + day_w, y, 0.4, GRID)
                    doc.text(M + pad, y + pad + lh - 2, fit(row.cells["day"], day_w - 2 * pad, size, True),
                             size, True)
                doc.line(M, y, M, y + total_h, 0.4, GRID)
                doc.line(M + day_w, y, M + day_w, y + total_h, 0.4, GRID)
                # the sortie's own cells, spanning the block
                for k, _, w, _, num in cols:
                    if k not in SORTIE_KEYS:
                        continue
                    doc.rect(xs[k], y, w, total_h, stroke=GRID, line=0.4)
                    for j, ln in enumerate(own[k]):
                        bold = j == 0 and k in ("no", "takeoff", "landing")
                        tx = xs[k] + w - pad - text_width(ln, size) if num else xs[k] + pad
                        doc.text(tx, y + pad + lh * (j + 1) - 2, ln, size, bold)
                # one row per load
                yy = y
                for r, wl, h in zip(block, wrapped, heights):
                    for k, _, w, _, num in cols:
                        if k in SORTIE_KEYS or k == "day":
                            continue
                        fill = P1FILL if k == "priority" and r.priority == "I" else None
                        doc.rect(xs[k], yy, w, h, fill=fill, stroke=GRID, line=0.4)
                        for j, ln in enumerate(wl[k]):
                            tx = xs[k] + w - pad - text_width(ln, size) if num else xs[k] + pad
                            doc.text(tx, yy + pad + lh * (j + 1) - 2, ln, size, j == 0 and k == "dest")
                    yy += h
                y += total_h
                i += len(block)
                continue
            else:
                h = lh + 2 * pad
                if y + h > H - 24:
                    y = header(t, new_page(), True)
                grand = row.kind == "grand"
                fill = GRANDFILL if grand else TOTALFILL
                color = (1, 1, 1) if grand else NAVY
                cols = t.columns
                label_w = sum(w for k, _, w, _, _ in cols[:cols.index(next(c for c in cols if c[0] == "passengers"))])
                doc.rect(M, y, label_w, h, fill=fill, stroke=GRID, line=0.4)
                doc.text(M + pad, y + pad + lh - 2, fit(row.cells["day"], label_w - 2 * pad, size, True),
                         size, True, color)
                x = M + label_w
                for k, _, w, _, num in cols[cols.index(next(c for c in cols if c[0] == "passengers")):]:
                    v = _show(row.cells.get(k)) if k in ("passengers", "cargo_kg", "units", "flying_h") else ""
                    doc.rect(x, y, w, h, fill=fill, stroke=GRID, line=0.4)
                    if v:
                        doc.text(x + w - pad - text_width(v, size, True), y + pad + lh - 2, v, size, True, color)
                    x += w
                y += h
                i += 1
        y += 16


# ---- Excel -------------------------------------------------------------------------------

def _xl_lines(text: str, width: int) -> int:
    """About how many lines `text` takes in a wrapped cell `width` characters wide."""
    per = max(width - 1, 4)
    return sum(max(1, -(-len(p) // per)) for p in text.split("\n")) if text else 1


def print_setup(ws, landscape: bool = True) -> None:
    """A4, one page wide, and the credit and page number at the foot of every printed page."""
    ws.set_paper(9)
    if landscape:
        ws.set_landscape()
    else:
        ws.set_portrait()
    ws.fit_to_pages(1, 0)
    ws.set_margins(left=0.4, right=0.4, top=0.5, bottom=0.6)
    ws.set_footer("&L&7" + APP_NAME + "&C&7" + CREDIT.replace("&", "&&") + "&R&7Page &P of &N")

def sheets_xlsx(title: str, subtitle: str, tables: list[Table],
                summary: list[tuple[str, list[Any]]] | None = None) -> bytes:
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    add_sheet_tables(wb, title, subtitle, tables, summary)
    wb.close()
    return buf.getvalue()


def add_sheet_tables(wb: Any, title: str, subtitle: str, tables: list[Table],
                     summary: list[tuple[str, list[Any]]] | None = None) -> None:
    """Add a Summary sheet (if given) and one sheet per helicopter to an open workbook."""
    navy = "#1F3A5F"
    base = {"border": 1, "border_color": "#7F8B99", "valign": "top", "text_wrap": True}
    f = {
        "title": wb.add_format({"bold": True, "font_size": 15, "font_color": navy}),
        "table": wb.add_format({"bold": True, "font_size": 12, "font_color": navy}),
        "note": wb.add_format({"italic": True, "font_color": "#555555"}),
        "head": wb.add_format(base | {"bold": True, "font_color": "white", "bg_color": navy,
                                      "valign": "vcenter"}),
        "cell": wb.add_format(base),
        "cellb": wb.add_format(base | {"bold": True}),
        "num": wb.add_format(base | {"num_format": "0.##"}),
        "p1": wb.add_format(base | {"bg_color": "#FDE2E1", "bold": True}),
        "day": wb.add_format(base | {"bold": True, "bg_color": "#D6E0EE", "font_color": navy}),
        "daynum": wb.add_format(base | {"bold": True, "bg_color": "#D6E0EE", "font_color": navy,
                                        "num_format": "0.##"}),
        "grand": wb.add_format(base | {"bold": True, "bg_color": navy, "font_color": "white"}),
        "grandnum": wb.add_format(base | {"bold": True, "bg_color": navy, "font_color": "white",
                                          "num_format": "0.##"}),
    }

    heights: dict[int, int] = {}
    start_need: dict[int, tuple[range, int]] = {}

    def write_tables(ws, tabs: list[Table], r: int) -> None:
        for t in tabs:
            cols = t.columns
            for c, (_, _, _, w, _) in enumerate(cols):
                ws.set_column(c, c, w)
            ws.write(r, 0, t.title, f["table"])
            r += 1
            for c, (_, name, _, _, _) in enumerate(cols):
                ws.write(r, c, name, f["head"])
            r += 1
            if not t.rows:
                ws.merge_range(r, 0, r, len(cols) - 1, "No sorties.", f["cell"])
                r += 3
                continue
            first_num = next(i for i, c in enumerate(cols) if c[0] == "passengers")
            width = {k: w for k, _, _, w, _ in cols}
            for n, row in enumerate(t.rows):
                if row.kind == "load":
                    for c, (k, _, _, _, num) in enumerate(cols):
                        v = row.cells.get(k, "")
                        fmt = f["p1"] if k == "priority" and row.priority == "I" else \
                            f["num"] if num else f["cellb"] if k == "day" else f["cell"]
                        span = row.day_rows if k == "day" else row.sortie_rows if k in SORTIE_KEYS else 1
                        if k == "day" and not row.day_rows or k in SORTIE_KEYS and not row.sortie_rows:
                            continue                     # covered by the merged cell above
                        if span > 1:
                            ws.merge_range(r, c, r + span - 1, c, "", fmt)
                        if num and v != "":
                            ws.write_number(r, c, float(v), fmt)
                        else:
                            ws.write(r, c, "" if v is None else v, fmt)
                    # row height: the load cells' lines; the last row of a sortie also makes room
                    # for the sortie's own cells
                    lines = max(_xl_lines(_show(row.cells.get(k)), width[k]) for k in width
                                if k not in SORTIE_KEYS and k != "day")
                    heights[r] = lines
                    if row.sortie_rows:
                        need = max(_xl_lines(_show(row.cells.get(k)), width[k]) for k in width if k in SORTIE_KEYS)
                        block = range(r, r + row.sortie_rows)
                        start_need[r] = (block, need)
                    for blk, need in start_need.values():
                        if r == blk[-1]:
                            have = sum(heights[x] for x in blk)
                            if have < need:
                                heights[r] += need - have
                else:
                    lab, num = (f["grand"], f["grandnum"]) if row.kind == "grand" else (f["day"], f["daynum"])
                    ws.merge_range(r, 0, r, first_num - 1, row.cells["day"], lab)
                    for c in range(first_num, len(cols)):
                        k = cols[c][0]
                        if k in ("passengers", "cargo_kg", "units", "flying_h"):
                            ws.write_number(r, c, float(row.cells[k]), num)
                        else:
                            ws.write(r, c, "", lab)
                r += 1
            for rr, lines in heights.items():
                ws.set_row(rr, 15 * lines + 4)
            heights.clear()
            start_need.clear()
            r += 2

    if summary:
        ws = wb.add_worksheet("Summary")
        ws.write(0, 0, f"{APP_NAME} - {title}", f["title"])
        ws.write(1, 0, subtitle, f["note"])
        r = 3
        for name, rows in summary:
            ws.write(r, 0, name, f["table"])
            r += 1
            heads, *body = rows
            for c, h in enumerate(heads):
                ws.write(r, c, h, f["head"])
                ws.set_column(c, c, 16)
            r += 1
            for i, vals in enumerate(body):
                last = i == len(body) - 1
                for c, v in enumerate(vals):
                    fmt = (f["grandnum"] if last else f["num"]) if isinstance(v, (int, float)) \
                        else (f["grand"] if last else f["cell"])
                    ws.write(r, c, v, fmt)
                r += 1
            r += 2
        ws.write(r, 0, DISCLAIMER, f["note"])
        ws.write(r + 1, 0, CREDIT, f["note"])
        print_setup(ws, landscape=False)

    groups: dict[str, list[Table]] = {}
    for t in tables:
        groups.setdefault(t.heli or "Sorties", []).append(t)
    for name, tabs in groups.items():
        ws = wb.add_worksheet(name[:31].translate(str.maketrans("[]:*?/\\", "_______")))
        what = "DIV-wise, then BAQ-wise" if any(t.baq is None for t in tabs) else "your loads"
        ws.write(0, 0, f"{APP_NAME} - {title} - {name} ({what})", f["title"])
        ws.write(1, 0, f"{subtitle}. Made {datetime.now():%d %b %Y %H:%M}. Times are local, "
                       "24-hour clock.", f["note"])
        ws.freeze_panes(3, 0)
        write_tables(ws, tabs, 3)
        print_setup(ws)
        ws.repeat_rows(0, 1)


# ---- CSV ---------------------------------------------------------------------------------

def sheets_csv(title: str, subtitle: str, tables: list[Table]) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([f"{APP_NAME} - {title}", subtitle])
    for t in tables:
        w.writerow([])
        w.writerow([t.title])
        w.writerow([name for _, name, _, _, _ in t.columns])
        for row in t.rows:
            w.writerow([_show(row.cells.get(k)).replace("\n", " / ") for k, _, _, _, _ in t.columns])
    return ("﻿" + out.getvalue()).encode()


def heli_summary(sorties: list[dict[str, Any]], tables: list[Table]) -> list[tuple[str, list[Any]]]:
    """Summary tables: helicopter-wise and BAQ-wise totals, each with a grand total row."""
    by_ac: dict[str, list[dict[str, Any]]] = {}
    for s in sorted(sorties, key=lambda s: s["aircraft"]):
        by_ac.setdefault(s["aircraft"], []).append(s)

    def line(name: str, items: list[dict[str, Any]]) -> list[Any]:
        return [name, len({_day(s["day"]) for s in items}), len(items),
                sum(s["passengers"] for s in items), round(sum(s["cargo_kg"] for s in items), 2),
                round(sum(s.get("load_units", 0) for s in items), 2),
                round(sum(s["flying_min"] for s in items) / 60, 2)]

    heli = [["Helicopter", "Days", "Sorties", "Psg", "Cargo (kg)", "Total load (Units)",
             "Flying (h)"], *(line(a, xs) for a, xs in by_ac.items()), line("Grand total", sorties)]
    baq = [["BAQ", "Sorties", "Psg", "Cargo (kg)", "Load (Units)"]]
    per: dict[str, list[float]] = {}
    for t in tables:
        if t.baq is not None and t.rows:
            g = t.rows[-1].cells
            n = sum(1 for r in t.rows if r.kind == "load" and r.cells.get("no") != "")
            acc = per.setdefault(_who(t.baq), [0, 0, 0.0, 0.0])
            for i, v in enumerate((n, g["passengers"], g["cargo_kg"], g["units"])):
                acc[i] += v
    for name in sorted(per):
        n, pax, kg, u = per[name]
        baq.append([name, n, pax, round(kg, 2), round(u, 2)])
    if len(baq) > 1:
        baq.append(["Grand total", sum(r[1] for r in baq[1:]), sum(r[2] for r in baq[1:]),
                    round(sum(r[3] for r in baq[1:]), 2), round(sum(r[4] for r in baq[1:]), 2)])
    return [("Helicopter-wise", heli), *([("BAQ-wise", baq)] if len(baq) > 1 else [])]
