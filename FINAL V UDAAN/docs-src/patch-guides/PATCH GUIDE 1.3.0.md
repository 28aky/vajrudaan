# VAJR UDAAN — Patch 1.3.0

**Any version from 1.0.0 to 1.2.0 → 1.3.0** · The DIV_AQ can remove demand lists and single demand lines · about 5 minutes

---

## 1. What this patch changes

| | Change |
|---|---|
| Removing a demand list | The **DIV_AQ** can remove any BAQ's demand list, **approved or not**, with **Remove list** on the list's page. The list stays on record, marked *withdrawn*, and is left out of new plans. |
| Removing single lines | On a list's page, the DIV_AQ has a **Remove** button on each line. A removed line moves to a **Removed lines** table, which shows who removed it and when. The list's totals and new plans no longer count it. |
| Record | Nothing is erased. Every removal asks for a reason and is written to the audit log (*Demand lists removed (DIV_AQ)*, *Demand lines removed (DIV_AQ)*). Plans already made are not changed. |
| Includes 1.0.1 to 1.2.0 | If the server is on an older version, this patch also brings their changes. |

Only the DIV_AQ can remove. A BAQ can still withdraw their own list before it is approved,
as before.

**Database:** this patch adds two empty columns to the demand lines table, to record who
removed a line and when. `update.sh` adds them by itself (database migration `0015`). No
existing record is changed or removed. The users and passwords, demands, plans, sorties,
hours, reports and settings stay as they are. The patch holds no data and no settings files.

Users who are signed in stay signed in. The app is off for about 10–30 seconds while it
restarts. Anyone with the app open should reload the page (F5) after the update.

### Tested before release

On a copy of the server, with its real scripts (`update.sh`, `rollback.sh`), the shipped
data and an approved demand list:

- **Update from 1.2.0 (PATCH 4), and directly from 1.0.0:** every row of every table and
  every settings file was identical before and after; the database reached version `0015`.
- **Rollback, then re-applying the update:** identical each time.
- **Removing:** a BAQ and the admin were refused. The DIV_AQ removed one line of an approved
  list, and a plan used the other lines only. Then the DIV_AQ removed the whole list, and
  plans used none of it. All lines were still in the database, and each step was in the
  audit log.

---

## 2. Files

| File | What it is |
|---|---|
| `vudaan-patch-1.3.0.tar.gz` | The patch |
| `vudaan-patch-1.3.0.tar.gz.sha256` | Its checksum |
| `PATCH GUIDE 1.3.0.pdf` | This guide |

You do **not** need to apply PATCH 1, 2, 3 or 4 first.

---

## 3. Applying the patch

Choose a quiet time, when nobody is entering demands.

**Step 1 — Copy the two patch files to the server**, by USB drive or `scp`:

```bash
scp vudaan-patch-1.3.0.tar.gz vudaan-patch-1.3.0.tar.gz.sha256 <user>@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and check the file arrived undamaged:**

```bash
cd /tmp
sha256sum -c vudaan-patch-1.3.0.tar.gz.sha256
```

It must print `vudaan-patch-1.3.0.tar.gz: OK`. If it does not, copy the file again.

**Step 3 — Check the version in use.** It must say `1.0.0`, `1.0.1`, `1.0.2`, `1.1.0` or
`1.2.0`:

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
sudo /opt/vudaan/bin/backup.sh before-1.3.0
```

**Step 6 — Apply the patch:**

```bash
sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.3.0.tar.gz
```

It shows the patch notes, then:

1. It takes a backup.
2. It installs 1.3.0 beside the version in use.
3. It adds the two new columns to the database.
4. It restarts the app and checks that it answers.

It ends with **"VAJR UDAAN updated: … -> 1.3.0. Data kept"** and the backup folder.

> If anything goes wrong in this step, `update.sh` goes back to the version you had and the
> data as it was, by itself. You do not need to do anything; see Section 5.

---

## 4. Checking the update

**The version in use** must be `1.3.0`:

```bash
cat /opt/vudaan/current/VERSION
curl -s http://127.0.0.1:8100/api/health
```

The second line must show `"status":"ok"` and `"version":"1.3.0"`. If you changed the port,
use your port instead of `8100`.

**The records:** run the Step 4 box again, this time writing to `~/counts-after.txt`
instead of `~/counts-before.txt`. Then compare:

```bash
diff ~/counts-before.txt ~/counts-after.txt && echo "SAME RECORDS"
```

`SAME RECORDS` means nothing was lost. Two tables may change only if someone used the app
meanwhile: `login_sessions` (someone signed in or out) and `audit_log` (someone did
something). Every other count must be equal.

**The app:** open `http://<server-IP>:8100` and reload the page (F5). Sign in as the
DIV_AQ and open a demand list: it has a **Remove list** button, and each line has a
**Remove** button.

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
was just before the update (without the two new columns). The settings are not touched by
the update or by the rollback.

> **The database goes back to the moment before the update.** Anything entered in the app
> after the update (demand lists, removals, plans, hours) is not carried back. It is not
> lost: it is saved first in a backup named `…-before-rollback-from-1.3.0`.

---

## 6. Quick reference

| Task | Command |
|---|---|
| Apply the patch | `sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.3.0.tar.gz` |
| Version in use | `cat /opt/vudaan/current/VERSION` |
| Is the app running? | `sudo systemctl status vudaan` |
| Live log | `sudo journalctl -u vudaan -f` |
| Backup by hand | `sudo /opt/vudaan/bin/backup.sh before-something` |
| List backups | `sudo /opt/vudaan/bin/restore.sh` |
| Undo the update | `sudo /opt/vudaan/bin/rollback.sh` |

---

## 7. For the DIV_AQ: removing demand

Sign in as the **DIV_AQ**, open **Demand** and click a list to open it.

### Removing a whole list

**Step 1 —** Press **Remove list** (top right).

**Step 2 —** Type the reason and press **OK** (**Cancel** changes nothing).

The list is marked **withdrawn**. New plans leave it out; plans already made keep it.

### Removing single lines

**Step 1 —** On the line to remove, press **Remove** (right-hand end of the line).

**Step 2 —** Type the reason and press **OK**.

The line moves to the **Removed lines** table under the list, with who removed it and when.
The list's totals and new plans no longer count it. The other lines stay as they are,
approved or not.

> A removal cannot be undone in the app. To bring the demand back, the BAQ submits it again
> as a new list. The removed lines stay on record, and the audit log shows each removal and
> its reason.
