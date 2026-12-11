@echo off
setlocal EnableExtensions DisableDelayedExpansion
title GhostFish build
cd /d "%~dp0"

rem ======================================================================
rem  GhostFish - build.bat
rem  Double-click it. Internet is needed the first time only.
rem
rem  - Downloads its own copy of uv and Python 3.12 into
rem    %LOCALAPPDATA%\GhostFish-build  (nothing is installed system-wide,
rem    PATH and registry are not touched; delete that folder to remove it).
rem  - Installs the exact library versions GhostFish was tested with.
rem  - Builds GhostFish.exe next to this file and opens it.
rem
rem  Optional overrides: GF_BUILD_DIR (tools folder), GF_NO_LAUNCH=1.
rem ======================================================================

set "NAME=GhostFish"
set "SCRIPT=ghostfish_gui.py"
set "PYVER=3.12"
set "UV_VER=0.13.14"
set "UV_SHA=6590eab7ee7abf178b34ac8213e3b9ecff61c79c04a4f84cc381481cd0269113"
set "UV_URL=https://github.com/astral-sh/uv/releases/download/%UV_VER%/uv-x86_64-pc-windows-msvc.zip"
set "PKGS=PyQt5==5.15.11 PyQt5-Qt5==5.15.2 PyQt5_sip==12.18.0 mss==10.2.0 numpy==2.4.6 PyDirectInput==1.0.4 pywin32==312 pyinstaller==6.21.0 pyinstaller-hooks-contrib==2026.6"

set "HERE=%~dp0"
if not defined GF_BUILD_DIR set "GF_BUILD_DIR=%LOCALAPPDATA%\GhostFish-build"
set "ROOT=%GF_BUILD_DIR%"
set "UVDIR=%ROOT%\uv-%UV_VER%"
set "UV=%UVDIR%\uv.exe"
set "UVZIP=%ROOT%\uv-%UV_VER%.zip"
set "VENV=%ROOT%\venv"
set "PY=%VENV%\Scripts\python.exe"
set "WORK=%ROOT%\work"

rem uv keeps its Python and cache inside ROOT and ignores any other Python
set "UV_PYTHON_INSTALL_DIR=%ROOT%\python"
set "UV_CACHE_DIR=%ROOT%\cache"
set "UV_PYTHON_PREFERENCE=only-managed"
set "UV_PYTHON_INSTALL_BIN=0"
set "UV_PYTHON_INSTALL_REGISTRY=0"
set "UV_NO_CONFIG=1"
set "UV_LINK_MODE=copy"
set "UV_HTTP_TIMEOUT=120"
set "VIRTUAL_ENV="
set "CONDA_PREFIX="
set "PYTHONHOME="
set "PYTHONPATH="

echo.
echo  GhostFish build
echo  --------------------------------------------------------------
echo  The first run downloads about 150 MB and takes 3-10 minutes.
echo  Nothing is installed on the system.
echo.

if not exist "%HERE%%SCRIPT%" goto :no_source
if /i "%PROCESSOR_ARCHITECTURE%"=="x86" if not defined PROCESSOR_ARCHITEW6432 goto :no_64bit
if not exist "%ROOT%" mkdir "%ROOT%" 2>nul
if not exist "%ROOT%" goto :no_root

rem Only one build at a time: the lock is the open handle on build.lock,
rem so a crashed run never leaves a stale lock behind.
set "GF_RAN="
set "GF_RC=1"
2>nul (9>"%ROOT%\build.lock" call :main 2>&1)
if not defined GF_RAN goto :busy
exit /b %GF_RC%

:main
set "GF_RAN=1"

rem ---------------------------------------------------------------- 1. uv
echo [1/4] uv
if exist "%UV%" goto :uv_ok
del /q "%UVZIP%" 2>nul
call :download "%UV_URL%" "%UVZIP%"
if errorlevel 1 goto :net_fail
call :check_sha "%UVZIP%" "%UV_SHA%"
if errorlevel 1 goto :bad_hash
if not exist "%UVDIR%" mkdir "%UVDIR%"
tar -xf "%UVZIP%" -C "%UVDIR%" 2>nul
if not exist "%UV%" powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath $env:UVZIP -DestinationPath $env:UVDIR -Force"
if not exist "%UV%" goto :unzip_fail
del /q "%UVZIP%" 2>nul
:uv_ok
"%UV%" --version
if errorlevel 1 goto :uv_broken

