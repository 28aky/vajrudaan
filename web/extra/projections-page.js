/* VAJR UDAAN 1.7.0 - "Projections" page (DIV_AQ, ADMIN): a month calendar.
 *
 * web/extra/apply.py inserts this function into the bundle's module scope, adds
 * "Projections" to the top bar after "Air Maint Report", and routes #/projections to it.
 * It uses the bundle's own names: a (JSX runtime), z (React), ve (error note), We (loading).
 *
 * Server side: GET /api/projections?month=YYYY-MM (vhot.projections).
 * Green, top right of a day gone: passengers and time flown. Red, today and the days ahead:
 * about how many passengers the free hours can carry, and those hours; under it the
 * helicopters available and what approved plans already fly that day.
 */
function PJv() {
  const [month, setMonth] = z.useState(null),
    [d, setD] = z.useState(null),
    [err, setErr] = z.useState(null),
    [tab, setTab] = z.useState("calendar");
  z.useEffect(() => {
    let live = !0;
    setErr(null);
    fetch(`/api/projections${month ? `?month=${month}` : ""}`, { credentials: "same-origin" })
      .then(r => r.ok ? r.json() : r.json().then(j => Promise.reject(new Error(j.detail || r.statusText))))
      .then(j => { live && setD(j); }).catch(e => { live && setErr(e.message); });
    return () => { live = !1; };
  }, [month]);
  const hm = m => `${Math.floor(m / 60)}h ${String(Math.round(m % 60)).padStart(2, "0")}m`;
  const shift = (ym, k) => { const [y, m] = ym.split("-").map(Number); const x = new Date(Date.UTC(y, m - 1 + k, 1));
    return `${x.getUTCFullYear()}-${String(x.getUTCMonth() + 1).padStart(2, "0")}`; };
  if (err && !d) return a.jsx(ve, { error: err });
  if (!d) return a.jsx(We, {});
  const cur = d.month,
    seasonFirst = d.season.start.slice(0, 7), seasonLast = d.season.end.slice(0, 7),
    title = new Date(d.first + "T00:00:00").toLocaleDateString("en-GB", { month: "long", year: "numeric" }),
    lead = (new Date(d.first + "T00:00:00").getDay() + 6) % 7,
    t = d.totals;
  const cells = [...Array(lead).fill(null), ...d.days];
  while (cells.length % 7) cells.push(null);
  const dayCell = (x, i) => {
    if (!x) return a.jsx("div", { className: "pj-cell pj-blank" }, "b" + i);
    const n = Number(x.day.slice(8)), f = x.flown, av = x.available, pl = x.planned;
    const cls = ["pj-cell", x.in_season ? "" : "pj-off", x.today ? "pj-today" : "", x.past ? "pj-past" : ""].join(" ");
    const tip = av ? av.by_heli.map(h => `${h.id}: ${h.limit_min ? `${hm(h.free_min)} free of ${hm(h.limit_min)}, about ${h.pax} pax` : "not flying"}`).join("\n") : "";
    return a.jsxs("div", { className: cls, children: [
      a.jsxs("div", { className: "pj-top", children: [
        a.jsx("span", { className: "pj-num", children: n }),
        a.jsxs("span", { className: "pj-badges", children: [
          f && (f.sorties > 0 || x.past) && a.jsxs("span", { className: "pj-badge pj-green", title: `Flown: ${f.sorties} sortie(s), ${f.pax} passengers, ${f.cargo_t} t cargo, ${hm(f.min)}`, children: [
            a.jsxs("strong", { children: [f.pax, " pax"] }), " \u00b7 ", hm(f.min)] }),
          av && !av.no_flying && a.jsxs("span", { className: "pj-badge pj-red", title: tip, children: [
            a.jsxs("strong", { children: ["\u2248", av.pax, " pax"] }), " \u00b7 ", hm(av.free_min)] })] })] }),
      a.jsxs("div", { className: "pj-body", children: [
        f && f.sorties > 0 && a.jsxs("div", { className: "pj-line pj-g", children: [f.sorties, " flown", f.cargo_t ? ` \u00b7 ${f.cargo_t} t` : ""] }),
        f && f.not_completed > 0 && a.jsxs("div", { className: "pj-line pj-r", children: [f.not_completed, " not completed"] }),
        f && x.past && f.not_reported > 0 && a.jsxs("div", { className: "pj-line pj-warn", children: [f.not_reported, " not reported"] }),
        av && (av.no_flying ? a.jsxs("div", { className: "pj-line pj-nofly", children: ["No flying \u00b7 ", av.no_flying] })
          : a.jsxs("div", { className: "pj-line pj-r", title: tip, children: [av.helis, "/", av.of, " heptrs free"] })),
        pl && a.jsxs("div", { className: "pj-line pj-plan", title: `Approved plans already fly ${pl.sorties} sortie(s): ${pl.pax} passengers, ${pl.cargo_t} t cargo, ${hm(pl.min)}`, children: [
          "Planned ", pl.pax, " pax \u00b7 ", hm(pl.min)] })] })] }, x.day);
  };
  // since 1.9.0: the month as a report, completed (green) or forecast (red)
  const report = (kind) => {
    const done = kind === "completed",
      list = d.days.filter((x) => (done ? x.flown : x.available)),
      heads = done ? ["Date", "Sorties flown", "Pax", "Cargo (t)", "Time flown", "Not completed", "Not reported"]
        : ["Date", "Heptrs free", "Free hours", "Pax can be flown (est)", "Already planned", "Remarks"],
      add = (k) => list.reduce((t, x) => t + (x.flown?.[k] ?? 0), 0),
      pl = list.filter((x) => x.planned),
      plan = (p) => `${p.sorties} sortie(s), ${p.pax} pax, ${hm(p.min)}`;
    return a.jsxs("section", { className: `card am-card pj-rep ${done ? "pj-rep-g" : "pj-rep-r"}`, children: [
      a.jsx("div", { className: "am-title", children: `PROJECTIONS - ${done ? "COMPLETED (FLOWN)" : "FORECAST (CAN STILL BE FLOWN)"}: ${title.toUpperCase()}` }),
      a.jsxs("table", { className: "am-table", children: [
        a.jsx("thead", { children: a.jsx("tr", { children: heads.map((h) => a.jsx("th", { children: h }, h)) }) }),
        a.jsxs("tbody", { children: [
          !list.length && a.jsx("tr", { children: a.jsx("td", { colSpan: heads.length, className: "muted", children: done ? "No days flown yet in this month." : "No days ahead in this month." }) }),
          ...list.map((x) => done
            ? a.jsxs("tr", { className: x.flown.sorties ? "am-flown" : "", children: [
                a.jsx("td", { className: "am-bde", children: Ne(x.day) }), a.jsx("td", { children: x.flown.sorties }),
                a.jsx("td", { children: x.flown.pax }), a.jsx("td", { children: Number(x.flown.cargo_t).toFixed(3) }),
                a.jsx("td", { children: hm(x.flown.min) }), a.jsx("td", { children: x.flown.not_completed }),
                a.jsx("td", { children: x.flown.not_reported })] }, x.day)
            : a.jsxs("tr", { children: [
                a.jsxs("td", { className: "am-bde", children: [Ne(x.day), x.today ? " (today)" : ""] }),
                a.jsx("td", { children: `${x.available.helis}/${x.available.of}` }),
                a.jsx("td", { children: hm(x.available.free_min) }), a.jsx("td", { children: `≈${x.available.pax}` }),
                a.jsx("td", { children: x.planned ? plan(x.planned) : "-" }),
                a.jsx("td", { children: x.available.no_flying ? `No flying: ${x.available.no_flying}` : "" })] }, x.day)),
          list.length > 0 && (done
            ? a.jsxs("tr", { className: "am-total", children: [a.jsx("td", { children: "Total" }), a.jsx("td", { children: add("sorties") }),
                a.jsx("td", { children: add("pax") }), a.jsx("td", { children: add("cargo_t").toFixed(3) }), a.jsx("td", { children: hm(add("min")) }),
                a.jsx("td", { children: add("not_completed") }), a.jsx("td", { children: add("not_reported") })] })
            : a.jsxs("tr", { className: "am-total", children: [a.jsx("td", { children: "Total" }), a.jsx("td", {}),
                a.jsx("td", { children: hm(list.reduce((t, x) => t + x.available.free_min, 0)) }),
                a.jsx("td", { children: `≈${list.reduce((t, x) => t + x.available.pax, 0)}` }),
                a.jsx("td", { children: pl.length ? plan({ sorties: pl.reduce((t, x) => t + x.planned.sorties, 0), pax: pl.reduce((t, x) => t + x.planned.pax, 0), min: pl.reduce((t, x) => t + x.planned.min, 0) }) : "-" }),
                a.jsx("td", {})] }))] })] })] });
  };
  return a.jsxs(a.Fragment, { children: [
    a.jsx("div", { className: "page-head", children: a.jsxs("div", { children: [
      a.jsx("h1", { children: "Projections" }),
      a.jsx("p", { className: "muted", children: "The month at a glance. Green: passengers and time flown, as the Heptr Management Officer reported them. " +
        "Red, today and the days ahead: about how many passengers can still be flown and the flying hours still free (the helicopters' hours " +
        "from the Weekly report and Daily availability, less what approved plans already fly)." })] }) }),
    a.jsxs("section", { className: "card pj-bar", children: [
      a.jsxs("div", { className: "pj-nav", children: [
        a.jsx("button", { type: "button", className: "btn", disabled: cur <= seasonFirst, onClick: () => setMonth(shift(cur, -1)), children: "\u25C0 Previous month" }),
        a.jsx("h2", { children: title }),
        a.jsx("button", { type: "button", className: "btn", disabled: cur >= seasonLast, onClick: () => setMonth(shift(cur, 1)), children: "Next month \u25B6" }),
        a.jsx("button", { type: "button", className: "btn", onClick: () => setMonth(null), children: "This month" })] }),
      a.jsxs("div", { className: "pj-sum", children: [
        a.jsxs("div", { className: "pj-stat pj-g", children: [a.jsx("span", { children: "Flown this month" }),
          a.jsxs("strong", { children: [t.flown_pax, " pax \u00b7 ", hm(t.flown_min)] }),
          a.jsxs("small", { children: [t.flown_sorties, " sorties \u00b7 ", t.flown_cargo_t, " t cargo"] })] }),
        a.jsxs("div", { className: "pj-stat pj-r", children: [a.jsx("span", { children: "Can still be flown this month" }),
          a.jsxs("strong", { children: ["\u2248", t.free_pax, " pax \u00b7 ", hm(t.free_min)] }),
          a.jsxs("small", { children: [t.days_ahead, " day(s) ahead in the season"] })] })] }),
      a.jsxs("div", { className: "pj-legend muted small", children: [
        a.jsx("span", { className: "pj-badge pj-green", children: "pax \u00b7 time" }), " flown",
        a.jsx("span", { className: "pj-badge pj-red", children: "\u2248pax \u00b7 time" }), " can still be flown (estimate; hover for each helicopter)",
        a.jsx("span", { className: "pj-line pj-plan pj-inline", children: "Planned" }), " already in approved plans"] })] }),
    err && a.jsx(ve, { error: err }),
    a.jsxs("div", { className: "pj-tabs", children: [
      a.jsxs("div", { className: "day-tabs", role: "tablist", "aria-label": "Projections", children: [
        a.jsx("button", { role: "tab", className: tab === "calendar" ? "on" : "", onClick: () => setTab("calendar"), children: "Calendar" }),
        a.jsx("button", { role: "tab", className: `pj-tab-g${tab === "completed" ? " on" : ""}`, onClick: () => setTab("completed"), children: "Completed report (green)" }),
        a.jsx("button", { role: "tab", className: `pj-tab-r${tab === "forecast" ? " on" : ""}`, onClick: () => setTab("forecast"), children: "Forecast report (red)" })] }),
      tab !== "calendar" && a.jsx($s, { kinds: ["pdf", "xlsx"], url: (f) => `/api/projections.${f}?month=${cur}&kind=${tab}` })] }),
    tab === "calendar" ? a.jsxs("section", { className: "card pj-cal", children: [
      ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map(w => a.jsx("div", { className: "pj-wd", children: w }, w)),
      cells.map(dayCell)] }) : report(tab)] });
}
