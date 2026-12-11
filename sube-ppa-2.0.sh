#!/bin/bash
set -e
# Sube debreate 2.0~<serie> a ppa:algodelinux/ppa. Ejecutar en la raíz del repo.
SERIE="${1:?uso: $0 noble|jammy}"
VERSION=2.0
KEY=7865188EA50A404ACC6D39302F6F4D9317BE1C6A
WORK="ppa-2.0/$SERIE"

rm -rf "$WORK"
mkdir -p "$WORK"
git archive master | tar -x -C "$WORK"
cd "$WORK"

# debian/changelog: el repo no lo lleva; se genera por serie
cat > debian/changelog << EOF
debreate (${VERSION}~${SERIE}) ${SERIE}; urgency=medium

  * Source & PPA page (Build/Sign/Upload) and Import Source Package.
  * Documentation tour mode (debreate --tour).
  * Light/dark themes, grouped sidebar, Welcome and Summary pages,
    status bar, i18n updates (es, fr, it, ru, ar).
  * New modern 2.0 logo; credits and project maintenance updated.

 -- Esteban Manuel Navas Martin <esteban@algodelinux.com>  Fri, 11 Dec 2026 12:00:00 +0100

debreate (1.3~${SERIE}) ${SERIE}; urgency=medium

  * Import Source Package page and menu/sidebar icons.

 -- Esteban Manuel Navas Martin <esteban@algodelinux.com>  Wed, 09 Dec 2026 14:00:00 +0100
EOF

dpkg-buildpackage -S -us -uc
debsign -k "$KEY" "../debreate_${VERSION}~${SERIE}_source.changes"
dput ppa:algodelinux/ppa "../debreate_${VERSION}~${SERIE}_source.changes"
echo "OK: subida 2.0~${SERIE} enviada a Launchpad"
