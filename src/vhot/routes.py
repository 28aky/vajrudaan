"""Sorties as routes, helicopter by helicopter: who each load is for, and route sheets.

A plan sums the demand of every BAQ per day, base, helipad and priority, so a sortie's
load at a helipad may belong to several BAQs (two BAQs at one base are different users).
`attribute` traces it back: the lines the plan was made from are used up in order (oldest
list first), sortie by sortie, as the helicopters fly them. Each stop then says which BAQ
(and list) its passengers and cargo are for, and each BAQ sees the sorties carrying its
demand.

Route sheets are the approved or proposed sorties grouped by helicopter and day, as an
Excel workbook (a summary and one sheet per helicopter) or a printable PDF.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date, datetime
from typing import Any, Iterable

import xlsxwriter

from vhot.names import fmn_key
from vhot import APP_NAME, CREDIT
from vhot.db import PlanRun, SortieRow
from vhot.manifest import load_kg, load_units, run_unit_kg
from vhot.pdfsheet import PdfDoc, fit, text_width
from vhot.plan import clock


# ---- who each load is for ------------------------------------------------------------

def _stops(s: SortieRow) -> list[dict[str, Any]]:
    return s.stops or [{"helipad": s.helipad, "arrive": s.takeoff, "depart": s.takeoff,
                        "passengers": s.passengers, "cargo_kg": s.cargo_kg,
                        "priority": s.priority, "demand_day": s.demand_day.isoformat()}]


def visits(s: SortieRow, stops: list[dict[str, Any]], unit_kg: float) -> list[dict[str, Any]]:
    """Every place the sortie calls at, take-off base to landing base, with the loads picked
    up and set down there and the load on board when it leaves (units and kg)."""
    land = s.end_base or s.base
    via: dict[int, list[str]] = {}
    if s.end_base is not None:
        places = [(r["place"], r["arrive"], r["depart"]) for r in s.route or []]
        via = {k + 1: r["via"] for k, r in enumerate(s.route or []) if r.get("via")}
        home = (s.route or [{}])[-1].get("via_home") if s.route else None
    else:
        first: dict[str, tuple[int, int]] = {}
        way: dict[str, list[str]] = {}
        for x in stops:
            first.setdefault(x["helipad"], (x["arrive"], x["depart"]))
            if x.get("via"):
                way.setdefault(x["helipad"], x["via"])
        places = [(p, a, d) for p, (a, d) in first.items()]
        via = {k + 1: way[p] for k, (p, _, _) in enumerate(places) if p in way}
        home = stops[-1].get("via_home") if stops else None
    if home:
        via[len(places) + 1] = home
    points = [{"place": s.base, "arrive": s.takeoff, "depart": s.takeoff, "kind": "take-off"},
              *({"place": p, "arrive": a, "depart": d, "kind": "stop"} for p, a, d in places),
              {"place": land, "arrive": s.landing, "depart": s.landing, "kind": "landing"}]
    for k, v in via.items():
        points[k]["via"] = v
    for pt in points:
        pt |= {"pick": [], "drop": [], "arrive_hhmm": clock(pt["arrive"]),
               "depart_hhmm": clock(pt["depart"])}
    names = [p for p, _, _ in places]
    for x in stops:
        origin = x.get("from") or s.base
        i = 0 if origin == s.base else (1 + names.index(origin) if origin in names else 0)
        later = [k + 1 for k in range(i, len(names)) if names[k] == x["helipad"]]
        j = later[0] if later else len(points) - 1
        load = {"passengers": x["passengers"], "cargo_kg": x["cargo_kg"],
                "priority": x["priority"], "from": origin, "to": x["helipad"],
                "for": x.get("for", []), "trip": x.get("trip", ""), "halt": x.get("halt", 0)}
        points[i]["pick"].append(load)
        points[j]["drop"].append(load)
    pax = kg = 0.0
    for pt in points:
        for ld in pt["drop"]:
            pax -= ld["passengers"]
            kg -= ld["cargo_kg"]
        for ld in pt["pick"]:
            pax += ld["passengers"]
            kg += ld["cargo_kg"]
        pt["on_board_units"] = round(pax + kg / unit_kg, 2) if pt["kind"] != "landing" else 0
        pt["on_board_kg"] = round(pax * unit_kg + kg, 1) if pt["kind"] != "landing" else 0
    return points


def trip_tag(load: dict[str, Any]) -> str:
    """" (round trip, halt 60 min)" for a round trip's way there, " (round trip back)" for
    its way back, "" for a one-way load."""
    if load.get("trip") == "out":
        return f" (round trip, halt {load.get('halt', 0)} min)"
    if load.get("trip") == "back":
        return " (round trip back)"
    return ""


def attribute(run: PlanRun) -> dict[int, list[list[dict[str, Any]]]]:
    """sortie id -> for each stop, [{"baq", "list_id", "passengers", "cargo_kg"}]. A round
    trip's line is traced both ways: there, and back the other way."""
    queues: dict[tuple, list[list[Any]]] = defaultdict(list)
    for ln in run.demand_lines or []:
        frm = ln.get("from") or ln["base"]
        h = ln.get("round_halt")
        if h is None:
            keys = [(ln["day"], frm, ln["helipad"], ln["priority"], "", 0)]
        else:
            keys = [(ln["day"], frm, ln["helipad"], ln["priority"], "out", h),
                    (ln["day"], ln["helipad"], frm, ln["priority"], "back", h)]
        for key in keys:
            queues[key].append([ln["passengers"], float(ln["cargo_kg"]), ln["baq"], ln["list_id"]])
    out: dict[int, list[list[dict[str, Any]]]] = {}
    for s in sorted(run.sorties, key=lambda s: (s.day, s.takeoff, s.id)):
        per_stop = []
        for x in _stops(s):
            demand_day = x["demand_day"] if isinstance(x["demand_day"], str) else x["demand_day"].isoformat()
            trip = x.get("trip", "")
            q = queues.get((demand_day, x.get("from") or s.base, x["helipad"], x["priority"], trip,
                            x.get("halt", 0) if trip else 0), [])
            pax, kg = int(x["passengers"]), float(x["cargo_kg"])
            share: dict[tuple[str, int], list[float]] = {}
            for entry in q:
                if pax <= 0 and kg <= 1e-9:
                    break
                take_p, take_c = min(pax, entry[0]), min(kg, entry[1])
                if take_p <= 0 and take_c <= 1e-9:
                    continue
                entry[0] -= take_p
                entry[1] -= take_c
                pax -= take_p
                kg -= take_c
                got = share.setdefault((entry[2], entry[3]), [0, 0.0])
                got[0] += take_p
                got[1] += take_c
            q[:] = [e for e in q if e[0] > 0 or e[1] > 1e-9]
            per_stop.append([{"baq": baq, "list_id": lid, "passengers": int(p),
                              "cargo_kg": round(c, 2)} for (baq, lid), (p, c) in share.items()])
        out[s.id] = per_stop
    return out


