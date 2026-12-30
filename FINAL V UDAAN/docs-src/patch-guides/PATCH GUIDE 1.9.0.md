# VAJR UDAAN — Patch 1.9.0

**Any version from 1.0.0 to 1.8.1 → 1.9.0** · One-day plans, sorties day by day, new report views, clean downloads · about 5 minutes

---

## 1. What this patch changes

| | Change |
|---|---|
| Optimize Plan/Route | A plan is made for **one day**. The form lists the approved **demand lists still to fly** (with their lines), older demand first: choose **All approved lists** or **Choose lists**. Demand already in approved plans (planned or flown) is not listed. What the plan cannot fly stays for the next day's plan. |
| A day already planned | If a plan is approved for that day, a pop-up shows **"Already plan for Date - …"**, with a link to see that plan, and asks whether to cancel it. The old plan stays until the new one is approved; it is then cancelled and removed from every page. A plan with sorties already reported cannot be replaced. |
| Sorties not completed | Their loads come back to the DIV_AQ's Demand List **unchanged** (same route, load, priority and demand date), as a list **awaiting the DIV_AQ's approval**; once approved, the next plan takes them. The Heptr Management Officer can mark **all sorties of a day Not completed** at once; remarks are optional for every report. The yellow "sortie(s) not flown as planned" box is gone. |
| Approved Sorties | One day at a time: today's and the coming days' buttons on top (latest date first), earlier days in an **Archive** at the bottom. No From/To dates. |
| Air Maint Report | A **Week** button (Monday to Sunday) and, for the DIV_AQ, an **Overall Summary**: brigade-wise sorties, Psg-Ind, Psg-Deind, cargo, hours utilized, allocated, remaining and current pace. |
| Projections | Besides the calendar, a **Completed report (green)** and a **Forecast report (red)** for the month, with PDF and Excel. |
| Overview | **Season Pace : Brigade-wise** for the DIV_AQ. **Flying hours left** = season total less the hours flown (in step with *Flown so far*). **Psg / Cargo** flown so far replaces the *Flying day* tile. |
| Downloads | PDF and Excel files hold only the report: no "Planning aid only…", "Made …", credit or legend lines. |
| Includes 1.0.1 to 1.8.1 | If the server is on an older version, this patch also brings their changes. |

**Database:** this patch changes no database tables, so no database migration of its own
runs. Plans already approved stay as they are. (Coming from an older version, `update.sh` also makes the database changes of 1.3.0,
1.4.0, 1.6.0 and 1.8.0 by itself.) The users and passwords, demands, plans, sorties, hours,
reports and settings stay as they are. The patch holds no data and no settings files.

Users who are signed in stay signed in. The app is off for about 10–30 seconds while it
restarts. Anyone with the app open should reload the page (F5) after the update.

### Tested before release

On a copy of the server, with its real scripts (`update.sh`, `rollback.sh`):

- **Update from 1.8.1 (PATCH 11), with an approved plan of 28 sorties:** every row of every
  table and every settings file was identical before and after.
- **Directly from 1.0.0:** the same, except the new, empty `alerts` table of 1.6.0.
- **Rollback, then re-applying the update:** identical each time.
- **In a browser** as DIV_AQ, BAQ and Heptr Management Officer: one-day plans, the pop-up
  and replacing a plan, choosing lists, returned loads awaiting approval, marking a day not
  completed, the day-by-day sorties, the new report views and every download.

---

## 2. Files

| File | What it is |
|---|---|
| `vudaan-patch-1.9.0.tar.gz` | The patch |
| `vudaan-patch-1.9.0.tar.gz.sha256` | Its checksum |
| `PATCH GUIDE 1.9.0.pdf` | This guide |

You do **not** need to apply PATCH 1 to 11 first.

---

## 3. Applying the patch

Choose a quiet time, when nobody is entering demands or marking sorties.

**Step 1 — Copy the two patch files to the server**, by USB drive or `scp`:

```bash
scp vudaan-patch-1.9.0.tar.gz vudaan-patch-1.9.0.tar.gz.sha256 <user>@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and check the file arrived undamaged:**

```bash
cd /tmp
sha256sum -c vudaan-patch-1.9.0.tar.gz.sha256
```

It must print `vudaan-patch-1.9.0.tar.gz: OK`. If it does not, copy the file again.

**Step 3 — Check the version in use.** It must be between `1.0.0` and `1.8.1`:

```bash
cat /opt/vudaan/current/VERSION
```

**Step 4 — (Recommended) Count the records before the update.** Copy the whole box at once:

```bash
sudo /opt/vudaan/python/bin/python3 - > ~/counts-before.txt <<'EOF'
import sqlite3
c = sqlite3.connect("file:/var/lib/vudaan/vhot.db?mode=ro", uri=True)
for (t,) in c.execute("select name from sqlite_master where type='table' order by name"):
    print(t, c.execute(f'select count(*) from "{t}"').fetchone()[0])