rem ------------------------------------------------------------ 2. Python
echo.
echo [2/4] Python %PYVER%
"%PY%" -c "import sys" >nul 2>&1
if not errorlevel 1 goto :venv_ok
"%UV%" python install %PYVER% --no-bin --no-registry
if errorlevel 1 goto :net_fail
"%UV%" venv "%VENV%" --python %PYVER% --clear
if errorlevel 1 goto :venv_fail
:venv_ok
"%PY%" --version

rem --------------------------------------------------------- 3. libraries
echo.
echo [3/4] Libraries
"%UV%" pip install --python "%PY%" %PKGS%
if errorlevel 1 goto :net_fail

rem ------------------------------------------------------------- 4. build
echo.
echo [4/4] Building %NAME%.exe (1-3 minutes)
if exist "%WORK%" rmdir /s /q "%WORK%"
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed --log-level WARN --name "%NAME%" --hidden-import win32api --hidden-import win32con --distpath "%WORK%\dist" --workpath "%WORK%\build" --specpath "%WORK%" "%HERE%%SCRIPT%"
if errorlevel 1 goto :build_fail
if not exist "%WORK%\dist\%NAME%.exe" goto :av_removed
copy /y "%WORK%\dist\%NAME%.exe" "%HERE%%NAME%.exe" >nul
if errorlevel 1 goto :copy_fail
if not exist "%HERE%%NAME%.exe" goto :av_removed
rmdir /s /q "%WORK%" 2>nul
"%UV%" cache clean >nul 2>&1

echo.
echo  --------------------------------------------------------------
echo  Done. %NAME%.exe is in this folder.
echo  Next time just open %NAME%.exe, no need to run build.bat again.
echo  --------------------------------------------------------------
set "GF_RC=0"
if defined GF_NO_LAUNCH goto :end_ok
start "" "%HERE%%NAME%.exe"
echo  Opening it now. You can close this window.
:end_ok
ping -n 6 127.0.0.1 >nul 2>&1
exit /b 0

rem ============================================================ helpers
:download
rem %1 = url, %2 = output file
where curl.exe >nul 2>&1
if errorlevel 1 goto :download_ps
curl.exe -L --fail -# --retry 3 --retry-delay 2 --connect-timeout 30 -o "%~2" "%~1"
if not errorlevel 1 exit /b 0
:download_ps
set "DL_URL=%~1"
set "DL_OUT=%~2"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; try { Invoke-WebRequest -UseBasicParsing -Uri $env:DL_URL -OutFile $env:DL_OUT; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }"
exit /b %errorlevel%

:check_sha
rem %1 = file, %2 = expected sha256
certutil -hashfile "%~1" SHA256 | findstr /i /x "%~2" >nul
exit /b %errorlevel%

rem ============================================================= errors
:no_source
echo  [!] %SCRIPT% is not next to build.bat.
echo      Unzip first (right-click the zip, Extract All), then run build.bat
echo      from the extracted folder.
goto :fail
:no_64bit
echo  [!] This needs 64-bit Windows.
goto :fail
:busy
echo  [!] build.bat is already running in another window.
echo      Wait for that one to finish.
goto :fail
:no_root
echo  [!] Could not create the tools folder:
echo      "%ROOT%"
goto :fail
:net_fail
echo.
echo  [!] A download failed. Check the internet connection and run build.bat
echo      again. It continues from where it stopped.
goto :fail
:bad_hash
del /q "%UVZIP%" 2>nul
echo  [!] The downloaded uv file is not the expected one (checksum mismatch).
echo      Run build.bat again. If this repeats, something is altering the download.
goto :fail
:unzip_fail
echo  [!] Could not unzip uv.
goto :fail
:uv_broken
echo  [!] uv does not start. Delete this folder and run build.bat again:
echo      "%ROOT%"
goto :fail
:venv_fail
echo  [!] Could not create the Python environment. Run build.bat again.
goto :fail
:build_fail
echo.
echo  [!] Building the exe failed. The lines above say why.
goto :fail
:av_removed
echo.
echo  [!] The exe was built and then disappeared. The antivirus most likely
echo      removed it (a false alarm: GhostFish controls the mouse and keyboard).
echo      Windows Security, Virus and threat protection, Protection history:
echo      allow GhostFish.exe, then run build.bat again.
goto :fail
:copy_fail
echo.
echo  [!] Could not replace %NAME%.exe in this folder. Close GhostFish if it is
echo      open and run build.bat again.
goto :fail
:fail
echo.
pause
exit /b 1
