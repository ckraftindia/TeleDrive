@echo off
REM ============================================================
REM  TeleDrive by CKraft - one-click installer
REM  Double-click this file. It does everything:
REM    1. Finds Python 3.11, installs it if missing
REM    2. Finds WinFsp driver, installs it if missing
REM       (Windows will ask for admin approval for the driver)
REM    3. Installs build libraries and builds the app
REM    4. Installs to %LOCALAPPDATA%\TeleDrive
REM    5. Desktop + Start Menu shortcuts
REM    6. Asks: run automatically when Windows starts?
REM    7. Launches TeleDrive
REM  Your existing config / file index / cache are NEVER
REM  overwritten. Full log: install.log next to this file.
REM ============================================================
setlocal EnableDelayedExpansion
title TeleDrive by CKraft - Installer
cd /d "%~dp0"
set "SRC=%~dp0"
set "INSTALLDIR=%LOCALAPPDATA%\TeleDrive"
set "EXE=%INSTALLDIR%\TelegramDrive.exe"
set "LOG=%SRC%install.log"
set "PF86=%ProgramFiles(x86)%"
echo TeleDrive installer started %DATE% %TIME% > "%LOG%"

echo.
echo  ============================================
echo   TeleDrive by CKraft - Installer
echo  ============================================
echo.

REM ------------------------------------------------------------
call :step "Step 1 of 7: Checking Python 3.11"
call :find_python
if defined PYEXE goto :python_ok
echo  Python 3.11 not found. Installing it for you...
call :log "Python 3.11 missing, trying winget"
where winget >nul 2>nul
if errorlevel 1 goto :python_download
winget install -e --id Python.Python.3.11 --silent --accept-package-agreements --accept-source-agreements >> "%LOG%" 2>&1
call :find_python
if defined PYEXE goto :python_ok
:python_download
call :log "winget did not provide Python 3.11, downloading from python.org"
echo  Downloading Python 3.11.9 from python.org...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe' -OutFile \"$env:TEMP\python-3.11.9-amd64.exe\" -UseBasicParsing" >> "%LOG%" 2>&1
if not exist "%TEMP%\python-3.11.9-amd64.exe" goto :fail_python
echo  Installing Python 3.11 silently, just for your user...
"%TEMP%\python-3.11.9-amd64.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0 >> "%LOG%" 2>&1
call :find_python
if not defined PYEXE goto :fail_python
:python_ok
call :log "Using Python: %PYEXE% %PYARGS%"
"%PYEXE%" %PYARGS% --version
echo  [OK] Python 3.11 ready.

REM ------------------------------------------------------------
call :step "Step 2 of 7: Checking WinFsp driver"
call :find_winfsp
if defined WINFSP_OK goto :winfsp_ok
echo  WinFsp not found. It is the small driver that lets
echo  Windows show TeleDrive as a disk letter.
echo  Downloading the official WinFsp installer...
call :log "WinFsp missing, downloading latest MSI from official GitHub releases"
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $r=Invoke-RestMethod -Uri 'https://api.github.com/repos/winfsp/winfsp/releases/latest' -Headers @{'User-Agent'='TeleDrive-Installer'}; $a=$r.assets | Where-Object { $_.name -match '^winfsp-.*\.msi$' } | Select-Object -First 1; if(-not $a){ exit 2 }; Invoke-WebRequest -Uri $a.browser_download_url -OutFile \"$env:TEMP\winfsp.msi\" -UseBasicParsing" >> "%LOG%" 2>&1
if not exist "%TEMP%\winfsp.msi" goto :winfsp_manual
echo.
echo  Windows will now ask for ADMIN approval - click YES.
echo  This is only for the WinFsp driver install.
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=Start-Process msiexec.exe -ArgumentList '/i',\"$env:TEMP\winfsp.msi\",'/passive','/norestart' -Verb RunAs -Wait -PassThru; exit $p.ExitCode" >> "%LOG%" 2>&1
set "MSI_RC=%ERRORLEVEL%"
call :log "WinFsp msiexec exit code %MSI_RC%"
call :find_winfsp
if defined WINFSP_OK goto :winfsp_ok
if "%MSI_RC%"=="3010" goto :winfsp_restart
goto :winfsp_manual
:winfsp_restart
echo  WinFsp installed but Windows wants a restart.
echo  Restart your PC, then double-click INSTALL.bat again.
call :log "WinFsp needs restart (3010)"
pause
exit /b 0
:winfsp_manual
echo.
echo  Could not install WinFsp automatically.
echo  Opening the official download page: winfsp.dev
echo  Install WinFsp from there, then run INSTALL.bat again.
call :log "WinFsp auto-install failed, opened winfsp.dev"
start "" "https://winfsp.dev/rel/"
pause
exit /b 1
:winfsp_ok
echo  [OK] WinFsp driver ready.

