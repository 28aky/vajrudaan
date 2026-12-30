# VAJR UDAAN — Patch 1.8.0

**Any version from 1.0.0 to 1.7.0 → 1.8.0** · Every user arranges the top-bar tabs in their own order · about 5 minutes

---

## 1. What this patch changes

| | Change |
|---|---|
| Arrange tabs | Every user can put the tabs of the top bar in the order they like: click your name at the top right, then **Arrange tabs**. Drag a tab, or use the ▲ ▼ arrows, and press **Save order**. **Reset to default** brings back the standard order. |
| Each user their own | The order is kept for each user on the server, so it is the same on any computer they sign in from. Other users keep theirs. It changes only the order: everyone sees the same tabs as before. |
| Includes 1.0.1 to 1.7.0 | If the server is on an older version, this patch also brings their changes. |

**Database:** this patch adds **one empty column** to the users table, `nav_order`, for each
user's tab order (database migration `0018`). The users, their passwords and every other
record stay exactly as they are. (Coming from a version before 1.6.0, `update.sh` also adds
the columns of 1.3.0 and 1.4.0 and the `alerts` table of 1.6.0 by itself.) The patch holds no
data and no settings files.

Users who are signed in stay signed in. The app is off for about 10–30 seconds while it
restarts. Anyone with the app open should reload the page (F5) after the update.

### Tested before release

On a copy of the server, with its real scripts (`update.sh`, `rollback.sh`):

- **Update from 1.7.0 (PATCH 9), with an approved plan of 28 sorties:** every row of every
  table, every user included, and every settings file was identical before and after.
- **Directly from 1.0.0:** the same, except the new, empty `alerts` table of 1.6.0.
- **Rollback, then re-applying the update:** identical each time.
- **The migration on a copy of the real data:** all 8 users and every other row identical
  (compared row by row, not only counted); signing in works as before.
- **Arranging tabs** in a browser as Heptr Management Officer, DIV_AQ and BAQ: with the arrows
  and by dragging, kept after reloading the page, reset to the default; other users unchanged.

---

## 2. Files

| File | What it is |
|---|---|
| `vudaan-patch-1.8.0.tar.gz` | The patch |
| `vudaan-patch-1.8.0.tar.gz.sha256` | Its checksum |
| `PATCH GUIDE 1.8.0.pdf` | This guide |

You do **not** need to apply PATCH 1 to 9 first.

---

## 3. Applying the patch

Choose a quiet time, when nobody is entering demands or marking sorties.

**Step 1 — Copy the two patch files to the server**, by USB drive or `scp`:

```bash
scp vudaan-patch-1.8.0.tar.gz vudaan-patch-1.8.0.tar.gz.sha256 <user>@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and check the file arrived undamaged:**

```bash
cd /tmp
sha256sum -c vudaan-patch-1.8.0.tar.gz.sha256
```

It must print `vudaan-patch-1.8.0.tar.gz: OK`. If it does not, copy the file again.

**Step 3 — Check the version in use.** It must be between `1.0.0` and `1.7.0`:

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
sudo /opt/vudaan/bin/backup.sh before-1.8.0
```

**Step 6 — Apply the patch:**

```bash
sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.8.0.tar.gz
```

It shows the patch notes, then:

1. It takes a backup.
2. It installs 1.8.0 beside the version in use.
3. It brings the database up to date (it adds the `nav_order` column).
4. It restarts the app and checks that it answers.

It ends with **"VAJR UDAAN updated: … -> 1.8.0. Data kept"** and the backup folder.

> If anything goes wrong in this step, `update.sh` goes back to the version you had and the
> data as it was, by itself. You do not need to do anything; see Section 5.

---

## 4. Checking the update

**The version in use** must be `1.8.0`:

```bash
cat /opt/vudaan/current/VERSION
curl -s http://127.0.0.1:8100/api/health
```

The second line must show `"status":"ok"` and `"version":"1.8.0"`. If you changed the port,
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

**The app:** open `http://<server-IP>:8100` and reload the page (F5). Click your name at the top right: the
menu has **Arrange tabs**.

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
> lost: it is saved first in a backup named `…-before-rollback-from-1.8.0`.

---

## 6. Quick reference

| Task | Command |
|---|---|
| Apply the patch | `sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.8.0.tar.gz` |
| Version in use | `cat /opt/vudaan/current/VERSION` |
| Is the app running? | `sudo systemctl status vudaan` |
| Live log | `sudo journalctl -u vudaan -f` |
| Backup by hand | `sudo /opt/vudaan/bin/backup.sh before-something` |
| List backups | `sudo /opt/vudaan/bin/restore.sh` |
| Undo the update | `sudo /opt/vudaan/bin/rollback.sh` |

---

## 7. Arranging the tabs

**Step 1 —** Click your name at the top right, then **Arrange tabs**.

**Step 2 —** Drag a tab to its new place, or press ▲ (earlier) and ▼ (later).

**Step 3 —** Press **Save order**. The top bar changes at once and keeps this order each time
you sign in, on any computer.

> To go back to the standard order: **Arrange tabs → Reset to default**.