def line_carried(run: PlanRun, skip_sorties: set[int] = frozenset()) -> dict[int, list[float]]:
    """demand line id -> [passengers, cargo kg] the plan's sorties carry for it (the way
    there of a round trip; its way back is the same load). Sorties in `skip_sorties` carry
    nothing (not flown, their loads not given back otherwise)."""
    queues: dict[tuple, list[list[Any]]] = defaultdict(list)
    for ln in run.demand_lines or []:
        if ln.get("line_id") is None:
            continue
        frm = ln.get("from") or ln["base"]
        h = ln.get("round_halt")
        key = (ln["day"], frm, ln["helipad"], ln["priority"], "" if h is None else "out",
               0 if h is None else h)
        queues[key].append([ln["passengers"], float(ln["cargo_kg"]), ln["line_id"]])
    out: dict[int, list[float]] = {}
    for s in sorted(run.sorties, key=lambda s: (s.day, s.takeoff, s.id)):
        for x in _stops(s):
            trip = x.get("trip", "")
            if trip == "back":
                continue
            demand_day = x["demand_day"] if isinstance(x["demand_day"], str) else x["demand_day"].isoformat()
            q = queues.get((demand_day, x.get("from") or s.base, x["helipad"], x["priority"], trip,
                            x.get("halt", 0) if trip else 0), [])
            pax, kg = int(x["passengers"]), float(x["cargo_kg"])
            for entry in q:
                if pax <= 0 and kg <= 1e-9:
                    break
                take_p, take_c = min(pax, entry[0]), min(kg, entry[1])
                if take_p <= 0 and take_c <= 1e-9:
                    continue
                entry[0] -= take_p
                entry[1] -= take_c
                pax -= take_p
                kg -= take_c
                if s.id not in skip_sorties:
                    got = out.setdefault(entry[2], [0, 0.0])
                    got[0] += take_p
                    got[1] += take_c
            q[:] = [e for e in q if e[0] > 0 or e[1] > 1e-9]
    return out


