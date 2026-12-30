#!/usr/bin/env bash
# VAJR UDAAN - undo the last update: go back to the previous version and the database as it
# was just before that update (from the "before-update" backup).
#
#   sudo /opt/vudaan/bin/rollback.sh
#
# Anything entered in the app AFTER the update is lost by going back (a backup of the data
# as it is now is taken first, so nothing is lost for good).
set -euo pipefail
PREFIX=/opt/vudaan
DATA=/var/lib/vudaan
SVC_USER=vudaan
[ "$(id -u)" -eq 0 ] || { echo "run as root: sudo $0" >&2; exit 1; }

CUR="$(cat "$PREFIX/current/VERSION")"
# the newest kept version older than the one in use
PREV="$(ls -1 "$PREFIX/releases" | sort -V | awk -v c="$CUR" '$0 == c { exit } { p = $0 } END { print p }')"
[ -n "$PREV" ] || { echo "no earlier version is kept in $PREFIX/releases" >&2; exit 1; }
BACKUP="$(ls -1d "$DATA"/backups/*-before-update-"$CUR" 2>/dev/null | sort | tail -1)"
[ -n "$BACKUP" ] || { echo "no backup taken before the update to $CUR was found" >&2; exit 1; }

echo "Going back: $CUR -> $PREV, with the data as it was before the update ($BACKUP)."
read -r -p "Type YES to go on: " a
[ "$a" = "YES" ] || { echo "Nothing changed."; exit 0; }

NOW="$("$PREFIX/bin/backup.sh" "before-rollback-from-$CUR")"
echo "The data as it is now was saved in $NOW"
systemctl stop vudaan.service
install -o "$SVC_USER" -g "$SVC_USER" -m 0640 "$BACKUP/vhot.db" "$DATA/vhot.db"
rm -f "$DATA/vhot.db-wal" "$DATA/vhot.db-shm"
ln -sfn "$PREFIX/releases/$PREV" "$PREFIX/current"
systemctl start vudaan.service
echo "Back on VAJR UDAAN $PREV."
