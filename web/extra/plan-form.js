/* VAJR UDAAN 1.9.0 - Optimize Plan/Route: a plan is made for ONE day.
 *
 * Replaces the bundle's "Optimize new plan" form (function ov; apply.py renames the original
 * to ov_orig, unused). The DIV_AQ picks the day; the form lists the approved demand still to
 * fly on it (GET /api/plans/open-demand): that day's demand and what is still waiting from
 * earlier days (older first). Demand already in approved plans, planned or flown, is not
 * listed. What the plan cannot fly that day stays in the list for the next day's plan.
 *
 * If a plan is already approved for that day, a pop-up asks whether to cancel it (with a
 * link to see that plan first). The new plan then replaces it: once the new plan is
 * approved, the old one is cancelled and gone from every page.
 *
 * Uses the bundle's own names: a (JSX runtime), z (React), Ee (data hook), me (GET),
 * _t (POST body), We (loading), ve (error), Ne (date), Fe (hours), kl (BAQ name),
 * dv (route closures of the day).
 */
function ov({ onClose: c }) {
  const [day, setDay] = z.useState(null),
    { data: D, error: E } = Ee(() => me(`/api/plans/open-demand${day ? `?day=${day}` : ""}`), [day]),
    [engine, setEngine] = z.useState("cpsat"),
    [off, setOff] = z.useState(() => new Set()),
    [pick, setPick] = z.useState("all"),
    [order, setOrder] = z.useState([]),
    [busy, setBusy] = z.useState(!1),
    [err, setErr] = z.useState(null),
    [ask, setAsk] = z.useState(null),
    [open, setOpen] = z.useState(() => new Set());
  z.useEffect(() => { setOff(pick === "choose" && D ? new Set(D.lines.map((l) => l.line_id)) : new Set()); setOrder([]); setErr(null); setAsk(null); }, [D?.day]);
  if (E && !D) return a.jsx("section", { className: "card", children: a.jsx(ve, { error: E }) });
  if (!D) return a.jsx("section", { className: "card", children: a.jsx(We, {}) });
  const lines = D.lines,
    on = lines.filter((l) => !off.has(l.line_id)),
    byId = new Map(lines.map((l) => [l.line_id, l])),
    ord = order.filter((i) => byId.has(i) && !off.has(i)),
    psg = on.reduce((t, l) => t + l.passengers, 0),
    kg = on.reduce((t, l) => t + l.cargo_kg, 0),
    older = on.filter((l) => l.day < D.day).length,
    old = D.approved[0],
    route = (l) => `${l.from} ${l.round_halt != null ? "⇄" : "→"} ${l.helipad}${l.round_halt != null ? ` (round trip, halt ${l.round_halt} min)` : ""}`,
    toggle = (id) => { const s = new Set(off); s.has(id) ? s.delete(id) : s.add(id); setOff(s); },
    allOn = off.size === 0,
    groups = (() => { const m = new Map(); for (const l of lines) { let g = m.get(l.list_id); if (!g) m.set(l.list_id, g = { id: l.list_id, title: l.list_title, baq: l.baq, base: l.base, lines: [] }); g.lines.push(l); } return [...m.values()]; })(),
    openAll = groups.length > 0 && groups.every((g) => open.has(g.id)),
    flip = (id) => { const s = new Set(open); s.has(id) ? s.delete(id) : s.add(id); setOpen(s); },
    choose = (m) => { setPick(m); setOrder([]); setOff(m === "choose" ? new Set(lines.map((l) => l.line_id)) : new Set()); setOpen(new Set()); },
    fixed = pick === "all",
    setList = (g, want) => { const s = new Set(off); for (const l of g.lines) want ? s.delete(l.line_id) : s.add(l.line_id); setOff(s); },
    move = (i, d) => { const j = ord.indexOf(i), k = j + d; if (k < 0 || k >= ord.length) return; const x = [...ord]; [x[j], x[k]] = [x[k], x[j]]; setOrder(x); };
  async function go(replaces) {
    setBusy(!0); setErr(null); setAsk(null);
    try {
      const r = await me("/api/plans", _t({
        engine, day: D.day, list_ids: null, line_ids: allOn ? null : on.map((l) => l.line_id),
        first_ids: engine === "manual" ? ord : [], replaces: replaces ?? null,
      }));
      location.hash = `#/plans/${r.id}`;
    } catch (e) { setErr(e.message); setBusy(!1); }
  }
  const start = () => (old ? setAsk(old) : go(null));
  return a.jsxs("section", {
    className: "card steps pf",
    children: [
      a.jsxs("div", { className: "card-head", children: [
        a.jsx("h2", { children: "Plan one day" }),
        a.jsx("button", { className: "btn tiny", onClick: c, children: "Hide" })] }),
      // 1. the day
      a.jsxs("div", { className: "step", children: [
        a.jsx("h3", { children: "Day" }),
        a.jsxs("div", { className: "form-row", children: [
          a.jsxs("label", { className: "field", children: [
            a.jsx("span", { children: "Plan for" }),
            a.jsx("input", { type: "date", value: D.day, min: D.today > D.season.start ? D.today : D.season.start, max: D.season.end,
              onChange: (e) => e.target.value && setDay(e.target.value) })] }),
          a.jsxs("div", { className: "field", children: [
            a.jsx("span", { children: "Demand still to fly" }),
            a.jsxs("strong", { className: "field-value", children: [lines.length, " line(s) · ", lines.reduce((t, l) => t + l.passengers, 0), " Psg"] })] }),
          old && a.jsxs("div", { className: "field", children: [
            a.jsx("span", { children: "Already approved" }),
            a.jsxs("a", { className: "field-value", href: `#/plans/${old.id}`, target: "_blank", rel: "noopener", children: ["Plan ", old.id, " · ", old.sorties, " sortie(s)"] })] })] }),
        !D.flying_day && a.jsxs("p", { className: "bad-text", children: [Ne(D.day), " is not a flying day: choose another day."] }),
        a.jsx("p", { className: "muted small", children: "A plan flies one day. Demand already in approved plans (planned or flown) is not listed. What cannot be flown on this day stays here for the next day's plan, ahead of newer demand." }),
        D.waiting_lists > 0 && a.jsxs("p", { className: "muted small", children: [D.waiting_lists, " list(s) still wait for approval in ", a.jsx("a", { href: "#/demand", children: "Demand" }), " and are left out."] }),
        a.jsx(dv, { from: D.day, to: D.day })] }),
      // 2. the demand
      a.jsxs("div", { className: "step mt", children: [
        a.jsxs("h3", { children: ["Demand to plan ", a.jsxs("span", { className: "muted small", children: ["· ", groups.length, " list(s), ", on.length, " of ", lines.length, " line(s) ticked", older ? ` · ${older} waiting from earlier days` : ""] })] }),
        lines.length === 0
          ? a.jsxs("p", { className: "muted", children: ["No approved demand is still to fly on ", Ne(D.day), "."] })
          : a.jsxs(a.Fragment, { children: [
            a.jsxs("div", { className: "choices pf-pick", children: [
              a.jsxs("label", { className: `choice ${fixed ? "on" : ""}`, children: [
                a.jsx("input", { type: "radio", name: "pf-pick", checked: fixed, onChange: () => choose("all") }),
                a.jsx("strong", { children: "All approved lists" }),
                a.jsxs("span", { children: ["Every approved demand list below goes into the plan (", groups.length, " list(s), ", lines.length, " line(s))."] })] }),
              a.jsxs("label", { className: `choice ${fixed ? "" : "on"}`, children: [
                a.jsx("input", { type: "radio", name: "pf-pick", checked: !fixed, onChange: () => choose("choose") }),
                a.jsx("strong", { children: "Choose lists" }),
                a.jsx("span", { children: "Tick the demand lists to plan (open a list to tick single lines). The rest stays for a later plan." })] })] }),
            a.jsxs("div", { className: "pf-bar", children: [
              fixed ? a.jsxs("span", { className: "pf-all", children: ["All ", groups.length, " approved demand list(s) are planned"] }) : a.jsxs("label", { className: "pf-all", children: [
                a.jsx("input", { type: "checkbox", checked: allOn, ref: (el) => el && (el.indeterminate = !allOn && on.length > 0),
                  onChange: () => setOff(allOn ? new Set(lines.map((l) => l.line_id)) : new Set()) }),
                " Tick all ", groups.length, " list(s) · ", new Set(on.map((l) => l.list_id)).size, " chosen"] }),
              engine !== "manual" && a.jsx("button", { className: "btn tiny", onClick: () => setOpen(openAll ? new Set() : new Set(groups.map((g) => g.id))),
                children: openAll ? "Hide all lines" : "Show all lines" })] }),
            a.jsx("div", { className: "table-wrap pf-lines", children: a.jsxs("table", { className: "table small", children: [
              a.jsx("thead", { children: a.jsxs("tr", { children: [
                a.jsx("th", {}),
                a.jsx("th", { children: "Demand list · date" }),
                a.jsx("th", { children: "From → To" }),
                a.jsx("th", { className: "num", children: "Psg" }),
                a.jsx("th", { className: "num", children: "Cargo kg" }),
                a.jsx("th", { children: "Priority" }),
                a.jsx("th", { children: engine === "manual" ? "Order" : "" })] }) }),
              groups.map((g) => {
                const gOn = g.lines.filter((l) => !off.has(l.line_id)), full = gOn.length === g.lines.length, shown = engine === "manual" || open.has(g.id),
                  d0 = g.lines[0].day, d1 = g.lines[g.lines.length - 1].day,
                  pr = [...new Set(g.lines.map((l) => l.priority))].sort().join(", ");
                return a.jsxs("tbody", { className: `pf-list${gOn.length ? "" : " pf-off"}`, children: [
                  a.jsxs("tr", { className: "pf-head", children: [
                    a.jsx("td", { children: a.jsx("input", { type: "checkbox", "aria-label": `List ${g.id}`, disabled: fixed, checked: gOn.length > 0, ref: (el) => el && (el.indeterminate = gOn.length > 0 && !full), onChange: () => setList(g, !full) }) }),
                    a.jsxs("td", { colSpan: 2, children: [
                      a.jsxs("strong", { children: ["#", g.id, " ", g.title || "Demand list"] }),
                      g.lines.some((l) => l.day < D.day) && a.jsx("span", { className: "pf-tag", children: "waiting" }),
                      g.lines.some((l) => l.returned) && a.jsx("span", { className: "pf-tag pf-ret", title: "From a sortie reported not completed", children: "not flown" }),
                      a.jsxs("div", { className: "muted", children: [kl(g.baq), g.base ? ` · ${g.base}` : "", " · ", d0 === d1 ? Ne(d0) : `${Ne(d0)} – ${Ne(d1)}`, " · ",
                        full ? `${g.lines.length} line(s)` : `${gOn.length} of ${g.lines.length} line(s) ticked`] })] }),
                    a.jsx("td", { className: "num", children: gOn.reduce((t, l) => t + l.passengers, 0) }),
                    a.jsx("td", { className: "num", children: Math.round(gOn.reduce((t, l) => t + l.cargo_kg, 0) * 100) / 100 || "" }),
                    a.jsx("td", { children: pr }),
                    a.jsx("td", { className: "nowrap", children: engine !== "manual" && a.jsx("button", { className: "btn tiny", onClick: () => flip(g.id), children: shown ? "Hide lines ▴" : "Show lines ▾" }) })] }),
                  shown && g.lines.map((l) => {
                    const n = ord.indexOf(l.line_id), part = l.passengers < l.line_passengers || l.cargo_kg < l.line_cargo_kg;
                    return a.jsxs("tr", { className: `pf-line${off.has(l.line_id) ? " pf-off" : ""}`, children: [
                      a.jsx("td", { children: a.jsx("input", { type: "checkbox", disabled: fixed, checked: !off.has(l.line_id), onChange: () => toggle(l.line_id) }) }),
                      a.jsxs("td", { className: "nowrap", children: [Ne(l.day),
                        l.day < D.day && a.jsx("span", { className: "pf-tag", children: "waiting" }),
                        l.returned && a.jsx("span", { className: "pf-tag pf-ret", title: "From a sortie reported not completed", children: "not flown" })] }),
                      a.jsxs("td", { children: [route(l), part && a.jsxs("div", { className: "muted", children: ["rest of ", l.line_passengers, " Psg", l.line_cargo_kg ? ` / ${l.line_cargo_kg} kg` : "", " (part already planned)"] })] }),
                      a.jsx("td", { className: "num", children: l.passengers }),
                      a.jsx("td", { className: "num", children: l.cargo_kg || "" }),
                      a.jsx("td", { children: l.priority }),
                      a.jsx("td", { children: engine === "manual" && (off.has(l.line_id) ? "" : n >= 0
                        ? a.jsxs("span", { className: "pf-ord", children: [a.jsx("span", { className: "order-no", children: n + 1 }),
                            a.jsx("button", { className: "btn tiny", disabled: n === 0, onClick: () => move(l.line_id, -1), "aria-label": "Earlier", children: "▲" }),
                            a.jsx("button", { className: "btn tiny", disabled: n === ord.length - 1, onClick: () => move(l.line_id, 1), "aria-label": "Later", children: "▼" }),
                            a.jsx("button", { className: "btn tiny", onClick: () => setOrder(ord.filter((i) => i !== l.line_id)), "aria-label": "Remove", children: "✕" })] })
                        : a.jsx("button", { className: "btn tiny primary", onClick: () => setOrder([...ord, l.line_id]), children: "Fly first" })) })] }, l.line_id);
                  })] }, g.id);
              })] }) })] })] }),
      // 3. the approach
      a.jsxs("div", { className: "step mt", children: [
        a.jsx("h3", { children: "Approach" }),
        a.jsxs("div", { className: "choices", children: [
          a.jsxs("label", { className: `choice ${engine === "cpsat" ? "on" : ""}`, children: [
            a.jsx("input", { type: "radio", name: "engine", checked: engine === "cpsat", onChange: () => setEngine("cpsat") }),
            a.jsx("strong", { children: "1 · Optimised approach" }),
            a.jsx("span", { children: "The computer chooses every sortie: most Priority I load first, then Priority II, older demand first, in the fewest flying hours." })] }),
          a.jsxs("label", { className: `choice ${engine === "manual" ? "on" : ""}`, children: [
            a.jsx("input", { type: "radio", name: "engine", checked: engine === "manual", onChange: () => setEngine("manual") }),
            a.jsx("strong", { children: "2 · Manual approach" }),
            a.jsx("span", { children: "You choose which demand flies first (\"Fly first\" in the list above, in your order). The rest is then planned by the quick planner." })] })] })] }),
      a.jsx(ve, { error: err }),
      a.jsxs("div", { className: "actions mt", children: [
        a.jsx("button", { className: "btn primary", disabled: busy || !on.length || !D.flying_day || (engine === "manual" && !ord.length), onClick: start,
          children: busy ? "Starting…" : `Plan ${Ne(D.day)}` }),
        a.jsxs("span", { className: "muted", children: [!on.length && !fixed ? "Tick at least one demand list · " : "", new Set(on.map((l) => l.list_id)).size, " list(s), ", on.length, " line(s) · ", psg, " Psg", kg ? ` · ${Math.round(kg * 100) / 100} kg` : "", engine === "manual" && !ord.length ? " · choose the demand to fly first" : ""] })] }),
      // the pop-up: a plan is already approved for the day
      ask && a.jsx("div", { className: "nv-back", onClick: (e) => e.target === e.currentTarget && setAsk(null), children:
        a.jsxs("div", { className: "nv-box pf-ask", role: "dialog", "aria-modal": "true", children: [
          a.jsxs("h2", { children: ["Already plan for Date - ", Ne(D.day)] }),
          a.jsxs("p", { children: [
            a.jsxs("a", { href: `#/plans/${ask.id}`, target: "_blank", rel: "noopener", children: ["Plan ", ask.id] }),
            " is approved for this day: ", ask.sorties, " sortie(s) · ", ask.passengers, " Psg", ask.cargo_kg ? ` · ${ask.cargo_kg} kg` : "", " · ", Fe(ask.flying_min, 2), " h",
            ask.approved_by ? ` · approved by ${ask.approved_by}` : "", "."] }),
          a.jsx("p", { children: a.jsxs("a", { className: "btn tiny", href: `#/plans/${ask.id}`, target: "_blank", rel: "noopener", children: ["See plan ", ask.id, " ↗"] }) }),
          ask.days.length > 1 && a.jsxs("p", { className: "small", children: ["It also covers ", ask.days.filter((d) => d !== D.day).map(Ne).join(", "), ": those days are cancelled with it, and their demand comes back to be planned."] }),
          ask.reported > 0
            ? a.jsxs(a.Fragment, { children: [
                a.jsxs("p", { className: "bad-text", children: ["It cannot be cancelled: ", ask.reported, " of its sorties are already reported by the Heptr Management Officer."] }),
                a.jsx("div", { className: "actions", children: a.jsx("button", { className: "btn", onClick: () => setAsk(null), children: "Close" }) })] })
            : a.jsxs(a.Fragment, { children: [
                a.jsx("p", { children: a.jsx("strong", { children: "Are you sure want to cancel it?" }) }),
                a.jsxs("p", { className: "muted small", children: ["The new plan is made now. Plan ", ask.id, " stays as it is until you approve the new plan; it is then cancelled and removed from every page."] }),
                a.jsxs("div", { className: "actions", children: [
                  a.jsx("button", { className: "btn danger", onClick: () => go(ask.id), children: `Yes, cancel plan ${ask.id} and plan again` }),
                  a.jsx("button", { className: "btn", onClick: () => setAsk(null), children: `No, keep plan ${ask.id}` })] })] })] }) }),
    ],
  });
}