REM ------------------------------------------------------------
call :step "Step 3 of 7: Installing build libraries"
echo  This can take a few minutes the first time...
"%PYEXE%" %PYARGS% -m pip install --upgrade pip >> "%LOG%" 2>&1
"%PYEXE%" %PYARGS% -m pip install --upgrade pyinstaller winfspy pystray Pillow >> "%LOG%" 2>&1
if errorlevel 1 goto :fail_pip
echo  [OK] Libraries ready.

REM ------------------------------------------------------------
call :step "Step 4 of 7: Building TeleDrive app"
"%PYEXE%" %PYARGS% -m PyInstaller --noconfirm --onefile --windowed --name TelegramDrive ^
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
    telegram_drive_app.py >> "%LOG%" 2>&1
if errorlevel 1 goto :fail_build
if not exist "%SRC%dist\TelegramDrive.exe" goto :fail_build
echo  [OK] App built.
echo  Building TeleDrive-Uninstall.exe...
%PY% -m PyInstaller --noconfirm --onefile --windowed --name TeleDrive-Uninstall --icon logo.ico --version-file version_info.txt --hidden-import PIL --collect-all PIL uninstaller_gui.py >> "%LOG%" 2>&1
if errorlevel 1 echo  [WARN] Uninstaller exe build failed - UNINSTALL.bat fallback will be used.

REM ------------------------------------------------------------
call :step "Step 5 of 7: Installing to %INSTALLDIR%"
tasklist /FI "IMAGENAME eq TelegramDrive.exe" 2>nul | find /I "TelegramDrive.exe" >nul
if not errorlevel 1 (
    echo  Closing the running TeleDrive so it can be updated...
    call :log "Stopping running TelegramDrive.exe for update"
    taskkill /IM TelegramDrive.exe /F >nul 2>nul
    timeout /t 2 /nobreak >nul
)
if not exist "%INSTALLDIR%" mkdir "%INSTALLDIR%"
copy /Y "%SRC%dist\TelegramDrive.exe" "%EXE%" >nul
if errorlevel 1 goto :fail_copy
copy /Y "%SRC%logo.ico" "%INSTALLDIR%\logo.ico" >nul
copy /Y "%SRC%USER_MANUAL.pdf" "%INSTALLDIR%\USER_MANUAL.pdf" >nul 2>nul
copy /Y "%SRC%USER_MANUAL.md" "%INSTALLDIR%\USER_MANUAL.md" >nul 2>nul
copy /Y "%SRC%UNINSTALL.bat" "%INSTALLDIR%\UNINSTALL.bat" >nul 2>nul
copy /Y "%SRC%dist\TeleDrive-Uninstall.exe" "%INSTALLDIR%\TeleDrive-Uninstall.exe" >nul 2>nul
copy /Y "%SRC%logo.png" "%INSTALLDIR%\logo.png" >nul 2>nul
REM Migrate existing setup from the build folder ONLY if the
REM installed copy has none. Never overwrite user data.
if not exist "%INSTALLDIR%\telegram_drive_config.json" (
    if exist "%SRC%dist\telegram_drive_config.json" copy /Y "%SRC%dist\telegram_drive_config.json" "%INSTALLDIR%\" >nul
)
if not exist "%INSTALLDIR%\telegram_drive_index.json" (
    if exist "%SRC%dist\telegram_drive_index.json" copy /Y "%SRC%dist\telegram_drive_index.json" "%INSTALLDIR%\" >nul
)
copy /Y "%LOG%" "%INSTALLDIR%\install.log" >nul 2>nul
echo  [OK] Installed. Existing config/index/cache kept.

REM ------------------------------------------------------------
call :step "Step 6 of 7: Creating shortcuts"
set "TD_EXE=%EXE%"
set "TD_DIR=%INSTALLDIR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws=New-Object -ComObject WScript.Shell; $d=[Environment]::GetFolderPath('Desktop'); $s=$ws.CreateShortcut(\"$d\TeleDrive.lnk\"); $s.TargetPath=$env:TD_EXE; $s.WorkingDirectory=$env:TD_DIR; $s.IconLocation=\"$env:TD_DIR\logo.ico\"; $s.Description='TeleDrive by CKraft'; $s.Save(); $m=[Environment]::GetFolderPath('Programs'); $s2=$ws.CreateShortcut(\"$m\TeleDrive.lnk\"); $s2.TargetPath=$env:TD_EXE; $s2.WorkingDirectory=$env:TD_DIR; $s2.IconLocation=\"$env:TD_DIR\logo.ico\"; $s2.Description='TeleDrive by CKraft'; $s2.Save(); $s3=$ws.CreateShortcut(\"$m\Uninstall TeleDrive.lnk\"); $s3.TargetPath=\"$env:TD_DIR\TeleDrive-Uninstall.exe\"; $s3.WorkingDirectory=$env:TD_DIR; $s3.IconLocation=\"$env:TD_DIR\logo.ico\"; $s3.Description='Uninstall TeleDrive by CKraft'; $s3.Save()" >> "%LOG%" 2>&1
if errorlevel 1 echo  [WARN] Shortcut creation had a problem - see install.log
echo  [OK] Desktop + Start Menu shortcuts created.
REM Windows Settings ^> Apps entry (per-user)
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\TeleDrive" /v DisplayName /t REG_SZ /d "TeleDrive" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\TeleDrive" /v Publisher /t REG_SZ /d "CKraft" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\TeleDrive" /v DisplayVersion /t REG_SZ /d "1.0.1" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\TeleDrive" /v DisplayIcon /t REG_SZ /d "%INSTALLDIR%\logo.ico" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\TeleDrive" /v InstallLocation /t REG_SZ /d "%INSTALLDIR%" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\TeleDrive" /v UninstallString /t REG_SZ /d "\"%INSTALLDIR%\TeleDrive-Uninstall.exe\"" /f >nul
echo  [OK] Registered in Windows Settings ^> Apps.

