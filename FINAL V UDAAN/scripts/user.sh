#!/usr/bin/env bash
# VAJR UDAAN - user accounts from the server console (normally the admin manages users in
# the app's Users tab). Mainly to rescue a locked-out admin.
#
#   sudo /opt/vudaan/bin/user.sh list
#   sudo /opt/vudaan/bin/user.sh reset-password admin     (asks for a temporary password;
#                                                          it must be changed at next sign-in)
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run as root: sudo $0 $*" >&2; exit 1; }
[ $# -ge 1 ] || { sed -n '2,8p' "$0"; exit 1; }
[ -r /etc/vudaan/vudaan.env ] && . /etc/vudaan/vudaan.env
cd /opt/vudaan/current
exec runuser -u vudaan -- env VHOT_DB_URL="${VHOT_DB_URL:-sqlite:////var/lib/vudaan/vhot.db}" \
     PYTHONPATH=/opt/vudaan/current/src /opt/vudaan/python/bin/python3 -m vhot.cli \
     user --config "${VUDAAN_CONFIG:-/var/lib/vudaan/config}" "$@"
