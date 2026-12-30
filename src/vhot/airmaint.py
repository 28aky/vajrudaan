"""The RW Air Maint report, in the format the DIV_AQ uses ("DAILY RW AIR MAINT REPORT").

One table per section, row per location (forward post) under its mounting base:

    S No | Mtg Base | Loc | Sorties | Indn: Tsts, Cargo | De-Indn: Tsts, Cargo

then the section's Total, its flying time (Hr, Mins), the load lifted (Tsts and Cargo) and
the helicopters employed. Tsts are persons (passengers); Cargo is in tonnes (3 decimals).
Induction (Indn) is a load flown to a location from a base; de-induction (De-Indn) a load
flown from a forward location back to a base.

Two kinds:
* "planned"   - every approved sortie of the dates, as planned (AM Tonnage Planned);
* "completed" - only sorties the Heptr Management Officer reported completed or amended,
  with what was flown and the hours flown (AM Tonnage Completed). Sorties not completed or
  not yet reported are counted under each table.

Three views (sections):
* "div"  - by mounting base, titled by the formations (BAQs) of that base (the DIV_AQ's
  daily report);
* "heli" - helicopter by helicopter;
* "baq"  - BAQ by BAQ (formation).

Who sees what (`scope`): the DIV_AQ and the ADMIN everything; a BAQ only its own loads, on
the helicopters of its bases; a Heptr Management Officer only the sorties of his helicopters.
"""

from __future__ import annotations

import io
from collections import defaultdict
from datetime import date, datetime
from typing import Any

from vhot import APP_NAME, CREDIT
from vhot.config import Config
from vhot.names import formation
from vhot.pdfsheet import PdfDoc, fit, text_width

VIEWS = ("div", "heli", "baq")
MODES = ("planned", "completed")
FLOWN = ("completed", "amended")


def _round_shares(values: list[float], total: int) -> list[int]:
    """Whole numbers in proportion to `values` that add up to `total` (largest remainder)."""
    s = sum(values)
    if s <= 0 or total <= 0:
        return [0] * len(values)
    raw = [v * total / s for v in values]
    out = [int(x) for x in raw]
    rest = sorted(range(len(raw)), key=lambda i: raw[i] - out[i], reverse=True)
    for i in rest[: total - sum(out)]:
        out[i] += 1
    return out


def _loads(s: dict[str, Any], mode: str) -> list[dict[str, Any]]:
    """The sortie's loads, one per stop and BAQ: from, to, baq, passengers, cargo_kg. In the
    completed report an amended sortie's loads are scaled to what was flown."""
    out = []
    for st in s.get("stops") or []:
        origin = st.get("from") or s["base"]
        shares = st.get("for") or [{"baq": "", "passengers": st["passengers"], "cargo_kg": st["cargo_kg"]}]
        for f in shares:
            out.append({"from": origin, "to": st["helipad"], "baq": f.get("baq") or "",
                        "passengers": float(f["passengers"]), "cargo_kg": float(f["cargo_kg"])})
    if mode == "completed" and s.get("completion") == "amended":
        fp, fk = s.get("flown_passengers"), s.get("flown_cargo_kg")
        if fp is not None:
            for ld, p in zip(out, _round_shares([x["passengers"] for x in out], int(fp))):
                ld["passengers"] = p
        if fk is not None:
            planned = sum(x["cargo_kg"] for x in out)
            for ld in out:
                ld["cargo_kg"] = ld["cargo_kg"] * float(fk) / planned if planned > 0 else 0.0
    return out


def _minutes(s: dict[str, Any], mode: str) -> float:
    if mode == "completed" and s.get("actual_min") is not None:
        return float(s["actual_min"])
    return float(s.get("flying_min") or 0)