def refuel_notes(s: dict[str, Any]) -> list[str]:
    """Refuelling on a sortie, in words (helicopter endurance)."""
    out = []
    if s.get("refuel_min"):
        out.append(f"refuel {s['refuel_min']} min at {s['refuel_at']} before take-off")
    if s.get("home_refuel_min"):
        out.append(f"refuel {s['home_refuel_min']} min at {s.get('end_base') or s['base']} "
                   "before flying home")
    return out


def sortie_out(s: SortieRow, shares: list[list[dict[str, Any]]] | None = None,
               actual_min: int | None = None) -> dict[str, Any]:
    stops = []
    for n, x in enumerate(s.stops or []):
        stops.append(x | {"arrive_hhmm": clock(x["arrive"]), "depart_hhmm": clock(x["depart"]),
                          "for": (shares[n] if shares and n < len(shares) else [])})
    unit_kg = run_unit_kg(s.run)
    route = visits(s, stops, unit_kg)
    return {
        "id": s.id, "run_id": s.run_id, "day": s.day, "aircraft": s.aircraft, "base": s.base,
        "helipad": s.helipad, "takeoff": s.takeoff, "landing": s.landing,
        "takeoff_hhmm": clock(s.takeoff), "landing_hhmm": clock(s.landing),
        "transit_from": s.transit_from, "transit_depart": s.transit_depart,
        "transit_min": s.transit_min, "service_min": s.service_min,
        "return_to": s.return_to, "return_min": s.return_min,
        "home_by_hhmm": clock(s.landing + s.service_min + (s.home_refuel_min or 0) + s.return_min)
        if s.return_to else None,
        "refuel_min": s.refuel_min or 0, "refuel_at": s.refuel_at,
        "home_refuel_min": s.home_refuel_min or 0,
        "flying_min": s.flying_min, "passengers": s.passengers, "cargo_kg": s.cargo_kg,
        "priority": s.priority, "demand_day": s.demand_day, "pool": s.pool,
        "actual_min": actual_min, "halt_min": s.halt_min or 0, "stops": stops,
        "baqs": sorted({f["baq"] for st in stops for f in st["for"]}, key=fmn_key),
        "end_base": s.end_base or s.base, "from_to": s.end_base is not None,
        "visits": route,
        # total load: 1 unit per passenger, cargo kg / unit weight (100 kg)
        "load_units": load_units(s.passengers, s.cargo_kg, unit_kg),
        "load_kg": load_kg(s.passengers, s.cargo_kg, unit_kg),
        "unit_kg": unit_kg,
        "completion": s.completion or "", "completion_note": s.completion_note or "",
        "completed_by": s.completed_by or "", "completed_at": s.completed_at,
        "flown_passengers": s.flown_passengers, "flown_cargo_kg": s.flown_cargo_kg,
    }


