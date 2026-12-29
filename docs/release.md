# Construcción y publicación de releases

Los helpers genéricos `scripts/release-build.sh` y `scripts/release-upload.sh` están versionados. Las copias `construye-deb-2.12.sh` y `sube-ppa-2.12.sh` de la raíz son atajos para esta release y están ignoradas por Git, igual que las de versiones anteriores.

Los scripts trabajan sobre un `git archive` limpio. Por tanto, no incluyen cambios sin confirmar: utiliza `origin/master` después de fusionar la release o indica `HEAD` después de crear el commit correspondiente.

## Crear las copias locales de la 2.12

Las copias específicas no se incluyen en el PR. Para crearlas en la raíz del repositorio:

```bash
cat > construye-deb-2.12.sh <<'EOF'
#!/bin/bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
export DEBREATE_VERSION=2.12
exec "$ROOT/scripts/release-build.sh" "$@"
EOF

cat > sube-ppa-2.12.sh <<'EOF'
#!/bin/bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
export DEBREATE_VERSION=2.12
exec "$ROOT/scripts/release-upload.sh" "$@"
EOF

chmod 755 construye-deb-2.12.sh sube-ppa-2.12.sh
```

## Requisitos

En Debian/Ubuntu se necesitan Python 3, Git, `devscripts`, `debhelper`, las herramientas de construcción Debian y, para una subida real, GnuPG y `dput`:

```bash
sudo apt install python3 git devscripts debhelper build-essential fakeroot gnupg dput
```

## Construir la 2.12

Desde la raíz del repositorio:

```bash
./construye-deb-2.12.sh
```

La ref predeterminada es `origin/master`. Para construir un commit local ya confirmado:

```bash
./construye-deb-2.12.sh HEAD
```

El script genera primero el paquete fuente Debian unsigned desde el árbol limpio, ejecuta las pruebas, crea el ZIP portable y construye el `.deb` binario. Los artefactos se copian a `build-2.12/dist/` y el script comprueba que existan el `.deb`, el `.dsc`, el `.tar.xz` Debian y el ZIP portable. No firma ni publica nada.

También se puede usar el helper genérico con otra versión:

```bash
DEBREATE_VERSION=2.12 scripts/release-build.sh HEAD
```

## Ensayar una subida PPA

Para generar el paquete fuente de una serie Ubuntu sin firmarlo ni subirlo:

```bash
DEBREATE_DRY_RUN=1 ./sube-ppa-2.12.sh jammy
```

Se puede indicar otra ref como segundo argumento:

```bash
DEBREATE_DRY_RUN=1 ./sube-ppa-2.12.sh noble HEAD
```

El trabajo queda en `ppa-2.12/<serie>/` y los artefactos en `ppa-2.12/`. La primera entrada del changelog se convierte en `2.12~<serie>` solo dentro de esa copia. El dry-run termina antes de comprobar la clave, ejecutar `debsign` o invocar `dput`.

## Subida real a Launchpad

Una subida real firma y publica remotamente. Revisa primero el resultado del dry-run y ejecuta expresamente:

```bash
DEBREATE_CONFIRM_UPLOAD=YES \
DEBREATE_GPG_KEY='HUELLA_O_ID_DE_TU_CLAVE' \
  ./sube-ppa-2.12.sh jammy
```

El destino predeterminado es `ppa:algodelinux/ppa`. Puede cambiarse con `DEBREATE_PPA` y la ref con `DEBREATE_REF` o el segundo argumento. Sin `DEBREATE_CONFIRM_UPLOAD=YES`, el script cancela antes de firmar o subir.