def build(cfg: Config, sorties: list[dict[str, Any]], baq_users: list[dict[str, Any]], *,
          view: str, mode: str, date_from: date, date_to: date,
          baq: str | None = None, aircraft: set[str] | None = None, ref: str = "",
          flown_only: bool = False) -> dict[str, Any]:
    """The report. `sorties`: approved sorties with every BAQ's loads (sortie_out rows).
    `baq_users`: [{"username", "bases"}] of the BAQs. `baq` / `aircraft` limit the scope."""
    if view not in VIEWS:
        raise ValueError("view must be div, heli or baq")
    if mode not in MODES:
        raise ValueError("mode must be planned or completed")
    bases = set(cfg.base_ids)
    unit_kg = 100.0
    base_order = [b for u in cfg.fleet.units for b in u.bases]
    base_order += [b for b in cfg.base_ids if b not in base_order]
    # since 1.9.1: bases in the order of their formations (FMN_ORDER), then the others
    first_fmn = {}
    for i, u in enumerate(baq_users):                      # baq_users come in formation order
        for b in u.get("bases") or []:
            first_fmn.setdefault(b, i)
    pos = {b: i for i, b in enumerate(base_order)}
    base_order.sort(key=lambda b: (first_fmn.get(b, len(baq_users)), pos[b]))
    locs_of = defaultdict(list)                       # base -> its forward locations, in order
    for r in cfg.routes:
        if r.helipad not in locs_of[r.base]:
            locs_of[r.base].append(r.helipad)
    ac_bases = {a.id: list(a.bases) for a in cfg.fleet.aircraft}

    # the sections and their bases
    sections: list[dict[str, Any]] = []
    if view == "div":
        for b in base_order:
            who = [u["username"] for u in baq_users if b in (u.get("bases") or [])]
            title = " & ".join(f"HQ {formation(w)}".upper() for w in who) or f"{b.upper()}"
            sections.append({"key": b, "title": title, "bases": [b]})
    elif view == "heli":
        for a in cfg.fleet.aircraft:
            if aircraft is None or a.id in aircraft:
                sections.append({"key": a.id, "title": f"{a.id} (home {a.home})", "bases": list(a.bases)})
    else:
        for u in baq_users:
            if baq is None or u["username"] == baq:
                sections.append({"key": u["username"], "title": f"HQ {formation(u['username'])}".upper(),
                                 "bases": list(u.get("bases") or [])})
    by_key = {sec["key"]: sec for sec in sections}
    for sec in sections:
        sec["cells"] = {}                               # (base, loc) -> figures
        for b in sec["bases"]:
            for loc in locs_of.get(b, []):
                sec["cells"][(b, loc)] = None
        sec["sorties"], sec["helis"] = set(), set()
        sec["minutes"] = 0.0
        sec["not_completed"], sec["awaiting"] = set(), set()

    def cell(sec: dict[str, Any], base: str, loc: str) -> dict[str, Any]:
        c = sec["cells"].get((base, loc))
        if c is None:
            c = {"sorties": set(), "indn_tsts": 0, "indn_kg": 0.0, "de_tsts": 0, "de_kg": 0.0}
            sec["cells"][(base, loc)] = c
        return c

    for s in sorties:
        if not (date_from <= _day(s["day"]) <= date_to):
            continue
        if aircraft is not None and s["aircraft"] not in aircraft:
            continue
        loads = _loads(s, mode)
        if baq is not None:
            loads = [x for x in loads if x["baq"] == baq]
            if not loads:
                continue
        # which section each load belongs to
        def key_of(ld: dict[str, Any]) -> str | None:
            if view == "div":
                return s["base"]
            if view == "heli":
                return s["aircraft"]
            return ld["baq"] or None
        keys = {key_of(ld) for ld in loads} - {None}
        if mode == "completed" and s.get("completion") not in FLOWN:
            for k in keys:
                if k in by_key:
                    by_key[k]["not_completed" if s.get("completion") == "not_completed"
                              else "awaiting"].add(s["id"])
            continue
        units = {k: 0.0 for k in keys}
        for ld in loads:
            k = key_of(ld)
            if k not in by_key:
                continue
            sec = by_key[k]
            if ld["to"] not in bases:
                where, side = ld["to"], "indn"
            elif ld["from"] not in bases:
                where, side = ld["from"], "de"
            else:
                where, side = ld["to"], "indn"
            c = cell(sec, s["base"], where)
            c["sorties"].add(s["id"])
            c[f"{side}_tsts"] += int(round(ld["passengers"]))
            c[f"{side}_kg"] += ld["cargo_kg"]
            units[k] += ld["passengers"] + ld["cargo_kg"] / unit_kg
        total_units = sum(units.values())
        for k in keys:
            if k not in by_key:
                continue
            sec = by_key[k]
            sec["sorties"].add(s["id"])
            sec["helis"].add(s["aircraft"])
            share = 1.0 if view != "baq" or total_units <= 0 else units[k] / total_units
            if view == "baq" and baq is None and len(keys) == 1:
                share = 1.0
            sec["minutes"] += _minutes(s, mode) * share

    out_sections = []
    for sec in sections:
        rows, n = [], 0
        order = {b: i for i, b in enumerate(base_order)}
        keys = sorted(sec["cells"], key=lambda bl: (order.get(bl[0], 99),
                      locs_of.get(bl[0], []).index(bl[1]) if bl[1] in locs_of.get(bl[0], []) else 999, bl[1]))
        for b, loc in keys:
            c = sec["cells"][(b, loc)] or {"sorties": set(), "indn_tsts": 0, "indn_kg": 0.0, "de_tsts": 0, "de_kg": 0.0}
            if flown_only and not c["sorties"]:
                continue
            n += 1
            rows.append({"sno": n, "base": b, "loc": loc, "sorties": len(c["sorties"]),
                         "indn_tsts": c["indn_tsts"], "indn_t": round(c["indn_kg"] / 1000, 3),
                         "de_tsts": c["de_tsts"], "de_t": round(c["de_kg"] / 1000, 3)})
        mins = int(round(sec["minutes"]))
        tot = {"sorties": len(sec["sorties"]),
               "loc_sorties": sum(r["sorties"] for r in rows),
               "indn_tsts": sum(r["indn_tsts"] for r in rows),
               "indn_t": round(sum(r["indn_t"] for r in rows), 3),
               "de_tsts": sum(r["de_tsts"] for r in rows),
               "de_t": round(sum(r["de_t"] for r in rows), 3)}
        tot |= {"tsts": tot["indn_tsts"] + tot["de_tsts"], "cargo_t": round(tot["indn_t"] + tot["de_t"], 3),
                "flying_min": mins, "hr": mins // 60, "min": mins % 60,
                "helis": sorted(sec["helis"]), "helis_emp": len(sec["helis"]),
                "not_completed": len(sec["not_completed"]), "awaiting": len(sec["awaiting"])}
        out_sections.append({"key": sec["key"], "title": sec["title"], "rows": rows, "total": tot})
    one_day = date_from == date_to
    period = f"{date_from:%d %b %Y}".upper() if one_day else \
        f"{date_from:%d %b %Y} - {date_to:%d %b %Y}".upper()
    kind = "AIR MAINT REPORT" if mode == "completed" else "AIR MAINT PLAN"
    view_name = {"div": "", "heli": " - HEPTR WISE", "baq": " - BAQ WISE"}[view]
    return {"title": f"{'DAILY ' if one_day else ''}RW {kind}{view_name}: {period}",
            "tonnage": "AM Tonnage Completed" if mode == "completed" else "AM Tonnage Planned",
            "ref": ref.strip(), "view": view, "mode": mode,
            "date_from": date_from, "date_to": date_to, "sections": out_sections}


