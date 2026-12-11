#!/bin/bash
set -e
umask 022   # permisos estándar 755/644 aunque el shell tenga umask 002
# Construye debreate_2.0_all.deb desde master. Ejecutar en la raíz del repo.
VERSION=2.0
DEB_PREVIO=""   # opcional: ruta al deb previo (el 1.7) p. ej. /tmp/debreate_1.7_all.deb
OUT=build-2.0

rm -rf "$OUT"
mkdir -p "$OUT/pkg"

# 1) Staging del árbol completo
PYTHONPATH=lib PYTHONDONTWRITEBYTECODE=1 python3 build.py -t install -p /usr -d "$OUT/pkg"

# 2) DEBIAN/
#    Orden de preferencia:
#    a) DEB_PREVIO (ruta a un .deb anterior, p. ej. el 1.7)
#    b) El debreate YA INSTALADO en el sistema (dpkg guarda el control,
#       postinst y postrm validados en /var/lib/dpkg/info)
#    c) Plantillas mínimas (revisar antes de distribuir)
mkdir -p "$OUT/pkg/DEBIAN"
if [ -n "$DEB_PREVIO" ]; then
  dpkg-deb -R "$DEB_PREVIO" "$OUT/previo"
  for f in control postinst postrm; do
    [ -f "$OUT/previo/DEBIAN/$f" ] && cp "$OUT/previo/DEBIAN/$f" "$OUT/pkg/DEBIAN/$f"
  done
  echo "DEBIAN tomado de: $DEB_PREVIO"
elif [ -f /var/lib/dpkg/info/debreate.postinst ] || dpkg -s debreate >/dev/null 2>&1; then
  # control desde dpkg (quitando campos de estado que no van en un .deb)
  dpkg -s debreate | grep -vE '^(Status|Conffiles|Config-Version|Essential):' \
    > "$OUT/pkg/DEBIAN/control"
  [ -f /var/lib/dpkg/info/debreate.postinst ] && \
    cp /var/lib/dpkg/info/debreate.postinst "$OUT/pkg/DEBIAN/postinst"
  [ -f /var/lib/dpkg/info/debreate.postrm ] && \
    cp /var/lib/dpkg/info/debreate.postrm "$OUT/pkg/DEBIAN/postrm"
  echo "DEBIAN tomado del debreate instalado (version $(dpkg-query -W -f='${Version}' debreate))"
else
  echo "AVISO: usando plantillas DEBIAN sin validar; revisa el control antes de distribuir."
  cat > "$OUT/pkg/DEBIAN/control" << EOF
Package: debreate
Version: $VERSION
Section: devel
Priority: optional
Architecture: all
Maintainer: Esteban Manuel Navas Martin <esteban@algodelinux.com>
Depends: python3, python3-wxgtk4.0
Recommends: python3-wxgtk-webview4.0
Description: Debian Package Builder
 GUI to build binary and source Debian packages, with PPA upload support.
EOF
  cat > "$OUT/pkg/DEBIAN/postinst" << 'EOF'
#!/bin/sh
debreate -c compile
exit 0
EOF
  cat > "$OUT/pkg/DEBIAN/postrm" << 'EOF'
#!/bin/sh
if [ "$1" = "purge" ]; then
  find /usr/share/debreate -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null
  update-icon-caches /usr/share/icons >/dev/null 2>&1 || true
fi
exit 0
EOF
fi
chmod 755 "$OUT/pkg/DEBIAN/postinst" "$OUT/pkg/DEBIAN/postrm"

# Version siempre a 2.0 en el control (venga de donde venga)
sed -i "s/^Version:.*/Version: $VERSION/" "$OUT/pkg/DEBIAN/control"

# Pulido del control reutilizado:
#  - libc-bin es esencial: no debe ir en Recommends (lintian E)
sed -i "s/libc-bin, //; s/, libc-bin//" "$OUT/pkg/DEBIAN/control"
#  - Homepage del fork
sed -i "s|^Homepage:.*|Homepage: https://github.com/algodelinux/debreate|" \
  "$OUT/pkg/DEBIAN/control"
#  - Descripcion actualizada a la 2.0 (la del PPA 1.5 dice que solo
#    soporta binarios, que ya no es cierto)
python3 - "$OUT/pkg/DEBIAN/control" << 'PYEOF'
import re, sys
path = sys.argv[1]
text = open(path).read()
new_desc = """Description: Debian Package Builder
 Debreate is a utility to aid in creating installable Debian packages
 (.deb), from your own projects to packages ready for a PPA.
 .
 It supports binary packaging as well as building, signing and
 uploading source packages to a Launchpad PPA, importing existing
 source packages back into a project, and a documentation tour mode.
 .
 Version 2.0 adds light/dark themes with a grouped sidebar, Welcome
 and Summary pages, a status bar and a redesigned logo."""
text = re.sub(r"Description:.*?(?=Homepage:)", new_desc + "\n", text, flags=re.S)
open(path, "w").write(text)
PYEOF

# Permisos estándar en todo el staging (evita los W de lintian por umask)
find "$OUT/pkg" -type d -exec chmod 755 {} +
find "$OUT/pkg" -type f -exec chmod 644 {} +
chmod 755 "$OUT/pkg/DEBIAN/postinst" "$OUT/pkg/DEBIAN/postrm"
chmod 755 "$OUT/pkg/usr/share/debreate/init.py" 2>/dev/null || true

# 3) changelog.gz (nativo: sin revision Debian, lintian exige este
#    nombre en vez de changelog.Debian.gz)
GZDIR="$OUT/pkg/usr/share/doc/debreate"
mkdir -p "$GZDIR"
cat > "$OUT/changelog.Debian" << EOF
debreate ($VERSION) unstable; urgency=medium

  * Version 2.0: Source & PPA page (Build/Sign/Upload) and Import
    Source Package.
  * Documentation tour mode (debreate --tour).
  * Light/dark themes, grouped sidebar, Welcome and Summary pages,
    status bar, i18n updates (es, fr, it, ru, ar).
  * New modern 2.0 logo; credits and project maintenance updated.

 -- Esteban M. Navas Martin <algodelinux@gmail.com>  Fri, 11 Dec 2026 12:00:00 +0100
EOF
gzip -9n < "$OUT/changelog.Debian" > "$GZDIR/changelog.gz"

# 4) Construcción y validación
dpkg-deb --build --root-owner-group "$OUT/pkg" "$OUT/debreate_${VERSION}_all.deb"
dpkg-deb -I "$OUT/debreate_${VERSION}_all.deb"
lintian "$OUT/debreate_${VERSION}_all.deb" || true
echo "OK: $OUT/debreate_${VERSION}_all.deb"
