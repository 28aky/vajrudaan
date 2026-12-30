# VAJR UDAAN: rules for changes and patches

VAJR UDAAN 1.0.0 is **live on the server**. Its database (`/var/lib/vudaan/vhot.db`) and
settings (`/var/lib/vudaan/config/`) hold real data and must never be replaced or lost.
Every change reaches the server only as a patch, `vudaan-patch-X.Y.Z.tar.gz`, applied
there with `sudo /opt/vudaan/bin/update.sh <patch>`.

## Layout

- `FINAL V UDAAN/` is the shipped 1.0.0 bundle (installer, app, runtime, scripts, docs).
  Treat it as the release record. Do not edit files inside it except `scripts/`, the docs
  and `runtime/` when a change really needs it, and re-check `SHA256SUMS` afterwards.
- `tools/make-patch.sh` builds patches from the **source tree**, which it expects in this
  folder (the one holding `FINAL V UDAAN`): `src/`, `migrations/`, `web/` (with
  `web/dist` built), `alembic.ini`, `pyproject.toml`, `data/`, `docs/`, `tests/`.
  If the source tree is missing, set `VUDAAN_SRC=<path>` or recreate it from
  `FINAL V UDAAN/app/` (src, migrations, web/dist, alembic.ini, pyproject.toml).
  The web front-end source is **not** in the bundle, only the built `web/dist`.

## Rules (keep the database safe)

1. **Never ship a database file or a config file in a patch.** `make-patch.sh` already
   leaves them out. Do not change that.
2. **Every change to the database tables is a new Alembic migration** in
   `migrations/versions/`, numbered after the last one (currently `0018`, so the next is `0019_<name>.py`, with `down_revision = "0018"`).
   - Only add or adjust: add tables or nullable columns (or columns with a server default),
     add indexes, and backfill data. Never drop or rename a table or column that holds
     data, and never delete rows, unless the user says so explicitly.
   - Use `op.batch_alter_table` for SQLite column changes.
   - Write a working `downgrade()` too.
3. **Code must accept the settings files as they are on the server.** If a new setting is
   needed, give it a default when it is missing. Never require the user to replace
   `config/`.
4. **Bump the version.** Use semver: 1.0.1 for fixes, 1.1.0 for features. Also set
   `__version__` in `src/vhot/__init__.py` to match (1.0.0 still reports `2.0.0a2`).
5. **Test before building a patch**, every time:
   - Run `pytest` if `tests/` exists.
   - Run a migration test on a copy of the real data, in a scratch folder and never in
     place:
     ```bash
     S=<scratch>; cp "FINAL V UDAAN/initial-data/vhot.db" $S/; cp -a "FINAL V UDAAN/initial-data/config" $S/config
     VHOT_DB_URL=sqlite:///$S/vhot.db PYTHONPATH=src python -m alembic upgrade head
     ```
     Then check that the users, demand lists, plans, audit_log and the other row counts
     are unchanged, and check `alembic downgrade -1` followed by `upgrade head`. If the
     user provides a recent server backup (`/var/lib/vudaan/backups/<dir>/vhot.db`), test
     against that instead.
   - Start the app against that copy and check `GET /api/health`.
6. **Review on localhost first, and build only when the user says so.** After a change,
   run the source tree on http://localhost:8100 against a COPY of the data, and let the
   user review it. Do not run make-patch.sh, make a PATCH folder or write a guide until the
   user explicitly says to build the patch. More changes requested means another review,
   still with no patch.
   **Build the patch** (only after that go-ahead):
   `"FINAL V UDAAN/tools/make-patch.sh" X.Y.Z "what changed"`, adding `--with-libraries`
   only if `runtime/requirements.lock` changed (the wheels must be cp314,
   manylinux x86_64, so the server stays offline). Output:
   `FINAL V UDAAN/patches/vudaan-patch-X.Y.Z.tar.gz` and `.sha256`.
7. **Tell the user how to apply it** on the server: copy the patch over, run
   `sudo /opt/vudaan/bin/backup.sh before-X.Y.Z` (optional; update.sh also backs up),
   then `sudo /opt/vudaan/bin/update.sh vudaan-patch-X.Y.Z.tar.gz`. If the update fails it
   goes back on its own. To undo a good update: `sudo /opt/vudaan/bin/rollback.sh`.
   Warn that rollback returns the database to the moment before the update.
8. Never run anything against the live server or its data yourself. Never ask for its
   passwords, and never print the password hashes from `vhot.db`.

