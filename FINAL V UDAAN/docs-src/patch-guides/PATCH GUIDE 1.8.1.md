# VAJR UDAAN — Patch 1.8.1

**Any version from 1.0.0 to 1.8.0 → 1.8.1** · Clear Completed / Amended / Not completed buttons for each sortie · about 5 minutes

---

## 1. What this patch changes

| | Change |
|---|---|
| Reporting a sortie | In **Approved Sorties**, each sortie due for a report (its day has come) now shows three buttons instead of the single **Mark done**: **✓ Completed** (flown as planned: saves at once), **Amended** (flown, but not as planned) and **✗ Not completed** (did not fly, or turned back). |
| Amended / Not completed | The report form opens with that choice already picked. *Not completed* needs the reason, and its hours flown start at 0; its loads go back to the DIV_AQ's Demand List, as before. |
| Changing a report | Once reported, a sortie shows **Change**, to correct it to any of the three. |
| Includes 1.0.1 to 1.8.0 | If the server is on an older version, this patch also brings their changes. |

**Database:** this patch changes no database tables, so no database migration of its own
runs. (Coming from an older version, `update.sh` also makes the database changes of 1.3.0,
1.4.0, 1.6.0 and 1.8.0 by itself.) The users and passwords, demands, plans, sorties, hours,
reports and settings stay as they are. The patch holds no data and no settings files.

Users who are signed in stay signed in. The app is off for about 10–30 seconds while it
restarts. Anyone with the app open should reload the page (F5) after the update.

### Tested before release

On a copy of the server, with its real scripts (`update.sh`, `rollback.sh`):

- **Update from 1.8.0 (PATCH 10), with an approved plan of 28 sorties:** every row of every
  table and every settings file was identical before and after.
- **Directly from 1.0.0:** the same, except the new, empty `alerts` table of 1.6.0.
- **Rollback, then re-applying the update:** identical each time.
- **The buttons** in a browser as Heptr Management Officer: Completed saved in one click;
  Not completed opened the form with it picked, the reason required and hours at 0.

---

## 2. Files

| File | What it is |
|---|---|
| `vudaan-patch-1.8.1.tar.gz` | The patch |
| `vudaan-patch-1.8.1.tar.gz.sha256` | Its checksum |
| `PATCH GUIDE 1.8.1.pdf` | This guide |

You do **not** need to apply PATCH 1 to 10 first.

---

## 3. Applying the patch

Choose a quiet time, when nobody is entering demands or marking sorties.

**Step 1 — Copy the two patch files to the server**, by USB drive or `scp`:

```bash
scp vudaan-patch-1.8.1.tar.gz vudaan-patch-1.8.1.tar.gz.sha256 <user>@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and check the file arrived undamaged:**

```bash
cd /tmp
sha256sum -c vudaan-patch-1.8.1.tar.gz.sha256
```

It must print `vudaan-patch-1.8.1.tar.gz: OK`. If it does not, copy the file again.

**Step 3 — Check the version in use.** It must be between `1.0.0` and `1.8.0`:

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
sudo /opt/vudaan/bin/backup.sh before-1.8.1
```

**Step 6 — Apply the patch:**

```bash
sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.8.1.tar.gz
```

It shows the patch notes, then:

1. It takes a backup.
2. It installs 1.8.1 beside the version in use.
3. It brings the database up to date (nothing to do if the server is on 1.8.0).
4. It restarts the app and checks that it answers.

It ends with **"VAJR UDAAN updated: … -> 1.8.1. Data kept"** and the backup folder.

> If anything goes wrong in this step, `update.sh` goes back to the version you had and the
> data as it was, by itself. You do not need to do anything; see Section 5.

---

## 4. Checking the update

**The version in use** must be `1.8.1`:

```bash
cat /opt/vudaan/current/VERSION
curl -s http://127.0.0.1:8100/api/health
```

The second line must show `"status":"ok"` and `"version":"1.8.1"`. If you changed the port,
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

**The app:** open `http://<server-IP>:8100` and reload the page (F5). As the Heptr Management Officer, open
**Approved Sorties**: a sortie of today or earlier not yet reported shows **✓ Completed**,
**Amended** and **✗ Not completed**.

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
> lost: it is saved first in a backup named `…-before-rollback-from-1.8.1`.

---

## 6. Quick reference

| Task | Command |
|---|---|
| Apply the patch | `sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.8.1.tar.gz` |
| Version in use | `cat /opt/vudaan/current/VERSION` |
| Is the app running? | `sudo systemctl status vudaan` |
| Live log | `sudo journalctl -u vudaan -f` |
| Backup by hand | `sudo /opt/vudaan/bin/backup.sh before-something` |
| List backups | `sudo /opt/vudaan/bin/restore.sh` |
| Undo the update | `sudo /opt/vudaan/bin/rollback.sh` |

---

## 7. Reporting a sortie (Heptr Management Officer)

**Step 1 —** Open **Approved Sorties**. Sorties of today and earlier that are not reported yet
show three buttons in the **Status** column.

**Step 2 —** Press the one that fits:

- **✓ Completed** — flown as planned. Saved at once.
- **Amended** — flown, but not as planned. Fill in the passengers, cargo and hours actually
  flown and what happened, then **Save**.
- **✗ Not completed** — did not fly, or turned back. Give the reason (and the hours flown, if
  it turned back), then **Save**. Its loads go back to the DIV_AQ as demand, to plan again.

**Step 3 —** To correct a report later, press **Change** on that sortie.
