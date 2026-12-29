@echo off
setlocal
set "DISTRO=%DEBREATE_WSL_DISTRO%"
if not defined DISTRO set "DISTRO=Debian"

where wsl.exe >nul 2>&1
if errorlevel 1 goto no_wsl

wsl.exe -d "%DISTRO%" --exec bash -lc "true" >nul 2>&1
if errorlevel 1 goto no_distro

wsl.exe -d "%DISTRO%" --exec bash -lc "command -v dpkg-source >/dev/null && command -v dpkg-buildpackage >/dev/null && command -v dpkg-architecture >/dev/null" >nul 2>&1
if not errorlevel 1 goto ready

echo Installing Debian build tools in WSL distribution "%DISTRO%"...
wsl.exe -u root -d "%DISTRO%" --exec bash -lc "apt-get update && apt-get install -y build-essential dpkg-dev fakeroot lintian"
if errorlevel 1 goto tools_failed
goto ready

:no_wsl
echo WSL is not available. Open an administrator terminal and run:
echo   wsl --install -d %DISTRO%
echo Restart Windows if requested, then run this configurator again.
goto failed

:no_distro
echo WSL distribution "%DISTRO%" is not installed or could not be started.
echo Install it with:
echo   wsl --install -d %DISTRO%
echo Then run this configurator again.
goto failed

:tools_failed
echo The Debian build tools could not be installed. Review the error above.
goto failed

:ready
echo.
echo WSL backend ready. Debreate Build binary can use distribution "%DISTRO%".
echo Only Build binary uses WSL in this MVP; other Debian functions are not migrated yet.
pause
exit /b 0

:failed
echo.
pause
exit /b 1
