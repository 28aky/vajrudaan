/* VAJR UDAAN 1.9.0 - "Approved Sorties" page, day by day.
 *
 * Replaces the bundle's page (function Eg; apply.py renames the original to Eg_orig, unused).
 * No From/To dates: the days with approved sorties from today on are buttons at the top,
 * latest date first; one day's sorties are shown at a time (today's by default). Earlier
 * days are in the Archive at the bottom, latest first; opening one shows its sorties above.
 *
 * Uses the bundle's own names: a (JSX runtime), z (React), Ee (data hook), se (API),
 * mt (signed-in user), Ue (permission), Te (stat tile), $s (downloads), Vg (sortie table,
 * web/extra/sortie-table.js), Fe (hours), Ne (date), kl (BAQ name), We (loading), ve (error).
 */
function Eg() {
  const user = mt(), mayComplete = Ue(user, "complete"),
    { data: E, error: N, reload } = Ee(() => se.sorties(void 0, void 0), []),
    [pick, setPick] = z.useState(null),
    [heli, setHeli] = z.useState("all"),
    [arch, setArch] = z.useState(!1);
  if (N) return a.jsx(ve, { error: N });
  if (!E) return a.jsx(We, {});
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`,
    today = iso(new Date()),
    mine = E.baq,
    byDay = new Map();
  for (const s of E.sorties) { const d = String(s.day).slice(0, 10); (byDay.get(d) || byDay.set(d, []).get(d)).push(s); }
  const days = [...byDay.keys()].sort().reverse(),                       // latest first
    ahead = days.filter((d) => d >= today),
    past = days.filter((d) => d < today),
    first = byDay.has(today) ? today : ahead.length ? ahead[ahead.length - 1] : past[0] || null,
    day = pick && byDay.has(pick) ? pick : first,
    list = day ? byDay.get(day) : [],
    helis = E.aircraft.filter((h) => list.some((s) => s.aircraft === h.id)),
    hsel = heli !== "all" && helis.some((h) => h.id === heli) ? heli : "all",
    shown = list.filter((s) => hsel === "all" || s.aircraft === hsel),
    sum = (rows, k) => rows.reduce((t, s) => t + (s[k] ?? 0), 0),
    done = (rows) => rows.filter((s) => s.completion === "completed" || s.completion === "amended").length,
    waiting = (rows) => rows.filter((s) => !s.completion).length,
    label = (d) => (d === today ? `Today · ${Ne(d)}` : Ne(d)),
    open = (d) => { setPick(d); setHeli("all"); window.scrollTo({ top: 0, behavior: "smooth" }); };
  return a.jsxs(a.Fragment, { children: [
    a.jsxs("div", { className: "page-head", children: [
      a.jsxs("div", { children: [
        a.jsx("h1", { children: mine ? "My Approved Sorties" : "Approved Sorties" }),
        a.jsx("p", { className: "muted", children: mine
          ? `Approved sorties carrying ${kl(mine)}'s passengers and cargo, one day at a time. Only your own loads are shown.`
          : mayComplete ? "One day at a time, latest date first. After each sortie, report it Completed, Amended or Not completed. Earlier days are in the Archive below."
          : "One day at a time, latest date first. Earlier days are in the Archive below." })] }),
      day && a.jsx($s, { label: `${Ne(day)}${hsel === "all" ? "" : ` · ${hsel}`}:`, url: (f) => se.sortieRoutesUrl(f, day, day, hsel === "all" ? void 0 : hsel) })] }),
    !days.length ? a.jsx("section", { className: "card empty", children: a.jsx("p", { className: "muted", children: mine
      ? "No approved sorties carry your demand yet. They appear here once the DIV_AQ approves a plan."
      : "No approved sorties yet. They appear here once the DIV_AQ approves a plan." }) })
    : a.jsxs(a.Fragment, { children: [
      // the days from today on, latest first (and the archived day being looked at)
      a.jsxs("section", { className: "card sp-days", children: [
        a.jsx("span", { className: "sp-days-label", children: ahead.length ? "Today and coming days" : "No sorties today or later" }),
        a.jsxs("div", { className: "sp-chips", children: [
          ahead.map((d) => a.jsxs("button", { className: `sp-chip${d === day ? " on" : ""}${d === today ? " today" : ""}`, onClick: () => open(d), children: [
            a.jsx("strong", { children: label(d) }),
            a.jsxs("span", { children: [byDay.get(d).length, " sortie(s)", waiting(byDay.get(d)) && d <= today ? ` · ${waiting(byDay.get(d))} to report` : ""] })] }, d)),
          day && day < today && a.jsxs("button", { className: "sp-chip on arch", onClick: () => open(day), children: [
            a.jsx("strong", { children: Ne(day) }), a.jsx("span", { children: "from the Archive" })] })] })] }),
      // the day shown
      a.jsxs("div", { className: "sp-day-head", children: [
        a.jsx("h2", { children: day === today ? `Today's sorties · ${Ne(day)}` : `Sorties of ${Ne(day)}` }),
        helis.length > 1 && a.jsxs("div", { className: "day-tabs heli-tabs", role: "tablist", "aria-label": "Helicopter", children: [
          a.jsxs("button", { role: "tab", className: hsel === "all" ? "on" : "", onClick: () => setHeli("all"), children: ["All helicopters ", a.jsx("span", { className: "count", children: list.length })] }),
          helis.map((h) => a.jsxs("button", { role: "tab", className: hsel === h.id ? "on" : "", onClick: () => setHeli(h.id), children: [h.id, " ", a.jsx("span", { className: "count", children: list.filter((s) => s.aircraft === h.id).length })] }, h.id))] })] }),
      a.jsxs("section", { className: "stats", children: [
        a.jsx(Te, { label: "Sorties", value: shown.length, sub: hsel === "all" ? `${helis.length} helicopter(s)` : hsel }),
        a.jsx(Te, { label: mine ? "Your passengers" : "Passengers", value: sum(shown, "passengers") }),
        a.jsx(Te, { label: mine ? "Your cargo" : "Cargo", value: `${sum(shown, "cargo_kg").toLocaleString()} kg` }),
        !mine && a.jsx(Te, { label: "Flying hours", value: `${Fe(sum(shown, "flying_min"), 2)} h` }),
        a.jsx(Te, { label: "Reported flown", value: `${done(shown)} / ${shown.length}`, sub: `${waiting(shown)} awaiting the Heptr manager`, tone: waiting(shown) && day <= today ? "warn" : "good" })] }),
      (hsel === "all" ? helis : helis.filter((h) => h.id === hsel)).map((h) => {
        const rows = list.filter((s) => s.aircraft === h.id);
        return a.jsxs("section", { className: "card flush heli-section", children: [
          a.jsxs("div", { className: "heli-head", children: [
            a.jsxs("div", { children: [a.jsx("h2", { children: h.id }),
              a.jsxs("span", { className: "muted small", children: ["Home ", h.home, " · ", h.unit, " · ", rows.length, " sortie(s) · ", sum(rows, "passengers"), " Psg · ", sum(rows, "cargo_kg"), " kg",
                !mine && ` · ${Fe(sum(rows, "flying_min"), 2)} h flying`] })] }),
            a.jsx($s, { small: !0, label: `${h.id} only:`, url: (f) => se.sortieRoutesUrl(f, day, day, h.id) })] }),
          a.jsx(Vg, { sorties: rows, showWho: !mine, mineOnly: !!mine, mayComplete, onChanged: () => reload() })] }, h.id);
      }),
      // the archive: earlier days, latest first
      past.length > 0 && a.jsxs("section", { className: "card sp-arch", children: [
        a.jsxs("button", { className: "sp-arch-head", onClick: () => setArch(!arch), "aria-expanded": arch, children: [
          a.jsx("h2", { children: "Archive" }),
          a.jsxs("span", { className: "muted small", children: [past.length, " earlier day(s) · ", past.reduce((t, d) => t + byDay.get(d).length, 0), " sortie(s)",
            past.some((d) => waiting(byDay.get(d))) ? ` · ${past.reduce((t, d) => t + waiting(byDay.get(d)), 0)} still to report` : ""] }),
          a.jsx("span", { className: "sp-arch-toggle", children: arch ? "Hide ▴" : "Show ▾" })] }),
        arch && a.jsx("div", { className: "table-wrap", children: a.jsxs("table", { className: "table", children: [
          a.jsx("thead", { children: a.jsxs("tr", { children: [
            a.jsx("th", { children: "Day" }), a.jsx("th", { className: "num", children: "Sorties" }),
            a.jsx("th", { className: "num", children: mine ? "Your Psg" : "Psg" }), a.jsx("th", { className: "num", children: mine ? "Your cargo kg" : "Cargo kg" }),
            !mine && a.jsx("th", { className: "num", children: "Flying h" }),
            a.jsx("th", { children: "Reports" }), a.jsx("th", {})] }) }),
          a.jsx("tbody", { children: past.map((d) => { const rows = byDay.get(d), w = waiting(rows);
            return a.jsxs("tr", { className: `clickable${d === day ? " sp-row-on" : ""}`, onClick: () => open(d), children: [
              a.jsx("td", { children: a.jsx("strong", { children: Ne(d) }) }),
              a.jsx("td", { className: "num", children: rows.length }),
              a.jsx("td", { className: "num", children: sum(rows, "passengers") }),
              a.jsx("td", { className: "num", children: sum(rows, "cargo_kg") }),
              !mine && a.jsx("td", { className: "num", children: Fe(sum(rows, "flying_min"), 2) }),
              a.jsxs("td", { children: [done(rows), " / ", rows.length, " flown", w ? a.jsxs("span", { className: "warn-text", children: [" · ", w, " to report"] }) : ""] }),
              a.jsx("td", { className: "num", children: a.jsx("span", { className: "btn tiny", children: "Open" }) })] }, d); }) })] }) })] })] })] });
}