## Release history

- **1.0.0**: the first install on the server.
- **1.0.1** (2026-12-18): the version now shows 1.0.1 (it was `2.0.0a2`); `/docs`, `/redoc`
  and `/openapi.json` are off; `update.sh` installs the new scripts only after success.
  There are no database changes. Patch and guide are in `patches/PATCH 1 (v1.0.1)/`.
  Tested on a fake server (real install.sh, then the server's 1.0.0 update.sh, then
  rollback.sh, plus a deliberately failing patch): every row and every settings file was
  identical.
- **1.0.2** (2026-12-18): the admin can remove helipads and helicopters. In
  `settingsedit._follow_ups`, the rows naming them in legs, halts, refuel, capacity and
  endurance (files the admin cannot edit) are dropped in the same save. `admin_check`
  shows the errors plus only the warnings the change causes. There is a clearer `NO_ROUTE`
  message, an `OPEN_DEMAND` warning, and a plan with lines to a removed place is refused
  with a clear message (`api.new_plan`). No database changes. It includes 1.0.1 and is
  tested from both 1.0.0 and 1.0.1.
- **1.1.0** (2026-12-18), PATCH 3: Settings has a card "Add or remove bases and helipads"
  (ADMIN). The server side is `vhot/network.py` with `POST /api/places/add|remove`
  (`save:false` only checks), and `GET /api/places` now also returns units and aircraft.
  It writes fleet.yaml, budgets.yaml and routes.csv through `settingsedit.save_settings`.
  A removal is refused for a base still given to an active user, or the only base of a
  unit or helicopter. No database changes. Tested in headless Chrome (CDP) and on the fake
  server from 1.0.0 and 1.0.2.
- **1.2.0** (2026-12-18), PATCH 4: routes are confirmed only by Route Enable / Route Disable
  (the `UNVERIFIED_*` warnings and the plan's unverified flag are gone; `verified` columns are
  still read). Renaming a base (`places.rename_places`) also renames a unit or pool id named
  after it; ledger hours move by append-only transfer entries (`source="pool renamed"`);
  user display names and demand list titles follow. Samples and docs say Sonarwain. The user
  wants Bandipura renamed to Sonarwain: the admin does it in Settings after the update (a
  patch never changes settings). Before a rollback after that rename, rename it back first.
  No database changes. Tested from 1.1.0 and 1.0.0 on the fake server, plus the rename there.
  Note: migration 0014's downgrade drops `no_flying_days` (data lost on `downgrade -1`);
  update.sh never downgrades.
- **1.3.0** (2026-12-18), PATCH 5: the DIV_AQ removes a demand list (approved or not) or
  single lines (permission `demand_remove`; `POST /api/demand/lists/{id}/remove`,
  `POST /api/demand/lines/{id}/remove`). A removed list becomes `withdrawn`; a removed line
  gets `removed_by`/`removed_at` (migration **0015**), is left out of `active_demand_csv`,
  the list totals and `items` (shown in `removed_items`). Nothing is deleted; audit actions
  `demand_remove`, `demand_line_remove`. Web: apply.py step 6. Tested on a fake server
  (real update.sh/rollback.sh in a scratch prefix, stub systemctl) from 1.2.0 and 1.0.0.
  reportlab is not installed system-wide: make-pdf.py ran from a scratch venv.
