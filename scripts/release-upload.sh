#!/bin/bash
set -euo pipefail

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  printf 'Uso: %s <serie> [ref]\n' "$0"
  printf 'DEBREATE_DRY_RUN=1 genera el fuente sin firmar ni subir.\n'
  exit 0
fi

if [[ $# -lt 1 || $# -gt 2 ]]; then
  printf 'Uso: %s <serie> [ref]\n' "$0" >&2
  exit 2
fi

VERSION=${DEBREATE_VERSION:?Define DEBREATE_VERSION}
SERIE=$1
REF=${2:-${DEBREATE_REF:-origin/master}}
PPA=${DEBREATE_PPA:-ppa:algodelinux/ppa}
if [[ ! "$VERSION" =~ ^[0-9]+(\.[0-9]+)*(-[0-9]+)?$ ]]; then
  printf 'Versión no válida: %s\n' "$VERSION" >&2
  exit 2
fi
if [[ ! "$SERIE" =~ ^[a-z][a-z0-9+-]*$ ]]; then
  printf 'Serie no válida: %s\n' "$SERIE" >&2
  exit 2
fi
if [[ "$PPA" != ppa:* ]]; then
  printf 'Destino PPA no válido: %s\n' "$PPA" >&2
  exit 2
fi

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd -- "$SCRIPT_DIR/.." && pwd)
for TOOL in git tar python3 dpkg-buildpackage; do
  command -v "$TOOL" >/dev/null 2>&1 || {
    printf 'Falta la herramienta requerida: %s\n' "$TOOL" >&2
    exit 1
  }
done

COMMIT=$(git -C "$ROOT" rev-parse --verify --end-of-options "${REF}^{commit}")
WORK="$ROOT/ppa-$VERSION/$SERIE"
rm -rf "$WORK"
mkdir -p "$WORK"
git -C "$ROOT" archive "$COMMIT" | tar -x -C "$WORK"
cd "$WORK"

python3 - "$VERSION" "$SERIE" <<'PY'
from pathlib import Path
import sys

version, series = sys.argv[1:]
path = Path("debian/changelog")
lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
previous = "debreate ({}) unstable; urgency=medium".format(version)
target = "debreate ({}~{}) {}; urgency=medium".format(version, series, series)
if not lines or lines[0].strip() != previous:
  raise SystemExit("La primera entrada no corresponde a {} unstable".format(version))
lines[0] = lines[0].replace(previous, target, 1)
path.write_text("".join(lines), encoding="utf-8")
PY

dpkg-buildpackage -S -us -uc
CHANGES="../debreate_${VERSION}~${SERIE}_source.changes"
if [[ ! -f "$CHANGES" ]]; then
  printf 'No se generó %s\n' "$CHANGES" >&2
  exit 1
fi

if [[ "${DEBREATE_DRY_RUN:-0}" == "1" ]]; then
  printf 'OK: dry-run completado; no se ha firmado ni subido %s\n' "$CHANGES"
  exit 0
fi

if [[ "${DEBREATE_CONFIRM_UPLOAD:-}" != "YES" ]]; then
  printf 'Subida cancelada: define DEBREATE_CONFIRM_UPLOAD=YES para publicar.\n' >&2
  exit 2
fi
KEY=${DEBREATE_GPG_KEY:?Define DEBREATE_GPG_KEY para firmar la subida}
for TOOL in debsign dput; do
  command -v "$TOOL" >/dev/null 2>&1 || {
    printf 'Falta la herramienta requerida: %s\n' "$TOOL" >&2
    exit 1
  }
done

debsign -k "$KEY" "$CHANGES"
dput "$PPA" "$CHANGES"
printf 'OK: %s~%s subido a %s\n' "$VERSION" "$SERIE" "$PPA"
