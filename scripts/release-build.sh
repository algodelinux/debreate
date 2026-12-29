#!/bin/bash
set -euo pipefail

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  printf 'Uso: %s [ref]\n' "$0"
  printf 'Construye los paquetes Debian y portable de DEBREATE_VERSION.\n'
  printf 'Ref predeterminada: %s\n' "${DEBREATE_REF:-origin/master}"
  exit 0
fi

if [[ $# -gt 1 ]]; then
  printf 'Uso: %s [ref]\n' "$0" >&2
  exit 2
fi

VERSION=${DEBREATE_VERSION:?Define DEBREATE_VERSION}
REF=${1:-${DEBREATE_REF:-origin/master}}
if [[ ! "$VERSION" =~ ^[0-9]+(\.[0-9]+)*(-[0-9]+)?$ ]]; then
  printf 'Versión no válida: %s\n' "$VERSION" >&2
  exit 2
fi

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd -- "$SCRIPT_DIR/.." && pwd)
for TOOL in git tar python3 debuild dpkg-buildpackage; do
  command -v "$TOOL" >/dev/null 2>&1 || {
    printf 'Falta la herramienta requerida: %s\n' "$TOOL" >&2
    exit 1
  }
done

COMMIT=$(git -C "$ROOT" rev-parse --verify --end-of-options "${REF}^{commit}")
OUT="$ROOT/build-$VERSION"
WORK="$OUT/src"
rm -rf "$OUT"
mkdir -p "$WORK" "$OUT/dist"
git -C "$ROOT" archive "$COMMIT" | tar -x -C "$WORK"
cd "$WORK"

debuild -S -us -uc
python3 build.py -t test
python3 build.py -t dist-bin
cp -a "$WORK/build/dist/." "$OUT/dist/"
debuild -b -us -uc
find "$OUT" -maxdepth 1 -type f -name "debreate_${VERSION}*" \
  -exec cp -a {} "$OUT/dist/" \;

for ARTIFACT in \
  "debreate_${VERSION}_all.deb" \
  "debreate_${VERSION}.dsc" \
  "debreate_${VERSION}.tar.xz" \
  "debreate_${VERSION}_portable.zip"; do
  if [[ ! -f "$OUT/dist/$ARTIFACT" ]]; then
    printf 'No se generó el artefacto esperado: %s\n' "$ARTIFACT" >&2
    exit 1
  fi
done

printf 'OK: artefactos en %s\n' "$OUT/dist"
