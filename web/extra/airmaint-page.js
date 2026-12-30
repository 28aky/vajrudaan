/* VAJR UDAAN 1.6.0 - "Air Maint Report" page: the RW Air Maint report in the DIV_AQ's format.
 *
 * web/extra/apply.py inserts this function into the bundle's module scope, adds the page
 * to the top bar (permission "airmaint") and to the router (#/airmaint). It uses the
 * bundle's own names: a (JSX runtime), z (React), me (fetch), ve (error note), We (loading).
 *
 * Server side: GET /api/airmaint, /api/airmaint.pdf, /api/airmaint.xlsx (vhot.airmaint).
 * The server decides what each role sees: the DIV_AQ and the ADMIN every view; a BAQ its
 * own loads (BAQ-wise, helicopter-wise); a Heptr Management Officer his helicopters.
 */
function AMv() {
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`,
    today = iso(new Date()),
    [from, setFrom] = z.useState(today),
    [to, setTo] = z.useState(today),
    mode = "completed",                     // since 1.9.1: the completed report only
    [view, setView] = z.useState(null),
    [ref, setRef] = z.useState(""),
    [flownOnly, setFlownOnly] = z.useState(!1),
    [data, setData] = z.useState(null),
    [err, setErr] = z.useState(null),
    [busy, setBusy] = z.useState(!1);
  const params = (v) => {
    const p = new URLSearchParams({ date_from: from, date_to: to || from, mode, view: v });
    if (ref.trim()) p.set("ref", ref.trim());
    if (flownOnly) p.set("flown_only", "true");
    return p.toString();
  };
  z.useEffect(() => {
    let live = !0;
    setBusy(!0); setErr(null);
    // the first answer tells the views open to this role; start on the first of them
    const tryView = async () => {
      for (const v of view ? [view] : ["div", "baq", "heli"]) {
        try { return await me(`/api/airmaint?${params(v)}`); } catch (e) { if (view || !/not open/.test(e.message)) throw e; }
      }
      throw new Error("no report is open to your role");
    };
    tryView().then((r) => { if (live) { setData(r); if (!view) setView(r.view); } })
      .catch((e) => live && setErr(e.message)).finally(() => live && setBusy(!1));
    return () => { live = !1; };
  }, [from, to, mode, view, flownOnly]);

  const names = { div: "Daily report (formation-wise)", heli: "Heptr-wise", baq: "BAQ-wise", summary: "Overall Summary" },
    f3 = (x) => Number(x).toFixed(3),
    day = (n) => { const d = new Date(); d.setDate(d.getDate() + n); const s = iso(d); setFrom(s); setTo(s); },
    // since 1.9.0: the week (Monday to Sunday) of the date chosen
    week = () => { const d = new Date(`${from || today}T00:00:00`); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); const m = iso(d); d.setDate(d.getDate() + 6); setFrom(m); setTo(iso(d)); },
    isWeek = (() => { const d = new Date(`${from}T00:00:00`), e = new Date(`${to}T00:00:00`); return d.getDay() === 1 && (e - d) / 864e5 === 6; })(),
    hh = (x) => (x === null || x === undefined ? "-" : `${Math.round(x * 100) / 100}`),
    summary = () => a.jsx("section", { className: "card am-card", children: a.jsxs("table", { className: "am-table am-sum-table", children: [
      a.jsx("thead", { children: a.jsx("tr", { children: ["Fmn", "Sorties", "Psg-Ind", "Psg-Deind", "Cargo (kg)", "Total Hrs Allocated", "Previous Week Utilized", "Utilized This Week", "Bal Hrs", "Current Pace of Week", "Tgt Pace Next Week"].map((h) => a.jsx("th", { children: h }, h)) }) }),
      a.jsx("tbody", { children: [...data.summary, data.summary_total].map((r) => a.jsxs("tr", { className: r === data.summary_total ? "am-total" : r.sorties ? "am-flown" : "", children: [
        a.jsx("td", { className: "am-bde", children: r.fmn }), a.jsx("td", { children: r.sorties }),
        a.jsx("td", { children: r.psg_ind }), a.jsx("td", { children: r.psg_deind }), a.jsx("td", { children: r.cargo_kg }),
        a.jsx("td", { children: hh(r.alloc) }), a.jsx("td", { children: hh(r.prev_h) }), a.jsx("td", { children: hh(r.week_h) }),
        a.jsx("td", { className: r.bal !== null && r.bal < 0 ? "bad-text" : "", children: hh(r.bal) }),
        a.jsx("td", { children: r.pace === null ? "-" : `${hh(r.pace)} h/day` }),
        a.jsx("td", { children: r.tgt === null ? "-" : `${hh(r.tgt)} h/day` })] }, r.fmn)) })] }) });

  const section = (sec) => {
    const rows = sec.rows, t = sec.total, has = t.sorties > 0, out = [];
    rows.forEach((r, i) => {
      const first = i === 0 || rows[i - 1].base !== r.base;
      const span = first ? rows.slice(i).findIndex((x) => x.base !== r.base) : 0;
      out.push(a.jsxs("tr", { className: r.sorties ? "am-flown" : "", children: [
        a.jsx("td", { children: `${r.sno}.` }),
        first && a.jsx("td", { rowSpan: span < 0 ? rows.length - i : span, className: "am-base", children: r.base }),
        a.jsx("td", { children: r.loc }),
        a.jsx("td", { children: r.sorties }),
        a.jsx("td", { children: r.indn_tsts }), a.jsx("td", { children: f3(r.indn_t) }),
        a.jsx("td", { children: r.de_tsts }), a.jsx("td", { children: f3(r.de_t) })] }, `${r.base}|${r.loc}`));
    });
    const notes = [t.not_completed ? `${t.not_completed} sortie(s) not completed` : "",
      t.awaiting ? `${t.awaiting} sortie(s) not yet reported` : ""].filter(Boolean);
    return a.jsxs("section", { className: "card am-card", children: [
      a.jsxs("table", { className: "am-table", children: [
        a.jsxs("thead", { children: [
          a.jsx("tr", { children: a.jsx("th", { colSpan: 8, className: "am-sec", children: sec.title }) }),
          a.jsxs("tr", { children: [
            a.jsx("th", { rowSpan: 3, children: "S No" }), a.jsx("th", { rowSpan: 3, children: "Mtg Base" }),
            a.jsx("th", { rowSpan: 3, children: "Loc" }), a.jsx("th", { rowSpan: 3, children: "Sorties" }),
            a.jsx("th", { colSpan: 4, children: data.tonnage })] }),
          a.jsxs("tr", { children: [a.jsx("th", { colSpan: 2, children: "Indn" }), a.jsx("th", { colSpan: 2, children: "De-Indn" })] }),
          a.jsxs("tr", { children: [a.jsx("th", { children: "Tsts" }), a.jsx("th", { children: "Cargo" }),
            a.jsx("th", { children: "Tsts" }), a.jsx("th", { children: "Cargo" })] })] }),
        a.jsxs("tbody", { children: [
          ...out,
          !rows.length && a.jsx("tr", { children: a.jsx("td", { colSpan: 8, className: "muted", children: "No locations flown." }) }),
          a.jsxs("tr", { className: "am-total", children: [
            a.jsx("td", { colSpan: 3, children: "Total" }), a.jsx("td", { children: t.sorties }),
            a.jsx("td", { children: t.indn_tsts }), a.jsx("td", { children: f3(t.indn_t) }),
            a.jsx("td", { children: t.de_tsts }), a.jsx("td", { children: f3(t.de_t) })] }),
          a.jsxs("tr", { className: "am-sum", children: [
            a.jsx("td", { colSpan: 4, children: from === to ? "Total Flying time for the day" : "Total Flying time" }),
            a.jsx("th", { children: "Hr" }), a.jsx("td", { children: has ? String(t.hr).padStart(2, "0") : "-" }),
            a.jsx("th", { children: "Mins" }), a.jsx("td", { children: has ? String(t.min).padStart(2, "0") : "-" })] }),
          a.jsxs("tr", { className: "am-sum", children: [
            a.jsx("td", { colSpan: 4, children: "Total Load Lifted (Tsts & Cargo):" }),
            a.jsx("th", { children: "Tsts" }), a.jsx("td", { children: has ? t.tsts : "-" }),
            a.jsx("th", { children: "Cargo" }), a.jsx("td", { children: has ? f3(t.cargo_t) : "-" })] }),
          a.jsxs("tr", { className: "am-sum", children: [
            a.jsx("td", { colSpan: 4, children: "Total Hepters Emp:" }),
            a.jsx("td", { colSpan: 4, children: has ? `${t.helis_emp} (${t.helis.join(", ")})` : "-" })] })] })] }),
      notes.length > 0 && a.jsx("p", { className: "muted small am-note", children: `${notes.join("; ")} - not counted above.` })] }, sec.key);
  };

  return a.jsxs(a.Fragment, { children: [
    a.jsxs("div", { className: "page-head", children: [
      a.jsxs("div", { children: [
        a.jsx("h1", { children: "Air Maint Report" }),
        a.jsx("p", { className: "muted", children: "The RW Air Maint report: what was flown (completed and amended sorties, as reported by the " +
          "Heptr Management Officer). Tsts are persons, Cargo in tonnes." })] }),
      data && a.jsx($s, { kinds: ["pdf", "xlsx"], url: f => `/api/airmaint.${f}?${params(view)}` })] }),
    a.jsxs("section", { className: "card filters", children: [
      a.jsxs("div", { className: "form-row", children: [
        a.jsxs("label", { className: "field", children: [a.jsx("span", { children: "From date" }),
          a.jsx("input", { type: "date", value: from, onChange: (e) => { setFrom(e.target.value); if (!to || e.target.value > to) setTo(e.target.value); } })] }),
        a.jsxs("label", { className: "field", children: [a.jsx("span", { children: "To date" }),
          a.jsx("input", { type: "date", value: to, min: from, onChange: (e) => setTo(e.target.value) })] }),
        a.jsxs("div", { className: "field", children: [a.jsx("span", { children: "Day" }), a.jsxs("div", { className: "am-quick", children: [
          a.jsx("button", { className: "btn tiny", onClick: () => day(-1), children: "Yesterday" }),
          a.jsx("button", { className: "btn tiny", onClick: () => day(0), children: "Today" }),
          a.jsx("button", { className: "btn tiny", onClick: () => day(1), children: "Tomorrow" }),
          a.jsx("button", { className: `btn tiny${isWeek ? " primary" : ""}`, title: "Monday to Sunday of the week of the From date", onClick: week, children: "Week" })] })] }),
        a.jsxs("label", { className: "field grow", children: [a.jsx("span", { children: "Reference line (optional, printed as \"Appx (Ref ...)\")" }),
          a.jsx("input", { value: ref, maxLength: 200, placeholder: "e.g. HQ 109 Inf Bde Letter No 615/2/Q (RW) dt 18 Dec 2026",
            onChange: (e) => setRef(e.target.value) })] })] }),
      a.jsxs("div", { className: "form-row mt", children: [
        data && data.views.length > 1 && a.jsx("div", { className: "day-tabs", role: "tablist", "aria-label": "View", children:
          data.views.map((v) => a.jsx("button", { role: "tab", className: view === v ? "on" : "", onClick: () => { setView(v); if (v === "summary") week(); }, children: names[v] }, v)) }),
        view !== "summary" && a.jsxs("label", { className: "check", children: [a.jsx("input", { type: "checkbox", checked: flownOnly, onChange: (e) => setFlownOnly(e.target.checked) }),
          " Only locations flown"] })] })] }),
    a.jsx(ve, { error: err }),
    !data ? (busy ? a.jsx(We, {}) : null) : a.jsxs("div", { className: `am-report${busy ? " am-busy" : ""}`, children: [
      data.ref && a.jsxs("div", { className: "am-ref", children: [a.jsx("strong", { children: "Appx" }), a.jsx("div", { children: `(Ref ${data.ref})` })] }),
      a.jsx("div", { className: "am-title", children: data.title }),
      data.view === "summary" ? summary()
        : data.sections.length ? data.sections.map(section) : a.jsx("section", { className: "card empty", children: a.jsx("p", { className: "muted", children: "Nothing to show." }) }),
      data.view === "summary"
        ? a.jsxs("p", { className: "muted small am-legend", children: ["The week of the From date, Monday to Sunday; only sorties reported flown. Sorties, Psg and Cargo: this week. Previous Week Utilized: ", Ne(data.prev_from), " – ", Ne(data.prev_to),
            ". Bal Hrs = Total Hrs Allocated less every hour flown up to the end of this week. Current Pace of Week = Utilized This Week ÷ ", data.days_gone, " flying day(s) gone this week. Tgt Pace Next Week = Bal Hrs ÷ the ", data.days_ahead, " flying day(s) left in the season after this week."] })
        : a.jsx("p", { className: "muted small am-legend", children: "Indn: to the location from a base. De-Indn: from the location back to a base. A sortie to two locations counts at each; the Total counts it once." })] })] });
}
