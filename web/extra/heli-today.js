/* VAJR UDAAN 1.6.0 - top bar: "Heptrs today" in place of the fixed "Flying day 07:00-17:00".
 *
 * web/extra/apply.py inserts this function into the bundle's module scope and puts it in the
 * top bar (Ov) where "Flying day" was. It uses the bundle's own names: a (JSX runtime),
 * z (React). It fetches by itself (not through me) so its refresh every 2 minutes does not
 * flash the page's loading bar.
 *
 * Server side: GET /api/heli-today. A Heptr Management Officer sees his own helicopters,
 * a BAQ those flying from his bases, DIV_AQ and ADMIN the whole fleet.
 */
function HTv() {
  const [d, setD] = z.useState(null);
  z.useEffect(() => {
    let live = !0;
    const get = () => fetch("/api/heli-today", { credentials: "same-origin" })
      .then(r => r.ok ? r.json() : null).then(j => { live && j && setD(j); }).catch(() => {});
    get();
    const t = window.setInterval(get, 12e4);
    return () => { live = !1; window.clearInterval(t); };
  }, []);
  if (!d) return null;
  const list = d.aircraft || [];
  if (!list.length) return null;
  const word = { available: "flying", limited: "limited hours", off: "off today", no_flying: "no-flying day" };
  const tip = h => {
    let s = `${h.id} (home ${h.home}): ${word[h.state]}`;
    if (h.state === "limited") s += ` (${h.hours} of ${h.limit_h} h)`;
    if (h.note) s += ` - ${h.note}`;
    const n = h.sorties;
    s += n.planned ? ` · ${n.planned} sortie${n.planned === 1 ? "" : "s"} today, ${n.reported} reported` : " · no sorties today";
    return s;
  };
  if (d.fleet_no_flying)
    return a.jsxs("span", { className: "ops-heli", title: list.map(tip).join("\n"), children: [
      "Heptrs today ", a.jsx("strong", { className: "ht-stop", children: "No flying" }),
      d.fleet_reason ? a.jsx("span", { className: "muted-on-dark", children: d.fleet_reason }) : null] });
  const up = list.filter(h => h.state === "available" || h.state === "limited").length,
    down = list.length - up,
    planned = list.reduce((k, h) => k + h.sorties.planned, 0),
    reported = list.reduce((k, h) => k + h.sorties.reported, 0);
  return a.jsxs("span", { className: "ops-heli", children: [
    "Heptrs today ",
    a.jsxs("strong", { children: [up, " of ", list.length, " flying"] }),
    list.length <= 8 && a.jsx("span", { className: "ht-chips", children: list.map(h =>
      a.jsx("span", { className: `ht-chip ht-${h.state}`, title: tip(h), children: h.id }, h.id)) }),
    down > 0 && a.jsxs("span", { className: "ht-down", title: list.filter(h => h.state === "off" || h.state === "no_flying").map(tip).join("\n"),
      children: [down, " off"] }),
    planned > 0 && a.jsxs("span", { className: "muted-on-dark", children: ["Sorties ", reported, "/", planned, " reported"] })] });
}

/* The warning after the Heptr Management Officer cuts hours (Weekly report, Daily
 * availability) on a day an approved plan already flies that helicopter more: the server
 * gives "approved_short". New plans already use the new hours; approved ones stay. */
function HSw(list) {
  if (!list || !list.length) return null;
  const plans = [...new Set(list.flatMap(x => x.plans))].sort((p, q) => p - q);
  return `Saved, but approved plan${plans.length > 1 ? "s" : ""} ${plans.join(", ")} still ` +
    `fl${plans.length > 1 ? "y" : "ies"} these helicopters more than the hours now set: ` +
    list.map(x => x.text).join("; ") + ". New plans use the new hours. For the approved " +
    "sorties, tell the DIV_AQ to cancel that plan and plan again, or report them Not completed.";
}

/* The DIV_AQ's alerts (and the ADMIN's): changes by the Heptr Management Officer that touch
 * approved sorties. A button at the right of the top bar, red with the count of changes not
 * seen yet; it opens the list. Server side: GET /api/alerts, POST /api/alerts/seen. */
