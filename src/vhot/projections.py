"""Projections (1.7.0): the DIV_AQ's month calendar.

Days gone (and today, so far): what was flown, as the Heptr Management Officer reported it:
passengers, cargo and flying time (completed sorties, and amended ones as flown).

Today and the days to come: what can still be flown: the helicopters available, the flying
hours available (the daily limits, less the Weekly report / Daily availability cuts and the
no-flying days, less what approved plans already fly) and about how many passengers those
hours can carry. The passengers are an estimate: each helicopter's free hours divided by its
average sortie (round trip to its bases' forward posts plus the halt there), times the
passengers it carries.
"""
from __future__ import annotations

import calendar as _cal
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vhot.alerts import heli_state
from vhot.config import Config
from vhot.db import LedgerEntry, PlanRun, SortieRow


def _avg_sortie_min(cfg: Config) -> dict[str, float]:
    """Each helicopter's average sortie: round trip from its bases to their posts + halt."""
    out = {}
    for a in cfg.fleet.aircraft:
        trips = [r.round_trip_h * 60 + cfg.halt_at(a.id, r.helipad)
                 for r in cfg.routes if r.base in a.bases and r.round_trip_h]
        out[a.id] = sum(trips) / len(trips) if trips else 0.0
    return out


def month_days(month: date) -> tuple[date, date]:
    first = month.replace(day=1)
    return first, first.replace(day=_cal.monthrange(first.year, first.month)[1])


