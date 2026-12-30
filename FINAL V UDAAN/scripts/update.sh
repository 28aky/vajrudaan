#!/usr/bin/env bash
# VAJR UDAAN - apply an update (patch) without disturbing the data.
#
#   sudo /opt/vudaan/bin/update.sh vudaan-patch-1.1.0.tar.gz
#
# What it does, in order:
#   1. checks the patch (SHA256SUMS) and that it is newer than the version in use
#   2. BACKS UP the database and settings  (/var/lib/vudaan/backups/<time>-before-update-<ver>)
#   3. installs the new application beside the old one (/opt/vudaan/releases/<ver>);
#      new libraries too, if the patch brings them
#   4. stops the app, migrates the database (adds what the new version needs; users, demands,
#      plans, sorties, hours and reports are kept), switches to the new version, starts the app
#   5. checks the app answers; if anything fails it goes back to the old version and the
#      database as it was before the update, automatically
# The data in /var/lib/vudaan is never replaced; the settings (config/) are never overwritten.
set -euo pipefail
PREFIX=/opt/vudaan
DATA=/var/lib/vudaan
SVC_USER=vudaan
[ -r /etc/vudaan/vudaan.env ] && . /etc/vudaan/vudaan.env
PORT="${VUDAAN_PORT:-8100}"
PY="$PREFIX/python/bin/python3"

say()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || fail "run as root: sudo $0 <patch file>"
PATCH="${1:-}"
[ -n "$PATCH" ] && [ -f "$PATCH" ] || fail "give the patch file: sudo $0 vudaan-patch-X.Y.Z.tar.gz"
[ -L "$PREFIX/current" ] || fail "VAJR UDAAN is not installed here (no $PREFIX/current); use install.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
say "Checking the patch"
tar -xzf "$PATCH" -C "$WORK"
P="$(find "$WORK" -mindepth 1 -maxdepth 1 -type d | head -1)"
[ -f "$P/VERSION" ] && [ -d "$P/app/src/vhot" ] || fail "this is not a VAJR UDAAN patch"
( cd "$P" && sha256sum --quiet -c SHA256SUMS ) || fail "the patch is damaged or changed (SHA256SUMS check failed)"
NEW="$(cat "$P/VERSION")"
OLD="$(cat "$PREFIX/current/VERSION")"
[ "$NEW" != "$OLD" ] || fail "version $NEW is already in use"
if [ "$(printf '%s\n%s\n' "$OLD" "$NEW" | sort -V | tail -1)" != "$NEW" ] && [ "${FORCE:-0}" != 1 ]; then
  fail "the patch ($NEW) is older than the version in use ($OLD). To go back use rollback.sh (or FORCE=1)."
fi
echo "Updating VAJR UDAAN $OLD -> $NEW"
[ -f "$P/PATCH-NOTES.txt" ] && { echo; cat "$P/PATCH-NOTES.txt"; }

say "Backing up the data before the update"
BACKUP="$("$PREFIX/bin/backup.sh" "before-update-$NEW")"
echo "Backup: $BACKUP"

say "Installing version $NEW beside $OLD"
rm -rf "$PREFIX/releases/$NEW"
cp -a "$P/app" "$PREFIX/releases/$NEW"
echo "$NEW" > "$PREFIX/releases/$NEW/VERSION"
"$PY" -m compileall -q "$PREFIX/releases/$NEW/src" "$PREFIX/releases/$NEW/migrations" >/dev/null
if [ -f "$P/runtime/requirements.lock" ] && ! cmp -s "$P/runtime/requirements.lock" "$PREFIX/python/requirements.lock"; then
  [ -d "$P/runtime/wheels" ] || fail "the patch needs new libraries but carries none (runtime/wheels)"
  echo "Installing the new libraries (offline)"
  "$PY" -m pip install --quiet --no-index --no-cache-dir --disable-pip-version-check \
        --find-links "$P/runtime/wheels" -r "$P/runtime/requirements.lock"
  cp "$P/runtime/requirements.lock" "$PREFIX/python/requirements.lock"
fi
chown -R root:root "$PREFIX/releases/$NEW"; chmod -R go-w "$PREFIX/releases/$NEW"

rollback() {
  printf '\n\033[1;31mThe update failed: going back to %s and the data as it was.\033[0m\n' "$OLD" >&2
  systemctl stop vudaan.service 2>/dev/null || true
  ln -sfn "$PREFIX/releases/$OLD" "$PREFIX/current"
  install -o "$SVC_USER" -g "$SVC_USER" -m 0640 "$BACKUP/vhot.db" "$DATA/vhot.db"
  rm -f "$DATA/vhot.db-wal" "$DATA/vhot.db-shm"
  systemctl start vudaan.service 2>/dev/null || true
  fail "update to $NEW not applied; still on $OLD. Backup kept: $BACKUP. See: journalctl -u vudaan -n 80"
}

say "Stopping the app, migrating the database, switching to $NEW"
systemctl stop vudaan.service 2>/dev/null || true
( cd "$PREFIX/releases/$NEW" && runuser -u "$SVC_USER" -- env \
    VHOT_DB_URL="sqlite:///$DATA/vhot.db" PYTHONPATH="$PREFIX/releases/$NEW/src" \
    "$PY" -m alembic upgrade head ) || rollback
ln -sfn "$PREFIX/releases/$NEW" "$PREFIX/current"
systemctl start vudaan.service || rollback

say "Checking the app answers"
ok=0
for _ in $(seq 1 30); do
  if "$PY" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$PORT/api/health', timeout=2)" 2>/dev/null; then ok=1; break; fi
  sleep 1
done
[ "$ok" = 1 ] || rollback

# Only now, with the new version running, replace the scripts in $PREFIX/bin (a failed
# update goes back with the old scripts still in place).
if [ -d "$P/scripts" ]; then install -m 0755 "$P"/scripts/*.sh "$PREFIX/bin/"; fi

# Keep the last 3 versions (for rollback.sh); older ones are removed.
ls -1 "$PREFIX/releases" | sort -V | head -n -3 | while read -r v; do
  [ "$PREFIX/releases/$v" != "$(readlink -f "$PREFIX/current")" ] && rm -rf "$PREFIX/releases/${v:?}"
done

cat <<EOF

  VAJR UDAAN updated: $OLD -> $NEW. Data kept; backup taken before the update:
    $BACKUP
  To undo this update:  sudo $PREFIX/bin/rollback.sh
EOF
