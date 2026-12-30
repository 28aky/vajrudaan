/* VAJR UDAAN 1.8.0 - each user arranges the top-bar tabs in their own order.
 *
 * web/extra/apply.py inserts these functions into the bundle's module scope, sorts the
 * top bar's tabs (Av: m = Tv.filter(...)) with NVo, and adds "Arrange tabs" to the account
 * menu (top right), which opens NVd. It uses the bundle's own names: a (JSX runtime),
 * z (React).
 *
 * Server side: the user's order is "nav_order" in /api/auth/me (a list of the tabs' links);
 * PUT /api/auth/nav-order {order} saves it (empty = the default order) and returns the user.
 */
function NVo(tabs, order) {
  if (!order || !order.length) return tabs;
  const rank = new Map(order.map((h, i) => [h, i]));
  const known = tabs.filter(t => rank.has(t.href)).sort((p, q) => rank.get(p.href) - rank.get(q.href));
  // a tab the saved order does not name (a new feature): at its default place, after the tab
  // that comes before it by default
  const out = [...known];
  tabs.forEach((t, i) => {
    if (rank.has(t.href)) return;
    const prev = i > 0 ? out.indexOf(tabs[i - 1]) : -1;
    out.splice(prev + 1, 0, t);
  });
  return out;
}

function NVd({ tabs, onSaved, onClose }) {
  const [list, setList] = z.useState(tabs),
    [drag, setDrag] = z.useState(null),
    [busy, setBusy] = z.useState(!1),
    [err, setErr] = z.useState(null);
  const move = (i, k) => {
    const j = i + k;
    if (j < 0 || j >= list.length) return;
    const x = [...list];
    [x[i], x[j]] = [x[j], x[i]];
    setList(x);
  };
  const drop = j => {
    if (drag === null || drag === j) return;
    const x = [...list], [t] = x.splice(drag, 1);
    x.splice(j, 0, t);
    setList(x);
    setDrag(null);
  };
  const save = order => {
    setBusy(!0); setErr(null);
    fetch("/api/auth/nav-order", { method: "PUT", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ order }) })
      .then(r => r.ok ? r.json() : r.json().then(j => Promise.reject(new Error(j.detail || r.statusText))))
      .then(onSaved).catch(e => { setErr(e.message); setBusy(!1); });
  };
  return a.jsx("div", { className: "nv-back", onClick: e => { e.target === e.currentTarget && onClose(); }, children:
    a.jsxs("div", { className: "nv-box", role: "dialog", "aria-label": "Arrange tabs", children: [
      a.jsx("h2", { children: "Arrange tabs" }),
      a.jsx("p", { className: "muted small", children: "Drag a tab, or use the arrows, to put the top-bar tabs in the order you like. Only your own tabs change; other users keep theirs." }),
      a.jsx("ol", { className: "nv-list", children: list.map((t, i) => a.jsxs("li", {
        className: `nv-item${drag === i ? " nv-drag" : ""}`, draggable: !0,
        onDragStart: e => { setDrag(i); e.dataTransfer.effectAllowed = "move"; },
        onDragOver: e => { e.preventDefault(); },
        onDrop: e => { e.preventDefault(); drop(i); },
        onDragEnd: () => setDrag(null),
        children: [
          a.jsx("span", { className: "nv-grip", "aria-hidden": "true", children: "\u2630" }),
          a.jsx("span", { className: "nv-pos", children: i + 1 }),
          a.jsx("span", { className: "nv-label", children: t.label }),
          a.jsx("button", { type: "button", className: "btn tiny", disabled: i === 0, "aria-label": `Move ${t.label} earlier`, onClick: () => move(i, -1), children: "\u25B2" }),
          a.jsx("button", { type: "button", className: "btn tiny", disabled: i === list.length - 1, "aria-label": `Move ${t.label} later`, onClick: () => move(i, 1), children: "\u25BC" })] }, t.href + t.label)) }),
      err && a.jsx("div", { className: "note bad", role: "alert", children: err }),
      a.jsxs("div", { className: "nv-actions", children: [
        a.jsx("button", { type: "button", className: "btn", disabled: busy, onClick: () => save([]), children: "Reset to default" }),
        a.jsx("span", { className: "nv-gap" }),
        a.jsx("button", { type: "button", className: "btn", disabled: busy, onClick: onClose, children: "Cancel" }),
        a.jsx("button", { type: "button", className: "btn primary", disabled: busy, onClick: () => save(list.map(t => t.href)), children: busy ? "Saving\u2026" : "Save order" })] })] }) });
}
