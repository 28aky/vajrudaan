# VAJR UDAAN — Installation Guide

**Version 1.0.0** · Heli sortie planner · for Ubuntu 24.04 LTS (64-bit, x86-64 / AMD EPYC)

This folder installs VAJR UDAAN on the internal server. Everything it needs is in this folder,
including its own Python and all its libraries. The server needs **no internet** and **no
extra Ubuntu packages**.

---

## 1. What is in this folder

| Item | What it is |
|---|---|
| `INSTALLATION GUIDE.pdf` / `.md` | This guide |
| `USER MANUAL.pdf` | How to use the app, role by role (BAQ, DIV_AQ, Heptr Management Officer, Admin) |
| `ABOUT VAJR UDAAN.pdf` | What VAJR UDAAN is, what it does and how it works |
| `docs-src/` | The editable text of the User Manual and About documents |
| `install.sh` | First installation (run once) |
| `VERSION` | The version in this folder (1.0.0) |
| `app/` | The application: program code, database migrations, web pages |
| `runtime/` | Python 3.14 for Linux x86-64 and every library, offline |
| `initial-data/` | The starting data: `vhot.db` (users kept, demands cleared) and `config/` (bases, helipads, helicopters, routes, flight times, hours) |
| `scripts/` | `update.sh`, `backup.sh`, `restore.sh`, `rollback.sh`, `user.sh` (installed to `/opt/vudaan/bin`) |
| `systemd/` | The service, the daily backup timer and the settings file |
| `tools/make-patch.sh` | For the developer: builds future updates (patches) |
| `SHA256SUMS` | Checksums; the installer checks every file against them |

### What the starting data holds

- **All users and their passwords**, unchanged. Everyone signs in exactly as before:
  `admin`, `div_aq`, `baq_53`, `baq_104`, `baq_109`, `baq_268`, `heptr_manager_zc`,
  `heptr_manager_b`.
- **No demands.** Every demand list was deleted, so the app opens fresh for every user. There
  were no plans or sorties.
- **Everything else is kept:**
  - the settings: bases, helipads, helicopters, routes, flight times and season dates;
  - the DIV_AQ's split of the season hours among the BAQs;
  - the Heptr Management reports and the no-flying day already set;
  - the audit history.
- Sign-in sessions were cleared, so everyone signs in once on the new server.

---

## 2. Server requirements

| | Needed | Your server |
|---|---|---|
| Processor | 64-bit x86 (AMD64) | AMD EPYC 7252 ✔ |
| Operating system | Ubuntu 24.04 LTS | Ubuntu 24.04.4 LTS ✔ |
| Memory | 2 GB free (4 GB or more recommended) | |
| Disk | 1 GB for the program, plus space for backups | |
| Network | One TCP port reachable by the users (default **8100**) | |
| Access | An account with `sudo` | |

---

## 3. Installation (about 2 minutes)

**Step 1 — Copy this folder to the server.** Use a USB drive or `scp`, for example:

```bash
scp -r "FINAL V UDAAN" admin@<server-IP>:/tmp/
```

**Step 2 — Sign in to the server and run the installer.**

```bash
cd "/tmp/FINAL V UDAAN"
sudo ./install.sh
```

To use a port other than 8100: `sudo PORT=8200 ./install.sh`.

The installer does the following, in order:

1. Checks every file against `SHA256SUMS`.
2. Creates the service account `vudaan`.
3. Installs Python and the libraries, offline.
4. Installs the app in `/opt/vudaan`.
5. Puts the data in `/var/lib/vudaan`.
6. Starts the app as a service, and starts it again on every reboot.
7. Turns on the daily backup.
8. Takes a first backup.

It ends with the address to open. The installer **refuses to run** if VAJR UDAAN data already
exists, so it can never overwrite a running installation.

**Step 3 — Open the port in the firewall**, if the firewall is on:

```bash
sudo ufw status            # "Status: active"? then:
sudo ufw allow 8100/tcp
```

**Step 4 — Open the app** from any computer on the network:

```
http://<server-IP>:8100
```

Sign in with an existing user name and password. If you see the sign-in page and can sign
in, the installation is complete.

---

## 4. Where everything lives

| Path | Contents | Changed by updates? |
|---|---|---|
| `/var/lib/vudaan/vhot.db` | **The database:** users, demands, plans, sorties, hours, Heptr reports, audit. Reports are produced from it. | Only by database *migrations*, which keep every record, after a backup |
| `/var/lib/vudaan/config/` | **The settings** edited in the app | **Never** |
| `/var/lib/vudaan/backups/` | Backups | Never (daily backups older than 60 days are removed) |
| `/etc/vudaan/vudaan.env` | Port and paths | Never |
| `/opt/vudaan/current` | The app version in use (a link to `/opt/vudaan/releases/<version>`) | Yes: each update adds a new version beside the old one |
| `/opt/vudaan/python` | Python and libraries | Only when an update brings new libraries |
| `/opt/vudaan/bin` | `update.sh`, `backup.sh`, `restore.sh`, `rollback.sh`, `user.sh` | Yes |

**The program and the data are kept apart.** Updates replace only the program in
`/opt/vudaan`. The data in `/var/lib/vudaan` stays where it is.

---

## 5. Everyday operation

```bash
sudo systemctl status vudaan        # is it running?
sudo systemctl restart vudaan       # restart (e.g. after changing /etc/vudaan/vudaan.env)
sudo systemctl stop vudaan          # stop
sudo journalctl -u vudaan -f        # live log (Ctrl+C to leave)
cat /opt/vudaan/current/VERSION     # version in use
```

### Users and passwords

Users are managed in the app by the **admin** account (Users tab).

From the server console:

