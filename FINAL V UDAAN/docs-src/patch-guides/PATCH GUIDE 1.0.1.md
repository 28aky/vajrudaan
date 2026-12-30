# VAJR UDAAN — Patch 1.0.1

**Version 1.0.0 → 1.0.1** · How to apply the update on the server · about 5 minutes

---

## 1. What this patch changes

| | Change |
|---|---|
| Version | The app now shows **1.0.1** everywhere. Before, its status page wrongly said `2.0.0a2`. |
| Security | The technical API pages (`/docs`, `/redoc`, `/openapi.json`) are turned off. Anyone on the network could open them without signing in. The app itself works exactly as before. |
| Updates | `update.sh` now replaces its own scripts only after an update has succeeded. |

**What it does not change:** the database, the users and passwords, the demands, plans,
sorties, hours, reports and the settings. The patch holds no data and no settings files.
Database tables are unchanged, so no database migration runs.

Users who are signed in stay signed in. The app is off for about 10–30 seconds while it
restarts.

### Tested before release

On a copy of the server with version 1.0.0 installed, plus a test user and a demand list:

- **Update:** every row of every table and every settings file was identical before and
  after.
- **Rollback to 1.0.0:** identical again.
- **A deliberately failed update:** it went back by itself, with the data identical.

---

## 2. Files

| File | What it is |
|---|---|
| `vudaan-patch-1.0.1.tar.gz` | The patch |
| `vudaan-patch-1.0.1.tar.gz.sha256` | Its checksum |
| `PATCH GUIDE 1.0.1.pdf` | This guide |

---

## 3. Applying the patch

Choose a quiet time, when nobody is entering demands.

**Step 1 — Copy the two patch files to the server**, by USB drive or `scp`:

```bash
scp vudaan-patch-1.0.1.tar.gz vudaan-patch-1.0.1.tar.gz.sha256 <user>@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and check the file arrived undamaged:**

```bash
cd /tmp
sha256sum -c vudaan-patch-1.0.1.tar.gz.sha256
```

It must print `vudaan-patch-1.0.1.tar.gz: OK`. If it does not, copy the file again.

**Step 3 — Check the version in use.** It must say `1.0.0`:

```bash
cat /opt/vudaan/current/VERSION
```

**Step 4 — (Recommended) Count the records before the update**, to compare afterwards.
Copy the whole box at once:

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
sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.0.1.tar.gz
```

It shows the patch notes, then:

1. It takes a backup.
2. It installs 1.0.1 beside 1.0.0.
3. It restarts the app and checks that it answers.

It ends with **"VAJR UDAAN updated: 1.0.0 -> 1.0.1. Data kept"** and the backup folder.
Write down the backup folder name.

> If anything goes wrong in this step, `update.sh` goes back to 1.0.0 and the data as it was,
> by itself. You do not need to do anything; see Section 5.

---

## 4. Checking the update

**The version in use** must be `1.0.1`:

```bash
cat /opt/vudaan/current/VERSION
curl -s http://127.0.0.1:8100/api/health
```

The second line must show `"status":"ok"` and `"version":"1.0.1"`. If you changed the port,
use your port instead of `8100`.

**The records** must be the same as in Step 4. Run the Step 4 command again, this time
writing to `~/counts-after.txt`, then compare:

```bash
diff ~/counts-before.txt ~/counts-after.txt && echo "SAME RECORDS"
```

`SAME RECORDS` means nothing was lost. Two tables may change only if someone used the app
meanwhile: `login_sessions` (someone signed in or out) and `audit_log` (someone did
something). Every other count must be equal.

**The app:** open `http://<server-IP>:8100` in a browser. Sign in, and check that the
demand lists, plans and reports are all there.

**The users:**

```bash
sudo /opt/vudaan/bin/user.sh list
```

---

## 5. If something is wrong

### The update failed

`update.sh` already went back. The app runs on **1.0.0** with the data exactly as it was.
Check with `cat /opt/vudaan/current/VERSION`. Send the screen output and the log to the
developer:

```bash
sudo journalctl -u vudaan -n 80 --no-pager > ~/vudaan-log.txt
```

### The update worked, but you want 1.0.0 back

```bash
sudo /opt/vudaan/bin/rollback.sh
```

Type **YES** when asked. The app goes back to 1.0.0, with the data as it was just before
the update.

> Anything entered **after** the update is not carried back. It is not lost: it is saved in
> a backup named `…-before-rollback-from-1.0.1` first.

### The app does not open

```bash
sudo systemctl status vudaan
sudo journalctl -u vudaan -n 80
```

---

## 6. Quick reference

| Task | Command |
|---|---|
| Apply the patch | `sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.0.1.tar.gz` |
| Version in use | `cat /opt/vudaan/current/VERSION` |
| Is the app running? | `sudo systemctl status vudaan` |
| Live log | `sudo journalctl -u vudaan -f` |
| Backup by hand | `sudo /opt/vudaan/bin/backup.sh before-something` |
| List backups | `sudo /opt/vudaan/bin/restore.sh` |
| Undo the update | `sudo /opt/vudaan/bin/rollback.sh` |

The backups are in `/var/lib/vudaan/backups/`. The update keeps the last 3 versions in
`/opt/vudaan/releases/`.

