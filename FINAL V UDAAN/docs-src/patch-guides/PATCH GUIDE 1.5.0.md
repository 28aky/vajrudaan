# VAJR UDAAN — Patch 1.5.0

**Any version from 1.0.0 to 1.4.0 → 1.5.0** · The admin can rename helicopters · about 5 minutes

---

## 1. What this patch changes

| | Change |
|---|---|
| Renaming helicopters | **Settings → Rename helicopters** (admin). Type a new name next to a helicopter (e.g. HEP-1 → ALH-1201) and press **Rename**. The new name is used everywhere at once (see below). |
| What follows the new name | The settings (the helicopter, its flight times, load capacity, endurance and halting times); approved and planned sorties; daily availability and flying timings; no-flying days; plans' totals. Its **flying hours** move to the new name with the same totals: the hours record keeps its history and shows the move as a transfer. |
| What keeps the old name | The audit log, which records what happened, and saved plans' settings snapshots. |
| Includes 1.0.1 to 1.4.0 | If the server is on an older version, this patch also brings their changes. |

A new name has up to 20 letters, digits, spaces and `. _ -`. It is refused, with the reason,
if another helicopter, a base or a helipad already has it.

**Database:** this patch changes no database tables, so no database migration of its own
runs. (Coming from a version before 1.4.0, `update.sh` also adds the columns of 1.3.0 and
1.4.0 by itself.) The users and passwords, demands, plans, sorties, hours, reports and
settings stay as they are. The patch holds no data and no settings files.

Users who are signed in stay signed in. The app is off for about 10–30 seconds while it
restarts. Anyone with the app open should reload the page (F5) after the update.

### Tested before release

On a copy of the server, with its real scripts (`update.sh`, `rollback.sh`):

- **Update from 1.4.0 (PATCH 6), with an approved plan of 28 sorties, and directly from
  1.0.0:** every row of every table and every settings file was identical before and after.
- **Rollback, then re-applying the update:** identical each time.
- **Renaming after the update:** HEP-1 → ALH-1201 renamed all 28 sorties, the availability,
  the plan's totals and every settings file; the flying hours moved with the same totals.
  Also renamed from the Settings page in a browser (HEP-2 → ALH-1202), and two at once
  (HEP-1 and HEP-3). Duplicate names, names of bases and names over 20 characters were
  refused.

---

## 2. Files

| File | What it is |
|---|---|
| `vudaan-patch-1.5.0.tar.gz` | The patch |
| `vudaan-patch-1.5.0.tar.gz.sha256` | Its checksum |
| `PATCH GUIDE 1.5.0.pdf` | This guide |

You do **not** need to apply PATCH 1 to 6 first.

---

## 3. Applying the patch

Choose a quiet time, when nobody is entering demands or marking sorties.

**Step 1 — Copy the two patch files to the server**, by USB drive or `scp`:

```bash
scp vudaan-patch-1.5.0.tar.gz vudaan-patch-1.5.0.tar.gz.sha256 <user>@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and check the file arrived undamaged:**

```bash
cd /tmp
sha256sum -c vudaan-patch-1.5.0.tar.gz.sha256
```

It must print `vudaan-patch-1.5.0.tar.gz: OK`. If it does not, copy the file again.

**Step 3 — Check the version in use.** It must be between `1.0.0` and `1.4.0`:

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
sudo /opt/vudaan/bin/backup.sh before-1.5.0
```

**Step 6 — Apply the patch:**

```bash
sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.5.0.tar.gz
```

It shows the patch notes, then:

1. It takes a backup.
2. It installs 1.5.0 beside the version in use.
3. It brings the database up to date (nothing to do if the server is on 1.4.0).
4. It restarts the app and checks that it answers.

It ends with **"VAJR UDAAN updated: … -> 1.5.0. Data kept"** and the backup folder.

> If anything goes wrong in this step, `update.sh` goes back to the version you had and the
> data as it was, by itself. You do not need to do anything; see Section 5.

---

## 4. Checking the update

**The version in use** must be `1.5.0`:

```bash
cat /opt/vudaan/current/VERSION
curl -s http://127.0.0.1:8100/api/health
```

The second line must show `"status":"ok"` and `"version":"1.5.0"`. If you changed the port,
use your port instead of `8100`.

**The records:** run the Step 4 box again, this time writing to `~/counts-after.txt`
instead of `~/counts-before.txt`. Then compare:

```bash
diff ~/counts-before.txt ~/counts-after.txt && echo "SAME RECORDS"
```

`SAME RECORDS` means nothing was lost. Two tables may change only if someone used the app
meanwhile: `login_sessions` (someone signed in or out) and `audit_log` (someone did
something). Every other count must be equal.

**The app:** open `http://<server-IP>:8100` and reload the page (F5). Sign in as admin and
open **Settings**: the card **Rename helicopters** is under **Add or remove bases and
helipads**.

---

## 5. If something is wrong

### The update failed

`update.sh` already went back, with the data exactly as it was. Check with
`cat /opt/vudaan/current/VERSION`. Send the screen output and this log to the developer:

```bash
sudo journalctl -u vudaan -n 80 --no-pager > ~/vudaan-log.txt
```

### The update worked, but you want the previous version back

> **If a helicopter was renamed after the update**, first rename it back in **Settings →
> Rename helicopters**, and only then run `rollback.sh`. Otherwise the settings would have the
> new name while the restored database has the old one.

```bash
sudo /opt/vudaan/bin/rollback.sh
```

Type **YES** when asked. The app goes back to the previous version, with the database as it
was just before the update. The settings are not touched by the update or by the rollback.

> **The database goes back to the moment before the update.** Anything entered in the app
> after the update is not carried back. It is not lost: it is saved first in a backup named
> `…-before-rollback-from-1.5.0`.

---

## 6. Quick reference

| Task | Command |
|---|---|
| Apply the patch | `sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.5.0.tar.gz` |
| Version in use | `cat /opt/vudaan/current/VERSION` |
| Is the app running? | `sudo systemctl status vudaan` |
| Live log | `sudo journalctl -u vudaan -f` |
| Backup by hand | `sudo /opt/vudaan/bin/backup.sh before-something` |
| List backups | `sudo /opt/vudaan/bin/restore.sh` |
| Undo the update | `sudo /opt/vudaan/bin/rollback.sh` |

---

## 7. For the admin: renaming a helicopter

Do this at a quiet time: a plan still waiting in the queue would have to be submitted again.

**Step 1 —** Sign in as **admin** and open **Settings**.

**Step 2 —** In the card **Rename helicopters**, press **Rename…** to open it. It lists each
helicopter with its bases.

**Step 3 —** Type the new name in **New name** next to the helicopter. Several can be renamed
at once.

**Step 4 —** Press **Rename (1)**. The app asks to confirm *"Rename everywhere …?"*: press
**OK**. It then reports the records it updated, e.g. *"Renamed HEP-1 → ALH-1201. Records
updated: 28 sorties, 1 availability days, 1 plans, 28 hours ledger transfers."*

**Step 5 —** Ask users with the app open to reload the page (F5).

> To undo it, rename the helicopter back the same way.