def for_baq(sortie: dict[str, Any], username: str) -> dict[str, Any] | None:
    """The sortie as a BAQ sees it, or None if it carries none of that BAQ's demand. Only
    that BAQ's own loads are left in: other BAQs' passengers and cargo are taken out of the
    stops, the pick-ups and set-downs and the totals."""
    stops = []
    for st in sortie["stops"]:
        own = [f for f in st["for"] if f["baq"] == username]
        if own:
            stops.append(st | {"for": own, "mine": True,
                               "passengers": sum(f["passengers"] for f in own),
                               "cargo_kg": round(sum(f["cargo_kg"] for f in own), 2)})
    if not stops:
        return None
    pax = sum(st["passengers"] for st in stops)
    cargo = round(sum(st["cargo_kg"] for st in stops), 2)
    unit_kg = sortie.get("unit_kg") or 100.0
    visits = []
    for pt in sortie.get("visits", []):
        keep = {}
        for side in ("pick", "drop"):
            loads = []
            for ld in pt[side]:
                own = [f for f in ld["for"] if f["baq"] == username]
                if own:
                    p = sum(f["passengers"] for f in own)
                    c = round(sum(f["cargo_kg"] for f in own), 2)
                    loads.append(ld | {"for": own, "passengers": p, "cargo_kg": c})
            keep[side] = loads
        mine = bool(keep["pick"] or keep["drop"])
        # what is on board includes other BAQs' loads: not shown to a BAQ
        visits.append(pt | keep | {"mine": mine, "on_board_units": None, "on_board_kg": None})
    if len(sortie.get("baqs") or []) > 1:
        # what was flown in all is the other BAQs' business too
        sortie = sortie | {"flown_passengers": None, "flown_cargo_kg": None}
    return sortie | {"stops": stops, "visits": visits, "passengers": pax, "cargo_kg": cargo,
                     "load_units": round(pax + cargo / unit_kg, 2),
                     "load_kg": round(pax * unit_kg + cargo, 2),
                     "baqs": [username], "my_passengers": pax, "my_cargo_kg": cargo,
                     "own_only": True}


# ---- route sheets --------------------------------------------------------------------

def route_text(s: dict[str, Any], arrow: str = " → ") -> str:
    if s.get("visits"):
        return arrow.join(pt["place"] for pt in s["visits"])
    pads = list(dict.fromkeys(x["helipad"] for x in s["stops"])) or s["helipad"].split(" > ")
    return arrow.join([s["base"], *pads, s["base"]])


def _load(p: float, c: float) -> str:
    parts = []
    if p:
        parts.append(f"{int(p)} Psg")
    if c:
        parts.append(f"{c:g} kg")
    return " + ".join(parts) or "-"


def total_load(s: dict[str, Any]) -> str:
    return f"{s.get('load_units', 0):g} units ({s.get('load_kg', 0):g} kg)"


def _stop_lines(s: dict[str, Any], baq_names: dict[str, str]) -> list[str]:
    if s.get("from_to"):
        return _visit_lines(s, baq_names)
    lines = []
    by_pad: dict[str, list[dict[str, Any]]] = {}
    for x in s["stops"]:
        by_pad.setdefault(x["helipad"], []).append(x)
    for pad, xs in by_pad.items():
        p = sum(x["passengers"] for x in xs)
        c = sum(x["cargo_kg"] for x in xs)
        who = sorted({baq_names.get(f["baq"], _who(f["baq"])) for x in xs for f in x["for"]}, key=fmn_key)
        prio = "I" if any(x["priority"] == "I" for x in xs) else "II"
        at = xs[0]["arrive_hhmm"]
        if xs[0]["depart_hhmm"] != at:
            at += f"-{xs[0]['depart_hhmm']}"
        lines.append(f"{pad} {at}: {_load(p, c)} "
                     f"(P-{prio}){' for ' + ', '.join(who) if who else ''}")
    return lines


