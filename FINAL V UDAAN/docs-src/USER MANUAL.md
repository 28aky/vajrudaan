# VAJR UDAAN — User Manual

**Version 1.0.0** · Heli sortie planner · for every user: BAQ, DIV_AQ, Heptr Management Officer and Admin

VAJR UDAAN plans helicopter sorties from the bases to the forward posts within the season's
flying hours. Each BAQ puts in its demand. The DIV_AQ approves it, divides the hours and
plans the sorties. The Heptr Management Officer keeps the helicopters' data and reports what
was flown. Everyone sees, in real time, how the season's hours are being used.

> VAJR UDAAN is a planning aid. Weather, airworthiness, crew duty, payload, helipad condition
> and airspace must be confirmed by responsible personnel. Authorization rests with the chain
> of command.

---

## 1. Who does what

| Role | Who | Main tasks |
|---|---|---|
| **BAQ** | Each brigade's air quartering staff (one account per BAQ) | Puts in demand for its own base; follows its allotted hours and pace; sees its own approved sorties |
| **DIV_AQ** | The division's air staff (one account) | Approves demand and sets priorities; allocates flying hours to brigades; plans and approves sorties; follows the season |
| **Heptr Management Officer** | One per base or bases (base-wise) | Keeps the helicopters' data: weekly report, hours, timings, routes, closures, no-flying days, load and endurance; reports sorties flown |
| **Admin** | System administrator | Manages user accounts and the static settings; reads the audit log |

### Tabs each role sees

| Tab | BAQ | DIV_AQ | Heptr Mgmt Officer | Admin |
|---|---|---|---|---|
| Overview | ✔ (own) | ✔ | ✔ | ✔ |
| Approved Sorties | ✔ (own helicopters) | ✔ | ✔ | ✔ |
| Demand List | ✔ (own) | ✔ (all) | | |
| Optimize Plan/Route | | ✔ | | ✔ |
| Heptr Management | | ✔ (view) | ✔ (edit own base) | ✔ |
| Budget & ledger | | | ✔ | ✔ |
| Reports | | ✔ | | ✔ |
| Users, Settings, Audit | | | | ✔ |

---

## 2. Getting started

### Opening the app and signing in

1. Open a web browser (Chrome, Edge or Firefox) and go to the address given by your
   administrator, for example `http://<server-IP>:8100`.
2. Type your **user name** and **password** and press **Sign in**.
3. **First sign-in:** you are asked to choose your own password, at least 8 characters.
   Keep it to yourself.

After signing in, every user lands on the **Overview** page.

**Good to know**

- After **5 wrong passwords** the account is locked for **15 minutes**.
- A sign-in lasts **12 hours**. After that, sign in again.
- **Forgot your password?** Contact 28 IDSR or the Admin, who can set a temporary one.
- **Sign out** and **Change password**: click your name at the top right.

### The screen

- **Top bar:** the VAJR UDAAN logo, the tabs for your role, and your name and role on the right.
- **The logo turns** while the app is working, for example while a plan is being worked out
  or a page is loading. Wait until it stops.
- **Clicking a tab** always opens that tab at its first page.
- **The (i) button** on a card explains how its figures are worked out. Point at it to read.

---

## 3. How a season runs

1. **Admin** — sets up the users and checks the static settings: season dates, bases,
   helipads, helicopters and route times.
2. **DIV_AQ** — **Allocates the flying hours to the brigades**: the season total is divided
   among the BAQs.
3. **Heptr Management Officer** — every week puts in the **Weekly report**: hours each
   helicopter can fly, flying timings and remarks. Keeps the routes, flight times,
   closures, no-flying days and load and endurance up to date.
4. **BAQ** — puts in **demand lists**: date, from, to, passengers, cargo and priority.
5. **DIV_AQ** — reviews the demand, **changes priorities** where needed and **approves** the lists.
6. **DIV_AQ** — runs **Optimize Plan/Route** for the dates, checks the plan and **approves** it.
7. **Everyone** — the approved sorties appear under **Approved Sorties**: the full picture
   for the DIV_AQ and the Officers, and each BAQ's own helicopters and loads.
8. **Heptr Management Officer** — after flying, **reports each sortie**: completed, not
   completed or amended, with the hours flown.
9. **DIV_AQ and BAQs** — the **pace** and **hours used** update at once.

---

## 4. BAQ

### 4.1 Overview

- **Allotted Hours Analysis:** the hours the DIV_AQ allotted to your brigade, what your
  loads have used so far, and what is left.
- **My pace:** two bars, in hours per flying day.
  - **Current pace:** your share of the hours actually flown, over the flying days gone.
  - **Required pace:** your hours left, over the flying days left.

  A green note means you are on pace. An amber note says how much more a day is needed to
  use your hours. Point at **(i)** for the explanation.
- **Routes from your base:** the flight times the Heptr Management Officer has set, and any
  route or place that is **not available**.

### 4.2 Demand List — putting in demand

