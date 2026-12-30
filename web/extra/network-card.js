/* VAJR UDAAN 1.0.3 - Settings: "Add or remove bases and helipads" card (ADMIN).
 *
 * The web app's source is not available, only its built bundle. web/extra/apply.py
 * inserts this function into the bundle's module scope, just before the Rename card
 * (function xv), and puts it on the Settings page under that card. It uses the bundle's
 * own names: a (JSX runtime), z (React), Ee (data hook), se (API), me (fetch), _t (POST
 * body), ve (error note), _c (issue list).
 *
 * Server side: GET /api/places (units, aircraft), POST /api/places/add|remove
 * (vhot.network): {save: false} only checks; {save: true} saves.
 */
function NWv({ onChanged: done }) {
  const { data: o, error: d, reload: r } = Ee(se.places),
    [open, setOpen] = z.useState(!1),
    [mode, setMode] = z.useState("add"),
    [kind, setKind] = z.useState("helipad"),
    [name, setName] = z.useState(""),
    [unit, setUnit] = z.useState(""),
    [routes, setRoutes] = z.useState({}),
    [acs, setAcs] = z.useState([]),
    [trans, setTrans] = z.useState({}),
    [rem, setRem] = z.useState(""),
    [busy, setBusy] = z.useState(!1),
    [err, setErr] = z.useState(null),
    [res, setRes] = z.useState(null),
    [msg, setMsg] = z.useState(null);
  if (d) return a.jsx(ve, { error: d });
  if (!o) return null;
  const units = o.units || [],
    aircraft = o.aircraft || [],
    U = units.find((u) => u.id === unit) || units[0],
    uid = U ? U.id : "",
    clear = () => { setRes(null); setErr(null); setMsg(null); },
    edit = (f) => (e) => { f(e.target.value); clear(); },
    unitAc = U ? aircraft.filter((x) => x.bases.some((b) => U.bases.includes(b))) : [],
    others = [...new Set(acs.flatMap((id) => (aircraft.find((x) => x.id === id) || { bases: [] }).bases))],
    nm = name.trim().replace(/\s+/g, " "),
    ready = busy ? !1 : mode === "add" ? !!(nm && uid) : !!rem,
    pick = o.places.find((p) => p.name === rem);

  function body(save) {
    if (mode === "remove") return { save, name: rem };
    const keep = (m) => Object.fromEntries(Object.entries(m).filter(([, v]) => String(v).trim() !== ""));
    return {
      save, kind, name: nm, unit: uid, routes: keep(routes),
      aircraft: kind === "base" ? acs : [],
      transits: kind === "base" ? keep(trans) : {},
    };
  }

  async function go(save) {
    if (save) {
      const what = mode === "add" ? `Add ${kind} ${nm} to ${U.label}?` :
        `Remove ${pick ? pick.kind : ""} ${rem}? Its route times, flight times, halting times and refuelling entries go with it.`;
      if (!confirm(`${what}\n\nPlans waiting in the queue will have to be submitted again. Unsaved edits below are discarded.`)) return;
    }
    setBusy(!0); setErr(null); setMsg(null);
    try {
      const x = await me(`/api/places/${mode}`, _t(body(save)));
      if (save) {
        setMsg(`${mode === "add" ? "Added" : "Removed"} ${x.what}. Saved ${x.files.join(", ")}. The change is in the audit log.`);
        setRes({ ...x, saved: !0 });
        setName(""); setRoutes({}); setAcs([]); setTrans({}); setRem("");
        await r();
        done && done();
      } else setRes(x);
    } catch (e) {
      setErr(e.message);
      setRes(e.issues && e.issues.length ? { ok: !1, issues: e.issues, files: [] } : null);
    }
    setBusy(!1);
  }

  const hours = (label, value, set) => a.jsxs("label", { className: "field", children: [
    a.jsx("span", { children: label }),
    a.jsx("input", { type: "number", min: 0, step: 0.05, value: value ?? "", placeholder: "hours",
      onChange: (e) => { set(e.target.value); clear(); } })] });

  const addForm = () => a.jsxs(a.Fragment, { children: [
    a.jsxs("div", { className: "form-row mt", children: [
      a.jsxs("label", { className: "field", children: [a.jsx("span", { children: "Add a" }),
        a.jsxs("select", { value: kind, onChange: edit((v) => { setKind(v); setRoutes({}); setAcs([]); setTrans({}); }),
          children: [a.jsx("option", { value: "helipad", children: "Forward helipad" }),
                     a.jsx("option", { value: "base", children: "Base" })] })] }),
      a.jsxs("label", { className: "field grow", children: [a.jsx("span", { children: "Name" }),
        a.jsx("input", { value: name, maxLength: 40, placeholder: kind === "base" ? "e.g. Gurez" : "e.g. Y22",
          onChange: edit(setName) })] }),
      a.jsxs("label", { className: "field", children: [a.jsx("span", { children: "Unit" }),
        a.jsx("select", { value: uid, onChange: edit((v) => { setUnit(v); setRoutes({}); setAcs([]); setTrans({}); }),
          children: units.map((u) => a.jsx("option", { value: u.id, children: u.label }, u.id)) })] })] }),
    U && kind === "helipad" && a.jsxs(a.Fragment, { children: [
      a.jsx("p", { className: "muted small mt", children: "Round-trip flying hours from each base of the unit to the new helipad. Give at least one; leave a base blank if it does not fly there. The Heptr Management Officer then sets each helicopter's own flight times." }),
      a.jsx("div", { className: "form-row", children: U.bases.map((b) => a.jsx(z.Fragment, { children:
        hours(`From ${b}`, routes[b], (v) => setRoutes({ ...routes, [b]: v })) }, b)) })] }),
    U && kind === "base" && a.jsxs(a.Fragment, { children: [
      a.jsx("p", { className: "muted small mt", children: "Helicopters that will also fly from the new base (at least one):" }),
      a.jsx("div", { className: "form-row", children: unitAc.map((x) => a.jsxs("label", { className: "check", children: [
        a.jsx("input", { type: "checkbox", checked: acs.includes(x.id), onChange: (e) => {
          setAcs(e.target.checked ? [...acs, x.id] : acs.filter((y) => y !== x.id)); clear(); } }),
        ` ${x.id} (now ${x.bases.join(", ")})`] }, x.id)) }),
      others.length > 0 && a.jsxs(a.Fragment, { children: [
        a.jsx("p", { className: "muted small mt", children: "Transit flying time between the new base and each other base of those helicopters:" }),
        a.jsx("div", { className: "form-row", children: others.map((b) => a.jsx(z.Fragment, { children:
          hours(`To ${b}`, trans[b], (v) => setTrans({ ...trans, [b]: v })) }, b)) })] }),
      U.posts.length > 0 && a.jsxs(a.Fragment, { children: [
        a.jsx("p", { className: "muted small mt", children: "Round-trip flying hours from the new base to the unit's helipads (optional; leave blank where it does not fly):" }),
        a.jsx("div", { className: "form-row", children: U.posts.map((p) => a.jsx(z.Fragment, { children:
          hours(`To ${p}`, routes[p], (v) => setRoutes({ ...routes, [p]: v })) }, p)) })] })] })] });

  const removeForm = () => a.jsxs(a.Fragment, { children: [
    a.jsx("div", { className: "form-row mt", children: a.jsxs("label", { className: "field grow", children: [
      a.jsx("span", { children: "Base or helipad to remove" }),
      a.jsxs("select", { value: rem, onChange: edit(setRem), children: [
        a.jsx("option", { value: "", children: "Choose…" }),
        ...o.places.map((p) => a.jsx("option", { value: p.name,
          children: `${p.kind === "base" ? "Base" : "Helipad"} ${p.name} · ${p.unit}` }, p.name))] })] }) }),
    a.jsx("p", { className: "muted small", children: "Its route times, flight times, halting times and refuelling entries are removed with it. Demand lists, plans and sorties already made are kept as they are. A base still given to a user account, or the only base of its unit or of a helicopter, cannot be removed: the message says what to change first." })] });

  return a.jsxs("section", { className: "card mt", children: [
    a.jsxs("div", { className: "card-head", children: [
      a.jsx("h2", { children: "Add or remove bases and helipads" }),
      a.jsx("button", { className: "btn tiny", onClick: () => { setOpen(!open); clear(); }, children: open ? "Close" : "Add / remove…" })] }),
    open ? a.jsxs(a.Fragment, { children: [
      a.jsxs("div", { className: "day-tabs", role: "tablist", children: [
        a.jsx("button", { role: "tab", className: mode === "add" ? "on" : "", onClick: () => { setMode("add"); clear(); }, children: "Add" }),
        a.jsx("button", { role: "tab", className: mode === "remove" ? "on" : "", onClick: () => { setMode("remove"); clear(); }, children: "Remove" })] }),
      mode === "add" ? addForm() : removeForm(),
      a.jsx(ve, { error: err }),
      msg && a.jsx("div", { className: "note good", children: msg }),
      res && !res.saved && a.jsxs("div", { className: "mt", children: [
        a.jsx("p", { className: res.ok ? "good-text small" : "warn-text small", children: res.ok
          ? `No errors. Saving would change: ${res.files.join(", ")}.`
          : "Errors: this cannot be saved as it is." }),
        a.jsx(_c, { issues: (res.issues || []).filter((i) => i.severity !== "INFO") })] }),
      res && res.saved && a.jsx(_c, { issues: (res.issues || []).filter((i) => i.severity !== "INFO") }),
      a.jsxs("div", { className: "actions mt", children: [
        a.jsx("button", { className: "btn", disabled: !ready, onClick: () => { go(!1); }, children: "Check" }),
        a.jsx("button", { className: mode === "add" ? "btn primary" : "btn danger", disabled: !ready,
          onClick: () => { go(!0); },
          children: busy ? "Saving…" : mode === "add" ? `Add ${kind === "base" ? "base" : "helipad"}` : "Remove" })] })] })
    : a.jsx("p", { className: "muted small", children: "Add a new forward helipad or base to a unit, or remove one. Every change is checked with the full set of rules before it is saved; nothing with errors is written." })] });
}