def _visit_lines(s: dict[str, Any], baq_names: dict[str, str]) -> list[str]:
    """A From -> To sortie, place by place: what is set down and picked up, and what is on
    board after."""
    def loads(items, word, side):
        if not items:
            return ""
        p = sum(x["passengers"] for x in items)
        c = sum(x["cargo_kg"] for x in items)
        ends = ", ".join(dict.fromkeys(x[side] + trip_tag(x) for x in items))
        who = sorted({baq_names.get(f["baq"], _who(f["baq"])) for x in items for f in x["for"]}, key=fmn_key)
        return (f"{word} {_load(p, c)} ({'to' if side == 'to' else 'from'} {ends})"
                + (f" for {', '.join(who)}" if who else ""))
    lines = []
    for pt in s["visits"]:
        at = pt["arrive_hhmm"] + (f"-{pt['depart_hhmm']}" if pt["depart"] != pt["arrive"] else "")
        parts = [x for x in (loads(pt["drop"], "drop", "from"), loads(pt["pick"], "pick up", "to"))
                 if x]
        if not parts:
            continue
        shown = pt["kind"] != "landing" and pt.get("on_board_units") is not None
        board = f"; on board {pt['on_board_units']:g} Units" if shown else ""
        lines.append(f"{pt['place']} {at}: {'; '.join(parts)}{board}")
    return lines


def _day(d: Any) -> date:
    return d if isinstance(d, date) else date.fromisoformat(str(d))


