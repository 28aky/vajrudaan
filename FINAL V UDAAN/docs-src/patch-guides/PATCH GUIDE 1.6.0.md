# VAJR UDAAN — Patch 1.6.0

**Any version from 1.0.0 to 1.5.0 → 1.6.0** · Air Maint Report, Heptrs today, change alerts for the DIV_AQ · about 5 minutes

---

## 1. What this patch changes

| | Change |
|---|---|
| Air Maint Report | A new page, **Air Maint Report**, in the format of the Daily RW Air Maint Report: per mounting base and location, the sorties, and the Tsts and cargo inducted (Indn) and de-inducted (De-Indn), with the totals, the flying time of the day and the helicopters employed. **Completed** shows what was flown, as the Heptr Management Officer reported it. **Planned** shows the approved plan before the flying. **PDF** and **Excel** downloads in the same layout, with an optional reference line ("Appx (Ref …)"). |
| Who sees which report | **DIV_AQ** (and admin): the daily report by formation, Heptr-wise and BAQ-wise. **BAQ**: BAQ-wise (only their own demand) and Heptr-wise (the helicopters flying from their bases). **Heptr Management Officer**: Heptr-wise, only their own helicopters. |
| Heptrs today | The top bar shows **Heptrs today** instead of the fixed flying-day times: how many helicopters fly today, each one green (flying), gold (fewer hours) or red (off, or a no-flying day), and how many of today's sorties are reported. Hover over a helicopter for the reason. Each user sees their own helicopters. |
| 0 hours are respected | A helicopter set to 0 hours (Weekly report or Daily availability) is no longer given sorties on that day, including demand a plan carries over to later days. A plan made **before** the hours were cut cannot be approved: the DIV_AQ is told why and makes the plan again. |
| Alerts for the DIV_AQ | When the Heptr Management Officer changes something that touches sorties of an approved plan, from today on, the DIV_AQ sees a bell in the top bar: gold with the number of changes, **red** when approved sorties can no longer be flown as approved. This covers hours and flying timings, no-flying days, routes not available, load capacity, halting and flight times, endurance and refuelling, and sortie reports (Not completed, Amended, or a report changed). The DIV_AQ opens the list and marks the changes seen. |
| Warning to the Heptr Management Officer | Saving the Weekly report or Daily availability shows a red note when an approved plan still flies a helicopter more than the hours just set. |
| Download buttons | The PDF and Excel buttons show file icons. |
| Includes 1.0.1 to 1.5.0 | If the server is on an older version, this patch also brings their changes. |

**Database:** this patch adds **one new table**, `alerts`, for the DIV_AQ's alerts (database
migration `0017`). It adds nothing to the existing tables and changes or removes no records.
(Coming from a version before 1.4.0, `update.sh` also adds the columns of 1.3.0 and 1.4.0 by
itself.) The users and passwords, demands, plans, sorties, hours, reports and settings stay
as they are. The patch holds no data and no settings files.

Users who are signed in stay signed in. The app is off for about 10–30 seconds while it
restarts. Anyone with the app open should reload the page (F5) after the update.

### Tested before release

On a copy of the server, with its real scripts (`update.sh`, `rollback.sh`):

- **Update from 1.5.0 (PATCH 7), with an approved plan of 28 sorties, and directly from
  1.0.0:** every row of every table and every settings file was identical before and after.
  The only difference is the new, empty `alerts` table.
- **Rollback, then re-applying the update:** identical each time.
- **The migration on a copy of the real data:** every row count was the same after it.
- **The new features**, as DIV_AQ, BAQ and Heptr Management Officer, in a browser at 1280 and
  1366 px, without scrolling sideways. The report figures match the sorties. A helicopter set
  to 0 hours got no sorties in a new plan, an older plan was refused, and each kind of change
  gave the DIV_AQ the right alert.

---

## 2. Files

| File | What it is |
|---|---|
| `vudaan-patch-1.6.0.tar.gz` | The patch |
| `vudaan-patch-1.6.0.tar.gz.sha256` | Its checksum |
| `PATCH GUIDE 1.6.0.pdf` | This guide |

You do **not** need to apply PATCH 1 to 7 first.

---

