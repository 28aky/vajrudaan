#!/usr/bin/env bash
# VAJR UDAAN - first installation on Ubuntu 24.04 LTS (x86-64). Works fully offline.
#
#   sudo ./install.sh
#
# Installs:
#   /opt/vudaan/python          its own Python 3.14 with every library (no internet, no apt needed)
#   /opt/vudaan/releases/<ver>  the application; /opt/vudaan/current points at the one in use
#   /opt/vudaan/bin             update.sh, backup.sh, restore.sh, rollback.sh
#   /var/lib/vudaan             THE DATA: database (vhot.db), settings (config/), backups/
#   /etc/vudaan/vudaan.env      port and paths
#   systemd: vudaan.service (the web app), vudaan-backup.timer (daily backup at 02:00)
#
# It refuses to run if VAJR UDAAN data already exists: updates are applied with update.sh,
# which never touches the data except through database migrations, after a backup.
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
PREFIX=/opt/vudaan
DATA=/var/lib/vudaan
ETC=/etc/vudaan
SVC_USER=vudaan
PORT="${PORT:-8100}"

say()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || fail "run as root: sudo ./install.sh"
[ "$(uname -m)" = "x86_64" ] || fail "this package is for x86-64 (AMD64) servers; this one is $(uname -m)"
grep -q 'VERSION_ID="24.04"' /etc/os-release 2>/dev/null || echo "Note: built and tested for Ubuntu 24.04 LTS; continuing on $(. /etc/os-release; echo "$PRETTY_NAME")."
VERSION="$(cat "$HERE/VERSION")"

if [ -e "$DATA/vhot.db" ]; then
  fail "VAJR UDAAN data already exists in $DATA. Nothing was changed.
       To update an existing installation use:  sudo $PREFIX/bin/update.sh <patch file>
       (install.sh never overwrites existing data)"
fi

say "Checking the package files"
( cd "$HERE" && sha256sum --quiet -c SHA256SUMS ) || fail "package files are damaged or changed (SHA256SUMS check failed)"

say "Creating the service account '$SVC_USER'"
if ! id "$SVC_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$DATA" --no-create-home --shell /usr/sbin/nologin "$SVC_USER"
fi

say "Installing Python 3.14 and the libraries (offline)"
mkdir -p "$PREFIX"
rm -rf "$PREFIX/python"
tar -xzf "$HERE"/runtime/cpython-*-x86_64-unknown-linux-gnu-install_only.tar.gz -C "$PREFIX"
PY="$PREFIX/python/bin/python3"
"$PY" -m pip install --quiet --no-index --no-cache-dir --disable-pip-version-check \
      --find-links "$HERE/runtime/wheels" -r "$HERE/runtime/requirements.lock"
cp "$HERE/runtime/requirements.lock" "$PREFIX/python/requirements.lock"

say "Installing VAJR UDAAN $VERSION"
mkdir -p "$PREFIX/releases"
rm -rf "$PREFIX/releases/$VERSION"
cp -a "$HERE/app" "$PREFIX/releases/$VERSION"
echo "$VERSION" > "$PREFIX/releases/$VERSION/VERSION"
"$PY" -m compileall -q "$PREFIX/releases/$VERSION/src" "$PREFIX/releases/$VERSION/migrations" >/dev/null
ln -sfn "$PREFIX/releases/$VERSION" "$PREFIX/current"
mkdir -p "$PREFIX/bin"
install -m 0755 "$HERE"/scripts/*.sh "$PREFIX/bin/"
chown -R root:root "$PREFIX"
chmod -R go-w "$PREFIX"

say "Putting the data in $DATA (users kept, demands cleared)"
mkdir -p "$DATA/backups"
cp "$HERE/initial-data/vhot.db" "$DATA/vhot.db"
cp -a "$HERE/initial-data/config" "$DATA/config"
chown -R "$SVC_USER:$SVC_USER" "$DATA"
chmod 750 "$DATA"
chmod 640 "$DATA/vhot.db"

say "Writing settings $ETC/vudaan.env"
mkdir -p "$ETC"
if [ ! -e "$ETC/vudaan.env" ]; then
  sed "s/^VUDAAN_PORT=.*/VUDAAN_PORT=$PORT/" "$HERE/systemd/vudaan.env" > "$ETC/vudaan.env"
fi
chmod 644 "$ETC/vudaan.env"

say "Bringing the database to the current version"
( cd "$PREFIX/current" && runuser -u "$SVC_USER" -- env \
    VHOT_DB_URL="sqlite:///$DATA/vhot.db" PYTHONPATH="$PREFIX/current/src" \
    "$PY" -m alembic upgrade head )

if [ -d /run/systemd/system ]; then
  say "Starting the service"
  install -m 0644 "$HERE"/systemd/vudaan.service "$HERE"/systemd/vudaan-backup.service \
                  "$HERE"/systemd/vudaan-backup.timer /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable --now vudaan.service
  systemctl enable --now vudaan-backup.timer
  for _ in $(seq 1 30); do
    "$PY" -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:$PORT/api/health', timeout=2)" 2>/dev/null && break
    sleep 1
  done
  "$PY" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$PORT/api/health', timeout=3)" \
    || fail "the service did not answer; see: journalctl -u vudaan -n 50"
else
  echo "systemd is not running here: the service was not started (start it by hand, see the guide)."
fi

say "First backup"
"$PREFIX/bin/backup.sh" after-install >/dev/null && echo "Saved in $DATA/backups"

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
cat <<EOF

  VAJR UDAAN $VERSION is installed and running.

    Open:      http://${IP:-<server-IP>}:$PORT     (on this server: http://localhost:$PORT)
    Users:     every existing user signs in with the same user name and password as before.
    Service:   sudo systemctl status|restart|stop vudaan
    Logs:      sudo journalctl -u vudaan -f
    Data:      $DATA   (database, settings, backups - keep this folder safe)
    Backups:   daily at 02:00 to $DATA/backups; by hand: sudo $PREFIX/bin/backup.sh
    Updates:   sudo $PREFIX/bin/update.sh <vudaan-patch-X.Y.Z.tar.gz>

  If a firewall is on, open the port:  sudo ufw allow $PORT/tcp
EOF
