#!/usr/bin/env python3
"""Build web/dist with the additions in web/extra (the web app's source is not available).

Starts from the ORIGINAL 1.0.0 bundle in "FINAL V UDAAN/app/web/dist" every time, so it can
be run again safely. It writes the result under a new hashed name in web/dist/assets, so
browsers fetch it fresh, and points web/dist/index.html at it. index.html itself is served
with no-cache.

    python3 web/extra/apply.py
"""
import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]            # the source tree
ORIG = ROOT / "FINAL V UDAAN" / "app" / "web" / "dist"
DIST = ROOT / "web" / "dist"
EXTRA = ROOT / "web" / "extra"
ORIG_JS = "index-BPPYJvg5.js"
ORIG_CSS = "index-JqGy2zhm.css"


def sub(text: str, old: str, new: str, where: str) -> str:
    n = text.count(old)
    if n != 1:
        sys.exit(f"apply.py: expected exactly one {where!r} in the bundle, found {n}")
    return text.replace(old, new)


def main() -> None:
    js = (ORIG / "assets" / ORIG_JS).read_text(encoding="utf-8")
    card = (EXTRA / "network-card.js").read_text(encoding="utf-8") + "\n" + \
        (EXTRA / "heli-card.js").read_text(encoding="utf-8")

    # 1. the card, in the bundle's module scope, before the Rename card
    js = sub(js, "function xv({onRenamed:c}){", card + "\nfunction xv({onRenamed:c}){", "Rename card")
    # 2. on the Settings page (gv), under the Rename card; each card reloads the other's list
    gv = js.index("function gv(){")
    head, tail = js[:gv], js[gv:]
    tail = sub(tail, "[T,q]=z.useState(!1);",
               "[T,q]=z.useState(!1),[nwA,nwSetA]=z.useState(0),[nwB,nwSetB]=z.useState(0);",
               "Settings page state")
    tail = sub(tail, "a.jsx(xv,{onRenamed:()=>{d()}})",
               'a.jsx(xv,{onRenamed:()=>{nwSetB(k=>k+1),d()}},"r"+nwA),'
               'a.jsx(NWv,{onChanged:()=>{nwSetA(k=>k+1),d()}},"n"+nwB),'
               'a.jsx(HRv,{onChanged:()=>{d()}})', "Rename card on Settings")
    js = head + tail
    # 3. routes are confirmed by Route Enable / Route Disable only (1.1.0 review)
    js = sub(js, 'help:"Round-trip hours from each base to each forward post. Set verified to true once a time is approved."',
             'help:"Round-trip hours from each base to each forward post. Routes are confirmed by the Heptr '
             'Management Officer with Route Enable / Route Disable; the verified column is not needed."',
             "Route times help")
    # 4. Rename: unit and pool ids made of base names now follow the rename
    js = sub(js, "Unit and budget-pool ids stay the same; a unit's name follows its bases.",
             "A unit's name, and a unit or flying-hours pool named after its bases, follow the new names.",
             "Rename help")
    # 5. audit log names for the new entries
    js = sub(js, 'settings_change:"Settings changes",',
             'settings_change:"Settings changes",place_added:"Bases and helipads added",'
             'place_removed:"Bases and helipads removed",places_renamed:"Bases and helipads renamed",',
             "audit labels")
    # 6. the DIV_AQ removes a demand list or single lines (kept on record, left out of plans)
    js = sub(js, "withdrawList:(c,o)=>me(`/api/demand/lists/${c}/withdraw`,_t({note:o})),",
             "withdrawList:(c,o)=>me(`/api/demand/lists/${c}/withdraw`,_t({note:o})),"
             "removeList:(c,o)=>me(`/api/demand/lists/${c}/remove`,_t({note:o})),"
             "removeLine:(c,o)=>me(`/api/demand/lines/${c}/remove`,_t({note:o})),", "demand API")
    js = sub(js, 'C=Ue(d,"demand_approve")&&r.status==="active"&&!r.approved_at;async function L(',
             'C=Ue(d,"demand_approve")&&r.status==="active"&&!r.approved_at,'
             'RM=Ue(d,"demand_remove")&&r.status==="active",'
             'RL=p=>{const T=prompt(`Remove the line ${p.from} → ${p.helipad} on ${Ne(p.day)}? '
             'It stays on record and is left out of new plans.\\n\\nReason:`);'
             'T!==null&&(E(null),se.removeLine(p.id,T).then(q=>y({...r,...q})).catch(q=>E(q.message)))};'
             'async function L(', "demand list page state")
    js = sub(js, 'children:"Withdraw list"})]}),',
             'children:"Withdraw list"}),RM&&a.jsx("button",{className:"btn danger",onClick:()=>{'
             'const p=prompt("Remove this whole list? It stays on record (marked withdrawn) and is left '
             'out of new plans; plans already made are not changed.\\n\\nReason:");'
             'p!==null&&(E(null),se.removeList(r.id,p).then(()=>x()).catch(T=>E(T.message)))},'
             'children:"Remove list"})]}),', "Remove list button")
    js = sub(js, "You may change only a line's priority, with its selector. ",
             "You may change a line's priority with its selector, or remove a line (Remove) or the "
             "whole list (Remove list); removed lines stay on record and are left out of new plans. ",
             "DIV_AQ note")
    js = sub(js, 'a.jsx("th",{children:"Requested"})]})',
             'a.jsx("th",{children:"Requested"}),RM&&a.jsx("th",{})]})', "line table head")
    js = sub(js, 'children:p.requested_priority!==p.priority?`Priority ${p.requested_priority}`:"same"})]},p.id))',
             'children:p.requested_priority!==p.priority?`Priority ${p.requested_priority}`:"same"}),'
             'RM&&a.jsx("td",{className:"num",children:a.jsx("button",{className:"btn tiny danger",'
             'onClick:()=>RL(p),children:"Remove"})})]},p.id))', "line Remove button")
    js = sub(js, 'a.jsxs("p",{className:"muted small",children:["Base ",r.base," belongs to ",',
             '(r.removed_items??[]).length>0&&a.jsxs("section",{className:"card flush",children:['
             'a.jsx("div",{className:"toolbar",children:a.jsxs("h2",{children:["Removed lines (",'
             'r.removed_items.length,")"]})}),a.jsxs("table",{className:"table",children:[a.jsx("thead",'
             '{children:a.jsxs("tr",{children:[a.jsx("th",{children:"Date"}),a.jsx("th",{children:"From → To"}),'
             'a.jsx("th",{className:"num",children:"Passengers"}),a.jsx("th",{className:"num",children:"Cargo kg"}),'
             'a.jsx("th",{children:"Priority"}),a.jsx("th",{children:"Removed"})]})}),a.jsx("tbody",{children:'
             'r.removed_items.map(p=>a.jsxs("tr",{className:"muted",children:[a.jsx("td",{children:Ne(p.day)}),'
             'a.jsxs("td",{children:[p.from," ",p.trip==="round"?"⇄":"→"," ",p.helipad]}),'
             'a.jsx("td",{className:"num",children:p.passengers}),a.jsx("td",{className:"num",children:p.cargo_kg||""}),'
             'a.jsx("td",{children:p.priority}),a.jsxs("td",{children:[Zt(p.removed_at)," by ",La(p.removed_by??"")]})]},p.id))})]})]}),'
             'a.jsxs("p",{className:"muted small",children:["Base ",r.base," belongs to ",', "removed lines table")
    js = sub(js, 'Q.priority_changed>0&&a.jsxs("div",{className:"muted small",children:[Q.priority_changed," priority change(s)"]})',
             'Q.priority_changed>0&&a.jsxs("div",{className:"muted small",children:[Q.priority_changed," priority change(s)"]}),'
             'Q.removed_lines>0&&a.jsxs("div",{className:"muted small",children:[Q.removed_lines," line(s) removed"]})',
             "removed count on lists page")
    js = sub(js, 'demand_withdraw:"Demand withdrawn"',
             'demand_withdraw:"Demand withdrawn",demand_remove:"Demand lists removed (DIV_AQ)",'
             'demand_line_remove:"Demand lines removed (DIV_AQ)"', "audit labels for removal")

    # 7. the sortie table fits the screen (no scrolling to the right): sortie-table.js
    #    replaces the bundle's own (renamed Vg_orig, no longer used)
    js = sub(js, "function Vg({sorties:c,showWho:o,mineOnly:d,mayComplete:r,onChanged:f}){",
             (EXTRA / "sortie-table.js").read_text(encoding="utf-8")
             + "\nfunction Vg_orig({sorties:c,showWho:o,mineOnly:d,mayComplete:r,onChanged:f}){",
             "sortie table")

    # 8. a sortie reported not completed gives its loads back to the DIV_AQ as demand
    js = sub(js, '["not_completed","Not completed","Did not fly, or turned back"]',
             '["not_completed","Not completed","Did not fly, or turned back. Its loads go back to the '
             'DIV_AQ as demand, to plan again"]', "completion choice text")
    js = sub(js, 'Q.removed_lines>0&&a.jsxs("div",{className:"muted small",children:[Q.removed_lines," line(s) removed"]})',
             'Q.removed_lines>0&&a.jsxs("div",{className:"muted small",children:[Q.removed_lines," line(s) removed"]}),'
             'Q.returned_from_sortie&&a.jsx("div",{children:a.jsx("span",{className:"badge warnish",'
             'title:"Loads of a sortie reported not completed, given back to be planned again",'
             'children:"Returned – not flown"})})', "returned badge on lists page")
    js = sub(js, 'demand_line_remove:"Demand lines removed (DIV_AQ)"',
             'demand_line_remove:"Demand lines removed (DIV_AQ)",demand_returned:"Demand returned (sortie not completed)",'
             'demand_return_undone:"Returned demand withdrawn (sortie reported flown)",aircraft_renamed:"Helicopters renamed"', "audit labels for returns")

    # 9. the "Air Maint Report" page (airmaint-page.js): top bar, router, page
    js = sub(js, "function xv({onRenamed:c}){",
             (EXTRA / "airmaint-page.js").read_text(encoding="utf-8") + "\nfunction xv({onRenamed:c}){",
             "Air Maint page function")
    js = sub(js, '{href:"#/sorties",label:"Approved Sorties",match:c=>c==="/sorties",need:[]},',
             '{href:"#/sorties",label:"Approved Sorties",match:c=>c==="/sorties",need:[]},'
             '{href:"#/airmaint",label:"Air Maint Report",match:c=>c==="/airmaint",need:["airmaint"]},',
             "Air Maint in the top bar")
    js = sub(js, 'q==="/sorties"?g=a.jsx(Eg,{}):',
             'q==="/airmaint"&&Ue(c,"airmaint")?g=a.jsx(AMv,{}):q==="/sorties"?g=a.jsx(Eg,{}):',
             "Air Maint route")

    # 10. the top bar: "Heptrs today" (heli-today.js) in place of the fixed "Flying day"
    js = sub(js, "function xv({onRenamed:c}){",
             (EXTRA / "heli-today.js").read_text(encoding="utf-8") + "\nfunction xv({onRenamed:c}){",
             "Heptrs today function")
    js = sub(js, 'c&&a.jsxs("span",{className:"ops-window",children:["Flying day ",a.jsxs("strong",{children:[c.day_window[0],"–",c.day_window[1]]})]})',
             "c&&a.jsx(HTv,{}),a.jsx(ALv,{})", "Flying day in the top bar")

    # 11. Weekly report / Daily availability: warn when an approved plan still flies a
    #     helicopter more than the hours just set (server: "approved_short")
    js = sub(js, '.then(()=>(b({}),N(null),L("Week report saved. The DIV_AQ now sees this week and plans use these hours and timings."),x()))',
             '.then(R=>(b({}),N(null),L("Week report saved. The DIV_AQ now sees this week and plans use these hours and timings."),'
             'T(HSw(R&&R.approved_short)),x()))', "week saved message")
    js = sub(js, 'S(!0);try{for(const{a:P,h:K}of B){', 'S(!0);const WS=[];try{for(const{a:P,h:K}of B){',
             "daily availability save start")
    js = sub(js, '||await se.setAvailability(f,P.id,K,C,null)}g(`Saved flying hours for ${Ne(f)}.`),m({}),L(""),r(f)}catch(P){T(P.message)}',
             '||WS.push(...((await se.setAvailability(f,P.id,K,C,null))?.approved_short||[]))}'
             'g(`Saved flying hours for ${Ne(f)}.`),m({}),L(""),r(f),T(HSw(WS))}catch(P){T(P.message)}',
             "daily availability save end")
    js = sub(js, 'se.setAvailability(c,o,q,E,null).then(f)',
             'se.setAvailability(c,o,q,E,null).then(R=>{const w=HSw(R&&R.approved_short);w&&window.alert(w),f(R)})',
             "availability cell editor")

    # 12. the "Projections" page (projections-page.js): DIV_AQ's month calendar
    js = sub(js, "function xv({onRenamed:c}){",
             (EXTRA / "projections-page.js").read_text(encoding="utf-8") + "\nfunction xv({onRenamed:c}){",
             "Projections page function")
    js = sub(js, '{href:"#/airmaint",label:"Air Maint Report",match:c=>c==="/airmaint",need:["airmaint"]},',
             '{href:"#/airmaint",label:"Air Maint Report",match:c=>c==="/airmaint",need:["airmaint"]},'
             '{href:"#/projections",label:"Projections",match:c=>c==="/projections",need:["projections"]},',
             "Projections in the top bar")
    js = sub(js, 'q==="/airmaint"&&Ue(c,"airmaint")?g=a.jsx(AMv,{}):',
             'q==="/airmaint"&&Ue(c,"airmaint")?g=a.jsx(AMv,{}):q==="/projections"&&Ue(c,"projections")?g=a.jsx(PJv,{}):',
             "Projections route")

    # 13. each user's own order of the top-bar tabs (nav-order.js): sort, menu entry, dialog
    js = sub(js, "function xv({onRenamed:c}){",
             (EXTRA / "nav-order.js").read_text(encoding="utf-8") + "\nfunction xv({onRenamed:c}){",
             "tab order functions")
    tabs = ('Tv.filter(M=>M.need.every(S=>Ue(c,S))&&(!M.any||M.any.some(S=>Ue(c,S)))'
            '&&!M.hideFor?.includes(c.role)&&(!M.only||M.only.includes(c.role)))')
    js = sub(js, "m=" + tabs + ",", "m=NVo(" + tabs + ",c.nav_order),[nvOpen,nvSet]=z.useState(!1),",
             "top-bar tabs in the user's order")
    js = sub(js, 'a.jsx(Xg,{onDone:M=>{d(M),x(!1)},compact:!0}),',
             'a.jsx(Xg,{onDone:M=>{d(M),x(!1)},compact:!0}),'
             'a.jsx("button",{className:"btn",onClick:()=>{x(!1),nvSet(!0)},children:"Arrange tabs"}),',
             "Arrange tabs in the account menu")
    js = sub(js, 'a.jsx(Ov,{}),',
             'a.jsx(Ov,{}),nvOpen&&a.jsx(NVd,{tabs:m,onSaved:M=>{d(M),nvSet(!1)},onClose:()=>nvSet(!1)}),',
             "Arrange tabs dialog")

    # 14. the sortie report form (av) opens with the choice picked in the sortie table
    js = sub(js, 'function av({s:c,onDone:o}){const[d,r]=z.useState(c.completion||"completed"),[f,x]=z.useState(String(c.completion?"":(c.flying_min/60).toFixed(2)))',
             'function av({s:c,onDone:o,pick:pk}){const[d,r]=z.useState(pk||c.completion||"completed"),'
             '[f,x]=z.useState(String(c.completion||pk==="not_completed"?"":(c.flying_min/60).toFixed(2)))',
             "report form picked choice")

    # 15. Optimize Plan/Route: a plan is made for one day (plan-form.js replaces the bundle's
    #     form ov, renamed ov_orig, unused)
    js = sub(js, "function ov({onClose:c}){",
             (EXTRA / "plan-form.js").read_text(encoding="utf-8") + "\nfunction ov_orig({onClose:c}){",
             "new-plan form")
    js = sub(js, "Pick approved demand, optimise each helicopter's routes, check them, download the route sheets and approve.",
             "Plan one day at a time: the approved demand still to fly on that day, and what is still waiting "
             "from earlier days. Optimise each helicopter's routes, check them, download the route sheets and approve.",
             "Optimize Plan/Route help")
    #     a plan that replaces the day's approved plan: say so on the draft, and when approving
    js = sub(js, 'confirm(`Approve plan ${d.id}? Its ${Fe(Y.flying_min)} h will be authorized against the budget.`)',
             'confirm((d.replaces?`Plan ${d.replaces}, already approved for this day, will be cancelled and removed '
             'everywhere; this plan takes its place.\n\n`:"")+`Approve plan ${d.id}? Its ${Fe(Y.flying_min)} h will be '
             'authorized against the budget.`)', "approve confirm")
    js = sub(js, 'children:["Check each helicopter\'s routes below, then ",',
             'children:[d.replaces?a.jsxs("strong",{children:["This plan replaces plan ",d.replaces,": approving it '
             'cancels plan ",d.replaces,". "]}):null,"Check each helicopter\'s routes below, then ",',
             "draft note: replaces")

    # 16. Approved Sorties: no yellow "sortie(s) not flown as planned" box under the tabs (the
    #     table shows each sortie's report)
    i = js.index('(()=>{const S=T.filter(j=>j.completion==="not_completed"||j.completion==="amended");return S.length?')
    j = js.index(':null})(),', i) + len(':null})(),')
    js = sub(js, js[i:j], "", "not flown as planned box")

    # 17. the report form: the reason (remarks) is optional for every report
    js = sub(js, 'children:d==="completed"?"Remarks (optional)":"Reason / what happened (required)"',
             'children:d==="completed"?"Remarks (optional)":"Reason / what happened (optional)"', "reason label")
    js = sub(js, 'required:d!=="completed",', 'required:!1,', "reason not required")

    # 18. Overview: "Season Pace : Brigade-wise" (bde-pace.js) for the DIV_AQ, under the
    #     combined season pace
    js = sub(js, "\nfunction xv({onRenamed:c}){",
             (EXTRA / "bde-pace.js").read_text(encoding="utf-8") + "\nfunction xv({onRenamed:c}){",
             "brigade pace component")
    js = sub(js, 'c.role==="DIVAQ"&&a.jsx(Gg,{}),', 'c.role==="DIVAQ"&&a.jsx(Gg,{}),c.role==="DIVAQ"&&a.jsx(BPv,{}),',
             "brigade pace on overview")

    # 19. Overview tiles: "Flying hours left" = season total less the hours flown (in step with
    #     "Flown so far"); "Psg / Cargo" flown so far in place of the fixed "Flying day"
    js = sub(js, 'a.jsx(Te,{label:"Flying hours left",value:`${(w.remaining_min/60).toFixed(1)} h`,sub:`of ${o.global_ceiling_h} h season total`,tone:w.remaining_min<w.ceiling_min*.15?"warn":void 0})',
             'a.jsx(Te,{label:"Flying hours left",value:`${((w.ceiling_min-w.actual_min)/60).toFixed(1)} h`,sub:`${o.global_ceiling_h} h season total − ${(w.actual_min/60).toFixed(1)} h flown`,tone:w.ceiling_min-w.actual_min<w.ceiling_min*.15?"warn":void 0})',
             "hours left tile")
    js = sub(js, 'a.jsx(Te,{label:"Flying day",value:`${o.day_window[0]}–${o.day_window[1]}`,sub:`${o.aircraft.length} helicopters · ${o.helipads.length} forward posts`})',
             'a.jsx(Te,{label:"Psg / Cargo",value:o.flown?`${o.flown.passengers} / ${Math.round(o.flown.cargo_kg*100)/100} Kg`:"–",sub:o.flown?`flown so far · ${o.flown.sorties} sortie${o.flown.sorties===1?"":"s"} reported flown`:""})',
             "psg cargo tile")

    # 20. Approved Sorties day by day (sorties-page.js replaces the bundle's page Eg): today's
    #     and coming days' buttons on top, one day shown at a time, earlier days in an Archive
    js = sub(js, "function Eg(){", "function Eg_orig(){", "original sorties page")
    js = sub(js, "\nfunction xv({onRenamed:c}){",
             (EXTRA / "sorties-page.js").read_text(encoding="utf-8") + "\nfunction xv({onRenamed:c}){",
             "day-by-day sorties page")

    css = (ORIG / "assets" / ORIG_CSS).read_text(encoding="utf-8") + "\n" + \
        (EXTRA / "extra.css").read_text(encoding="utf-8")
    css_name = f"index-{hashlib.sha256(css.encode()).hexdigest()[:8]}.css"
    name = f"index-{hashlib.sha256(js.encode()).hexdigest()[:8]}.js"
    if DIST.exists():
        shutil.rmtree(DIST)
    shutil.copytree(ORIG, DIST)
    (DIST / "assets" / ORIG_JS).unlink()
    (DIST / "assets" / name).write_text(js, encoding="utf-8")
    (DIST / "assets" / ORIG_CSS).unlink()
    (DIST / "assets" / css_name).write_text(css, encoding="utf-8")
    html = (DIST / "index.html").read_text(encoding="utf-8")
    html = sub(html, f"/assets/{ORIG_JS}", f"/assets/{name}", "index.html script")
    html = sub(html, f"/assets/{ORIG_CSS}", f"/assets/{css_name}", "index.html stylesheet")
    (DIST / "index.html").write_text(html, encoding="utf-8")
    # the result must be valid JavaScript
    check = subprocess.run(["node", "--check", "--input-type=module"], input=js, text=True,
                           capture_output=True)
    if check.returncode:
        sys.exit("apply.py: the bundle is not valid JavaScript:\n" + check.stderr[-2000:])
    print(f"web/dist built: assets/{name}, assets/{css_name}")


if __name__ == "__main__":
    main()