EOF
cat ~/counts-before.txt
```

**Step 5 — (Optional) Take a backup by hand.** `update.sh` takes one anyway:

```bash
sudo /opt/vudaan/bin/backup.sh before-1.9.0
```

**Step 6 — Apply the patch:**

```bash
sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.9.0.tar.gz
```

It shows the patch notes, then:

1. It takes a backup.
2. It installs 1.9.0 beside the version in use.
3. It brings the database up to date (nothing to do if the server is on 1.8.0 or 1.8.1).
4. It restarts the app and checks that it answers.

It ends with **"VAJR UDAAN updated: … -> 1.9.0. Data kept"** and the backup folder.

> If anything goes wrong in this step, `update.sh` goes back to the version you had and the
> data as it was, by itself. You do not need to do anything; see Section 5.

---

## 4. Checking the update

**The version in use** must be `1.9.0`:

```bash
cat /opt/vudaan/current/VERSION
curl -s http://127.0.0.1:8100/api/health
```

The second line must show `"status":"ok"` and `"version":"1.9.0"`. If you changed the port,
use your port instead of `8100`.

**The records:** run the Step 4 box again, this time writing to `~/counts-after.txt`
instead of `~/counts-before.txt`. Then compare:

```bash
diff ~/counts-before.txt ~/counts-after.txt && echo "SAME RECORDS"
```

`SAME RECORDS` means nothing was lost. (Coming from a version before 1.6.0, the only new line
is `> alerts 0`: the empty table of 1.6.0.) Two tables may change only if someone used the
app meanwhile: `login_sessions` (someone signed in or out) and `audit_log`
(someone did something). Every other count must be equal.

**The app:** open `http://<server-IP>:8100` and reload the page (F5). As the DIV_AQ, open
**Optimize Plan/Route**: the form says **Plan one day** and lists the demand lists still to
fly. **Approved Sorties** shows today's sorties, with the Archive at the bottom.

---

## 5. If something is wrong

### The update failed

`update.sh` already went back, with the data exactly as it was. Check with
`cat /opt/vudaan/current/VERSION`. Send the screen output and this log to the developer:

```bash
sudo journalctl -u vudaan -n 80 --no-pager > ~/vudaan-log.txt
```

### The update worked, but you want the previous version back

> **If a helicopter or base was renamed after the update**, first rename it back in
> **Settings**, and only then run `rollback.sh`. Otherwise the settings would have the new
> name while the restored database has the old one.

```bash
sudo /opt/vudaan/bin/rollback.sh
```

Type **YES** when asked. The app goes back to the previous version, with the database as it
was just before the update. The settings are not touched by the update or by the rollback.

> **The database goes back to the moment before the update.** Anything entered in the app
> after the update (demands, plans, sorties marked, alerts) is not carried back. It is not
> lost: it is saved first in a backup named `…-before-rollback-from-1.9.0`.

---

## 6. Quick reference

| Task | Command |
|---|---|
| Apply the patch | `sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.9.0.tar.gz` |
| Version in use | `cat /opt/vudaan/current/VERSION` |
| Is the app running? | `sudo systemctl status vudaan` |
| Live log | `sudo journalctl -u vudaan -f` |
| Backup by hand | `sudo /opt/vudaan/bin/backup.sh before-something` |
| List backups | `sudo /opt/vudaan/bin/restore.sh` |
| Undo the update | `sudo /opt/vudaan/bin/rollback.sh` |

---

## 7. Planning a day (DIV_AQ)

**Step 1 —** Open **Optimize Plan/Route**. Under **Plan for**, pick the day (today or later).

**Step 2 —** Under **Demand to plan**, keep **All approved lists**, or pick **Choose lists**
and tick the lists to plan (**Show lines** to tick single lines). Lists still awaiting
approval are left out; approve them first in the **Demand List**.

**Step 3 —** Choose the approach and press **Plan** (with the day). If a plan is already approved for
that day, the pop-up shows it: **See plan** to look at it, then **Yes, cancel plan … and plan
again** or **No**. Approving the new plan cancels the old one.

**Step 4 —** Check the plan and approve it. Whatever it could not fly stays in the list for
the next day.

## 8. Reporting sorties (Heptr Management Officer)

Open **Approved Sorties**: today's sorties are shown; other days are the buttons on top, and
earlier days are in the **Archive** (press **Open**). For each sortie press **✓ Completed**,
**Amended** or **✗ Not completed** (remarks optional). If none of a day's sorties flew,
press **✗ Not completed: all … of** (that day) under that day. Loads not flown go back to the
DIV_AQ as a demand list, for approval and the next plan.
