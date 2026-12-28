# Debreate en Windows con WSL (MVP)

Este instalador proporciona la interfaz nativa de Debreate para Windows x64 y utiliza WSL como backend de **Build binary**. Es un MVP deliberadamente limitado:

- **Build binary** extrae un paquete fuente `.dsc` y construye sus paquetes binarios `.deb` dentro de una distribución Debian en WSL.
- **Las demás funciones Debian todavía no están migradas a WSL.** Este instalador no debe interpretarse como compatibilidad completa de Debreate con Windows o con todas las operaciones Debian.
- Linux y MSYS2 conservan su comportamiento anterior. WSL se activa automáticamente en el ejecutable empaquetado para Windows; en una ejecución Python nativa puede activarse con `DEBREATE_WSL=1`.

## Requisitos

- Windows 10 u 11 x64.
- WSL 2 y una distribución Debian. La distribución predeterminada se llama `Debian`.
- Conexión a Internet durante la primera configuración para descargar WSL, Debian o las herramientas, si faltan.
- Las dependencias de compilación declaradas por cada paquete fuente instaladas dentro de WSL.

## Instalación

1. Ejecute `Debreate-<versión>-Setup.exe`.
2. Al finalizar, puede dejar marcada la opción **Configure the Debian WSL build tools**. El configurador comprueba WSL, la distribución y las herramientas necesarias.
3. Si falta WSL o Debian, el configurador no los instala silenciosamente: muestra el comando que debe ejecutar y cómo repetir la configuración.

También puede abrir **Configure WSL** desde el menú Inicio más adelante.

### Configuración manual

En una terminal de Windows con permisos de administrador:

```cmd
wsl --install -d Debian
```

Reinicie Windows si WSL lo solicita. Después, dentro de una terminal de Windows:

```cmd
wsl -u root -d Debian --exec bash -lc "apt-get update && apt-get install -y build-essential dpkg-dev fakeroot lintian"
```

Si utiliza otra distribución, cambie `Debian` por su nombre en ambos comandos y defina la variable de entorno antes de abrir Debreate:

```cmd
setx DEBREATE_WSL_DISTRO "NombreDeLaDistribucion"
```

## Construir un paquete binario

1. Guarde el `.dsc` y sus archivos relacionados (`.tar.*`, `.debian.tar.*`, etc.) juntos en una carpeta de Windows.
2. Abra Debreate y seleccione **Build binary**.
3. Seleccione el archivo `.dsc` y una carpeta de salida de Windows.
4. Debreate convierte las rutas, por ejemplo `C:\work\pkg.dsc` a `/mnt/c/work/pkg.dsc`, y ejecuta `dpkg-source` y `dpkg-buildpackage` en WSL.
5. Los archivos `.deb` generados se copian a la carpeta de salida. Los archivos existentes no se sobrescriben.

El directorio temporal también se crea en Windows y se accede desde WSL mediante `/mnt/c`. Las rutas POSIX y las rutas UNC `\\wsl$\...` o `\\wsl.localhost\...` se reconocen al construir los comandos.

Si el paquete fuente declara dependencias adicionales, instálelas en la distribución WSL. El registro de la compilación mostrará las dependencias que falten.

## Solución de problemas

Compruebe las distribuciones disponibles:

```cmd
wsl -l -v
```

Compruebe las herramientas dentro de Debian:

```cmd
wsl -d Debian --exec bash -lc "command -v dpkg-source; command -v dpkg-buildpackage; command -v dpkg-architecture; command -v gcc; command -v make"
```

Si Debreate indica que falta una herramienta, ejecute nuevamente `configure-wsl.cmd` o instale los paquetes mostrados en el mensaje. Si la distribución predeterminada no es `Debian`, configure `DEBREATE_WSL_DISTRO`. Para una instalación WSL avanzada, `DEBREATE_WSL_EXE` permite indicar otra ruta al lanzador `wsl.exe`.

## Compilar el instalador

Requisitos de desarrollo: Python 3.12, wxPython, PyInstaller, Pillow e Inno Setup 6. Desde la raíz del repositorio:

```cmd
py -3.12 -m pip install wxPython==4.2.3 pyinstaller==6.16.0 pillow==11.3.0
py packaging\windows\build_installer.py
```

En un equipo con Chocolatey, Inno Setup puede instalarse con:

```cmd
choco install innosetup
```

El instalador se genera en `build\windows\Debreate-<versión>-Setup.exe`. Para preparar únicamente recursos, icono, versión y traducciones:

```cmd
py packaging\windows\build_installer.py --stage-only
```

Para compilar la aplicación sin el instalador:

```cmd
py packaging\windows\build_installer.py --skip-installer
```

Las pruebas del backend se ejecutan con:

```cmd
python tests/testWsl.py
python build.py -t test
```