```bash
sudo /opt/vudaan/bin/user.sh list                     # every user, role and base
sudo /opt/vudaan/bin/user.sh reset-password admin     # if the admin password is lost
```

`reset-password` asks for a temporary password. The user must choose their own at the next
sign-in.

### Changing the port

1. Edit `VUDAAN_PORT` in `/etc/vudaan/vudaan.env`.
2. Restart: `sudo systemctl restart vudaan`.
3. Open the new port in the firewall.

---

## 6. Backups

- **Automatic:** every day at 02:00 (`vudaan-backup.timer`). If the server was off at 02:00,
  the backup runs at the next start.
- **By hand**, before any big change:

  ```bash
  sudo /opt/vudaan/bin/backup.sh before-season-start
  ```

- **Before every update**, taken automatically by `update.sh`.

Each backup is a folder `/var/lib/vudaan/backups/<date-time>-<label>/` holding:

- `vhot.db`: the whole database. It is copied safely while the app runs, then checked.
- `config.tar.gz`: the settings.
- `VERSION`: the app version at the time.
- `SHA256SUMS`: checksums for the files above.

Daily backups are kept for 60 days. Backups taken by hand, or before an update, are never
removed automatically. Change the number of days with `VUDAAN_BACKUP_KEEP_DAYS` in
`/etc/vudaan/vudaan.env`.

**Keep a copy off the server.** Copy `/var/lib/vudaan/backups` to another machine or medium
regularly, for example weekly:

```bash
sudo rsync -a /var/lib/vudaan/backups/ /mnt/backup-disk/vudaan/
```

### Restoring a backup

```bash
sudo /opt/vudaan/bin/restore.sh                     # lists the backups
sudo /opt/vudaan/bin/restore.sh /var/lib/vudaan/backups/<folder>
```

`restore.sh` asks you to type **YES**. Before restoring, it backs up the data as it is now,
so a restore can itself be undone. A backup made with an older version is brought up to the
version in use automatically.

---

## 7. Updates (patches)

Future changes arrive as one file, `vudaan-patch-X.Y.Z.tar.gz`. Copy it to the server and run:

```bash
sudo /opt/vudaan/bin/update.sh vudaan-patch-1.1.0.tar.gz
```

`update.sh` does the following, in order:

1. **Checks the patch.** The checksums must match, and the patch must be newer than the
   version in use.
2. **Backs up** the database and settings (`…-before-update-1.1.0`).
3. **Installs the new version beside the old one.** The old version stays in
   `/opt/vudaan/releases`.
4. **Migrates the database.** Database changes are applied as migrations that only add or
   adjust. Users, demands, plans, sorties, hours and reports are all kept. The settings
   folder is never overwritten.
5. **Switches over, starts the app and checks it answers.**
6. **Goes back automatically if anything fails.** If step 4 or 5 fails, the old version
   and the database as it was are put back automatically, and the app keeps running on the
   old version.

**Undoing an update** that installed but is not wanted:

```bash
sudo /opt/vudaan/bin/rollback.sh
```

This goes back to the previous version and to the data as it was just before that update.
Anything entered after the update is saved in a backup first, and is not carried back.

The last 3 versions are kept for rollback.

### For the developer: making a patch

On the development machine, inside the source folder:

1. Make the change. A change to the database tables must come as a new **Alembic
   migration** in `migrations/versions/`. Never ship a new database file.
2. Build the web app (`cd web && npm run build`) and run the tests.
3. Build the patch:

   ```bash
   "FINAL V UDAAN/tools/make-patch.sh" 1.1.0 "Short note of what changed"
   ```

   If the libraries changed (`runtime/requirements.lock` and `runtime/wheels`), add
   `--with-libraries`.
4. Hand over `FINAL V UDAAN/patches/vudaan-patch-1.1.0.tar.gz` and its `.sha256` file.

A patch never contains data or settings, so applying it cannot overwrite them.

---

## 8. HTTPS (optional)

The app serves plain HTTP on the internal network. For HTTPS:

1. Put a TLS reverse proxy in front of it, such as nginx with the unit's certificate,
   forwarding to `http://127.0.0.1:8100`.
2. Set `VUDAAN_HOST=127.0.0.1` and `VHOT_SECURE_COOKIE=1` in `/etc/vudaan/vudaan.env`.
3. Restart: `sudo systemctl restart vudaan`.

---

## 9. Troubleshooting

| Problem | Check |
|---|---|
| The page does not open from other computers | `sudo systemctl status vudaan`; firewall: `sudo ufw allow 8100/tcp`; correct IP: `hostname -I` |
| The service does not start | `sudo journalctl -u vudaan -n 80` |
| "Port already in use" | Another program uses 8100: change `VUDAAN_PORT` (Section 5) |
| A user cannot sign in | The admin resets the password in the Users tab |
| The admin cannot sign in | Reset it on the server (Section 5) |
| An update failed | Nothing to do: `update.sh` already went back. Send the output and `journalctl -u vudaan -n 80` to the developer |
| Data entered wrongly / lost | Restore a backup (Section 6) |

---

## 10. Removing VAJR UDAAN

**Back up first** and copy `/var/lib/vudaan` somewhere safe. Then:

```bash
sudo systemctl disable --now vudaan.service vudaan-backup.timer
sudo rm -f /etc/systemd/system/vudaan*.service /etc/systemd/system/vudaan-backup.timer
sudo systemctl daemon-reload
sudo rm -rf /opt/vudaan /etc/vudaan
# The data, only if it is really no longer needed:  sudo rm -rf /var/lib/vudaan
sudo userdel vudaan
```

---

© Developed by Maj Abhishek Biswas & Lt Ankit Kumar — 28 IDSR