1. Open **Demand List** and press **New demand list**. Give it a title.
2. Choose how to enter it:
   - **Type the lines:** one line per load. Give the date, from and to (a base or forward
     post of your unit), **One way** or **Round trip** (with the halt time), passengers,
     cargo (kg) and priority (**I** most urgent, or **II**).
   - **Upload a CSV file:** columns `date, base, helipad (or from, to), passengers,
     cargo_kg, priority`. Dates may be `DD-MM-YYYY` or `YYYY-MM-DD`. Save from Excel as
     **CSV UTF-8**.
3. The app checks every line: unknown places, routes that do not exist and bad dates or
   numbers are shown in red. Correct them and submit.

The list then waits for the DIV_AQ: **Awaiting approval**, then **Approved**.

- You can **Withdraw** a list that is no longer needed.
- The DIV_AQ may change the **priority** of a line. You will see it marked as changed.
- You can see only your own lists.

### 4.3 Approved Sorties

- You see only the sorties of **your own helicopters** that carry **your loads**.
- Each sortie shows the take-off and landing, the places called at, your passengers and
  cargo, and the flying time.
- **Status:**
  - **Awaiting report:** not yet reported.
  - **Completed:** flown as planned.
  - **Completed, amended:** flown, but not exactly as planned.
  - **Not completed:** not flown, or turned back.
- **Downloads:** PDF, Excel or CSV route sheets.

---

## 5. DIV_AQ

### 5.1 Overview

- **Season overview:** the season dates, calendar days and **flying days**. Flying days are
  the calendar days less the no-flying days set by the Heptr Management Officers.
- Figure cards: **flying hours left**, **flown so far**, **fleet allowance** and **flying day**.
- **Season Pace : All Brigades Combined:** current pace against required pace for the whole
  season total. Point at **(i)** for the explanation.
- **Hours Allocation & Utilization Analysis:** each brigade's allotted hours, the hours used
  and left, and a bar of the share used.
- **Operations picture:** sorties by day and status.

**Allocating flying hours to the brigades**

1. On the **Hours Allocation & Utilization Analysis** card, press **Allocate Flying Hrs to Bde**.
2. Type each BAQ's hours, or use **Split evenly**.
3. The shares **must add up exactly to the season total**. The app shows how much you are
   over or short.
4. **Save.** Each BAQ immediately sees its own hours and pace.

### 5.2 Demand List — approving demand

- The tables show the **Demand Received: Awaiting Approval**, one table per BAQ. Filter by
  BAQ with the buttons on top.
- **Approve** a list from the table, or open it first:
  - open a list to see its lines;
  - **change a line's priority** (I or II), which is the only change you may make to a
    BAQ's demand;
  - then press **Approve list**.
- Only **approved** lists can be planned. The DIV_AQ does not put in demand of its own.

### 5.3 Optimize Plan/Route — planning sorties

1. Choose the **dates** to plan.
2. Choose what to plan: **All approved demand**, or **Choose lists or lines**, ticking whole
   lists or single lines.
3. Choose the approach:
   - **1 · Optimised approach:** the computer chooses every sortie: most Priority I load
     first, then Priority II, in the fewest flying hours. It takes a few seconds per busy day.
   - **2 · Manual approach:** you put chosen demand lines in a **Fly first** order. The rest
     is planned by the quick planner.
4. Press **Optimize new plan**. The logo turns while the plan is worked out.

The plan page then shows:

- **Figures:** sorties, passengers and cargo flown, flying hours, and **unmet demand** (what
  could not be fitted, with the reason).
- **Day timeline:** each helicopter's sorties through the day.
- **Helicopter-wise routes:** each sortie, its stops, loads and times.
- **Downloads:** route sheets (PDF, Excel, CSV) for all helicopters or one.

Before approving, check the plan: no helicopter flies more than its daily limit, every
sortie stays inside the flying timings, and loads stay within capacity. The app checks
these rules itself and refuses a plan that breaks them.

- **Approve** the plan. Its sorties go to **Approved Sorties** for everyone concerned.
- **Discard** a plan you do not want. **Cancel plan** withdraws an approved plan; give the
  reason.

### 5.4 Other tabs

- **Approved Sorties:** every approved sortie, helicopter by helicopter, with a
  **helicopter-wise summary** and downloads.
- **Heptr Management:** the week report put in by the Heptr Management Officers (view only).
- **Reports:** approved sorties of each helicopter unit, helicopter-wise: sorties, hours,
  passengers and cargo, for the whole season or chosen dates. Download as PDF, Excel or CSV.

---

## 6. Heptr Management Officer

Each Officer is assigned **one or more bases** by the Admin. You **see everything**, but you
**change only your own**:

- your own helicopters (those whose home base is yours);
- your own bases and the forward posts routed from them.

**Whole-fleet no-flying days** can be set by any Officer.

### 6.1 Heptr Management tabs

| Tab | What you do |
|---|---|
| **Weekly report** | Put in one week for the DIV_AQ to plan: each helicopter's flying hours, timings and remarks, day by day |
| **Daily availability** | Flying hours each helicopter can fly on a day (0 = not flying, full = the daily limit) |
| **Flying timings** | Earliest take-off and latest landing, day by day (default 07:00–17:00) |
| **Routes & flight times** | Minutes between places, halting times; **Route Enable / Route Disable** |
| **Route not available** | Close a route or place for weather, snow, landslide or other cut-off; **Open again** when clear |
| **No-flying days** | Days the whole fleet, or one helicopter, does not fly |
| **Load & Endurance** | What each helicopter can carry (kg / Units), its endurance and refuelling stations |

