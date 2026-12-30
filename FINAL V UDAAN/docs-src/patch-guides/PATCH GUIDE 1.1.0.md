# VAJR UDAAN — Patch 1.1.0

**Version 1.0.0, 1.0.1 or 1.0.2 → 1.1.0** · Add and remove bases and helipads · about 5 minutes

---

## 1. What this patch changes

| | Change |
|---|---|
| New on the Settings page | A card **Add or remove bases and helipads**, under **Rename bases and helipads**, for the admin. |
| Add a helipad | Choose its unit, type its name and the round-trip time from the unit's bases. It is ready for demand at once. |
| Add a base | Choose its unit and the helicopters that will also fly from it. Type its name and the transit time to their other bases. Route times to the unit's helipads are optional. |
| Remove a base or helipad | Choose it from a list. Its route times, flight times, halting times and refuelling entries are removed with it. |
| Safe removals | The app refuses to remove a base that a user account still has, or that is the only base of its unit or of a helicopter. It says what to change first. |
| Check before saving | **Check** shows what would change and any problem; nothing with errors is saved. Every change is written to the audit log, which now names additions, removals and renames. |
| Includes 1.0.1 and 1.0.2 | If the server is on an older version, this patch also brings their changes. |

**What it does not change:** the database, the users and passwords, the demands, plans,
sorties, hours, reports and the settings. The patch holds no data and no settings files.
Database tables are unchanged, so no database migration runs.

Users who are signed in stay signed in. The app is off for about 10–30 seconds while it
restarts. Anyone with the app open should reload the page (F5) after the update to see the
new card.

### Tested before release

On a copy of the server with test users and demand lists:

- **Update from 1.0.2, and directly from 1.0.0:** every row of every table and every
  settings file was identical before and after.
- **Rollback, then re-applying the update:** identical each time.
- **In a web browser, as the admin:**
  - added a helipad and a base;
  - removed a helipad: its route time and 12 flight times went with it;
  - a removal was refused for a base still given to user accounts;
  - no errors in the page.
- **New base Gurez:** a BAQ account at Gurez entered demand, the DIV_AQ approved it, and the
  plan flew it from Gurez.
- **Added then removed:** every settings file came back exactly as it was.

---

## 2. Files

| File | What it is |
|---|---|
| `vudaan-patch-1.1.0.tar.gz` | The patch |
| `vudaan-patch-1.1.0.tar.gz.sha256` | Its checksum |
| `PATCH GUIDE 1.1.0.pdf` | This guide |

You do **not** need to apply PATCH 1 or PATCH 2 first.

---

## 3. Applying the patch

Choose a quiet time, when nobody is entering demands.

**Step 1 — Copy the two patch files to the server**, by USB drive or `scp`:

```bash
scp vudaan-patch-1.1.0.tar.gz vudaan-patch-1.1.0.tar.gz.sha256 <user>@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and check the file arrived undamaged:**

```bash
cd /tmp
sha256sum -c vudaan-patch-1.1.0.tar.gz.sha256
```

It must print `vudaan-patch-1.1.0.tar.gz: OK`. If it does not, copy the file again.

**Step 3 — Check the version in use.** It must say `1.0.0`, `1.0.1` or `1.0.2`:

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
sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.1.0.tar.gz
```

It shows the patch notes, then:

1. It takes a backup.
2. It installs 1.1.0 beside the version in use.
3. It restarts the app and checks that it answers.

It ends with **"VAJR UDAAN updated: … -> 1.1.0. Data kept"** and the backup folder.

> If anything goes wrong in this step, `update.sh` goes back to the version you had and the
> data as it was, by itself. You do not need to do anything; see Section 5.

---

## 4. Checking the update

**The version in use** must be `1.1.0`:

```bash
cat /opt/vudaan/current/VERSION
curl -s http://127.0.0.1:8100/api/health
```

The second line must show `"status":"ok"` and `"version":"1.1.0"`. If you changed the port,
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
open **Settings**: the card **Add or remove bases and helipads** is under **Rename bases and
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

```bash
sudo /opt/vudaan/bin/rollback.sh
```

Type **YES** when asked. The app goes back to the previous version, with the database as it
was just before the update. The settings are not touched by the update or by the rollback:
a base or helipad added or removed after the update stays that way.

> Anything entered in the app **after** the update is not carried back. It is not lost: it
> is saved in a backup named `…-before-rollback-from-1.1.0` first.

---

## 6. Quick reference

| Task | Command |
|---|---|
| Apply the patch | `sudo /opt/vudaan/bin/update.sh /tmp/vudaan-patch-1.1.0.tar.gz` |
| Version in use | `cat /opt/vudaan/current/VERSION` |
| Is the app running? | `sudo systemctl status vudaan` |
| Live log | `sudo journalctl -u vudaan -f` |
| Backup by hand | `sudo /opt/vudaan/bin/backup.sh before-something` |
| List backups | `sudo /opt/vudaan/bin/restore.sh` |
| Undo the update | `sudo /opt/vudaan/bin/rollback.sh` |

---

## 7. For the admin: adding and removing bases and helipads

Sign in as **admin** and open **Settings**. Under **Rename bases and helipads** is the card
**Add or remove bases and helipads**: press **Add / remove…** to open it. In both tabs,
**Check** shows what would change, with no change made. **Add** or **Remove** saves, after
asking you to confirm.

### Adding a forward helipad

**Step 1 —** In the **Add** tab, choose **Add a: Forward helipad**, type its **Name** and
choose its **Unit**.

**Step 2 —** Type the round-trip flying hours **From** each base of the unit. Give at least
one; leave a base blank if it does not fly there.

**Step 3 —** Press **Check**, then **Add helipad**.

The helipad can be used in demand at once. The Heptr Management Officer then sets each
helicopter's real flight times to it on the flight times page.

### Adding a base

**Step 1 —** In the **Add** tab, choose **Add a: Base**, type its **Name** and choose its
**Unit**.

**Step 2 —** Tick the helicopters that will also fly from the new base. At least one is
needed.

**Step 3 —** Type the **transit** flying time **To** each of their other bases.

**Step 4 —** Optionally, type the round-trip hours **To** the unit's helipads that will be
flown from the new base.

**Step 5 —** Press **Check**, then **Add base**.

The base joins the unit's flying-hour pool. For a BAQ to enter demand from it, give the
base to that BAQ's account in **Users**.

### Removing a base or helipad

**Step 1 —** In the **Remove** tab, choose the base or helipad.

**Step 2 —** Press **Check**. It lists what is removed with it, for example: *"Also removed
with it: 1 route time(s) in routes.csv; 12 flight time(s) in legs.csv."*

**Step 3 —** Press **Remove**.

A removal is refused, with the reason, in three cases:

- **A user account still has the base.** Change that user's bases in **Users**, or
  deactivate the account, first.
- **It is the only base of its unit.**
- **It is the only base of a helicopter.** Give the helicopter another base first.

If open demand lists still go to a helipad being removed, Check warns about them. The DIV_AQ
then leaves those lines out when choosing the demand for a plan, or the BAQ withdraws the
list and enters it again. Demand lists, plans and sorties already made are kept as they are.

> Every daily backup keeps the settings, so an addition or removal can also be undone from
> a backup.