def build_summary(cfg: Config, sorties: list[dict[str, Any]], baq_users: list[dict[str, Any]],
                  allotted: dict[str, float | None], *, week_start: date, flying: list[date],
                  today: date, ref: str = "") -> dict[str, Any]:
    """The Overall Summary (since 1.9.1 by the week, Monday to Sunday, completed sorties only):
    one row per formation, in the DIV_AQ's order.

    Sorties, Psg-Ind, Psg-Deind and Cargo (kg): this week. Total Hrs Allocated: the
    formation's share of the season hours. Previous Week / This Week Utilized: hours its loads
    flew in each week. Bal Hrs: allocated less every hour flown up to the end of this week.
    Current Pace of Week: this week's hours over its flying days gone (to today). Tgt Pace Next
    Week: the balance over the season's flying days after this week. `sorties`: approved
    sorties from the season's start to the end of the week; `flying`: the season's flying days.
    """
    from datetime import timedelta
    week_end = week_start + timedelta(days=6)
    prev_start, prev_end = week_start - timedelta(days=7), week_start - timedelta(days=1)
    lo = cfg.calendar.start
    this = build(cfg, sorties, baq_users, view="baq", mode="completed", date_from=week_start, date_to=week_end)
    prev = build(cfg, sorties, baq_users, view="baq", mode="completed", date_from=prev_start, date_to=prev_end)
    upto = build(cfg, sorties, baq_users, view="baq", mode="completed", date_from=min(lo, week_start),
                 date_to=week_end)
    mins = lambda rep: {sec["key"]: sec["total"]["flying_min"] for sec in rep["sections"]}   # noqa: E731
    prev_m, upto_m = mins(prev), mins(upto)
    gone = [d for d in flying if week_start <= d <= min(week_end, today)]
    ahead = [d for d in flying if d > week_end]
    r2 = lambda x: round(x, 2)                                                            # noqa: E731
    rows = []
    for sec in this["sections"]:
        t, k = sec["total"], sec["key"]
        alloc = allotted.get(k)
        now_h = r2(t["flying_min"] / 60)
        bal = None if alloc is None else r2(alloc - upto_m.get(k, 0) / 60)
        rows.append({"key": k, "fmn": formation(k), "sorties": t["sorties"],
                     "psg_ind": t["indn_tsts"], "psg_deind": t["de_tsts"],
                     "cargo_kg": int(round(t["cargo_t"] * 1000)), "alloc": alloc,
                     "prev_h": r2(prev_m.get(k, 0) / 60), "week_h": now_h, "bal": bal,
                     "pace": r2(now_h / len(gone)) if gone else None,
                     "tgt": r2(max(bal, 0) / len(ahead)) if bal is not None and ahead else None})
    allocs = [r["alloc"] for r in rows if r["alloc"] is not None]
    bals = [r["bal"] for r in rows if r["bal"] is not None]
    week_h = r2(sum(r["week_h"] for r in rows))
    tot_bal = r2(sum(bals)) if bals else None
    total = {"fmn": "Total",
             "sorties": len({s["id"] for s in sorties if week_start <= _day(s["day"]) <= week_end
                             and s.get("completion") in FLOWN}),
             "psg_ind": sum(r["psg_ind"] for r in rows), "psg_deind": sum(r["psg_deind"] for r in rows),
             "cargo_kg": sum(r["cargo_kg"] for r in rows),
             "alloc": r2(sum(allocs)) if allocs else None,
             "prev_h": r2(sum(r["prev_h"] for r in rows)), "week_h": week_h, "bal": tot_bal,
             "pace": r2(week_h / len(gone)) if gone else None,
             "tgt": r2(max(tot_bal, 0) / len(ahead)) if tot_bal is not None and ahead else None}
    when = f"WEEK {week_start:%d %b} - {week_end:%d %b %Y}".upper()
    return {"title": f"RW AIR MAINT REPORT - OVERALL SUMMARY: {when}", "ref": ref.strip(),
            "view": "summary", "mode": "completed", "date_from": week_start, "date_to": week_end,
            "prev_from": prev_start, "prev_to": prev_end, "days_gone": len(gone),
            "days_ahead": len(ahead), "sections": [], "summary": rows, "summary_total": total}