- **1.4.0** (2026-12-18), PATCH 6: the sortie table (`web/extra/sortie-table.js`, replaces
  the bundle's `Vg`) fits the screen, 10 columns instead of 14; Mark done / Change for each
  sortie is always in view; day totals show the reports. A sortie reported `not_completed`
  gives its loads back (`vhot/returned.py`, using `routes.attribute`): one new demand list
  per BAQ and base, awaiting DIV_AQ approval, `returned_from_sortie` set (migration
  **0016**), dated on the first flying day after every approved plan (approved plans may not
  share days). Only on a change of report; changing back withdraws it, refused if an approved
  plan uses it. Amended sorties give nothing back. Tested on the fake server from 1.3.0 (with
  an approved 28-sortie plan) and 1.0.0.
- **1.5.0** (2026-12-20), PATCH 7: Settings card "Rename helicopters" (`web/extra/heli-card.js`,
  `HRv`), `PUT /api/aircraft/names` -> `vhot/helinames.py`. Renames the aircraft id in
  fleet.yaml (only its `- id:` line, comments kept), legs/capacity/endurance/halts.csv, and
  in sorties, availability, no_flying_days, plan_runs.availability keys and
  totals.flying_min_by_aircraft; ledger hours move by transfer entries
  (`source="helicopter renamed"`). Names: up to 20 chars, unique, not a place. No database
  changes. Before a rollback after a rename, rename it back first. Tested on the fake server
  from 1.4.0 (with a plan, plus a rename there) and 1.0.0.
- **1.6.0** (2026-12-21), PATCH 8: **Air Maint Report** page (`vhot/airmaint.py`,
  `GET /api/airmaint` and `/api/airmaint.{pdf,xlsx}`, permission `airmaint`, web
  `web/extra/airmaint-page.js` `AMv`, apply step 9) in the DIV_AQ's template layout: views
  div (formation-wise) / heli / baq, modes completed / planned; DIV_AQ+ADMIN all views, BAQ
  baq+heli (own), MANAGER heli (own). Top bar "Heptrs today" (`GET /api/heli-today`,
  `web/extra/heli-today.js` `HTv`, apply step 10) replaces the fixed flying day. Fix: a plan's
  availability snapshot now holds every day from its start (carried demand met 0 h days);
  `approve_run` refuses a plan whose helicopter-days now exceed the hours set
  (`availability.hours_short`); week/availability saves return `approved_short` (apply step 11
  shows it). **DIV_AQ alerts** (`vhot/alerts.py`, table `alerts`, migration **0017**,
  permission `alerts`, `GET /api/alerts`, `POST /api/alerts/seen`, top-bar bell `ALv`) for
  changes by anyone but the DIV_AQ touching approved sorties from today on: hours, timings,
  no-flying days, closures, halts/capacity/flight times/fuel, sortie reports. Tested on the
  fake server from 1.5.0 (with a plan) and 1.0.0 (only difference: the new empty table).
- **1.7.0** (2026-12-21), PATCH 9: **Projections** page (DIV_AQ, ADMIN; permission
  `projections`, `GET /api/projections?month=YYYY-MM`, `vhot/projections.py`, web
  `web/extra/projections-page.js` `PJv`, apply step 12): month calendar, green = pax and time
  flown (completed + amended as flown), red = today on, free hours (limits less availability
  cuts, no-flying days and approved sorties) and estimated pax (free min / average sortie x
  max_passengers). Top menu compact at <=1340 px (extra.css). No database changes. Tested on
  the fake server from 1.6.0 (with a plan) and 1.0.0.
- **1.8.0** (2026-12-21), PATCH 10: every user orders the top-bar tabs (account menu ->
  Arrange tabs; `web/extra/nav-order.js` `NVo`/`NVd`, apply step 13). Kept per user in
  `users.nav_order` (JSON, nullable; migration **0018**, batch rebuild of `users`: checked row by
  row), `PUT /api/auth/nav-order` (any user, own order; links `#/...` only), returned by
  `public()`. Tabs not in a saved order keep their default place. Tested on the fake server
  from 1.7.0 (with a plan) and 1.0.0 (fake/snap.py skips nav_order).
- **1.8.1** (2026-12-22), PATCH 11: in `sortie-table.js` a sortie due for a report shows
  **Completed** (one click: `se.complete` with the planned hours), **Amended** and **Not
  completed** (open the bundle's form `av` with that choice: apply step 14 adds its `pick`
  prop; Not completed starts at 0 h) instead of "Mark done"; reported ones show "Change". No
  database changes. Tested on the fake server from 1.8.0 (with a plan) and 1.0.0.
- **1.9.0** (2026-12-22), PATCH 12: **one-day plans** (`PlanIn.day`; `greedy.only_day`; plan
  snapshot keys `_plan_day`/`_replaces`): Optimize Plan/Route (`web/extra/plan-form.js` replaces
  `ov`, apply step 15) lists the approved demand still to fly (`GET /api/plans/open-demand`,
  `demandlists.open_demand`/`carried_by_plans`, `routes.line_carried`), grouped by list, "All
  approved lists" or "Choose lists". A day with an approved plan: 409 unless `replaces`; pop-up
  "Already plan for Date"; approving the new plan cancels the old (`store._cancel`), refused if it
  has reported sorties. Cancelled plans hidden in `GET /api/plans` (`?all=1`). Returned loads
  (`returned.py`) keep their own dates and await DIV_AQ approval. Sortie reports: remarks optional;
  "Not completed: all" of a day (`sortie-table.js`); yellow box removed (step 16). Approved Sorties
  day by day + Archive (`web/extra/sorties-page.js` replaces `Eg`, step 20). Air Maint: Week button,
  view `summary` (`airmaint.build_summary`, DIV_AQ+ADMIN). Projections: completed/forecast report
  tabs, `GET /api/projections.{pdf,xlsx}?kind=`. Overview: `BPv` brigade pace (`/api/pace`
  `brigades`, step 18), hours left = total - flown, Psg / Cargo tile (`summary.flown`, step 19).
  Downloads: no disclaimer / Made / credit / legend / xlsx footer. No database changes. Tested on
  the fake server from 1.8.1 (with a plan) and 1.0.0.
- **1.9.1** (2026-12-24), PATCH 13: formations in the DIV_AQ's order **109, 53, 268, 104**
  everywhere (`names.FMN_ORDER` / `fmn_key`: BAQ hours, `/api/pace` brigades, Air Maint BAQ list and
  div-view base order, sortie sheets BAQ-wise, route sheets; `/api/summary` sorts units, aircraft
  and budget pools by their formations). Air Maint **Overall Summary by the week** (`build_summary`:
  week of date_from, completed only; Fmn, Sorties, Psg-Ind, Psg-Deind, Cargo kg, Total Hrs Allocated,
  Previous Week Utilized, Utilized This Week, Bal Hrs = allocated - flown to the week's end, Current
  Pace = week h / flying days gone, Tgt Pace Next Week = Bal / flying days after the week). Air Maint
  page: Completed only (Planned tab removed; the API still takes mode). No database changes. Tested
  on a rebuilt fake server (scratch `fake/`: stub id/systemctl/runuser/chown/install, paths rewritten
  by fix.sh) from 1.9.0 and 1.8.1 (each with a plan) and 1.0.0.

## Web front-end changes

The web app's source is not available. Additions live in `web/extra/` as readable JS
(`network-card.js`, `heli-card.js`, `airmaint-page.js`, `heli-today.js`, `projections-page.js`, `nav-order.js`, `plan-form.js`, `sorties-page.js`, `bde-pace.js`), and `python3 web/extra/apply.py` inserts them into a copy of the
ORIGINAL 1.0.0 bundle (`FINAL V UDAAN/app/web/dist`). It writes `web/dist` with a new hashed
file name (index.html is served no-cache, so browsers pick it up) and checks the result
with `node --check`. Run it before every `make-patch.sh`. A new addition uses the bundle's
own names (a, z, Ee, se, me, _t, ve, _c); each insertion point must match exactly once,
or apply.py stops.
Since 1.4.0 `web/extra/sortie-table.js` replaces the bundle's sortie table (`Vg`, the original
is renamed `Vg_orig`) and `web/extra/extra.css` is appended to the stylesheet (new hashed CSS
name too). No page may scroll sideways: check at 1280 and 1366 px in headless Chrome.

