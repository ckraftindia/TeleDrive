@echo off
REM ============================================================
REM  Build TeleDrive-Setup.exe  (run ONCE on a Windows PC)
REM
REM  This creates ONE single installer file:
REM      dist\TeleDrive-Setup.exe
REM  That file bundles the whole TeleDrive app. Copy it anywhere
REM  and run it - the wizard asks where to save system files
REM  (app, logs, config, cache), desktop shortcut and
REM  run-on-start checkboxes, then installs everything.
REM
REM  Needs Python 3.11 x64 (this script installs it via winget
REM  if missing). PyInstaller cannot cross-build from Linux/Mac,
REM  so this step must run on Windows.
REM ============================================================
setlocal
title TeleDrive by CKraft - Build Setup
cd /d "%~dp0"

set "PY="
py -3.11 --version >nul 2>nul && set "PY=py -3.11"
if not defined PY (
    python --version 2>nul | findstr /C:"Python 3.11" >nul && set "PY=python"
)
if not defined PY (
    echo Python 3.11 not found. Trying winget install...
    where winget >nul 2>nul
    if not errorlevel 1 (
        winget install -e --id Python.Python.3.11 --silent --accept-package-agreements --accept-source-agreements
        py -3.11 --version >nul 2>nul && set "PY=py -3.11"
    )
)
if not defined PY (
    echo.
    echo ERROR: Python 3.11 x64 not found.
    echo What to do: install Python 3.11.9 from
    echo   https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe
    echo tick "Add python.exe to PATH", then run this file again.
    echo Newer Python versions cannot build the drive part.
    pause
    exit /b 1
)
echo Using: %PY%
%PY% --version

echo Installing PyInstaller + Pillow ...
%PY% -m pip install --upgrade pyinstaller Pillow
if errorlevel 1 (
    echo.
    echo ERROR: Library install failed.
    echo Likely cause: no internet or firewall/antivirus blocking pip.
    echo What to do: check internet, then run this file again.
    pause
    exit /b 1
)

echo Building single-file TeleDrive-Setup.exe ...
%PY% -m PyInstaller --noconfirm --onefile --windowed --name TeleDrive-Setup ^
    --icon logo.ico ^
    --version-file version_info_setup.txt ^
    --add-data "telegram_drive_app.py;payload" ^
    --add-data "telegram_drive.py;payload" ^
    --add-data "telegram_drive_mount.py;payload" ^
    --add-data "logo.png;payload" ^
    --add-data "logo.ico;payload" ^
    --add-data "ckraft-mark.png;payload" ^
    --add-data "ckraft-wordmark.png;payload" ^
    --add-data "version_info.txt;payload" ^
    --add-data "USER_MANUAL.pdf;payload" ^
    --add-data "USER_MANUAL.md;payload" ^
    --add-data "UNINSTALL.bat;payload" ^
    --add-data "logo.png;." ^
    --hidden-import PIL ^
    --hidden-import PIL.Image ^
    --hidden-import PIL.ImageTk ^
    --collect-all PIL ^
    installer_gui.py
if errorlevel 1 (
    echo.
    echo ERROR: Building TeleDrive-Setup.exe failed.
    echo Likely cause: antivirus blocked PyInstaller, or a file is missing.
    echo What to do: keep all files from the zip together, allow this
    echo folder in your antivirus, then run this file again.
    pause
    exit /b 1
)

echo.
echo DONE: dist\TeleDrive-Setup.exe
echo.
echo This ONE file is the installer. Copy it anywhere and run it:
echo   Welcome -^> choose install folder -^> tick desktop shortcut /
echo   run on start -^> Install -^> Finish.
echo Note: Windows SmartScreen may warn because the exe is unsigned -
echo click "More info" then "Run anyway". You built it yourself.
echo.
pause
