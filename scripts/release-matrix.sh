#!/bin/bash
set -euo pipefail

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  printf 'Uso: %s <serie> [ref]\n' "$0"
  printf 'Genera fuentes y binarios con el sufijo de la serie, sin firmar ni subir.\n'
  exit 0
fi

if [[ $# -lt 1 || $# -gt 2 ]]; then
  printf 'Uso: %s <serie> [ref]\n' "$0" >&2
  exit 2
fi

VERSION=${DEBREATE_VERSION:?Define DEBREATE_VERSION}
SERIE=$1
REF=${2:-HEAD}
if [[ ! "$VERSION" =~ ^[0-9]+(\.[0-9]+)*(-[0-9]+)?$ ]]; then
  printf 'Versión no válida: %s\n' "$VERSION" >&2
  exit 2
fi
if [[ ! "$SERIE" =~ ^[a-z][a-z0-9+-]*$ ]]; then
  printf 'Serie no válida: %s\n' "$SERIE" >&2
  exit 2
fi

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd -- "$SCRIPT_DIR/.." && pwd)
for TOOL in git tar python3 dpkg-buildpackage dpkg-architecture dpkg-deb; do
  command -v "$TOOL" >/dev/null 2>&1 || {
    printf 'Falta la herramienta requerida: %s\n' "$TOOL" >&2
    exit 1
  }
done

COMMIT=$(git -C "$ROOT" rev-parse --verify --end-of-options "${REF}^{commit}")
WORK="$ROOT/ppa-$VERSION/$SERIE"
DIST="$ROOT/build/dist"
ARCH=$(dpkg-architecture -qDEB_BUILD_ARCH)
rm -rf "$WORK"
mkdir -p "$WORK" "$DIST"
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
dpkg-buildpackage -b -us -uc

for artifact in ../debreate_${VERSION}~${SERIE}*; do
  [[ -f "$artifact" ]] || continue
  case "$artifact" in
    *.dsc|*.tar.xz|*.deb|*.buildinfo|*.changes)
      cp -a "$artifact" "$DIST/"
      ;;
  esac
done

expected=(
  "debreate_${VERSION}~${SERIE}.dsc"
  "debreate_${VERSION}~${SERIE}.tar.xz"
  "debreate_${VERSION}~${SERIE}_source.buildinfo"
  "debreate_${VERSION}~${SERIE}_source.changes"
  "debreate_${VERSION}~${SERIE}_all.deb"
  "debreate_${VERSION}~${SERIE}_${ARCH}.buildinfo"
  "debreate_${VERSION}~${SERIE}_${ARCH}.changes"
)
for name in "${expected[@]}"; do
  if [[ ! -s "$DIST/$name" ]]; then
    printf 'No se generó el artefacto esperado: %s\n' "$name" >&2
    exit 1
  fi
done

binary="$DIST/debreate_${VERSION}~${SERIE}_all.deb"
actual_version=$(dpkg-deb -f "$binary" Version)
if [[ "$actual_version" != "${VERSION}~${SERIE}" ]]; then
  printf 'Versión incorrecta en %s: %s\n' "$binary" "$actual_version" >&2
  exit 1
fi

printf 'Artefactos para %s~%s:\n' "$VERSION" "$SERIE"
find "$DIST" -maxdepth 1 -type f -name "debreate_${VERSION}~${SERIE}*" -printf '%f\n' | sort
