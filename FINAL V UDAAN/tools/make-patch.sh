#!/usr/bin/env bash
# VAJR UDAAN - build an update (patch) on the DEVELOPMENT machine, to be applied on the
# server with update.sh. Run it from anywhere:
#
#   "FINAL V UDAAN/tools/make-patch.sh" 1.1.0 "What changed, one line per item"
#   "FINAL V UDAAN/tools/make-patch.sh" 1.1.0 "..." --with-libraries    (the libraries changed)
#
# Before running it: build the web app (cd web && npm run build) and run the tests.
# The patch holds the application code, the database migrations and the scripts - never any
# data or settings. Database changes MUST come as Alembic migrations (migrations/versions/),
# so update.sh can bring the server's database forward without losing anything.
#
# Output: "FINAL V UDAAN/patches/vudaan-patch-<version>.tar.gz"
# (--app-only <dir>: only assemble the application into <dir>; used to build the full package)
set -euo pipefail
TOOLS="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
PKG="$(dirname "$TOOLS")"                  # "FINAL V UDAAN"
SRC="${VUDAAN_SRC:-$(dirname "$PKG")}"     # the source tree (the folder holding FINAL V UDAAN)

assemble_app() {   # $1 = destination app folder
  local D="$1"
  [ -f "$SRC/web/dist/index.html" ] || { echo "build the web app first: cd web && npm run build" >&2; exit 1; }
  rm -rf "$D"; mkdir -p "$D/web" "$D/samples"
  cp -a "$SRC/src" "$D/src"
  cp -a "$SRC/migrations" "$D/migrations"
  cp -a "$SRC/web/dist" "$D/web/dist"
  cp "$SRC/alembic.ini" "$SRC/pyproject.toml" "$D/"
  cp "$SRC"/data/sample_demand*.csv "$D/samples/" 2>/dev/null || true
  [ -f "$SRC/docs/data_formats.md" ] && cp "$SRC/docs/data_formats.md" "$D/"
  find "$D" -name '__pycache__' -type d -prune -exec rm -rf {} +
  find "$D" -name '*.egg-info' -type d -prune -exec rm -rf {} +
  find "$D" -name '*.pyc' -delete
}

if [ "${1:-}" = "--app-only" ]; then assemble_app "$2"; exit 0; fi

VERSION="${1:?give the new version, e.g. 1.1.0}"
NOTES="${2:-}"
WITH_LIBS=0; [ "${3:-}" = "--with-libraries" ] && WITH_LIBS=1
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "version must look like 1.1.0" >&2; exit 1; }

OUT="$PKG/patches"; mkdir -p "$OUT"
STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT
P="$STAGE/vudaan-patch-$VERSION"; mkdir -p "$P/runtime"
assemble_app "$P/app"
echo "$VERSION" > "$P/VERSION"
cp -a "$PKG/scripts" "$P/scripts"
cp "$PKG/runtime/requirements.lock" "$P/runtime/requirements.lock"
if [ "$WITH_LIBS" = 1 ]; then cp -a "$PKG/runtime/wheels" "$P/runtime/wheels"; fi
{
  echo "VAJR UDAAN $VERSION ($(date +%Y-%m-%d))"
  [ -n "$NOTES" ] && printf '%s\n' "$NOTES" | sed 's/^/  - /'
} > "$P/PATCH-NOTES.txt"
( cd "$P" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS )
tar -czf "$OUT/vudaan-patch-$VERSION.tar.gz" -C "$STAGE" "vudaan-patch-$VERSION"
( cd "$OUT" && sha256sum "vudaan-patch-$VERSION.tar.gz" > "vudaan-patch-$VERSION.tar.gz.sha256" )
echo "Patch: $OUT/vudaan-patch-$VERSION.tar.gz"
echo "Apply on the server: sudo /opt/vudaan/bin/update.sh vudaan-patch-$VERSION.tar.gz"
