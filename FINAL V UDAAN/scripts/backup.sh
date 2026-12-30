#!/usr/bin/env bash
# VAJR UDAAN - back up the data: the database (every user, demand, plan, sortie, hours and
# report figure lives in it) and the settings folder. Safe while the app is running.
#
#   sudo /opt/vudaan/bin/backup.sh [label]        e.g. label: before-update-1.1.0
#
# Each backup is a folder /var/lib/vudaan/backups/<date-time>-<label>/ holding
#   vhot.db  config.tar.gz  VERSION  SHA256SUMS
# Daily backups (label "daily") older than VUDAAN_BACKUP_KEEP_DAYS (default 60) are removed;
# backups with any other label (before updates, by hand) are never removed automatically.
set -euo pipefail
PREFIX=/opt/vudaan
DATA=/var/lib/vudaan
[ -r /etc/vudaan/vudaan.env ] && . /etc/vudaan/vudaan.env
KEEP="${VUDAAN_BACKUP_KEEP_DAYS:-60}"
LABEL="${1:-manual}"
LABEL="$(echo "$LABEL" | tr -c 'A-Za-z0-9._-' '-' | sed 's/-*$//')"

[ "$(id -u)" -eq 0 ] || { echo "run as root: sudo $0" >&2; exit 1; }
[ -e "$DATA/vhot.db" ] || { echo "no database at $DATA/vhot.db" >&2; exit 1; }

DEST="$DATA/backups/$(date +%Y%m%d-%H%M%S)-$LABEL"
mkdir -p "$DEST"
# A consistent copy even while the app writes (SQLite online backup).
"$PREFIX/python/bin/python3" - "$DATA/vhot.db" "$DEST/vhot.db" <<'EOF'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
ok = dst.execute("pragma integrity_check").fetchone()[0]
src.close(); dst.close()
if ok != "ok":
    sys.exit(f"backup integrity check failed: {ok}")
EOF
tar -czf "$DEST/config.tar.gz" -C "$DATA" config
cat "$PREFIX/current/VERSION" > "$DEST/VERSION" 2>/dev/null || echo unknown > "$DEST/VERSION"
( cd "$DEST" && sha256sum vhot.db config.tar.gz VERSION > SHA256SUMS )
chown -R vudaan:vudaan "$DEST"; chmod -R go-rwx "$DEST"

# Remove old daily backups only.
find "$DATA/backups" -mindepth 1 -maxdepth 1 -type d -name '*-daily' -mtime +"$KEEP" -exec rm -rf {} +
echo "$DEST"
