@echo off
REM ============================================================
REM  TeleDrive by CKraft - Uninstaller
REM  Removes the app, shortcuts and startup entry.
REM  Your files in Telegram are NOT deleted.
REM  Python and WinFsp are left installed (other apps may
REM  use them). Remove them from Windows Settings if wanted.
REM ============================================================
setlocal EnableDelayedExpansion
title TeleDrive by CKraft - Uninstall
set "INSTALLDIR=%LOCALAPPDATA%\TeleDrive"

REM If running from inside the install folder, copy self to
REM TEMP and relaunch from there so the folder can be removed.
if /I "%~dp0"=="%INSTALLDIR%\" (
    copy /Y "%~f0" "%TEMP%\TeleDrive_uninstall.bat" >nul
    start "" "%TEMP%\TeleDrive_uninstall.bat" fromtemp
    exit /b 0
)

echo.
echo  ============================================
echo   Uninstall TeleDrive by CKraft
echo  ============================================
echo.
set "CONFIRM=N"
set /p "CONFIRM=  Remove TeleDrive from this PC? Type Y to continue: "
if /I not "%CONFIRM%"=="Y" (
    echo  Cancelled. Nothing was removed.
    pause
    exit /b 0
)

echo  Closing TeleDrive...
taskkill /IM TelegramDrive.exe /F >nul 2>nul
timeout /t 2 /nobreak >nul

echo  Removing startup entry...
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v TelegramDrive /f >nul 2>nul
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\TeleDrive" /f >nul 2>nul

echo  Removing shortcuts...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); Remove-Item \"$d\TeleDrive.lnk\" -Force -ErrorAction SilentlyContinue; $m=[Environment]::GetFolderPath('Programs'); Remove-Item \"$m\TeleDrive.lnk\" -Force -ErrorAction SilentlyContinue; Remove-Item \"$m\Uninstall TeleDrive.lnk\" -Force -ErrorAction SilentlyContinue"

echo.
echo  Keep your TeleDrive data - config, file index, cache?
echo  Keeping it means reinstalling later restores your setup.
set "KEEP=Y"
set /p "KEEP=  Press ENTER to KEEP data, or type N to delete everything: "
if /I "%KEEP%"=="N" goto :delete_all
if /I "%KEEP%"=="NO" goto :delete_all

del /Q "%INSTALLDIR%\TelegramDrive.exe" >nul 2>nul
del /Q "%INSTALLDIR%\logo.ico" >nul 2>nul
del /Q "%INSTALLDIR%\USER_MANUAL.pdf" >nul 2>nul
del /Q "%INSTALLDIR%\USER_MANUAL.md" >nul 2>nul
del /Q "%INSTALLDIR%\UNINSTALL.bat" >nul 2>nul
del /Q "%INSTALLDIR%\TeleDrive-Uninstall.exe" >nul 2>nul
del /Q "%INSTALLDIR%\logo.png" >nul 2>nul
del /Q "%INSTALLDIR%\ckraft-mark.png" >nul 2>nul
del /Q "%INSTALLDIR%\ckraft-wordmark.png" >nul 2>nul
echo.
echo  Done. App removed. Your data is kept in:
echo    %INSTALLDIR%
echo  Your files in Telegram are untouched.
pause
exit /b 0

:delete_all
echo  Deleting %INSTALLDIR% ...
rmdir /S /Q "%INSTALLDIR%" >nul 2>nul
if exist "%INSTALLDIR%" (
    echo  Some files were locked. They will be removed shortly.
    set "TD_DIR=%INSTALLDIR%"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process cmd -ArgumentList '/c','timeout /t 3 /nobreak >nul & rmdir /S /Q',('"'+$env:TD_DIR+'"') -WindowStyle Hidden"
)
echo.
echo  Done. TeleDrive and its local data removed.
echo  Your files in Telegram are untouched, but without the
echo  index file TeleDrive cannot list them after reinstall.
pause
exit /b 0
