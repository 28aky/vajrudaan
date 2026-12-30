#!/usr/bin/env bash
# VAJR UDAAN - restore the data (database and settings) from a backup.
#
#   sudo /opt/vudaan/bin/restore.sh                       lists the backups
#   sudo /opt/vudaan/bin/restore.sh /var/lib/vudaan/backups/<folder>
#
# The data as it is now is backed up first ("before-restore"), so a restore can be undone.
set -euo pipefail
PREFIX=/opt/vudaan
DATA=/var/lib/vudaan
SVC_USER=vudaan
[ "$(id -u)" -eq 0 ] || { echo "run as root: sudo $0 <backup folder>" >&2; exit 1; }

if [ $# -eq 0 ]; then
  echo "Backups (newest last):"; ls -1d "$DATA"/backups/*/ 2>/dev/null | sed 's#/$##'
  echo; echo "Restore one with: sudo $0 <backup folder>"; exit 0
fi
B="${1%/}"
[ -f "$B/vhot.db" ] && [ -f "$B/config.tar.gz" ] || { echo "$B is not a VAJR UDAAN backup" >&2; exit 1; }
( cd "$B" && sha256sum --quiet -c SHA256SUMS ) || { echo "the backup is damaged (SHA256SUMS)" >&2; exit 1; }
echo "Restore the data from $B (made with version $(cat "$B/VERSION"); in use: $(cat "$PREFIX/current/VERSION"))?"
echo "Everything entered after that backup will be replaced by it."
read -r -p "Type YES to go on: " a
[ "$a" = "YES" ] || { echo "Nothing changed."; exit 0; }

NOW="$("$PREFIX/bin/backup.sh" before-restore)"
echo "The data as it is now was saved in $NOW"
systemctl stop vudaan.service
install -o "$SVC_USER" -g "$SVC_USER" -m 0640 "$B/vhot.db" "$DATA/vhot.db"
rm -f "$DATA/vhot.db-wal" "$DATA/vhot.db-shm"
rm -rf "$DATA/config.restoring" && mkdir "$DATA/config.restoring"
tar -xzf "$B/config.tar.gz" -C "$DATA/config.restoring"
rm -rf "$DATA/config" && mv "$DATA/config.restoring/config" "$DATA/config" && rmdir "$DATA/config.restoring"
chown -R "$SVC_USER:$SVC_USER" "$DATA/config"
# a backup from an older version is brought up to the version in use
( cd "$PREFIX/current" && runuser -u "$SVC_USER" -- env VHOT_DB_URL="sqlite:///$DATA/vhot.db" \
    PYTHONPATH="$PREFIX/current/src" "$PREFIX/python/bin/python3" -m alembic upgrade head )
systemctl start vudaan.service
echo "Restored from $B."