## 3. Applying the patch

Choose a quiet time, when nobody is entering demands or marking sorties.

**Step 1 — Copy the two patch files to the server**, by USB drive or `scp`:

```bash
scp vudaan-patch-1.6.0.tar.gz vudaan-patch-1.6.0.tar.gz.sha256 <user>@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and check the file arrived undamaged:**

```bash
cd /tmp
sha256sum -c vudaan-patch-1.6.0.tar.gz.sha256
```

It must print `vudaan-patch-1.6.0.tar.gz: OK`. If it does not, copy the file again.

**Step 3 — Check the version in use.** It must be between `1.0.0` and `1.5.0`:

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
sudo /opt/vudaan/bin/backup.sh before-1.6.0
```

**Step 6 — Apply the patch:**

```bash
sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.6.0.tar.gz
```

It shows the patch notes, then:

1. It takes a backup.
2. It installs 1.6.0 beside the version in use.
3. It brings the database up to date (it adds the `alerts` table).
4. It restarts the app and checks that it answers.

It ends with **"VAJR UDAAN updated: … -> 1.6.0. Data kept"** and the backup folder.

> If anything goes wrong in this step, `update.sh` goes back to the version you had and the
> data as it was, by itself. You do not need to do anything; see Section 5.

---

## 4. Checking the update

**The version in use** must be `1.6.0`:

```bash
cat /opt/vudaan/current/VERSION
curl -s http://127.0.0.1:8100/api/health
```

The second line must show `"status":"ok"` and `"version":"1.6.0"`. If you changed the port,
use your port instead of `8100`.

**The records:** run the Step 4 box again, this time writing to `~/counts-after.txt`
instead of `~/counts-before.txt`. Then compare:

```bash
diff ~/counts-before.txt ~/counts-after.txt
```

The only new line must be `> alerts 0`: the new, empty table. Two tables may change only if
someone used the app meanwhile: `login_sessions` (someone signed in or out) and `audit_log`
(someone did something). Every other count must be equal.

**The app:** open `http://<server-IP>:8100` and reload the page (F5). The menu has
**Air Maint Report**, and the top bar shows **Heptrs today**. Signed in as DIV_AQ, the top
bar also has the bell (**Changes**) at its right.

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
> lost: it is saved first in a backup named `…-before-rollback-from-1.6.0`.

---

## 6. Quick reference

| Task | Command |
|---|---|
| Apply the patch | `sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.6.0.tar.gz` |
| Version in use | `cat /opt/vudaan/current/VERSION` |
| Is the app running? | `sudo systemctl status vudaan` |
| Live log | `sudo journalctl -u vudaan -f` |
| Backup by hand | `sudo /opt/vudaan/bin/backup.sh before-something` |
| List backups | `sudo /opt/vudaan/bin/restore.sh` |
| Undo the update | `sudo /opt/vudaan/bin/rollback.sh` |

---

## 7. Using the new features

### The Air Maint Report

**Step 1 —** Open **Air Maint Report** in the menu.

**Step 2 —** Choose the date (or a range of dates), or press **Yesterday**, **Today** or
**Tomorrow**. If wanted, type the reference line, e.g. *HQ 109 Inf Bde Letter No …*.

**Step 3 —** Choose **Completed** (after the sorties: what was flown) or **Planned** (the
approved plan), then the report: **Daily report** (by formation), **Heptr-wise** or
**BAQ-wise**. Tick **Only locations flown** for a shorter report without the rows at zero.

**Step 4 —** Press **PDF** or **Excel** to download it.

*Indn* (induction) counts the Tsts and cargo flown into a location; *De-Indn* (de-induction)
those flown out of it. Sorties reported *Not completed*, and sorties not reported yet, are
left out of the Completed report and listed under the table.

### The DIV_AQ's alerts

**Step 1 —** When the bell at the right of the top bar is gold or red, press it.

**Step 2 —** Read each change. A **red** line means approved sorties can no longer be flown
as approved: cancel that plan in **Optimize Plan/Route** and plan again, or agree with the
Heptr Management Officer.

**Step 3 —** Press **Mark seen** (or **Mark all seen**). **Show last 30 days** shows the
earlier ones again.