SUMMARY_COLS = [("Fmn", 62), ("Sorties", 38), ("Psg-Ind", 40), ("Psg-Deind", 44), ("Cargo (kg)", 46),
                ("Total Hrs Allocated", 50), ("Previous Week Utilized", 52), ("Utilized This Week", 50),
                ("Bal Hrs", 44), ("Current Pace of Week", 48), ("Tgt Pace Next Week", 49)]


def _summary_cells(r: dict[str, Any]) -> list[str]:
    h = lambda x: "-" if x is None else f"{x:g}"                       # noqa: E731
    pace = lambda x: "-" if x is None else f"{x:g} h/day"              # noqa: E731
    return [r["fmn"], str(r["sorties"]), str(r["psg_ind"]), str(r["psg_deind"]), str(r["cargo_kg"]),
            h(r["alloc"]), h(r["prev_h"]), h(r["week_h"]), h(r["bal"]), pace(r["pace"]), pace(r["tgt"])]


def _day(v: Any) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _f3(x: float) -> str:
    return f"{x:.3f}"


# ---- PDF: A4 portrait, boxed like the printed report ----------------------------------

A4_PORTRAIT = (595.0, 842.0)
BLACK = (0, 0, 0)
SHADE = (0.9, 0.92, 0.95)
GREY = (0.4, 0.45, 0.5)