The source tree beside `FINAL V UDAAN` (`src/`, `migrations/`, `web/dist`, ...) was rebuilt
from the bundle and is now at 1.9.1 (identical to PATCH 13). There is no `tests/` folder and no web front-end source.

## Patch folders

Each release goes in its own folder, `FINAL V UDAAN/patches/PATCH <n> (v<X.Y.Z>)/`. It holds
the `.tar.gz`, its `.sha256` and `PATCH GUIDE X.Y.Z.pdf`, and nothing else. `make-patch.sh`
writes into `patches/`, so move the files into the new folder afterwards. Add a line for the
release to `patches/READ ME FIRST.txt` (and update its "which one" and scp lines), then
rebuild `FINAL V UDAAN/patches.zip` (a zip of the whole `patches/` folder):
`rm -f patches.zip && zip -qr patches.zip patches`. The guides' Markdown sources live in
`FINAL V UDAAN/docs-src/patch-guides/`.

## Patch guide PDF

Write `docs-src/patch-guides/PATCH GUIDE X.Y.Z.md`, then build it (reportlab and the DejaVu fonts needed):
`python tools/make-pdf.py "docs-src/patch-guides/PATCH GUIDE X.Y.Z.md" "patches/PATCH <n> (vX.Y.Z)/PATCH GUIDE X.Y.Z.pdf" app/web/dist/assets/logo-login-BzAEfQlG.jpg "VAJR UDAAN – Patch X.Y.Z Guide" X.Y.Z`
