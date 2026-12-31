@echo off
REM ============================================================
REM  Build TeleDrive by CKraft (TelegramDrive.exe - name kept for
REM  startup-registry compatibility)  (run this on Windows, one time)
REM
REM  Needs:
REM   1. Python 3.11 x64 from python.org
REM      (tick "Add python.exe to PATH" during install)
REM      WHY 3.11? The winfspy package (drive-letter support)
REM      publishes ready wheels only up to CPython 3.11. Newer
REM      Pythons would need to compile it against the WinFsp SDK.
REM   2. WinFsp runtime from https://winfsp.dev
REM      (filesystem driver, needed to RUN the mounted drive;
REM       install it before clicking Mount Drive)
REM
REM  PyInstaller + winfspy are build/run libraries only - your
REM  files still go only to your own Telegram channel.
REM ============================================================
setlocal
cd /d "%~dp0"

REM Prefer the Python 3.11 launcher if present.
set "PY="
py -3.11 --version >nul 2>nul && set "PY=py -3.11"
if not defined PY (
    python --version 2>nul | findstr /C:"Python 3.11" >nul && set "PY=python"
)
if not defined PY (
    echo ERROR: Python 3.11 x64 not found.
    echo Install it from https://www.python.org/downloads/release/python-3119/
    echo tick "Add python.exe to PATH", then run this again.
    echo ^(Newer Python versions cannot install winfspy from a wheel.^)
    pause
    exit /b 1
)
echo Using: %PY%
%PY% --version

echo Installing PyInstaller + winfspy + pystray + Pillow ...
%PY% -m pip install --upgrade pyinstaller winfspy pystray Pillow
if errorlevel 1 (
    echo ERROR: pip install failed. Check your internet and Python version.
    pause
    exit /b 1
)

echo Building TeleDrive by CKraft (TelegramDrive.exe) ...
%PY% -m PyInstaller --onefile --windowed --name TelegramDrive ^
    --icon logo.ico ^
    --version-file version_info.txt ^
    --add-data "logo.png;." ^
    --add-data "ckraft-mark.png;." ^
    --add-data "ckraft-wordmark.png;." ^
    --hidden-import telegram_drive_mount ^
    --hidden-import winfspy ^
    --hidden-import winfspy.plumbing.security_descriptor ^
    --hidden-import winfspy.plumbing.win32_filetime ^
    --hidden-import cffi ^
    --hidden-import _cffi_backend ^
    --collect-all winfspy ^
    --collect-all cffi ^
    --hidden-import pystray ^
    --hidden-import pystray._win32 ^
    --collect-all pystray ^
    --hidden-import PIL ^
    --hidden-import PIL.Image ^
    --hidden-import PIL.ImageDraw ^
    --collect-all PIL ^
    telegram_drive_app.py
if errorlevel 1 (
    echo ERROR: build failed. See messages above.
    pause
    exit /b 1
)

echo.
echo DONE: dist\TelegramDrive.exe  (TeleDrive by CKraft)
echo.
echo Next steps:
echo  1. Install WinFsp runtime from https://winfsp.dev  ^(one time^)
echo  2. Copy TelegramDrive.exe anywhere and double-click it.
echo  3. Paste Bot Token + Chat ID, click Save Config.
echo  4. Pick a drive letter ^(T: default^), click Mount Drive.
echo     Closing the window keeps the drive mounted in the system tray.
echo     It also starts with Windows and auto-mounts ^(uncheck in app to stop^).
echo     Tray icon ^(near clock^) -^> Exit truly unmounts and quits.
echo     TeleDrive then appears in File Explorer as that disk.
echo Note: Windows SmartScreen may warn because the exe is unsigned -
echo click "More info" then "Run anyway". You built it yourself.
echo.
pause