**No-flying days — rules**

- A **whole-fleet** no-flying day takes that day off the season's flying days. The required
  pace of the DIV_AQ and every BAQ rises at once.
- A **one-helicopter** no-flying day keeps that helicopter on the ground. The season's flying
  days do not change.
- **Past days cannot be marked**: only today and later days.
- A whole-fleet no-flying day **cannot be set on a day that has approved sorties.** First
  report those sorties as **Not completed** (or have the DIV_AQ cancel the plan).

### 6.2 Reporting sorties flown

In **Approved Sorties**, for each sortie of your helicopters, press **Mark done** and choose:

- **Completed:** flown as planned.
- **Not completed:** did not fly, or turned back. Give the reason. Its hours become 0.
- **Amended:** flown, but not as planned. Give the hours actually flown, the passengers and
  cargo carried, and the reason.

Things to know:

- A sortie can be reported **on its day or later**, never before. Future sorties show
  "Report on the day".
- **Change** corrects a report. The new figure replaces the old one.
- **Report every sortie of the day.** Today counts as a flying day still to come until all
  of today's sorties are reported. The pace is worked out only from reported sorties.

### 6.3 Budget & ledger

Shows the flying-hour budget pools and every entry against them: hours planned (committed)
and flown (actual).

---

## 7. Admin

### 7.1 Users

- **Add user:** give the user name, name or appointment, role, and the base(s) for a BAQ or
  Heptr Management Officer, plus a temporary password. The user changes it at first sign-in.
- **Edit:** change a user's user name or name. All their records follow the new user name.
- **Reset password:** sets a temporary password.
- **Deactivate / Reactivate:** an account that is deactivated cannot sign in.
  Its records are kept.
- There may be only **one active DIV_AQ**. Every Heptr Management Officer must have at least
  one base.

### 7.2 Settings (static values)

- **Period and rules:** season start and end, flying day window and other rules.
- **Units and helicopters:** helicopter units, bases, forward posts and helicopters.
- **Flying hours:** the season total and its pools.
- **Route times:** the master table of flight times.
- **Rename bases and helipads:** changes a name everywhere, in the settings and in all
  records.

Press **Check** before saving. The app refuses settings that do not fit together. **Undo
changes** discards unsaved edits.

### 7.3 Audit log

A record of every action: who did what, and when. Includes sign-ins, demand submitted and
approved, priority changes, plans run, approved and cancelled, sorties reported, settings
and user changes. Filter by action.

---

## 8. How the figures are worked out

| Figure | How it is worked out |
|---|---|
| **Flying days** | Season calendar days − whole-fleet no-flying days |
| **Hours consumed** | Only sorties the Heptr Management Officer has reported **Completed** or **Amended**, with the hours actually flown |
| **Current pace** | Hours consumed ÷ flying days gone |
| **Required pace** | (Hours allotted − hours consumed) ÷ flying days left |
| **Today** | Counts as a day *left* until all of today's sorties are reported |
| **A BAQ's share of a sortie** | The sortie's hours shared among the BAQs it carries, by load Units |
| **Load Unit** | 1 passenger, or 100 kg of cargo |
| **Hours used (Allotted Hours card)** | Flown hours where reported, planned hours otherwise |

The pace for the **DIV_AQ** is against the season total. The pace for each **BAQ** is
against its own allotted hours.

---

## 9. Rules the app enforces

- A BAQ puts in demand only for its own base(s), and sees only its own lists, helicopters
  and loads.
- Only approved demand is planned. Only the DIV_AQ approves demand and plans.
- The hours allocated to the brigades must add up exactly to the season total.
- No helicopter is planned beyond its daily flying limit, its flying timings or its load
  capacity. Every plan is re-checked against these rules before it is shown.
- A sortie is reported only on its day or later, and only by the Officer of its helicopter.
- No-flying days: never on a past day. A whole-fleet day is never on a day with approved
  sorties.

---

## 10. Questions and problems

| Question / problem | Answer |
|---|---|
| I cannot sign in | Check the user name and Caps Lock. After 5 wrong tries, wait 15 minutes. Forgot it: contact 28 IDSR or the Admin |
| My demand line is refused | Read the red message: unknown place, no route between the places, or a bad date or number |
| My list is not being planned | It must be **approved** by the DIV_AQ first |
| A load is in "Unmet demand" | It did not fit: no hours, timings or capacity left that day, or the route is closed. Plan it on another day or change its priority |
| My pace did not change after flying | The sortie must be **reported** by the Heptr Management Officer |
| "Report on the day" instead of "Mark done" | The sortie's day has not come yet |
| Cannot set a no-flying day | It is a past day, or approved sorties are on it: report them Not completed first |
| A page is slow | Wait while the logo turns. If it never loads, contact the administrator |

---

© Developed by Maj Abhishek Biswas & Lt Ankit Kumar — 28 IDSR