def build(session: Session, cfg: Config, month: date, today: date) -> dict[str, Any]:
    first, last = month_days(month)
    season_lo, season_hi = cfg.calendar.start, cfg.calendar.end

    # approved sorties of the month
    runs = list(session.scalars(select(PlanRun).where(PlanRun.approval == "approved")))
    run_ids = [r.id for r in runs]
    rows = list(session.scalars(select(SortieRow).where(
        SortieRow.run_id.in_(run_ids), SortieRow.day >= first, SortieRow.day <= last))) if run_ids else []
    actual: dict[int, int] = {}
    if run_ids:
        for e in session.scalars(select(LedgerEntry).where(LedgerEntry.kind == "actual",
                                                           LedgerEntry.run_id.in_(run_ids))):
            actual[e.sortie_id] = actual.get(e.sortie_id, 0) + e.minutes

    flown: dict[date, dict[str, Any]] = {}
    planned_min: dict[tuple[date, str], int] = {}
    planned: dict[date, dict[str, int]] = {}
    for s in rows:
        f = flown.setdefault(s.day, {"pax": 0, "cargo_kg": 0.0, "min": 0, "sorties": 0,
                                     "not_completed": 0, "not_reported": 0})
        if s.completion in ("completed", "amended"):
            amended = s.completion == "amended"
            f["pax"] += (s.flown_passengers if amended and s.flown_passengers is not None else s.passengers)
            f["cargo_kg"] += (s.flown_cargo_kg if amended and s.flown_cargo_kg is not None else s.cargo_kg)
            f["min"] += actual.get(s.id, s.flying_min)
            f["sorties"] += 1
        elif s.completion == "not_completed":
            f["not_completed"] += 1
        else:
            f["not_reported"] += 1
            # planned, still to fly (today and later): it takes hours from what is free
            planned_min[(s.day, s.aircraft)] = planned_min.get((s.day, s.aircraft), 0) + s.flying_min
            p = planned.setdefault(s.day, {"pax": 0, "cargo_kg": 0, "min": 0, "sorties": 0})
            p["pax"] += s.passengers
            p["cargo_kg"] += s.cargo_kg
            p["min"] += s.flying_min
            p["sorties"] += 1

    # what can still be flown, today on
    ahead = [first + timedelta(days=k) for k in range((last - first).days + 1)]
    ahead = [d for d in ahead if d >= today and season_lo <= d <= season_hi]
    state = heli_state(session, cfg, [(d, "") for d in ahead])
    avg = _avg_sortie_min(cfg)
    full = {a.id: a.daily_flying_limit_h for a in cfg.fleet.aircraft}
    days = []
    for k in range((last - first).days + 1):
        d = first + timedelta(days=k)
        out: dict[str, Any] = {"day": d, "in_season": season_lo <= d <= season_hi,
                               "past": d < today, "today": d == today}
        f = flown.get(d)
        if f and (d <= today):
            out["flown"] = f | {"cargo_t": round(f["cargo_kg"] / 1000, 3)}
        if d in ahead:
            helis, free_min, pax, no_fly = [], 0, 0, None
            for a in cfg.fleet.aircraft:
                hours, _s, _e, nofly = state.get((d, a.id), (None, None, None, None))
                if nofly is not None:
                    no_fly = nofly
                lim = 0 if nofly is not None else round(min(full[a.id], hours if hours is not None else full[a.id]) * 60)
                left = max(0, lim - planned_min.get((d, a.id), 0))
                n = int(left // avg[a.id]) * cfg.max_passengers(a.id) if avg[a.id] else 0
                helis.append({"id": a.id, "limit_min": lim, "free_min": left, "pax": n})
                free_min += left
                pax += n
            up = sum(1 for h in helis if h["limit_min"] > 0)
            out["available"] = {"helis": up, "of": len(helis), "free_min": free_min, "pax": pax,
                                "no_flying": no_fly if up == 0 else None, "by_heli": helis}
            if d in planned:
                out["planned"] = planned[d] | {"cargo_t": round(planned[d]["cargo_kg"] / 1000, 3)}
        days.append(out)

    past = [x["flown"] for x in days if "flown" in x]
    future = [x["available"] for x in days if "available" in x]
    return {"month": first.strftime("%Y-%m"), "first": first, "last": last, "today": today,
            "season": {"start": season_lo, "end": season_hi},
            "days": days,
            "totals": {"flown_pax": sum(f["pax"] for f in past),
                       "flown_cargo_t": round(sum(f["cargo_kg"] for f in past) / 1000, 3),
                       "flown_min": sum(f["min"] for f in past),
                       "flown_sorties": sum(f["sorties"] for f in past),
                       "free_min": sum(a["free_min"] for a in future),
                       "free_pax": sum(a["pax"] for a in future),
                       "days_ahead": len(future)}}


def season_flown(session: Session) -> dict[str, Any]:
    """Passengers and cargo flown so far in the season (since 1.9.0, for the Overview): the
    approved sorties reported completed, and amended ones with what they really carried."""
    run_ids = [r.id for r in session.scalars(select(PlanRun).where(PlanRun.approval == "approved"))]
    pax, kg, n = 0, 0.0, 0
    if run_ids:
        for s in session.scalars(select(SortieRow).where(
                SortieRow.run_id.in_(run_ids), SortieRow.completion.in_(("completed", "amended")))):
            amended = s.completion == "amended"
            pax += s.flown_passengers if amended and s.flown_passengers is not None else s.passengers
            kg += s.flown_cargo_kg if amended and s.flown_cargo_kg is not None else s.cargo_kg
            n += 1
    return {"passengers": pax, "cargo_kg": round(kg, 2), "sorties": n}


# ---- the month as a report (since 1.9.0): completed (green) or forecast (red) -----------

def _hm(m: float) -> str:
    m = int(round(m))
    return f"{m // 60}h {m % 60:02d}m"


def report_rows(proj: dict[str, Any], kind: str) -> tuple[list[str], list[list[str]], list[str], str]:
    """The heads, the rows (one per day), the total row and the title of the month's report.
    kind "completed": the days gone, what was flown; "forecast": today on, what can be flown."""
    month = proj["first"].strftime("%B %Y").upper()
    if kind == "completed":
        heads = ["Date", "Sorties flown", "Pax", "Cargo (t)", "Time flown", "Not completed", "Not reported"]
        rows, tot = [], [0, 0, 0.0, 0, 0, 0]
        for x in proj["days"]:
            f = x.get("flown")
            if not f:
                continue
            rows.append([f"{x['day']:%d %b %Y}", str(f["sorties"]), str(f["pax"]), f"{f['cargo_t']:.3f}",
                         _hm(f["min"]), str(f["not_completed"]), str(f["not_reported"])])
            for i, k in enumerate(("sorties", "pax", "cargo_t", "min", "not_completed", "not_reported")):
                tot[i] += f[k]
        total = ["Total", str(tot[0]), str(tot[1]), f"{tot[2]:.3f}", _hm(tot[3]), str(tot[4]), str(tot[5])]
        return heads, rows, total, f"PROJECTIONS - COMPLETED (FLOWN): {month}"
    heads = ["Date", "Heptrs free", "Free hours", "Pax can be flown (est)", "Already planned",
             "Remarks"]
    rows, tot_min, tot_pax, tot_pl = [], 0, 0, [0, 0, 0]
    for x in proj["days"]:
        av = x.get("available")
        if not av:
            continue
        pl = x.get("planned")
        rows.append([f"{x['day']:%d %b %Y}" + (" (today)" if x["today"] else ""),
                     f"{av['helis']}/{av['of']}", _hm(av["free_min"]), f"~{av['pax']}",
                     f"{pl['sorties']} sortie(s), {pl['pax']} pax, {_hm(pl['min'])}" if pl else "-",
                     f"No flying: {av['no_flying']}" if av["no_flying"] else ""])
        tot_min += av["free_min"]
        tot_pax += av["pax"]
        if pl:
            tot_pl = [tot_pl[0] + pl["sorties"], tot_pl[1] + pl["pax"], tot_pl[2] + pl["min"]]
    total = ["Total", "", _hm(tot_min), f"~{tot_pax}",
             f"{tot_pl[0]} sortie(s), {tot_pl[1]} pax, {_hm(tot_pl[2])}" if tot_pl[0] else "-", ""]
    return heads, rows, total, f"PROJECTIONS - FORECAST (CAN STILL BE FLOWN): {month}"


def report_pdf(proj: dict[str, Any], kind: str) -> bytes:
    from vhot.pdfsheet import PdfDoc, fit, text_width
    heads, rows, total, title = report_rows(proj, kind)
    doc = PdfDoc(width=595.0, height=842.0, title=title)
    W, H = doc.width, doc.height
    widths = ([80, 66, 50, 58, 64, 72, 72] if kind == "completed" else [92, 58, 64, 88, 150, 71])
    TW = sum(widths)
    x0 = (W - TW) / 2
    rh, BLACK, SHADE = 15.0, (0, 0, 0), (0.9, 0.92, 0.95)

    def box(x, y, w, h, s="", bold=False, fill=None, size=8.5, left=False):
        doc.rect(x, y, w, h, fill=fill, stroke=BLACK, line=0.6)
        if s:
            s = fit(s, w - 4, size, bold)
            tx = x + 3 if left else x + (w - text_width(s, size, bold)) / 2
            doc.text(tx, y + h / 2 + size * 0.35, s, size, bold)

    def page_head(first: bool) -> float:
        doc.new_page()
        y = 34.0
        if first:
            box(x0, y, TW, 20, title, True, size=11)
            y += 20
        x = x0
        for h, w in zip(heads, widths):
            box(x, y, w, rh * 1.4, h, True, SHADE, 8)
            x += w
        return y + rh * 1.4

    y = page_head(True)
    for r in rows + [total]:
        if y + rh > H - 30:
            y = page_head(False)
        x = x0
        for i, (v, w) in enumerate(zip(r, widths)):
            box(x, y, w, rh, v, r is total, left=i == 0 or (kind != "completed" and i >= 4))
            x += w
        y += rh
    if not rows:
        box(x0, y, TW, rh, "No days to show in this month.")
    return doc.output()


def report_xlsx(proj: dict[str, Any], kind: str) -> bytes:
    import io
    import xlsxwriter
    heads, rows, total, title = report_rows(proj, kind)
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    ws = wb.add_worksheet("Completed" if kind == "completed" else "Forecast")
    b = {"border": 1, "align": "center", "valign": "vcenter"}
    f, fb = wb.add_format(b), wb.add_format(b | {"bold": True})
    fh = wb.add_format(b | {"bold": True, "bg_color": "#E5EAF2", "text_wrap": True})
    ws.merge_range(0, 0, 0, len(heads) - 1, title,
                   wb.add_format({"bold": True, "align": "center", "font_size": 12, "border": 1}))
    for c, h in enumerate(heads):
        ws.set_column(c, c, 30 if (kind != "completed" and c == 4) else 16)
        ws.write(1, c, h, fh)
    for r, row in enumerate(rows + [total], start=2):
        for c, v in enumerate(row):
            ws.write(r, c, v, fb if row is total else f)
    ws.set_paper(9)
    ws.fit_to_pages(1, 0)
    wb.close()
    return buf.getvalue()
