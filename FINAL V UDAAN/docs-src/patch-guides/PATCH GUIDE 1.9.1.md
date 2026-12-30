# VAJR UDAAN — Patch 1.9.1

**Any version from 1.0.0 to 1.9.0 → 1.9.1** · Formations in the order 109, 53, 268, 104; weekly Overall Summary; Completed report only · about 5 minutes

---

## 1. What this patch changes

| | Change |
|---|---|
| Order of the formations | Everywhere formations are listed they come as **109, 53, 268, 104**: the Overview (Season Pace Brigade-wise, Hours Allocation, the units, their helicopters and hours), the Allocate Flying Hrs form, every Air Maint Report view and the BAQ-wise tables of the sortie downloads. |
| Air Maint: Overall Summary | Now by the **week** (Monday to Sunday, the week of the From date), completed sorties only. Columns: **Fmn, Sorties, Psg-Ind, Psg-Deind, Cargo (kg), Total Hrs Allocated, Previous Week Utilized, Utilized This Week, Bal Hrs, Current Pace of Week, Tgt Pace Next Week**. PDF and Excel the same. |
| Air Maint: Completed only | The *Planned (approved sorties)* tab is gone: the report always shows what was flown. |
| Includes 1.0.1 to 1.9.0 | If the server is on an older version, this patch also brings their changes (PATCH 12 included). |

**Overall Summary columns.** *Total Hrs Allocated*: the formation's share of the season hours.
*Previous Week / This Week Utilized*: the hours its loads flew in each week. *Bal Hrs*: allocated
less every hour flown up to the end of this week. *Current Pace of Week*: this week's hours over
the flying days gone this week. *Tgt Pace Next Week*: Bal Hrs over the flying days left in the
season after this week (hours per day needed to use the allocation).

**Database:** this patch changes no database tables, so no database migration of its own
runs. Plans already approved stay as they are. (Coming from an older version, `update.sh` also makes the database changes of 1.3.0,
1.4.0, 1.6.0 and 1.8.0 by itself.) The users and passwords, demands, plans, sorties, hours,
reports and settings stay as they are. The patch holds no data and no settings files.

Users who are signed in stay signed in. The app is off for about 10–30 seconds while it
restarts. Anyone with the app open should reload the page (F5) after the update.

### Tested before release

On a copy of the server, with its real scripts (`update.sh`, `rollback.sh`):

- **Update from 1.9.0 (PATCH 12) and from 1.8.1 (PATCH 11), each with an approved plan:**
  every row of every table and every settings file was identical before and after.
- **Directly from 1.0.0:** the same, except the new, empty `alerts` table of 1.6.0.
- **Rollback, then re-applying the update:** identical each time.
- **In a browser** as DIV_AQ: the order 109, 53, 268, 104 on the Overview and in the Air Maint
  Report, the weekly Overall Summary on screen, in PDF and in Excel.

---

## 2. Files

| File | What it is |
|---|---|
| `vudaan-patch-1.9.1.tar.gz` | The patch |
| `vudaan-patch-1.9.1.tar.gz.sha256` | Its checksum |
| `PATCH GUIDE 1.9.1.pdf` | This guide |

You do **not** need to apply PATCH 1 to 12 first.

---

## 3. Applying the patch

Choose a quiet time, when nobody is entering demands or marking sorties.

**Step 1 — Copy the two patch files to the server**, by USB drive or `scp`:

```bash
scp vudaan-patch-1.9.1.tar.gz vudaan-patch-1.9.1.tar.gz.sha256 <user>@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and check the file arrived undamaged:**

```bash
cd /tmp
sha256sum -c vudaan-patch-1.9.1.tar.gz.sha256
```

It must print `vudaan-patch-1.9.1.tar.gz: OK`. If it does not, copy the file again.

**Step 3 — Check the version in use.** It must be between `1.0.0` and `1.9.0`:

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
sudo /opt/vudaan/bin/backup.sh before-1.9.1
```

**Step 6 — Apply the patch:**

```bash
sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.9.1.tar.gz
```

It shows the patch notes, then:

1. It takes a backup.
2. It installs 1.9.1 beside the version in use.
3. It brings the database up to date (nothing to do if the server is on 1.8.0 or later).
4. It restarts the app and checks that it answers.

It ends with **"VAJR UDAAN updated: … -> 1.9.1. Data kept"** and the backup folder.

> If anything goes wrong in this step, `update.sh` goes back to the version you had and the
> data as it was, by itself. You do not need to do anything; see Section 5.

---

## 4. Checking the update

**The version in use** must be `1.9.1`:

```bash
cat /opt/vudaan/current/VERSION
curl -s http://127.0.0.1:8100/api/health
```

The second line must show `"status":"ok"` and `"version":"1.9.1"`. If you changed the port,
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

**The app:** open `http://<server-IP>:8100` and reload the page (F5). As the DIV_AQ, the
Overview lists 109 Inf Bde first; in **Air Maint Report** press **Overall Summary**: it shows the
week, with the columns above.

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
> lost: it is saved first in a backup named `…-before-rollback-from-1.9.1`.

---

## 6. Quick reference

| Task | Command |
|---|---|
| Apply the patch | `sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.9.1.tar.gz` |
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

## 9. Weekly Overall Summary (DIV_AQ)

Open **Air Maint Report** and press **Overall Summary**: the current week is chosen by itself.
For another week change the **From date** (any day of that week) and press **Week**. Download it
with **PDF** or **Excel**.