function ALv() {
  const me = mt();
  const ok = Ue(me, "alerts");
  const [d, setD] = z.useState(null),
    [open, setOpen] = z.useState(!1),
    [all, setAll] = z.useState(!1),
    [busy, setBusy] = z.useState(!1);
  const get = z.useCallback(() => ok ? fetch(`/api/alerts${all ? "?all=true" : ""}`, { credentials: "same-origin" })
    .then(r => r.ok ? r.json() : null).then(j => { j && setD(j); }).catch(() => {}) : Promise.resolve(), [ok, all]);
  z.useEffect(() => {
    if (!ok) return;
    get();
    const t = window.setInterval(get, 6e4);
    return () => window.clearInterval(t);
  }, [ok, get]);
  if (!ok || !d) return null;
  const seen = ids => {
    setBusy(!0);
    fetch("/api/alerts/seen", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(ids ? { ids } : {}) }).then(get).finally(() => setBusy(!1));
  };
  const when = t => { const x = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(t) ? t : t + "Z"); return x.toLocaleDateString("en-GB", { day: "2-digit", month: "short" }) + " " +
    x.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: !1 }); };
  const n = d.unseen, bad = d.conflicts;
  return a.jsxs("span", { className: "al-wrap", children: [
    a.jsxs("button", { type: "button", className: `al-btn${n ? (bad ? " al-bad" : " al-new") : ""}`, "aria-expanded": open,
      title: "Changes by the Heptr Management Officer that touch approved sorties", onClick: () => setOpen(v => !v), children: [
        a.jsx("span", { "aria-hidden": "true", children: "\u{1F514}" }),
        n ? a.jsxs(a.Fragment, { children: [" ", a.jsx("strong", { children: n }), ` change${n === 1 ? "" : "s"}`,
          bad ? a.jsxs("span", { className: "al-count", children: [bad, " conflict", bad === 1 ? "" : "s"] }) : null] })
          : " Changes"] }),
    open && a.jsxs("div", { className: "al-panel", role: "dialog", "aria-label": "Changes by the Heptr Management Officer", children: [
      a.jsxs("div", { className: "al-head", children: [
        a.jsxs("div", { children: [a.jsx("strong", { children: "Changes by the Heptr Management Officer" }),
          a.jsx("div", { className: "muted small", children: "Each one touches sorties of an approved plan. A conflict: those sorties cannot be flown as approved; cancel the plan and plan again, or agree with the Heptr Management Officer." })] }),
        a.jsx("button", { type: "button", className: "btn tiny", onClick: () => setOpen(!1), children: "Close" })] }),
      a.jsxs("div", { className: "al-tools", children: [
        a.jsx("button", { type: "button", className: "btn tiny", onClick: () => setAll(v => !v), children: all ? "Show new only" : "Show last 30 days" }),
        n > 0 && a.jsx("button", { type: "button", className: "btn tiny primary", disabled: busy, onClick: () => seen(null), children: "Mark all seen" }),
        a.jsx("a", { className: "btn tiny", href: "#/sorties", onClick: () => setOpen(!1), children: "Approved Sorties" })] }),
      d.alerts.length === 0 ? a.jsx("p", { className: "muted al-empty", children: all ? "No changes in the last 30 days." : "Nothing new. Every change has been seen." }) :
      a.jsx("ul", { className: "al-list", children: d.alerts.map(x => a.jsxs("li", { className: `al-item${x.seen ? " al-seen" : ""}${x.conflict ? " al-conflict" : ""}`, children: [
        a.jsxs("div", { className: "al-meta", children: [
          a.jsx("strong", { children: x.title }),
          a.jsxs("span", { className: "muted small", children: [when(x.at), " \u00b7 ", (x.by || "").toUpperCase(),
            x.seen ? ` \u00b7 seen by ${(x.seen_by || "").toUpperCase()}` : ""] }),
          !x.seen && a.jsx("button", { type: "button", className: "btn tiny", disabled: busy, onClick: () => seen([x.id]), children: "Mark seen" })] }),
        a.jsx("ul", { children: x.lines.map((l, i) => a.jsx("li", { className: l.conflict ? "al-line-bad" : "", children: l.text }, i)) })] }, x.id)) })] })] });
}