def report_pdf(rep: dict[str, Any]) -> bytes:
    doc = PdfDoc(width=A4_PORTRAIT[0], height=A4_PORTRAIT[1], title=f"{APP_NAME} - {rep['title']}")
    W, H, M = doc.width, doc.height, 36.0
    cols = [("S No", 34), ("Mtg Base", 82), ("Loc", 118), ("Sorties", 50),
            ("Tsts", 50), ("Cargo", 62), ("Tsts", 50), ("Cargo", 77)]
    TW = sum(w for _, w in cols)
    x0 = (W - TW) / 2
    xs = [x0]
    for _, w in cols:
        xs.append(xs[-1] + w)
    rh, size = 15.0, 8.5
    page = 0

    def box(x: float, y: float, w: float, h: float, s: str = "", bold: bool = False,
            align: str = "c", fill: tuple | None = None, sz: float = size) -> None:
        doc.rect(x, y, w, h, fill=fill, stroke=BLACK, line=0.6)
        if s:
            s = fit(s, w - 4, sz, bold)
            tw = text_width(s, sz, bold)
            tx = x + (w - tw) / 2 if align == "c" else x + 3 if align == "l" else x + w - tw - 3
            doc.text(tx, y + h / 2 + sz * 0.35, s, sz, bold)

    def new_page() -> float:
        nonlocal page
        doc.new_page()
        page += 1
        y = 34.0
        if page == 1:
            if rep["ref"]:
                doc.text((W - text_width("Appx", 11, True)) / 2, y, "Appx", 11, True)
                ref = fit(f"(Ref {rep['ref']})", TW, 9.5)
                doc.text((W - text_width(ref, 9.5)) / 2, y + 13, ref, 9.5)
                y += 22
            doc.rect(x0, y, TW, 20, stroke=BLACK, line=0.8)
            t = fit(rep["title"], TW - 8, 11.5, True)
            doc.text((W - text_width(t, 11.5, True)) / 2, y + 14, t, 11.5, True)
            y += 20
        return y

    def header(sec: dict[str, Any], y: float) -> float:
        box(x0, y, TW, rh, sec["title"], True, fill=SHADE)
        y += rh
        h3 = rh * 3
        for i in range(4):
            box(xs[i], y, cols[i][1], h3, cols[i][0], True)
        box(xs[4], y, xs[8] - xs[4], rh, rep["tonnage"], True)
        box(xs[4], y + rh, xs[6] - xs[4], rh, "Indn", True)
        box(xs[6], y + rh, xs[8] - xs[6], rh, "De-Indn", True)
        for i in range(4, 8):
            box(xs[i], y + 2 * rh, cols[i][1], rh, cols[i][0], True)
        return y + h3

    y = new_page()
    if rep.get("view") == "summary":
        sw = sum(w for _, w in SUMMARY_COLS)
        sx = [(W - sw) / 2]
        for _, w in SUMMARY_COLS:
            sx.append(sx[-1] + w)
        hh = rh * 2.2
        for i, (name, w) in enumerate(SUMMARY_COLS):
            doc.rect(sx[i], y, w, hh, fill=SHADE, stroke=BLACK, line=0.6)
            words, lines, cur = name.split(), [], ""
            for wd in words:                                   # wrap the head over two or three lines
                if cur and text_width(f"{cur} {wd}", 7, True) > w - 4:
                    lines.append(cur)
                    cur = wd
                else:
                    cur = f"{cur} {wd}".strip()
            lines.append(cur)
            top = y + (hh - 8.5 * len(lines)) / 2 + 6.5
            for j, ln in enumerate(lines):
                doc.text(sx[i] + (w - text_width(ln, 7, True)) / 2, top + j * 8.5, ln, 7, True)
        y += hh
        for r in rep["summary"] + [rep["summary_total"]]:
            last = r is rep["summary_total"]
            for i, v in enumerate(_summary_cells(r)):
                box(sx[i], y, SUMMARY_COLS[i][1], rh, v, last, align="l" if i == 0 else "c", sz=7.5)
            y += rh
        return doc.output()
    for sec in rep["sections"]:
        rows = sec["rows"]
        need = rh * (4 + max(len(rows), 1) + 4) + 10
        if y + need > H - 30 and y > 80:
            y = new_page()
        y = header(sec, y)
        # rows, the mounting base merged down its rows
        i = 0
        while i < len(rows):
            j = i
            while j + 1 < len(rows) and rows[j + 1]["base"] == rows[i]["base"]:
                j += 1
            span = j - i + 1
            if y + rh * span > H - 30:
                span = max(1, int((H - 30 - y) // rh))
                j = i + span - 1
            box(xs[1], y, cols[1][1], rh * span, rows[i]["base"])
            for r in rows[i:j + 1]:
                box(xs[0], y, cols[0][1], rh, f"{r['sno']}.")
                box(xs[2], y, cols[2][1], rh, r["loc"])
                box(xs[3], y, cols[3][1], rh, str(r["sorties"]))
                box(xs[4], y, cols[4][1], rh, str(r["indn_tsts"]))
                box(xs[5], y, cols[5][1], rh, _f3(r["indn_t"]))
                box(xs[6], y, cols[6][1], rh, str(r["de_tsts"]))
                box(xs[7], y, cols[7][1], rh, _f3(r["de_t"]))
                y += rh
            i = j + 1
            if i < len(rows) and y + rh > H - 30:
                y = new_page()
                y = header(sec, y)
        if not rows:
            box(x0, y, TW, rh, "No locations", align="c")
            y += rh
        t = sec["total"]
        box(x0, y, xs[3] - x0, rh, "Total", True)
        box(xs[3], y, cols[3][1], rh, str(t["sorties"]), True)
        box(xs[4], y, cols[4][1], rh, str(t["indn_tsts"]), True)
        box(xs[5], y, cols[5][1], rh, _f3(t["indn_t"]), True)
        box(xs[6], y, cols[6][1], rh, str(t["de_tsts"]), True)
        box(xs[7], y, cols[7][1], rh, _f3(t["de_t"]), True)
        y += rh
        has = t["sorties"] > 0
        box(x0, y, xs[4] - x0, rh, "Total Flying time for the day" if rep["date_from"] == rep["date_to"]
            else "Total Flying time", True)
        box(xs[4], y, cols[4][1], rh, "Hr", True)
        box(xs[5], y, cols[5][1], rh, f"{t['hr']:02d}" if has else "-")
        box(xs[6], y, cols[6][1], rh, "Mins", True)
        box(xs[7], y, cols[7][1], rh, f"{t['min']:02d}" if has else "-")
        y += rh
        box(x0, y, xs[4] - x0, rh, "Total Load Lifted (Tsts & Cargo):", True)
        box(xs[4], y, cols[4][1], rh, "Tsts", True)
        box(xs[5], y, cols[5][1], rh, str(t["tsts"]) if has else "-")
        box(xs[6], y, cols[6][1], rh, "Cargo", True)
        box(xs[7], y, cols[7][1], rh, _f3(t["cargo_t"]) if has else "-")
        y += rh
        helis = f"{t['helis_emp']} ({', '.join(t['helis'])})" if has else "-"
        box(x0, y, xs[4] - x0, rh, "Total Hepters Emp:", True)
        box(xs[4], y, xs[8] - xs[4], rh, helis)
        y += rh
        y += 6
    return doc.output()


# ---- Excel ---------------------------------------------------------------------------------

def report_xlsx(rep: dict[str, Any]) -> bytes:
    import xlsxwriter
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    ws = wb.add_worksheet("Report")
    b = {"border": 1, "align": "center", "valign": "vcenter"}
    f = wb.add_format(b)
    fb = wb.add_format(b | {"bold": True})
    fh = wb.add_format(b | {"bold": True, "bg_color": "#E5EAF2"})
    f3 = wb.add_format(b | {"num_format": "0.000"})
    f3b = wb.add_format(b | {"num_format": "0.000", "bold": True})
    ftitle = wb.add_format({"bold": True, "align": "center", "font_size": 12, "border": 1})
    fref = wb.add_format({"align": "center"})
    fnote = wb.add_format({"italic": True, "font_color": "#666666"})
    for c, w in enumerate((6, 14, 20, 9, 8, 10, 8, 10)):
        ws.set_column(c, c, w)
    r = 0
    if rep["ref"]:
        ws.merge_range(r, 0, r, 7, "Appx", wb.add_format({"bold": True, "align": "center"}))
        ws.merge_range(r + 1, 0, r + 1, 7, f"(Ref {rep['ref']})", fref)
        r += 2
    if rep.get("view") == "summary":
        n = len(SUMMARY_COLS)
        ws.merge_range(r, 0, r, n - 1, rep["title"], ftitle)
        r += 1
        fhw = wb.add_format(b | {"bold": True, "bg_color": "#E5EAF2", "text_wrap": True})
        for c, (name, _) in enumerate(SUMMARY_COLS):
            ws.set_column(c, c, 14 if c == 0 else 12)
            ws.write(r, c, name, fhw)
        ws.set_row(r, 32)
        r += 1
        for row in rep["summary"] + [rep["summary_total"]]:
            last = row is rep["summary_total"]
            num = lambda x: "-" if x is None else x                        # noqa: E731
            vals = [row["fmn"], row["sorties"], row["psg_ind"], row["psg_deind"], row["cargo_kg"],
                    num(row["alloc"]), row["prev_h"], row["week_h"], num(row["bal"]),
                    "-" if row["pace"] is None else f"{row['pace']:g} h/day",
                    "-" if row["tgt"] is None else f"{row['tgt']:g} h/day"]
            for c, v in enumerate(vals):
                ws.write(r, c, v, fb if last else f)
            r += 1
        ws.set_paper(9)
        ws.set_landscape()
        ws.fit_to_pages(1, 0)
        wb.close()
        return buf.getvalue()
    ws.merge_range(r, 0, r, 7, rep["title"], ftitle)
    r += 1
    for sec in rep["sections"]:
        ws.merge_range(r, 0, r, 7, sec["title"], fh)
        r += 1
        for c, name in enumerate(("S No", "Mtg Base", "Loc", "Sorties")):
            ws.merge_range(r, c, r + 2, c, name, fb)
        ws.merge_range(r, 4, r, 7, rep["tonnage"], fb)
        ws.merge_range(r + 1, 4, r + 1, 5, "Indn", fb)
        ws.merge_range(r + 1, 6, r + 1, 7, "De-Indn", fb)
        for c, name in enumerate(("Tsts", "Cargo", "Tsts", "Cargo"), start=4):
            ws.write(r + 2, c, name, fb)
        r += 3
        rows = sec["rows"]
        i = 0
        while i < len(rows):
            j = i
            while j + 1 < len(rows) and rows[j + 1]["base"] == rows[i]["base"]:
                j += 1
            if j > i:
                ws.merge_range(r + i, 1, r + j, 1, rows[i]["base"], f)
            else:
                ws.write(r + i, 1, rows[i]["base"], f)
            i = j + 1
        for k, row in enumerate(rows):
            ws.write(r + k, 0, row["sno"], f)
            ws.write(r + k, 2, row["loc"], f)
            ws.write(r + k, 3, row["sorties"], f)
            ws.write(r + k, 4, row["indn_tsts"], f)
            ws.write(r + k, 5, row["indn_t"], f3)
            ws.write(r + k, 6, row["de_tsts"], f)
            ws.write(r + k, 7, row["de_t"], f3)
        r += len(rows)
        t = sec["total"]
        has = t["sorties"] > 0
        ws.merge_range(r, 0, r, 2, "Total", fb)
        for c, v in ((3, t["sorties"]), (4, t["indn_tsts"]), (6, t["de_tsts"])):
            ws.write(r, c, v, fb)
        ws.write(r, 5, t["indn_t"], f3b)
        ws.write(r, 7, t["de_t"], f3b)
        r += 1
        ws.merge_range(r, 0, r, 3, "Total Flying time", fb)
        ws.write(r, 4, "Hr", fb); ws.write(r, 5, t["hr"] if has else "-", f)
        ws.write(r, 6, "Mins", fb); ws.write(r, 7, t["min"] if has else "-", f)
        r += 1
        ws.merge_range(r, 0, r, 3, "Total Load Lifted (Tsts & Cargo):", fb)
        ws.write(r, 4, "Tsts", fb); ws.write(r, 5, t["tsts"] if has else "-", f)
        ws.write(r, 6, "Cargo", fb); ws.write(r, 7, t["cargo_t"] if has else "-", f3 if has else f)
        r += 1
        ws.merge_range(r, 0, r, 3, "Total Hepters Emp:", fb)
        ws.merge_range(r, 4, r, 7, f"{t['helis_emp']} ({', '.join(t['helis'])})" if has else "-", f)
        r += 1
        r += 1
    ws.set_paper(9)
    ws.fit_to_pages(1, 0)
    wb.close()
    return buf.getvalue()
