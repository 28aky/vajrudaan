# VAJR UDAAN — Patch 1.0.2

**Version 1.0.0 or 1.0.1 → 1.0.2** · Adding and removing helipads · about 5 minutes

---

## 1. What this patch changes

| | Change |
|---|---|
| Removing a helipad | The admin can now remove a forward helipad on the Settings page. Its flight times, halting times and refuelling entries are removed with it automatically. Before, the save was always refused, because those times are kept in files the admin cannot edit. |
| Removing a helicopter | Works the same way: its flight times, halting times, load capacity and endurance are removed with it. |
| Adding a helipad | Works as before, but **Check** now says exactly what is missing: a route time on the Route times tab. |
| Fewer warnings | **Check** and **Save** show the errors first, and only the warnings the change itself causes. The warnings the settings already had (unverified times, open decisions) no longer hide the real problem. |
| Open demand | If open demand lists still go to a helipad being removed, the admin is warned. A plan that would include those lines is refused, with a message naming the list and line. |
| Includes 1.0.1 | If the server is still on 1.0.0, this patch also brings the 1.0.1 changes: the correct version number, the API pages turned off, and the safer `update.sh`. |

**What it does not change:** the database, the users and passwords, the demands, plans,
sorties, hours, reports and the settings. The patch holds no data and no settings files.
Database tables are unchanged, so no database migration runs.

Users who are signed in stay signed in. The app is off for about 10–30 seconds while it
restarts.

### Tested before release

On a copy of the server with test users, demand lists and plans:

- **Update from 1.0.1, and directly from 1.0.0:** every row of every table and every
  settings file was identical before and after.
- **Rollback, then re-applying the update:** identical each time.
- **On the Settings page:**
  - adding helipad Y22 with its route times;
  - a BAQ ordering a lift to Y22, the DIV_AQ approving it, and the plan flying it;
  - removing helipad Y21 (its route time and 12 flight times went with it);
  - removing a helicopter;
  - renaming a helipad.

---

## 2. Files

| File | What it is |
|---|---|
| `vudaan-patch-1.0.2.tar.gz` | The patch |
| `vudaan-patch-1.0.2.tar.gz.sha256` | Its checksum |
| `PATCH GUIDE 1.0.2.pdf` | This guide |

You do **not** need to apply 1.0.1 first.

---

## 3. Applying the patch

Choose a quiet time, when nobody is entering demands.

**Step 1 — Copy the two patch files to the server**, by USB drive or `scp`:

```bash
scp vudaan-patch-1.0.2.tar.gz vudaan-patch-1.0.2.tar.gz.sha256 <user>@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and check the file arrived undamaged:**

```bash
cd /tmp
sha256sum -c vudaan-patch-1.0.2.tar.gz.sha256
```

It must print `vudaan-patch-1.0.2.tar.gz: OK`. If it does not, copy the file again.

**Step 3 — Check the version in use.** It must say `1.0.0` or `1.0.1`:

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

**Step 5 — Apply the patch:**

```bash
sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.0.2.tar.gz
```

It shows the patch notes, then:

1. It takes a backup.
2. It installs 1.0.2 beside the version in use.
3. It restarts the app and checks that it answers.

It ends with **"VAJR UDAAN updated: … -> 1.0.2. Data kept"** and the backup folder.

> If anything goes wrong in this step, `update.sh` goes back to the version you had and the
> data as it was, by itself. You do not need to do anything; see Section 5.

---

## 4. Checking the update

**The version in use** must be `1.0.2`:

```bash
cat /opt/vudaan/current/VERSION
curl -s http://127.0.0.1:8100/api/health
```

The second line must show `"status":"ok"` and `"version":"1.0.2"`. If you changed the port,
use your port instead of `8100`.

**The records:** run the Step 4 box again, this time writing to `~/counts-after.txt`
instead of `~/counts-before.txt`. Then compare:

```bash
diff ~/counts-before.txt ~/counts-after.txt && echo "SAME RECORDS"
```

`SAME RECORDS` means nothing was lost. Two tables may change only if someone used the app
meanwhile: `login_sessions` (someone signed in or out) and `audit_log` (someone did
something). Every other count must be equal.

**The app:** open `http://<server-IP>:8100`. Sign in, and check that the demand lists, plans
and reports are all there.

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

Type **YES** when asked. The app goes back to the previous version, with the data as it was
just before the update. The settings are not touched by the update, so they stay as they
are; a helipad added or removed after the update stays that way.

> Anything entered **after** the update is not carried back. It is not lost: it is saved in
> a backup named `…-before-rollback-from-1.0.2` first.

---

## 6. Quick reference

| Task | Command |
|---|---|
| Apply the patch | `sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.0.2.tar.gz` |
| Version in use | `cat /opt/vudaan/current/VERSION` |
| Is the app running? | `sudo systemctl status vudaan` |
| Live log | `sudo journalctl -u vudaan -f` |
| Backup by hand | `sudo /opt/vudaan/bin/backup.sh before-something` |
| List backups | `sudo /opt/vudaan/bin/restore.sh` |
| Undo the update | `sudo /opt/vudaan/bin/rollback.sh` |

---

## 7. For the admin: adding and removing a helipad

Sign in as **admin** and open **Settings**. Edits on different tabs are saved together with
one **Save**. Press **Check** first: it lists any errors and the warnings this change causes.

### Adding a forward helipad

**Step 1 —** On the **Units and helicopters** tab, find the unit under `units:` and add the
helipad under its `posts:`, in the same style and indentation as the others:

```
  posts:
  - Y15
  - Y22
```

**Step 2 —** On the **Route times** tab, add one line at the end for each base of that unit:
base, helipad, round-trip hours, `false`, and a note.

```
Zangli,Y22,1.2,false,added by admin
Chowkibal,Y22,1.4,false,added by admin
```

**Step 3 —** Press **Check**, then **Save (2 files)**.

The new helipad appears at once for the BAQs and on the Heptr Management Officer's flight
times page. The Heptr Management Officer then sets its real flight times, which mark it
verified.

### Removing a forward helipad

1. On the **Units and helicopters** tab, delete its line under `posts:`.
2. Press **Check**. A warning lists what goes with it, for example: *"removed: Y21. Also
   removed with it: 1 route time(s) in routes.csv; 12 flight time(s) in legs.csv."*
3. Press **Save**.

Before removing a helipad, check that no open demand list still goes to it. If one does,
Check warns *"open demand lists still name Y21…"*. The DIV_AQ then leaves those lines out
when choosing the demand for a plan, or the BAQ withdraws the list and enters it again.

> Every settings change is written to the audit log with the files as they were before.
> Each daily backup also keeps the settings, so a removal can be undone from a backup.

### Renaming a helipad

Use **Rename bases and helipads** at the top of the Settings page, as before. It renames the
helipad everywhere, including demand lists and plans.
