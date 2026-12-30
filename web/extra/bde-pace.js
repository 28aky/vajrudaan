/* VAJR UDAAN 1.9.0 - Overview: "Season Pace : Brigade-wise" (DIV_AQ only).
 *
 * The same pace as the bundle's "Season Pace : All Brigades Combined" card (Gg), worked out for
 * each brigade (BAQ) on its own share of the season hours: current pace = hours its loads
 * have flown (reported sorties only) over the flying days gone; required pace = its hours
 * left over the flying days left. Data: GET /api/pace (its "brigades" list).
 *
 * Uses the bundle's own names: a (JSX runtime), Ee (data hook), se (API), ve (error),
 * Ne (date).
 */
function BPv() {
  const { data: c, error: o } = Ee(se.pace);
  if (o) return a.jsx(ve, { error: o });
  if (!c || c.scope !== "div" || !(c.brigades || []).length) return null;
  const r1 = (x) => Math.round(x * 10) / 10,
    pace = (x) => (x === null || x === undefined ? "–" : `${r1(x)} h / day`),
    top = Math.max(1e-9, ...c.brigades.flatMap((b) => [b.current_pace_h ?? 0, b.required_pace_h ?? 0])) * 1.1,
    bar = (v, color) => a.jsx("span", { className: "hbar-track bp-track", children: v !== null && v > 0 &&
      a.jsx("span", { className: "hbar-fill", style: { width: `${(v / top) * 100}%`, background: color } }) }),
    state = (b) => {
      if (b.budget_h === null) return { text: "Hours not allotted", tone: "" };
      if (c.state === "after" || b.required_pace_h === null) return { text: "Season over", tone: "" };
      if (c.state === "before" || b.current_pace_h === null) return { text: "Not started", tone: "" };
      if (b.left_h < 0) return { text: `Over its share by ${r1(-b.left_h)} h`, tone: "bad" };
      return b.current_pace_h + 0.005 >= b.required_pace_h
        ? { text: "On pace", tone: "good" }
        : { text: `Behind: fly ${pace(b.required_pace_h - b.current_pace_h)} more`, tone: "warn" };
    };
  return a.jsxs("section", {
    className: "card bp",
    children: [
      a.jsxs("div", { className: "card-head", children: [
        a.jsx("h2", { children: "Season Pace : Brigade-wise" }),
        a.jsxs("span", { className: "muted small", children: ["As of ", Ne(c.as_of), " · ", c.flying_days_gone, " flying days gone · ", c.flying_days_left, " left"] })] }),
      a.jsx("p", { className: "muted small", children: "Each brigade on its own share of the season hours. Hours used: only the sorties reported as flown, shared among the brigades they carried. Current pace: hours used over the flying days gone. Required pace: hours left over the flying days left." }),
      a.jsx("div", { className: "table-wrap", children: a.jsxs("table", { className: "table bp-table", children: [
        a.jsx("thead", { children: a.jsxs("tr", { children: [
          a.jsx("th", { children: "Brigade" }),
          a.jsx("th", { className: "num", children: "Hours" }),
          a.jsx("th", { className: "num", children: "Used" }),
          a.jsx("th", { className: "num", children: "Left" }),
          a.jsx("th", { children: a.jsx("span", { className: "bp-key", style: { "--k": "#1b64be" }, children: "Current pace" }) }),
          a.jsx("th", { children: a.jsx("span", { className: "bp-key", style: { "--k": "#d9a21b" }, children: "Required pace" }) }),
          a.jsx("th", { children: "Status" })] }) }),
        a.jsx("tbody", { children: c.brigades.map((b) => {
          const s = state(b);
          return a.jsxs("tr", { children: [
            a.jsxs("td", { children: [a.jsx("strong", { children: b.name }),
              a.jsxs("div", { className: "muted small", children: [b.username.toUpperCase(), b.bases.length ? ` · ${b.bases.join(", ")}` : ""] })] }),
            a.jsx("td", { className: "num", children: b.budget_h === null ? "–" : `${b.budget_h} h` }),
            a.jsxs("td", { className: "num", children: [b.used_h, " h"] }),
            a.jsx("td", { className: `num ${b.left_h !== null && b.left_h < 0 ? "bad-text" : ""}`, children: b.left_h === null ? "–" : `${b.left_h} h` }),
            a.jsx("td", { title: `Current pace: ${pace(b.current_pace_h)}`, children: a.jsxs("div", { className: "bp-cell", children: [bar(b.current_pace_h, "#1b64be"), a.jsx("strong", { children: pace(b.current_pace_h) })] }) }),
            a.jsx("td", { title: `Required pace: ${pace(b.required_pace_h)}`, children: a.jsxs("div", { className: "bp-cell", children: [bar(b.required_pace_h, "#d9a21b"), a.jsx("strong", { children: pace(b.required_pace_h) })] }) }),
            a.jsx("td", { children: a.jsx("span", { className: `bp-state ${s.tone}`, children: s.text }) })] }, b.username);
        }) })] }) })],
  });
}
