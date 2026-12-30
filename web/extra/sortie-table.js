/* VAJR UDAAN 1.4.0 - the sortie table (Approved Sorties, and each plan's page), fitted to the
 * screen: no scrolling to the right.
 *
 * It replaces the bundle's own sortie table (function Vg; apply.py renames the original to
 * Vg_orig, unused). 14 columns become 10, with nothing left out:
 *   Sortie + BAQ in one column; Take-off + Landing in "Time"; Psg + Cargo kg + Total load in
 *   "Load". Status, with the Heptr Management Officer's "Mark done" / "Change" for each
 *   sortie, is always in view.
 *
 * 1.9.0: the Heptr Management Officer marks every sortie of a day still awaiting its report
 * "Not completed" at once (the day did not fly); the reason is optional.
 *
 * Uses the bundle's own names: a (JSX runtime), z (React), Iy (stop lines), Py (route
 * steps), zg (roman numeral), Ne (date), $n (priority badge), Eo / Fe (numbers), ev (notes),
 * tv (status badge), av (completion form), Tg (today), nl (manager's helicopters), lv (BAQ).
 */
function Vg({ sorties: c, showWho: o, mineOnly: d, mayComplete: r, onChanged: f }) {
  const [open, setOpen] = z.useState(null),
    [pick, setPick] = z.useState(null),
    [busy, setBusy] = z.useState(null),
    [err, setErr] = z.useState(null),
    [bulk, setBulk] = z.useState(null),          // the day being marked "not completed" at once
    [bulkNote, setBulkNote] = z.useState(""),
    [bulkBusy, setBulkBusy] = z.useState(!1),
    [bulkErr, setBulkErr] = z.useState(null),
    mine = nl(),
    COLS = 10,
    rows = [...c].sort((A, B) => A.day.localeCompare(B.day) || A.takeoff - B.takeoff);
  if (!rows.length) return a.jsx("p", { className: "muted pad", children: "No sorties in these dates." });
  const days = [...new Set(rows.map((s) => s.day))],
    sum = (list, k) => list.reduce((t, s) => t + (s[k] ?? 0), 0),
    today = Tg(),
    loadCell = (psg, kg, units, ukg) =>
      a.jsxs("div", {
        className: "st-load",
        children: [
          a.jsxs("div", { children: [a.jsx("strong", { children: psg }), " Psg"] }),
          kg ? a.jsxs("div", { children: [Eo(kg), " kg"] }) : null,
          a.jsxs("div", { className: "muted small nowrap", children: [Eo(units), " Units", ukg != null ? ` · ${Eo(ukg)} kg` : ""] }),
        ],
      }),
    total = (label, list, cls) =>
      a.jsxs("tr", {
        className: cls,
        children: [
          a.jsx("td", { colSpan: 6, children: label }),
          a.jsx("td", { className: "num", children: loadCell(sum(list, "passengers"), sum(list, "cargo_kg"), sum(list, "load_units"), null) }),
          a.jsx("td", { className: "num", children: Fe(sum(list, "flying_min"), 2) }),
          a.jsx("td", { colSpan: 2 }),
        ],
      }),
    // the day's reports at a glance, once the day has come: "3 completed · 1 not completed · 1 awaiting report"
    reported = (list) => {
      if (list[0].day > today) return "";
      const n = (k) => list.filter((s) => (s.completion ?? "") === k).length,
        parts = [["completed", "completed"], ["amended", "amended"], ["not_completed", "not completed"], ["", "awaiting report"]]
          .filter(([k]) => n(k) > 0).map(([k, t]) => `${n(k)} ${t}`);
      return parts.length ? ` · ${parts.join(" · ")}` : "";
    },
    mayMark = (s) => r && mine.aircraft(s.aircraft),
    due = (list) => list.filter((s) => mayMark(s) && s.day <= today && !s.completion),
    markAll = async (list) => {
      setBulkBusy(!0); setBulkErr(null);
      let done = 0;
      try {
        for (const s of list) {
          await se.complete(s.id, { status: "not_completed", note: bulkNote.trim(), flown_h: 0, passengers: null, cargo_kg: null });
          done += 1;
        }
        setBulk(null); setBulkNote("");
      } catch (e) { setBulkErr(`${done} of ${list.length} marked; then: ${e.message}`); }
      setBulkBusy(!1);
      f?.();
    },
    bulkRow = (day, list) => {
      const left = due(list);
      if (left.length < 2) return null;     // one sortie: its own buttons do it
      return a.jsx("tr", { className: "st-bulk", children: a.jsx("td", { colSpan: COLS, children: bulk !== day
        ? a.jsx("button", { className: "btn tiny st-no", onClick: () => { setBulk(day); setBulkNote(""); setBulkErr(null); },
            title: "The day's sorties did not fly: mark every sortie of this day still awaiting its report as not completed",
            children: `✗ Not completed: all ${left.length} sortie(s) of ${Ne(day)} still awaiting report` })
        : a.jsxs("div", { className: "st-bulk-form", children: [
            a.jsxs("strong", { children: ["Mark ", left.length, " sortie(s) of ", Ne(day), " not completed"] }),
            a.jsx("input", { value: bulkNote, maxLength: 500, placeholder: "Remarks (optional), e.g. weather", onChange: (e) => setBulkNote(e.target.value) }),
            a.jsx("button", { className: "btn tiny danger", disabled: bulkBusy, onClick: () => markAll(left), children: bulkBusy ? "Saving…" : `Mark ${left.length} not completed` }),
            a.jsx("button", { className: "btn tiny", disabled: bulkBusy, onClick: () => setBulk(null), children: "Cancel" }),
            a.jsx("span", { className: "muted small", children: "Their loads go back to the DIV_AQ as a demand list, for approval and the next plan." }),
            bulkErr && a.jsx("div", { className: "bad-text small", children: bulkErr })] }) }) }, `b${day}`);
    },
    statusCell = (s) =>
      a.jsxs("td", {
        className: "st-status",
        children: [
          a.jsx(tv, { s }),
          mayMark(s) && s.day > today && a.jsx("div", { className: "muted small mt-xs", children: "Report on the day" }),
          // reported: "Change"; not yet: Completed (one click), Amended / Not completed (the form,
          // with that choice picked). The form itself (av) has all three choices.
          mayMark(s) && s.day <= today && (s.completion || open === s.id
            ? a.jsx("button", {
                className: "btn tiny mt-xs",
                onClick: () => { setPick(null); setOpen(open === s.id ? null : s.id); },
                children: open === s.id ? "Close" : "Change",
              })
            : a.jsxs("div", { className: "st-report", children: [
                a.jsx("button", { className: "btn tiny primary", disabled: busy === s.id, title: "Flown as planned: saves at once",
                  onClick: () => { setBusy(s.id); setErr(null);
                    se.complete(s.id, { status: "completed", note: "", flown_h: Math.round(s.flying_min / 60 * 100) / 100, passengers: null, cargo_kg: null })
                      .then(() => f?.()).catch((e) => setErr({ id: s.id, msg: e.message })).finally(() => setBusy(null)); },
                  children: busy === s.id ? "Saving\u2026" : "\u2713 Completed" }),
                a.jsx("button", { className: "btn tiny", title: "Flown, but not as planned: fewer loads or other times",
                  onClick: () => { setPick("amended"); setOpen(s.id); }, children: "Amended" }),
                a.jsx("button", { className: "btn tiny st-no", title: "Did not fly, or turned back; its loads go back to the DIV_AQ as demand",
                  onClick: () => { setPick("not_completed"); setOpen(s.id); }, children: "\u2717 Not completed" }),
                err && err.id === s.id && a.jsx("div", { className: "bad-text small", children: err.msg })] })),
        ],
      });
  return a.jsx("div", {
    className: "table-wrap",
    children: a.jsxs("table", {
      className: "table sortie-table fit bordered",
      children: [
        a.jsx("thead", {
          children: a.jsxs("tr", {
            children: [
              a.jsx("th", { children: "Date" }),
              a.jsx("th", { className: "center", children: o ? "Sortie / BAQ" : "Sortie" }),
              a.jsxs("th", { children: ["Time", a.jsx("div", { className: "th-sub", children: "take-off → landing" })] }),
              a.jsx("th", { children: "Route" }),
              a.jsxs("th", {
                className: "stops-head",
                children: [
                  d ? "Your loads at each stop" : "Stops",
                  a.jsxs("div", { className: "stops-cols", children: [a.jsx("span", { children: "Dest" }), a.jsx("span", { children: "Drop" }), a.jsx("span", { children: "Load" })] }),
                ],
              }),
              a.jsx("th", { className: "center", title: "Priority", children: "Pri" }),
              a.jsxs("th", { className: "num", children: ["Load", a.jsx("div", { className: "th-sub", children: "Psg · kg · Units" })] }),
              a.jsx("th", { className: "num", children: "Flying h" }),
              a.jsx("th", { children: "Note" }),
              a.jsx("th", { children: "Status" }),
            ],
          }),
        }),
        a.jsxs("tbody", {
          children: [
            days.map((day) => {
              const list = rows.filter((s) => s.day === day);
              return [
                ...list.flatMap((s, i) => {
                  const stops = Iy(s),
                    end = s.end_base ?? s.base,
                    out = [
                      a.jsxs("tr", {
                        className: `${i === 0 ? "day-start" : ""} st-${s.completion || "planned"}`,
                        children: [
                          a.jsx("td", { className: "nowrap", children: i === 0 ? a.jsx("strong", { children: Ne(s.day) }) : "" }),
                          a.jsxs("td", {
                            className: "center",
                            children: [
                              a.jsx("span", { className: "sortie-no", children: zg(i + 1) }),
                              o && a.jsx("div", { className: "st-who", children: lv(s) }),
                            ],
                          }),
                          a.jsxs("td", {
                            className: "nowrap",
                            children: [
                              a.jsxs("strong", { children: [s.takeoff_hhmm, " → ", s.landing_hhmm] }),
                              a.jsx("div", { className: "muted small", children: end === s.base ? s.base : `${s.base} → ${end}` }),
                            ],
                          }),
                          a.jsx("td", {
                            className: "route-steps",
                            children: a.jsx("ol", {
                              children: Py(s).map((t, j, all) =>
                                a.jsx("li", { className: t.startsWith("(via") ? "via" : j === 0 ? "start" : j === all.length - 1 ? "end" : "mid", children: t }, j)),
                            }),
                          }),
                          a.jsx("td", {
                            className: "stops-cell",
                            children: a.jsx("table", {
                              className: "inner-stops",
                              children: a.jsx("tbody", {
                                children: stops.map((t, j) =>
                                  a.jsxs("tr", {
                                    className: `sl-${t.kind}${t.mine ? " mine" : ""}`,
                                    children: [
                                      a.jsxs("td", { className: "is-stop", children: [a.jsx("strong", { children: t.place }), a.jsx("div", { className: "muted small", children: t.time })] }),
                                      a.jsxs("td", { className: "is-drop", children: [t.action, t.who && a.jsx("div", { className: "muted small", children: t.who })] }),
                                      a.jsx("td", { className: "is-load", children: t.load.map((x, k) => a.jsx("div", { className: "nowrap", children: x }, k)) }),
                                    ],
                                  }, j)),
                              }),
                            }),
                          }),
                          a.jsx("td", { className: "center", children: a.jsx($n, { p: s.priority, short: !0 }) }),
                          a.jsx("td", { className: "num", children: loadCell(s.passengers, s.cargo_kg, s.load_units ?? 0, s.load_kg ?? 0) }),
                          a.jsx("td", { className: "num", children: Fe(s.flying_min, 2) }),
                          a.jsx("td", { className: "note-cell small", children: ev(s).map((t, j) => a.jsx("div", { children: t }, j)) }),
                          statusCell(s),
                        ],
                      }, s.id),
                    ];
                  if (mayMark(s) && open === s.id)
                    out.push(a.jsx("tr", {
                      className: "completion-row",
                      children: a.jsx("td", { colSpan: COLS, children: a.jsx(av, { s, pick, onDone: () => { setOpen(null); setPick(null); f?.(); } }, s.id + (pick || "")) }),
                    }, `c${s.id}`));
                  return out;
                }),
                a.jsx(z.Fragment, { children: total(`Total ${Ne(day)} · ${list.length} sortie(s)${reported(list)}`, list, "total day-total") }, `t${day}`),
                bulkRow(day, list),
              ];
            }),
            total(`Grand total · ${rows.length} sortie(s) · ${days.length} day(s)`, rows, "total grand-total"),
          ],
        }),
      ],
    }),
  });
}