def _group(sorties: Iterable[dict[str, Any]]) -> dict[str, dict[date, list[dict[str, Any]]]]:
    out: dict[str, dict[date, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for s in sorted(sorties, key=lambda s: (s["aircraft"], _day(s["day"]), s["takeoff"])):
        out[s["aircraft"]][_day(s["day"])].append(s)
    return out


def _who(username: str) -> str:
    from vhot.names import formation
    return formation(username)


def routes_xlsx(title: str, subtitle: str, sorties: list[dict[str, Any]]) -> bytes:
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    navy = "#1F3A5F"
    f = {
        "title": wb.add_format({"bold": True, "font_size": 15, "font_color": navy}),
        "note": wb.add_format({"italic": True, "font_color": "#555555"}),
        "head": wb.add_format({"bold": True, "font_color": "white", "bg_color": navy, "border": 1,
                               "text_wrap": True, "valign": "top"}),
        "day": wb.add_format({"bold": True, "bg_color": "#E8EEF5", "border": 1}),
        "cell": wb.add_format({"border": 1, "border_color": "#D0D7DE", "valign": "top",
                               "text_wrap": True}),
        "num": wb.add_format({"border": 1, "border_color": "#D0D7DE", "valign": "top",
                              "num_format": "0.00"}),
        "p1": wb.add_format({"border": 1, "border_color": "#D0D7DE", "valign": "top",
                             "bg_color": "#FDE2E1"}),
    }
    groups = _group(sorties)

    ws = wb.add_worksheet("Summary")
    ws.write(0, 0, f"{APP_NAME} - {title}", f["title"])
    ws.write(1, 0, subtitle, f["note"])
    ws.write(2, 0, "Times are local, 24-hour clock.", f["note"])
    heads = ("Helicopter", "Days", "Sorties", "Psg", "Cargo (kg)", "Total load (Units)",
             "Total load (kg)", "Flying (h)")
    for c, h in enumerate(heads):
        ws.write(4, c, h, f["head"])
    r = 4
    for ac, days in groups.items():
        items = [s for d in days.values() for s in d]
        r += 1
        ws.write(r, 0, ac, f["cell"])
        ws.write(r, 1, len(days), f["cell"])
        ws.write(r, 2, len(items), f["cell"])
        ws.write(r, 3, sum(s["passengers"] for s in items), f["cell"])
        ws.write(r, 4, sum(s["cargo_kg"] for s in items), f["cell"])
        ws.write(r, 5, round(sum(s.get("load_units", 0) for s in items), 2), f["cell"])
        ws.write(r, 6, round(sum(s.get("load_kg", 0) for s in items), 1), f["cell"])
        ws.write_number(r, 7, round(sum(s["flying_min"] for s in items) / 60, 2), f["num"])
    if not groups:
        ws.write(5, 0, "No sorties.", f["note"])
    ws.set_column(0, 0, 14)
    ws.set_column(1, 7, 12)

    cols = ("Day", "Sortie", "Take-off", "Route", "Stop", "Picked up at", "Set down at", "Arrive",
            "Depart", "Psg", "Cargo (kg)", "Priority", "For (BAQ)", "Landing", "Note",
            "Flying (h)", "Total load")
    widths = (11, 7, 9, 34, 5, 11, 11, 8, 8, 10, 10, 8, 18, 9, 22, 10, 18)
    for ac, days in groups.items():
        ws = wb.add_worksheet(ac[:31])
        ws.write(0, 0, f"{ac} route sheet", f["title"])
        ws.write(1, 0, subtitle, f["note"])
        for c, (h, w) in enumerate(zip(cols, widths)):
            ws.write(3, c, h, f["head"])
            ws.set_column(c, c, w)
        ws.freeze_panes(4, 0)
        r = 3
        for d, items in days.items():
            r += 1
            fly = sum(s["flying_min"] for s in items) / 60
            ws.merge_range(r, 0, r, len(cols) - 1,
                           f"{d:%a %d %b %Y}: {len(items)} sortie(s), {fly:.2f} flying h", f["day"])
            for n, s in enumerate(items, start=1):
                then = (f"fly home to {s['return_to']} by {s['home_by_hhmm']}" if s["return_to"] else "")
                if refuel_notes(s):
                    then = "; ".join(refuel_notes(s)) + ("; " + then if then else "")
                if s["transit_from"]:
                    then = f"(came from {s['transit_from']} at {clock(s['transit_depart'])}) " + then
                for k, x in enumerate(s["stops"] or [{}], start=1):
                    r += 1
                    fmt = f["p1"] if x.get("priority") == "I" else f["cell"]
                    first = k == 1
                    values = [f"{d:%d %b %Y}", n, s["takeoff_hhmm"] if first else "",
                              route_text(s) if first else "", k, x.get("from") or s["base"],
                              x.get("helipad", ""),
                              x.get("arrive_hhmm", ""), x.get("depart_hhmm", ""),
                              x.get("passengers", 0), x.get("cargo_kg", 0), x.get("priority", ""),
                              ", ".join(_who(w["baq"]) for w in x.get("for", [])),
                              s["landing_hhmm"] if first else "", then if first else ""]
                    for c, v in enumerate(values):
                        ws.write(r, c, v, fmt)
                    if first:
                        ws.write_number(r, 15, round(s["flying_min"] / 60, 2), f["num"])
                        ws.write(r, 16, total_load(s), fmt)
                    else:
                        ws.write(r, 15, "", fmt)
                        ws.write(r, 16, "", fmt)
        ws.autofilter(3, 0, r, len(cols) - 1)
    wb.close()
    return buf.getvalue()


NAVY = (0.122, 0.227, 0.373)
LIGHT = (0.91, 0.933, 0.961)
P1 = (0.992, 0.886, 0.882)
GREY = (0.33, 0.33, 0.33)


def routes_csv(title: str, subtitle: str, sorties: list[dict[str, Any]]) -> bytes:
    """Every sortie as one CSV row, helicopter-wise (sorted by helicopter, day, take-off)."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([f"{APP_NAME} - {title}", subtitle])
    w.writerow(["Helicopter", "Date", "Sortie", "Take-off", "Landing", "Route", "Stops",
                "Priority", "Psg", "Cargo kg", "Total load (Units)", "Total load (kg)",
                "Flying h", "Note"])
    names: dict[str, str] = {}
    for ac, days in _group(sorties).items():
        for d, items in days.items():
            for n, s in enumerate(items, start=1):
                then = []
                if s["transit_from"]:
                    then.append(f"from {s['transit_from']} {clock(s['transit_depart'])}")
                if s["return_to"]:
                    then.append(f"home to {s['return_to']} by {s['home_by_hhmm']}")
                then.extend(refuel_notes(s))
                w.writerow([ac, d.isoformat(), n, s["takeoff_hhmm"], s["landing_hhmm"],
                            route_text(s, " -> "), " | ".join(_stop_lines(s, names)),
                            s["priority"], s["passengers"], f"{s['cargo_kg']:g}",
                            f"{s.get('load_units', 0):g}", f"{s.get('load_kg', 0):g}",
                            f"{s['flying_min'] / 60:.2f}", "; ".join(then)])
    return ("\ufeff" + out.getvalue()).encode()


def routes_pdf(title: str, subtitle: str, sorties: list[dict[str, Any]]) -> bytes:
    """Printable route sheets: a page (or more) per helicopter, sorties by day."""
    doc = PdfDoc(title=f"{APP_NAME} - {title}")
    W, H, M = doc.width, doc.height, 32.0
    cols = [("No.", 26), ("Take-off", 46), ("Route", 175), ("Stops: time, load, for", 265),
            ("Landing", 46), ("Note", 105), ("Flying h", 45), ("Total load", 70)]
    size, lh = 8.0, 11.0
    groups = _group(sorties)
    names: dict[str, str] = {}
    page_no = 0

    def header(ac: str, cont: bool) -> float:
        nonlocal page_no
        doc.new_page()
        page_no += 1
        doc.rect(0, 0, W, 46, fill=NAVY)
        doc.text(M, 20, f"{APP_NAME} - {title}", 13, True, (1, 1, 1))
        doc.text(M, 36, fit(subtitle, W - 2 * M - 120, 8.5), 8.5, False, (0.85, 0.9, 0.95))
        doc.text(W - M - 70, 20, f"Page {page_no}", 9, False, (1, 1, 1))
        doc.text(M, 70, f"{ac} route sheet{' (continued)' if cont else ''}", 14, True, NAVY)
        y = 82.0
        doc.rect(M, y, W - 2 * M, 16, fill=NAVY)
        x = M
        for name, w in cols:
            doc.text(x + 3, y + 11, name, 8, True, (1, 1, 1))
            x += w
        return y + 16

    def footer() -> None:
        """Since 1.9.0 nothing: the download holds only the report."""

    if not groups:
        header("No sorties", False)
        doc.text(M, 120, "There are no sorties for this selection.", 11)
        footer()
        return doc.output()

    for ac, days in groups.items():
        y = header(ac, False)
        footer()
        total_items = [s for d in days.values() for s in d]
        doc.text(M + 250, 70, f"{len(total_items)} sorties - {sum(s['passengers'] for s in total_items)} Psg - "
                 f"{sum(s['cargo_kg'] for s in total_items):g} kg - total load "
                 f"{round(sum(s.get('load_units', 0) for s in total_items), 2):g} units - "
                 f"{sum(s['flying_min'] for s in total_items) / 60:.2f} flying h", 9, False, GREY)
        for d, items in days.items():
            if y + 18 + lh > H - 30:
                y = header(ac, True)
                footer()
            doc.rect(M, y, W - 2 * M, 15, fill=LIGHT)
            fly = sum(s["flying_min"] for s in items) / 60
            doc.text(M + 4, y + 11, f"{d:%A %d %b %Y}  -  {len(items)} sortie(s), {fly:.2f} flying h",
                     8.5, True, NAVY)
            y += 15
            for n, s in enumerate(items, start=1):
                stops = _stop_lines(s, names)
                then = []
                if s["transit_from"]:
                    then.append(f"from {s['transit_from']} {clock(s['transit_depart'])}")
                if s["return_to"]:
                    then.append(f"home to {s['return_to']} by {s['home_by_hhmm']}")
                then.extend(refuel_notes(s))
                rows = max(2, len(stops), len(then))
                h = rows * lh + 4
                if y + h > H - 30:
                    y = header(ac, True)
                    footer()
                if s["priority"] == "I":
                    doc.rect(M, y, cols[0][1], h, fill=P1)
                cells = [[str(n)], [s["takeoff_hhmm"]], [route_text(s, " -> ")], stops,
                         [s["landing_hhmm"]], then, [f"{s['flying_min'] / 60:.2f}"],
                         [f"{s.get('load_units', 0):g} units", f"({s.get('load_kg', 0):g} kg)"]]
                x = M
                for (name, w), lines in zip(cols, cells):
                    for k, t in enumerate(lines):
                        doc.text(x + 3, y + 9 + k * lh, fit(t, w - 6, size), size)
                    x += w
                y += h
                doc.line(M, y, W - M, y)
    return doc.output()
