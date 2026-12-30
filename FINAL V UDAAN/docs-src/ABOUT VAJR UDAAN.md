# About VAJR UDAAN

**Version 1.0.0** · Heli sortie planner · decision support for helicopter sortie allocation and scheduling

---

## 1. What VAJR UDAAN is

VAJR UDAAN is a web application that **plans helicopter sorties** from the bases to the
forward posts, **within the season's flying hours**. It brings the whole cycle into one place:

- the brigades' demand for lift;
- the division's approval and priorities;
- the helicopters' availability;
- the optimised plan;
- the report of what was actually flown.

Every user sees the same up-to-date picture, each according to their role.

> VAJR UDAAN supports planners. It does not replace operational authorization, airworthiness
> decisions, weather assessment, payload verification or command judgement.

---

## 2. Why it was built

Helicopter lift to forward posts is scarce: a few helicopters, a fixed season budget of
flying hours, short flying days, and routes that close with the weather. Demand comes from
several brigades at once. Allocating it by hand is slow and hard to keep fair, and it is
difficult to know, during the season, whether the hours are being used at the right pace.

VAJR UDAAN addresses this by:

- **Collecting demand** from every BAQ in one standard form, checked line by line.
- **Planning sorties optimally:** most Priority I load first, in the fewest flying hours,
  within every limit.
- **Keeping every limit:** daily flying hours, flying timings, load capacity, endurance,
  closed routes and no-flying days.
- **Dividing the season's hours** among the brigades and tracking each brigade's use.
- **Showing the pace in real time:** the hours being flown per day against the hours per
  day needed to use the allotment by the end of the season.

---

## 3. What it does

| Capability | Description |
|---|---|
| **Demand management** | BAQs put in demand lists, typed or uploaded as CSV: date, from, to, one way or round trip, passengers, cargo and priority. Every line is checked |
| **Approval and priorities** | The DIV_AQ reviews each BAQ's lists, may change a line's priority, and approves them |
| **Hours allocation** | The DIV_AQ divides the season's flying hours among the brigades. The shares must equal the season total |
| **Route optimisation** | An optimiser builds each day's sorties, combining loads on board and calling at several places per sortie |
| **Manual approach** | The DIV_AQ may choose which loads fly first. The rest is planned automatically |
| **Plan checking** | Every plan is re-checked against all hard rules before it is shown, and refused if any rule is broken |
| **Helicopter management** | Heptr Management Officers, base-wise, keep weekly availability, timings, route times, closures, no-flying days, load capacity and endurance |
| **Sortie reporting** | After flying, each sortie is reported completed, not completed or amended, with the hours flown |
| **Real-time pace** | Current pace against required pace, in hours per flying day, for the division and for each brigade |
| **Reports and route sheets** | Helicopter-wise route sheets and unit reports in PDF, Excel and CSV |
| **Budget ledger and audit** | Every hour committed and flown is recorded, and every action is logged with who and when |

---

## 4. How it works

### The planning engine

- **Optimised approach:** a mathematical optimiser (Google OR-Tools CP-SAT) solves each day.
  It maximises the Priority I load carried first, then Priority II, and then uses the fewest
  flying hours. It is never worse than the quick planner and takes a few seconds per busy day.
- **Quick planner:** a fast rule-based (greedy) planner. It is used for the remaining demand
  in the manual approach, and as a fall-back.

### The rules every plan keeps

- each helicopter's **daily flying limit** and the **flying timings** of the day;
- **load capacity** on every leg (1 Unit = 1 passenger or 100 kg of cargo) and **endurance**
  with refuelling;
- only **open routes** with set flight times. Halting time is included at each place;
- **no-flying days**, for the whole fleet or one helicopter;
- every helicopter **ends the day at its home base**;
- **the season's flying-hour budget.**

### The pace

| | |
|---|---|
| **Flying days** | Season calendar days less the whole-fleet no-flying days |
| **Hours consumed** | Only sorties reported as flown, with the hours actually flown |
| **Current pace** | Hours consumed ÷ flying days gone |
| **Required pace** | Hours left ÷ flying days left, recalculated as sorties are reported and no-flying days are set |

---

## 5. Who uses it

| Role | Responsibility in VAJR UDAAN |
|---|---|
| **BAQ** (each brigade) | Puts in demand for its own base; sees its allotted hours, pace and approved sorties of its own helicopters |
| **DIV_AQ** (division) | Approves demand and priorities; allocates hours to brigades; plans and approves sorties; follows the season |
| **Heptr Management Officer** (base-wise) | Keeps the helicopters' data for own base(s); reports sorties flown |
| **Admin** | Manages user accounts and static settings; reads the audit log |

---

## 6. Configuration at release

These are the values as set at release. The Admin and the Heptr Management Officers change
them in the app.

| Item | Value |
|---|---|
| Bases | Chowkibal, Zangli, Bandipura |
| Helicopter units | Chowkibal / Zangli (home base Zangli); Bandipura |
| Helicopters | HEP-1 (Zangli and Chowkibal); HEP-2 and HEP-3 (Bandipura) |
| Daily flying limit | 6 h per helicopter |
| Flying day | 07:00 – 17:00 |
| Season | 14 Dec 2026 – 30 Apr 2027 (138 calendar days) |
| Season flying hours | 940 h, divided among the brigades by the DIV_AQ |

---

## 7. Security and data

- **On the unit's own server.** It runs entirely on the internal network and needs no
  internet. No data leaves the server.
- **Accounts and roles.** Each user sees and does only what their role allows. A BAQ sees
  only its own demand, helicopters and loads.
- **Passwords.** Passwords are stored only as strong one-way hashes (scrypt), never as text.
  The account is locked for 15 minutes after 5 wrong tries. Sign-ins expire after 12 hours.
  Every user chooses their own password at first sign-in.
- **Audit.** Every action is recorded with the user and the time.
- **Backups.** The database and settings are backed up every day and before every update.
  Each backup is checked for integrity.
- **Safe updates.** Updates come as patches that never replace the data. Database changes are
  applied as migrations that keep every record. A failed update goes back automatically, and
  any update can be rolled back.

---

## 8. Technology

| Layer | Technology |
|---|---|
| Web interface | React and TypeScript, served by the application itself |
| Application server | Python 3.14 with FastAPI and Uvicorn |
| Optimiser | Google OR-Tools (CP-SAT), plus a rule-based quick planner |
| Database | SQLite, with Alembic migrations for safe upgrades |
| Reports | PDF, Excel (XlsxWriter) and CSV, generated on demand |
| Server | Ubuntu 24.04 LTS (x86-64), run as a systemd service under its own restricted account |

---

## 9. Version and support

| | |
|---|---|
| **Version** | 1.0.0 |
| **Documents** | Installation Guide · User Manual · About VAJR UDAAN |
| **Support** | 28 IDSR |

---

**© Developed by Maj Abhishek Biswas & Lt Ankit Kumar — 28 IDSR**
