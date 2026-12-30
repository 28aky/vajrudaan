/* VAJR UDAAN 1.5.0 - Settings: "Rename helicopters" card (ADMIN).
 *
 * web/extra/apply.py inserts this function into the bundle's module scope (beside the
 * other Settings cards) and puts it on the Settings page under "Add or remove bases and
 * helipads". It uses the bundle's own names: a (JSX runtime), z (React), Ee (data hook),
 * se (API), me (fetch), St (PUT body), ve (error note).
 *
 * Server side: GET /api/places (its "aircraft" list), PUT /api/aircraft/names
 * (vhot.helinames): the settings files and the stored records follow the new name.
 */
function HRv({ onChanged: done }) {
  const { data: o, error: d, reload: r } = Ee(se.places),
    [open, setOpen] = z.useState(!1),
    [names, setNames] = z.useState({}),
    [busy, setBusy] = z.useState(!1),
    [err, setErr] = z.useState(null),
    [msg, setMsg] = z.useState(null);
  if (d) return a.jsx(ve, { error: d });
  if (!o) return null;
  const aircraft = o.aircraft || [],
    changes = aircraft
      .map((x) => ({ old: x.id, new: (names[x.id] ?? "").trim().replace(/\s+/g, " ") }))
      .filter((x) => x.new && x.new !== x.old);

  async function save() {
    const list = changes.map((x) => `${x.old} → ${x.new}`).join("\n");
    if (!confirm(`Rename everywhere?\n\n${list}\n\nThe settings, sorties, flying hours, daily availability and ` +
      "no-flying days follow the new name. Plans waiting in the queue will have to be submitted again.")) return;
    setBusy(!0); setErr(null); setMsg(null);
    try {
      const x = await me("/api/aircraft/names", St("PUT", { renames: changes }));
      const rec = Object.entries(x.records || {}).map(([k, v]) => `${v} ${k}`).join(", ");
      setMsg(`Renamed ${Object.entries(x.renamed).map(([a1, b]) => `${a1} → ${b}`).join(", ")}.` +
        (rec ? ` Records updated: ${rec}.` : "") + " The change is in the audit log.");
      setNames({});
      await r();
      done && done();
    } catch (e) { setErr(e.message); }
    setBusy(!1);
  }

  return a.jsxs("section", { className: "card mt", children: [
    a.jsxs("div", { className: "card-head", children: [
      a.jsx("h2", { children: "Rename helicopters" }),
      a.jsx("button", { className: "btn tiny", onClick: () => { setOpen(!open); setErr(null); setMsg(null); },
        children: open ? "Close" : "Rename…" })] }),
    open ? a.jsxs(a.Fragment, { children: [
      a.jsx("p", { className: "muted small", children: "Type a new name next to a helicopter, then press Rename. The settings " +
        "(flight times, load capacity, endurance, halting times), approved and planned sorties, flying hours, daily " +
        "availability and no-flying days all follow the new name. Up to 20 letters, digits, spaces and . _ -" }),
      a.jsxs("table", { className: "table", children: [
        a.jsx("thead", { children: a.jsxs("tr", { children: [
          a.jsx("th", { children: "Current name" }), a.jsx("th", { children: "Bases" }), a.jsx("th", { children: "New name" })] }) }),
        a.jsx("tbody", { children: aircraft.map((x) => a.jsxs("tr", { children: [
          a.jsx("td", { children: a.jsx("strong", { children: x.id }) }),
          a.jsx("td", { className: "muted", children: x.bases.join(", ") }),
          a.jsx("td", { children: a.jsx("input", { value: names[x.id] ?? "", maxLength: 20, placeholder: x.id,
            "aria-label": `New name for ${x.id}`,
            onChange: (e) => { setNames({ ...names, [x.id]: e.target.value }); setErr(null); setMsg(null); } }) })] }, x.id)) })] }),
      a.jsx(ve, { error: err }),
      msg && a.jsx("div", { className: "note good", children: msg }),
      a.jsx("div", { className: "actions mt", children: a.jsx("button", { className: "btn primary", disabled: busy || !changes.length,
        onClick: () => { save(); }, children: busy ? "Renaming…" : `Rename${changes.length ? ` (${changes.length})` : ""}` }) })] })
    : a.jsx("p", { className: "muted small", children: aircraft.map((x) => x.id).join(" · ") })] });
}