REM ------------------------------------------------------------
call :step "Step 7 of 7: Run on Windows startup?"
echo.
echo  Run TeleDrive automatically when Windows starts,
echo  so your drive appears after every restart/login?
set "RUNSTART=Y"
set /p "RUNSTART=  Press ENTER for Yes, or type N for No: "
if /I "%RUNSTART%"=="N" goto :startup_no
if /I "%RUNSTART%"=="NO" goto :startup_no
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v TelegramDrive /t REG_SZ /d "\"%EXE%\"" /f >nul
set "TD_START=1"
call :log "Startup enabled"
echo  [OK] Will run on startup and auto-mount.
goto :startup_sync
:startup_no
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v TelegramDrive /f >nul 2>nul
set "TD_START=0"
call :log "Startup disabled by user choice"
echo  [OK] Will NOT run on startup. Open it from the Desktop shortcut.
:startup_sync
REM Keep the in-app checkbox in sync with this choice.
set "TD_CFG=%INSTALLDIR%\telegram_drive_config.json"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=$env:TD_CFG; if(Test-Path $p){ $c=Get-Content $p -Raw | ConvertFrom-Json } else { $c=[pscustomobject]@{token='';chat_id='';letter='T';post_manifest=$false} }; $c | Add-Member -NotePropertyName startup -NotePropertyValue ($env:TD_START -eq '1') -Force; $c | ConvertTo-Json | Set-Content $p -Encoding UTF8" >> "%LOG%" 2>&1

echo.
echo  ============================================
echo   DONE! TeleDrive by CKraft is installed.
echo   Location : %INSTALLDIR%
echo   Shortcut : Desktop \ TeleDrive
echo  ============================================
echo.
echo  Opening TeleDrive now. First time: paste your Bot
echo  Token + Chat ID, click Save Config, then Mount Drive.
call :log "Install finished OK"
copy /Y "%LOG%" "%INSTALLDIR%\install.log" >nul 2>nul
start "" "%EXE%"
pause
exit /b 0

REM ------------------------------------------------------------
:find_python
set "PYEXE="
set "PYARGS="
py -3.11 --version >nul 2>nul
if not errorlevel 1 (
    set "PYEXE=py"
    set "PYARGS=-3.11"
    goto :eof
)
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    goto :eof
)
if exist "%ProgramFiles%\Python311\python.exe" (
    set "PYEXE=%ProgramFiles%\Python311\python.exe"
    goto :eof
)
python --version 2>nul | findstr /C:"Python 3.11" >nul
if not errorlevel 1 set "PYEXE=python"
goto :eof

:find_winfsp
set "WINFSP_OK="
reg query "HKLM\SOFTWARE\WinFsp" /v InstallDir >nul 2>nul
if not errorlevel 1 set "WINFSP_OK=1"
reg query "HKLM\SOFTWARE\WOW6432Node\WinFsp" /v InstallDir >nul 2>nul
if not errorlevel 1 set "WINFSP_OK=1"
sc query WinFsp >nul 2>nul
if not errorlevel 1 set "WINFSP_OK=1"
if exist "%PF86%\WinFsp\bin\winfsp-x64.dll" set "WINFSP_OK=1"
if exist "%ProgramFiles%\WinFsp\bin\winfsp-x64.dll" set "WINFSP_OK=1"
goto :eof

:step
echo.
echo  %~1
echo %~1 >> "%LOG%"
goto :eof

:log
echo %~1 >> "%LOG%"
goto :eof

:fail_python
echo.
echo  ERROR: Python 3.11 could not be installed automatically.
echo  Install it from https://www.python.org/downloads/release/python-3119/
echo  tick "Add python.exe to PATH", then run INSTALL.bat again.
call :log "FAIL: Python install"
pause
exit /b 1

:fail_pip
echo.
echo  ERROR: Library install failed. Check your internet,
echo  then run INSTALL.bat again. Details: install.log
call :log "FAIL: pip install"
pause
exit /b 1

:fail_build
echo.
echo  ERROR: Building the app failed. Details: install.log
call :log "FAIL: PyInstaller build"
pause
exit /b 1

:fail_copy
echo.
echo  ERROR: Could not copy the app to %INSTALLDIR%
echo  If TeleDrive is running, exit it from the tray first.
call :log "FAIL: copy to install dir"
pause
exit /b 1
