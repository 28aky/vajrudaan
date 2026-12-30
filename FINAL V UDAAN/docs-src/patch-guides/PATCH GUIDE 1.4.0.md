# VAJR UDAAN — Patch 1.4.0

**Any version from 1.0.0 to 1.3.0 → 1.4.0** · Sortie tables fit the screen · Each sortie marked done on its own · Sorties not completed go back to the DIV_AQ's demand · about 5 minutes

---

## 1. What this patch changes

| | Change |
|---|---|
| No scrolling to the right | The sortie table (**Approved Sorties** and each plan's page) now fits the screen, with nothing left out. **Sortie and BAQ** share a column, **Take-off and Landing** are one **Time** column, and **Psg, Cargo kg and Total load** are one **Load** column. Every page was checked on 1280, 1366 and 1920 pixel wide screens. |
| Marking each sortie | The Heptr Management Officer's **Mark done** button is on every sortie, always in view in the **Status** column. Each sortie is marked on its own: Completed, Amended or Not completed. **Change** corrects a sortie later. Each day's total line shows the day's reports, e.g. *"2 completed · 1 amended · 2 not completed"*. |
| Sorties not completed go back to the demand | When a sortie is marked **Not completed**, every load it carried goes back to its BAQ as a new demand list, marked **Returned – Not Flown**. The list waits for the DIV_AQ's approval in the **Demand List**, so the DIV_AQ can plan it again (or remove it). Its date is the first flying day after every approved plan, so a new plan can take it. |
| Changing the report back | If the sortie is later marked Completed or Amended, its returned list is withdrawn. If the returned list is already in an approved plan, the change is refused: cancel that plan first. |
| Includes 1.0.1 to 1.3.0 | If the server is on an older version, this patch also brings their changes, among them the DIV_AQ's **Remove list** and **Remove** buttons (1.3.0). |

Only a sortie marked Not completed **after** the update gives its loads back. Sorties
already marked Not completed before the update stay as they are; if their loads must still be
flown, the BAQ submits them again.

A sortie that flew with fewer loads (**Amended**) does not give back what was left behind.

**Database:** this patch adds one empty column to the demand lists table, to record which
sortie a returned list came from. `update.sh` adds it by itself (database migration `0016`).
No existing record is changed or removed. The users and passwords, demands, plans, sorties,
hours, reports and settings stay as they are. The patch holds no data and no settings files.

Users who are signed in stay signed in. The app is off for about 10–30 seconds while it
restarts. Anyone with the app open should reload the page (F5) after the update.

### Tested before release

On a copy of the server, with its real scripts (`update.sh`, `rollback.sh`):

- **Update from 1.3.0 (PATCH 5), with an approved plan of 28 sorties, and directly from
  1.0.0:** every row of every table and every settings file was identical before and after;
  the database reached version `0016`.
- **Rollback, then re-applying the update:** identical each time.
- **Marking:** on one day of 5 sorties, 2 were marked completed, 1 amended and 2 not
  completed; one was then changed to completed. A day still to come is refused.
- **Returned demand:** two sorties marked not completed came back as two lists awaiting the
  DIV_AQ's approval, dated after the approved plan. One was then marked completed after all,
  and its list was withdrawn. The DIV_AQ approved the other and planned it; marking that
  sortie completed was then refused. A sortie with two stops gave back both; a round trip
  came back as a round trip; the loads of two BAQs came back as one list each.

---

## 2. Files

| File | What it is |
|---|---|
| `vudaan-patch-1.4.0.tar.gz` | The patch |
| `vudaan-patch-1.4.0.tar.gz.sha256` | Its checksum |
| `PATCH GUIDE 1.4.0.pdf` | This guide |

You do **not** need to apply PATCH 1 to 5 first.

---

## 3. Applying the patch

Choose a quiet time, when nobody is entering demands or marking sorties.

**Step 1 — Copy the two patch files to the server**, by USB drive or `scp`:

```bash
scp vudaan-patch-1.4.0.tar.gz vudaan-patch-1.4.0.tar.gz.sha256 <user>@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and check the file arrived undamaged:**

```bash
cd /tmp
sha256sum -c vudaan-patch-1.4.0.tar.gz.sha256
```

It must print `vudaan-patch-1.4.0.tar.gz: OK`. If it does not, copy the file again.

**Step 3 — Check the version in use.** It must say `1.0.0`, `1.0.1`, `1.0.2`, `1.1.0`,
`1.2.0` or `1.3.0`:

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
sudo /opt/vudaan/bin/backup.sh before-1.4.0
```

**Step 6 — Apply the patch:**

```bash
sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.4.0.tar.gz
```

It shows the patch notes, then:

1. It takes a backup.
2. It installs 1.4.0 beside the version in use.
3. It adds the new column to the database (and, coming from a version before 1.3.0, the
   two columns of 1.3.0).
4. It restarts the app and checks that it answers.

It ends with **"VAJR UDAAN updated: … -> 1.4.0. Data kept"** and the backup folder.

> If anything goes wrong in this step, `update.sh` goes back to the version you had and the
> data as it was, by itself. You do not need to do anything; see Section 5.

---

## 4. Checking the update

**The version in use** must be `1.4.0`:

```bash
cat /opt/vudaan/current/VERSION
curl -s http://127.0.0.1:8100/api/health
```

The second line must show `"status":"ok"` and `"version":"1.4.0"`. If you changed the port,
use your port instead of `8100`.

**The records:** run the Step 4 box again, this time writing to `~/counts-after.txt`
instead of `~/counts-before.txt`. Then compare:

```bash
diff ~/counts-before.txt ~/counts-after.txt && echo "SAME RECORDS"
```

`SAME RECORDS` means nothing was lost. Two tables may change only if someone used the app
meanwhile: `login_sessions` (someone signed in or out) and `audit_log` (someone did
something). Every other count must be equal.

**The app:** open `http://<server-IP>:8100` and reload the page (F5). Open **Approved
Sorties**: the table fits the screen, with **Status** as its last column. Signed in as the
Heptr Management Officer, each sortie of today or earlier has a **Mark done** (or
**Change**) button there.

---

## 5. If something is wrong

### The update failed

`update.sh` already went back, with the data exactly as it was. Check with
`cat /opt/vudaan/current/VERSION`. Send the screen output and this log to the developer:

```bash
sudo journalctl -u vudaan -n 80 --no-pager > ~/vudaan-log.txt
```

### The update worked, but you want the previous version back

```bash
sudo /opt/vudaan/bin/rollback.sh
```

Type **YES** when asked. The app goes back to the previous version, with the database as it
was just before the update. The settings are not touched by the update or by the rollback.

> **The database goes back to the moment before the update.** Anything entered in the app
> after the update (sorties marked, returned demand, demand lists, plans, hours) is not
> carried back. It is not lost: it is saved first in a backup named
> `…-before-rollback-from-1.4.0`.

---

## 6. Quick reference

| Task | Command |
|---|---|
| Apply the patch | `sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.4.0.tar.gz` |
| Version in use | `cat /opt/vudaan/current/VERSION` |
| Is the app running? | `sudo systemctl status vudaan` |
| Live log | `sudo journalctl -u vudaan -f` |
| Backup by hand | `sudo /opt/vudaan/bin/backup.sh before-something` |
| List backups | `sudo /opt/vudaan/bin/restore.sh` |
| Undo the update | `sudo /opt/vudaan/bin/rollback.sh` |

---

## 7. For the Heptr Management Officer: marking each sortie

Sign in and open **Approved Sorties**. Choose a helicopter tab, or **All helicopters**.

**Step 1 —** On the sortie, press **Mark done** in the **Status** column (right-hand end of
the line). A sortie can be marked on its day or later; a day still to come shows *"Report on
the day"*.

**Step 2 —** Choose what happened:

- **Completed** — flown as planned.
- **Amended** — flown, but not as planned: type the passengers and cargo actually flown.
- **Not completed** — did not fly, or turned back. Its loads go back to the DIV_AQ as
  demand, to be planned again.

**Step 3 —** Check **Hours actually flown**, type the remarks (the reason is required for
Amended and Not completed), and press **Save**.

Mark every sortie on its own: of 4 sorties, 2 can be Completed and 2 Not completed. To
correct one later, press **Change** on it. The day's total line shows how many are reported.

---

## 8. For the DIV_AQ: demand returned by a sortie not completed

Open **Demand List**. A returned list is under **Awaiting approval**, with the badge
**Returned – Not Flown**. Its title names the sortie (e.g. *"Returned: sortie 1415 HEP-1 of
18 Dec 2026 not completed"*), and the list's page shows the Heptr Management Officer's reason.

- To fly it again: press **Approve**, then plan it in **Optimize Plan/Route** like any other
  approved demand (its date is after the approved plans).
- If it is no longer needed: open it and press **Remove list**.

The BAQ whose loads they are sees the returned list among their own lists.
