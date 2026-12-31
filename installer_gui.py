#!/usr/bin/env python3
"""
installer_gui.py - TeleDrive by CKraft, single-file GUI installer wizard.

Build TeleDrive-Setup.exe once on Windows with build_installer.bat.
That single .exe bundles the TeleDrive app sources; running it anywhere
opens this wizard:

  Welcome -> Choose install folder -> Options (checkboxes)
          -> Installing (progress + log) -> Finish

The chosen folder holds ALL TeleDrive system files: the app .exe,
config, file index, cache and logs (install.log, telegram_drive.log).

Errors are friendly: title, what failed, likely why, what to do next,
step/error code and log path, with Retry / Close. Raw tracebacks go
to the log file only, never to the user.
"""
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

APP_NAME = "TeleDrive"
APP_VERSION = "1.0.1"
BYLINE = "by CKraft"
UNINSTALL_EXE = "TeleDrive-Uninstall.exe"
UNINSTALL_KEY = (r"Software\Microsoft\Windows\CurrentVersion"
                 r"\Uninstall\TeleDrive")
EXE_NAME = "TelegramDrive.exe"          # kept for startup compatibility
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "TelegramDrive"
CONFIG_NAME = "telegram_drive_config.json"
INDEX_NAME = "telegram_drive_index.json"
LOG_NAME = "install.log"

# Exact checkbox labels (user-specified wording for run-on-start).
DESKTOP_LABEL = "Create a desktop shortcut"
STARTUP_LABEL = ("Run on start (select for running it all the time "
                 "you turn on the PC)")
STARTMENU_LABEL = "Create a Start Menu shortcut"
LAUNCH_LABEL = "Launch TeleDrive when finished"
DEFAULT_OPTIONS = {"desktop": True, "startup": True,
                   "startmenu": True, "launch": True}

# CKraft logo palette: purple #8220FF, black, white.
BG, CARD, CARD_HI = "#050508", "#0A0A0F", "#12121A"
BORDER, TEXT, MUTED = "#262633", "#FFFFFF", "#A7A7B8"
ACCENT, ACCENT_H = "#8220FF", "#9D4DFF"
GREEN, RED, AMBER = "#31C453", "#E5534B", "#E8A13A"
FONT = "Segoe UI"

PAYLOAD_FILES = [
    "telegram_drive_app.py", "telegram_drive.py",
    "telegram_drive_mount.py", "logo.png", "logo.ico",
    "ckraft-mark.png", "ckraft-wordmark.png", "version_info.txt",
    "USER_MANUAL.pdf", "USER_MANUAL.md", "UNINSTALL.bat",
    "uninstaller_gui.py",
]
# Files copied into the install folder beside the app exe.
SYSTEM_FILES = ["logo.ico", "logo.png", "USER_MANUAL.pdf",
                "USER_MANUAL.md", "UNINSTALL.bat"]


# ------------------------------------------------------------------ paths
def resource_dir():
    """Bundled payload folder (PyInstaller _MEIPASS) or this script's dir."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        payload = Path(meipass) / "payload"
        return payload if payload.is_dir() else Path(meipass)
    return Path(__file__).resolve().parent


def default_install_dir():
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "TeleDrive"
    return Path.home() / "TeleDrive"


def is_windows():
    return sys.platform == "win32"


# ------------------------------------------------------------------ errors
class InstallError(Exception):
    """Friendly, user-facing install error. Traceback stays in the log."""

    def __init__(self, code, step, title, what, why, next_step,
                 retryable=True):
        super().__init__(f"{code} {title}: {what}")
        self.code, self.step, self.title = code, step, title
        self.what, self.why, self.next_step = what, why, next_step
        self.retryable = retryable

    def friendly_text(self, log_path=None):
        lines = [self.what, "", f"Likely cause: {self.why}", "",
                 f"What to do: {self.next_step}", "",
                 f"Step: {self.step}   Error code: {self.code}"]
        if log_path:
            lines.append(f"Log file: {log_path}")
        return "\n".join(lines)


def err_no_internet(step, detail=""):
    return InstallError(
        "TD-NET-01", step, "No internet connection",
        "TeleDrive Setup could not download a required file.",
        "Your PC appears to be offline, or a firewall/antivirus "
        "blocked the download." + (f" ({detail})" if detail else ""),
        "Check your internet connection, then click Retry. "
        "If you use a VPN or firewall, allow TeleDrive Setup and retry.")


def err_python(step="Checking Python 3.11"):
    return InstallError(
        "TD-PY-01", step, "Python 3.11 could not be installed",
        "TeleDrive needs Python 3.11 (64-bit) to build the app, and "
        "automatic installation did not succeed.",
        "The download may have failed, or Windows blocked the "
        "installer. Newer Python versions (3.12+) cannot be used.",
        "Install Python 3.11.9 (64-bit) from python.org, tick "
        "\"Add python.exe to PATH\", then click Retry.")


def err_winfsp_declined():
    return InstallError(
        "TD-WF-01", "Installing WinFsp driver",
        "WinFsp driver was not installed",
        "The WinFsp driver install was cancelled or the Windows "
        "admin approval was declined.",
        "WinFsp is the small driver that lets Windows show TeleDrive "
        "as a disk drive (T:). It needs one admin approval.",
        "Click Retry and choose Yes on the Windows admin prompt. "
        "Or install WinFsp yourself from winfsp.dev, then Retry.")


def err_winfsp_restart():
    return InstallError(
        "TD-WF-02", "Installing WinFsp driver",
        "Restart needed to finish WinFsp",
        "WinFsp installed, but Windows needs a restart before the "
        "drive can work.",
        "Driver installs sometimes only activate after a restart.",
        "Restart your PC, then run TeleDrive Setup again. "
        "Your choices will be asked again; nothing is lost.",
        retryable=False)


def err_winfsp_download():
    return InstallError(
        "TD-WF-03", "Installing WinFsp driver",
        "WinFsp could not be downloaded",
        "TeleDrive Setup could not download the official WinFsp "
        "driver installer.",
        "No internet, or GitHub/winfsp.dev was unreachable.",
        "Check your internet and click Retry, or download WinFsp "
        "from winfsp.dev, install it, then Retry.")


def err_pip():
    return InstallError(
        "TD-PIP-01", "Installing build libraries",
        "Build libraries could not be installed",
        "Downloading the libraries needed to build TeleDrive failed.",
        "Usually no internet, a blocked package index, or antivirus "
        "interfering with pip.",
        "Check your internet connection and click Retry. "
        "If it keeps failing, temporarily allow Python through "
        "your firewall/antivirus.")


def err_build():
    return InstallError(
        "TD-BUILD-01", "Building TeleDrive app",
        "TeleDrive app could not be built",
        "Building TelegramDrive.exe from the bundled sources failed.",
        "A library may be missing/corrupt, or antivirus blocked "
        "PyInstaller from creating the .exe.",
        "Click Retry. If it fails again, allow this installer in "
        "your antivirus and check the log file for the exact line.")


def err_folder_not_writable(path):
    return InstallError(
        "TD-DIR-01", "Choosing install folder",
        "Install folder is not writable",
        f"TeleDrive Setup cannot write to:\n{path}",
        "The folder is protected by Windows, read-only, or on a "
        "drive that is not available.",
        "Choose a different folder (the default inside your user "
        "folder always works), then click Install again.")


def err_disk_full(path):
    return InstallError(
        "TD-DISK-01", "Installing system files",
        "Not enough free disk space",
        f"There is not enough free space to install TeleDrive in:\n{path}",
        "Building and installing TeleDrive needs roughly 400 MB "
        "of temporary + installed space.",
        "Free up some space on that drive, or choose a folder on "
        "another drive, then click Retry.")


def err_copy(path):
    return InstallError(
        "TD-COPY-01", "Installing system files",
        "System files could not be copied",
        f"Copying TeleDrive files into:\n{path}\nfailed.",
        "TeleDrive may still be running, the folder is not "
        "writable, or the disk is full.",
        "Exit TeleDrive from the system tray (right-click tray "
        "icon -> Exit), check free space, then click Retry.")


def err_shortcut():
    return InstallError(
        "TD-SC-01", "Creating shortcuts",
        "Shortcut could not be created",
        "TeleDrive installed, but a Desktop/Start Menu shortcut "
        "could not be created.",
        "Windows blocked shortcut creation, or the Desktop folder "
        "was moved (for example by OneDrive).",
        "You can still open TeleDrive from the install folder. "
        "Click Retry to try the shortcuts again, or Close to finish.")


def err_startup():
    return InstallError(
        "TD-START-01", "Setting run on start",
        "Run-on-start could not be set",
        "TeleDrive installed, but Windows startup registration failed.",
        "Registry access was blocked by policy or security software.",
        "Open TeleDrive and tick \"Start with Windows + auto-mount\" "
        "in the app, or click Retry.")


def err_already_running():
    return InstallError(
        "TD-RUN-01", "Installing system files",
        "TeleDrive is already running",
        "TeleDrive is open (possibly hidden in the system tray), so "
        "its files cannot be replaced.",
        "Windows locks the .exe of a running app.",
        "Right-click the TeleDrive icon near the clock and choose "
        "Exit, then click Retry.")


def classify_oserror(e, step, path=None):
    """Map raw OSError to a friendly InstallError (no traceback shown)."""
    import errno
    if getattr(e, "errno", None) == errno.ENOSPC:
        return err_disk_full(path or "")
    if isinstance(e, PermissionError):
        return err_folder_not_writable(path or "")
    return InstallError(
        "TD-IO-01", step, "Something went wrong",
        f"An unexpected file error happened during: {step}.",
        "Windows reported a file problem (details are in the log).",
        "Click Retry. If it happens again, restart the PC and "
        "run TeleDrive Setup once more.")


# ------------------------------------------------------------------ logger
class InstallLog:
    def __init__(self, on_line=None):
        self.on_line = on_line
        self.lines = []
        self.path = None

    def set_path(self, path):
        self.path = Path(path)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                for line in self.lines:
                    f.write(line + "\n")
        except OSError:
            self.path = None

    def log(self, msg):
        stamp = time.strftime("%H:%M:%S")
        line = f"[{stamp}] {msg}"
        self.lines.append(line)
        if self.path:
            try:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass
        if self.on_line:
            self.on_line(msg)

    def log_traceback(self):
        self.log("Traceback (for support, not shown to user):\n"
                 + traceback.format_exc())


# ------------------------------------------------------------- subprocess
def run_stream(cmd, log, cwd=None, env=None, step="Running command"):
    """Run cmd (list), stream output to log. Returns exit code."""
    log.log("$ " + " ".join(str(c) for c in cmd))
    flags = 0
    if is_windows():
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(
            [str(c) for c in cmd], cwd=str(cwd) if cwd else None,
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", creationflags=flags)
    except OSError as e:
        log.log(f"Could not start command: {e}")
        return 127
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            log.log("  " + line)
    return proc.wait()


def check_internet(log):
    try:
        req = urllib.request.Request(
            "https://www.python.org", method="HEAD",
            headers={"User-Agent": "TeleDrive-Setup"})
        urllib.request.urlopen(req, timeout=8)
        return True
    except Exception as e:
        log.log(f"Internet check failed: {e}")
        return False


# ------------------------------------------------------------------ python
def parse_python_version(text):
    m = re.search(r"Python\s+(\d+)\.(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def _version_of(cmd):
    try:
        out = subprocess.run([str(c) for c in cmd] + ["--version"],
                             capture_output=True, text=True, timeout=20)
        return parse_python_version(out.stdout + out.stderr)
    except (OSError, subprocess.SubprocessError):
        return None


def find_python311():
    """Return command list for Python 3.11, or None."""
    candidates = []
    if is_windows():
        candidates.append(["py", "-3.11"])
        local = os.environ.get("LOCALAPPDATA", "")
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        for p in [Path(local) / "Programs/Python/Python311/python.exe",
                  Path(pf) / "Python311/python.exe"]:
            if str(p):
                candidates.append([str(p)])
    candidates += [["python3.11"], ["python"], ["python3"]]
    for cmd in candidates:
        if _version_of(cmd) == (3, 11):
            return cmd
    return None


def ensure_python(log):
    cmd = find_python311()
    if cmd:
        log.log(f"Python 3.11 found: {' '.join(cmd)}")
        return cmd
    if not is_windows():
        raise err_python()
    log.log("Python 3.11 not found; installing it for you...")
    if not check_internet(log):
        raise err_no_internet("Installing Python 3.11")
    # 1) winget
    if shutil.which("winget"):
        rc = run_stream(
            ["winget", "install", "-e", "--id", "Python.Python.3.11",
             "--silent", "--accept-package-agreements",
             "--accept-source-agreements"], log, step="winget Python")
        cmd = find_python311()
        if cmd:
            return cmd
        log.log(f"winget did not provide Python 3.11 (rc={rc}); "
                "trying python.org download")
    # 2) python.org silent per-user install
    url = ("https://www.python.org/ftp/python/3.11.9/"
           "python-3.11.9-amd64.exe")
    dest = Path(tempfile.gettempdir()) / "python-3.11.9-amd64.exe"
    try:
        log.log(f"Downloading {url}")
        urllib.request.urlretrieve(url, dest)
    except Exception:
        log.log_traceback()
        raise err_no_internet("Downloading Python 3.11")
    rc = run_stream([str(dest), "/quiet", "InstallAllUsers=0",
                     "PrependPath=1", "Include_launcher=1",
                     "Include_test=0"], log, step="Python installer")
    cmd = find_python311()
    if not cmd:
        log.log(f"Python installer finished rc={rc} but 3.11 not found")
        raise err_python()
    return cmd


# ------------------------------------------------------------------ winfsp
def winfsp_installed():
    if not is_windows():
        return False
    try:
        import winreg
        for hive, key in [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WinFsp"),
                          (winreg.HKEY_LOCAL_MACHINE,
                           r"SOFTWARE\WOW6432Node\WinFsp")]:
            try:
                with winreg.OpenKey(hive, key) as k:
                    winreg.QueryValueEx(k, "InstallDir")
                    return True
            except OSError:
                pass
    except ImportError:
        pass
    for base in [os.environ.get("ProgramFiles(x86)", ""),
                 os.environ.get("ProgramFiles", "")]:
        if base and (Path(base) / "WinFsp/bin/winfsp-x64.dll").exists():
            return True
    return False


def ensure_winfsp(log):
    if winfsp_installed():
        log.log("WinFsp driver already installed.")
        return
    if not is_windows():
        raise err_winfsp_download()
    log.log("WinFsp not found; downloading official installer...")
    if not check_internet(log):
        raise err_no_internet("Downloading WinFsp driver")
    msi = Path(tempfile.gettempdir()) / "winfsp.msi"
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/winfsp/winfsp/releases/latest",
            headers={"User-Agent": "TeleDrive-Setup"})
        data = json.loads(urllib.request.urlopen(req, timeout=30).read())
        asset = next(a for a in data["assets"]
                     if re.match(r"winfsp-.*\.msi$", a["name"]))
        log.log(f"Downloading {asset['name']}")
        urllib.request.urlretrieve(asset["browser_download_url"], msi)
    except Exception:
        log.log_traceback()
        raise err_winfsp_download()
    log.log("Windows will ask for admin approval - please click Yes "
            "(only for the WinFsp driver).")
    ps = ("$p=Start-Process msiexec.exe -ArgumentList '/i',"
          f"'{msi}','/passive','/norestart' -Verb RunAs -Wait "
          "-PassThru; exit $p.ExitCode")
    rc = run_stream(["powershell", "-NoProfile", "-ExecutionPolicy",
                     "Bypass", "-Command", ps], log,
                    step="WinFsp MSI install")
    log.log(f"WinFsp installer exit code: {rc}")
    if winfsp_installed():
        log.log("WinFsp driver ready.")
        return
    if rc == 3010:
        raise err_winfsp_restart()
    raise err_winfsp_declined()


# ------------------------------------------------------------------- build
def prepare_payload(log):
    """Copy bundled app sources to a temp build folder; return its path."""
    src = resource_dir()
    build = Path(tempfile.mkdtemp(prefix="teledrive-build-"))
    missing = []
    for name in PAYLOAD_FILES:
        p = src / name
        if p.exists():
            shutil.copy2(p, build / name)
        else:
            missing.append(name)
    if missing:
        log.log(f"Payload files missing (optional ones skipped): "
                f"{', '.join(missing)}")
    for required in ("telegram_drive_app.py", "telegram_drive.py",
                     "telegram_drive_mount.py"):
        if not (build / required).exists():
            raise InstallError(
                "TD-PAYLOAD-01", "Preparing installer files",
                "Installer files are incomplete",
                f"A required file ({required}) is missing from "
                "TeleDrive Setup.",
                "The Setup file may be corrupted or only partly "
                "downloaded.",
                "Download TeleDrive Setup again and retry. "
                "Do not rename or move files inside the zip.",
                retryable=False)
    return build


def build_app(py_cmd, build_dir, log):
    log.log("Installing build libraries (first time can take minutes)...")
    if not check_internet(log):
        # pip may still work from cache; warn, let pip decide.
        log.log("Internet check failed; trying pip anyway (cache).")
    rc = run_stream(py_cmd + ["-m", "pip", "install", "--upgrade",
                              "pyinstaller", "winfspy", "pystray",
                              "Pillow"], log, step="pip install")
    if rc != 0:
        raise err_pip()
    log.log("Building TeleDrive app (TelegramDrive.exe)...")
    args = py_cmd + [
        "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
        "--name", "TelegramDrive",
        "--icon", "logo.ico",
        "--version-file", "version_info.txt",
        "--add-data", "logo.png;.",
        "--add-data", "ckraft-mark.png;.",
        "--add-data", "ckraft-wordmark.png;.",
        "--hidden-import", "telegram_drive_mount",
        "--hidden-import", "winfspy",
        "--hidden-import", "winfspy.plumbing.security_descriptor",
        "--hidden-import", "winfspy.plumbing.win32_filetime",
        "--hidden-import", "cffi",
        "--hidden-import", "_cffi_backend",
        "--collect-all", "winfspy",
        "--collect-all", "cffi",
        "--hidden-import", "pystray",
        "--hidden-import", "pystray._win32",
        "--collect-all", "pystray",
        "--hidden-import", "PIL",
        "--hidden-import", "PIL.Image",
        "--hidden-import", "PIL.ImageDraw",
        "--collect-all", "PIL",
        "telegram_drive_app.py",
    ]
    rc = run_stream(args, log, cwd=build_dir, step="PyInstaller build")
    exe = build_dir / "dist" / EXE_NAME
    if rc != 0 or not exe.exists():
        raise err_build()
    log.log("App built successfully.")
    # Proper uninstaller exe (Settings > Apps + Start Menu entry).
    if (build_dir / "uninstaller_gui.py").exists():
        log.log("Building TeleDrive-Uninstall.exe...")
        uargs = py_cmd + [
            "-m", "PyInstaller", "--noconfirm", "--onefile",
            "--windowed", "--name", "TeleDrive-Uninstall",
            "--icon", "logo.ico",
            "--version-file", "version_info.txt",
            "--hidden-import", "PIL", "--collect-all", "PIL",
            "uninstaller_gui.py"]
        rc = run_stream(uargs, log, cwd=build_dir,
                        step="PyInstaller uninstaller build")
        if rc != 0 or not (build_dir / "dist" / UNINSTALL_EXE).exists():
            log.log("Uninstaller exe build failed; UNINSTALL.bat "
                    "fallback will be installed instead.")
    return exe


# ----------------------------------------------------------------- install
def validate_install_dir(path):
    """Raise friendly error if folder cannot be used. Returns Path."""
    p = Path(path).expanduser()
    if not str(path).strip():
        raise err_folder_not_writable("(empty)")
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".teledrive-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        raise classify_oserror(e, "Choosing install folder", p)
    try:
        free = shutil.disk_usage(p).free
        if free < 400 * 1024 * 1024:
            raise err_disk_full(p)
    except OSError:
        pass
    return p


def stop_running_app(log):
    if not is_windows():
        return
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}"],
        capture_output=True, text=True)
    if EXE_NAME.lower() in (out.stdout or "").lower():
        log.log("TeleDrive is running; closing it so files can update...")
        subprocess.run(["taskkill", "/IM", EXE_NAME, "/F"],
                       capture_output=True)
        time.sleep(2)
        out = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}"],
            capture_output=True, text=True)
        if EXE_NAME.lower() in (out.stdout or "").lower():
            raise err_already_running()


def install_system_files(built_exe, payload_dir, dest, log):
    """Copy app + system files to dest. NEVER overwrite config/index/
    cache/logs already there. Migrate config/index from beside the
    Setup file only if dest has none."""
    dest.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(built_exe, dest / EXE_NAME)
        uninst = Path(built_exe).parent / UNINSTALL_EXE
        if uninst.exists():
            shutil.copy2(uninst, dest / UNINSTALL_EXE)
        for name in SYSTEM_FILES:
            src = payload_dir / name
            if src.exists():
                shutil.copy2(src, dest / name)
    except OSError as e:
        log.log_traceback()
        raise classify_oserror(e, "Installing system files", dest) \
            if getattr(e, "errno", None) else err_copy(dest)
    beside = Path(sys.executable).resolve().parent \
        if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent
    for name in (CONFIG_NAME, INDEX_NAME):
        if not (dest / name).exists():
            for cand in (beside / name, beside / "dist" / name):
                if cand.exists():
                    shutil.copy2(cand, dest / name)
                    log.log(f"Migrated existing {name} into install folder.")
                    break
    log.log(f"System files installed in {dest} "
            "(existing config/index/cache/logs kept).")


def create_shortcut(dest, where, log, name="TeleDrive",
                    target=None, description="TeleDrive by CKraft"):
    """where: 'Desktop' or 'Programs' (Start Menu). Windows only."""
    if not is_windows():
        log.log(f"Shortcut ({where}) skipped: Windows only.")
        return
    env = dict(os.environ, TD_EXE=str(target or (dest / EXE_NAME)),
               TD_DIR=str(dest), TD_WHERE=where, TD_NAME=name,
               TD_DESC=description)
    ps = ("$ws=New-Object -ComObject WScript.Shell; "
          "$d=[Environment]::GetFolderPath($env:TD_WHERE); "
          "$s=$ws.CreateShortcut(\"$d\\$env:TD_NAME.lnk\"); "
          "$s.TargetPath=$env:TD_EXE; "
          "$s.WorkingDirectory=$env:TD_DIR; "
          "$s.IconLocation=\"$env:TD_DIR\\logo.ico\"; "
          "$s.Description=$env:TD_DESC; $s.Save()")
    rc = run_stream(["powershell", "-NoProfile", "-ExecutionPolicy",
                     "Bypass", "-Command", ps], log, env=env,
                    step=f"Create {where} shortcut")
    if rc != 0:
        raise err_shortcut()
    log.log(f"{where} shortcut created.")


def apply_startup(enabled, dest, log):
    if not is_windows():
        log.log("Run-on-start skipped: Windows only.")
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ,
                                  f'"{dest / EXE_NAME}"')
                log.log("Run on start: ON (drive appears every login).")
            else:
                try:
                    winreg.DeleteValue(key, RUN_NAME)
                except FileNotFoundError:
                    pass
                log.log("Run on start: OFF.")
    except OSError:
        log.log_traceback()
        raise err_startup()


def register_uninstall_entry(dest, log):
    """Windows Settings > Apps entry (per-user HKCU)."""
    if not is_windows():
        log.log("Settings > Apps entry skipped: Windows only.")
        return
    uninst = dest / UNINSTALL_EXE
    if not uninst.exists():
        uninst = dest / "UNINSTALL.bat"
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                              UNINSTALL_KEY) as k:
            vals = {
                "DisplayName": "TeleDrive",
                "Publisher": "CKraft",
                "DisplayVersion": APP_VERSION,
                "DisplayIcon": str(dest / "logo.ico"),
                "InstallLocation": str(dest),
                "UninstallString": f'"{uninst}"',
                "QuietUninstallString": f'"{uninst}"',
                "NoModify": 1, "NoRepair": 1,
            }
            for name, val in vals.items():
                typ = winreg.REG_DWORD if isinstance(val, int) \
                    else winreg.REG_SZ
                winreg.SetValueEx(k, name, 0, typ, val)
        log.log("Registered in Windows Settings > Apps "
                "(TeleDrive, CKraft).")
    except OSError:
        log.log_traceback()
        log.log("Could not register Settings > Apps entry; "
                "uninstaller is still in the install folder.")


def sync_config_startup(dest, enabled, log):
    """Keep the in-app 'Start with Windows' checkbox in sync.
    Preserves token/chat_id/letter/etc."""
    p = dest / CONFIG_NAME
    cfg = {"token": "", "chat_id": "", "startup": bool(enabled),
           "letter": "T", "post_manifest": False}
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update(data)
        except (json.JSONDecodeError, OSError):
            log.log("Existing config unreadable; writing fresh config "
                    "(old file kept as .bak).")
            try:
                shutil.copy2(p, dest / (CONFIG_NAME + ".bak"))
            except OSError:
                pass
    cfg["startup"] = bool(enabled)
    try:
        p.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except OSError as e:
        raise classify_oserror(e, "Saving TeleDrive settings", dest)


def run_install(dest, options, log, progress):
    """Full install pipeline. progress(step_no, total, label).
    Raises InstallError with friendly text on failure."""
    steps = [
        "Checking Python 3.11",
        "Checking WinFsp driver",
        "Building TeleDrive app",
        "Installing system files",
        "Creating shortcuts",
        "Setting run on start",
        "Finishing",
    ]
    total = len(steps)

    def at(i):
        progress(i + 1, total, steps[i])
        log.log(f"Step {i + 1} of {total}: {steps[i]}")

    dest = validate_install_dir(dest)
    log.set_path(dest / LOG_NAME)
    log.log(f"TeleDrive Setup started. Install folder: {dest}")
    log.log(f"Options: {options}")

    at(0)
    py_cmd = ensure_python(log)
    at(1)
    ensure_winfsp(log)
    at(2)
    payload = prepare_payload(log)
    built = build_app(py_cmd, payload, log)
    at(3)
    stop_running_app(log)
    install_system_files(built, payload, dest, log)
    at(4)
    if options.get("desktop"):
        create_shortcut(dest, "Desktop", log)
    if options.get("startmenu"):
        create_shortcut(dest, "Programs", log)
        uninst = dest / UNINSTALL_EXE
        create_shortcut(
            dest, "Programs", log, name="Uninstall TeleDrive",
            target=uninst if uninst.exists() else dest / "UNINSTALL.bat",
            description="Uninstall TeleDrive by CKraft")
    register_uninstall_entry(dest, log)
    at(5)
    apply_startup(bool(options.get("startup")), dest, log)
    sync_config_startup(dest, bool(options.get("startup")), log)
    at(6)
    log.log("TeleDrive installed successfully.")
    log.log(f"App: {dest / EXE_NAME}")
    log.log(f"Logs/config/cache live in: {dest}")
    return dest


def launch_app(dest):
    exe = dest / EXE_NAME
    if is_windows():
        subprocess.Popen([str(exe)], cwd=str(dest),
                         creationflags=getattr(
                             subprocess, "CREATE_NO_WINDOW", 0))
    else:
        subprocess.Popen([str(exe)], cwd=str(dest))


# --------------------------------------------------------------------- GUI
def load_logo(size):
    for base in (resource_dir(), Path(__file__).resolve().parent):
        p = base / "logo.png"
        if p.exists():
            try:
                from PIL import Image, ImageTk
                img = Image.open(p).convert("RGBA").resize(
                    (size, size), Image.LANCZOS)
                return ImageTk.PhotoImage(img)
            except Exception:
                try:
                    img = tk.PhotoImage(file=str(p))
                    f = max(1, img.width() // size)
                    return img.subsample(f, f)
                except Exception:
                    return None
    return None


class InstallerWizard(tk.Tk):
    PAGES = ["welcome", "location", "options", "installing", "finish"]
    WIDTH = 760
    HEIGHT = 560

    def __init__(self, start_page="welcome"):
        super().__init__()
        self.title("TeleDrive Setup — by CKraft")
        self.configure(bg=BG)
        # Fixed-size wizard: no resize, no maximize, same size on
        # every page (content is designed to fill exactly this box).
        self.geometry(f"{self.WIDTH}x{self.HEIGHT}")
        self.minsize(self.WIDTH, self.HEIGHT)
        self.maxsize(self.WIDTH, self.HEIGHT)
        self.resizable(False, False)
        self._logo = load_logo(72)
        self._logo_small = load_logo(40)
        if self._logo_small:
            try:
                self.iconphoto(True, self._logo_small)
            except tk.TclError:
                pass

        self.dest_var = tk.StringVar(value=str(default_install_dir()))
        self.opt_vars = {k: tk.BooleanVar(value=v)
                         for k, v in DEFAULT_OPTIONS.items()}
        self.page = start_page if start_page in self.PAGES else "welcome"
        self.installing = False
        self.installed_dest = None
        self.last_error = None
        self._queue = queue.Queue()
        self.log = InstallLog(on_line=lambda m: self._queue.put(
            ("log", m)))

        self._build_chrome()
        self.show_page(self.page)
        self._center_on_screen()
        self.after(100, self._poll)
        self.protocol("WM_DELETE_WINDOW", self.on_cancel)

    def _center_on_screen(self):
        self.update_idletasks()
        x = max(0, (self.winfo_screenwidth() - self.WIDTH) // 2)
        y = max(0, (self.winfo_screenheight() - self.HEIGHT) // 2)
        self.geometry(f"{self.WIDTH}x{self.HEIGHT}+{x}+{y}")

    # -- chrome ------------------------------------------------------
    def _build_chrome(self):
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", padx=28, pady=(22, 6))
        if self._logo_small:
            tk.Label(header, image=self._logo_small, bg=BG).pack(
                side="left", padx=(0, 12))
        titles = tk.Frame(header, bg=BG)
        titles.pack(side="left")
        tk.Label(titles, text="TeleDrive Setup", bg=BG, fg=TEXT,
                 font=(FONT, 18, "bold")).pack(anchor="w")
        tk.Label(titles, text="by CKraft", bg=BG, fg=ACCENT_H,
                 font=(FONT, 10)).pack(anchor="w")
        self.step_label = tk.Label(header, text="", bg=BG, fg=MUTED,
                                   font=(FONT, 10))
        self.step_label.pack(side="right")

        footer = tk.Frame(self, bg=BG)
        footer.pack(side="bottom", fill="x", padx=28, pady=(6, 20))

        self.body = tk.Frame(self, bg=BG)
        self.body.pack(fill="both", expand=True, padx=28, pady=10)
        self.cancel_btn = self._button(footer, "Cancel", self.on_cancel,
                                       primary=False)
        self.cancel_btn.pack(side="left")
        self.next_btn = self._button(footer, "Next", self.on_next,
                                     primary=True)
        self.next_btn.pack(side="right")
        self.back_btn = self._button(footer, "Back", self.on_back,
                                     primary=False)
        self.back_btn.pack(side="right", padx=(0, 10))

    def _button(self, parent, text, cmd, primary=True):
        bg = ACCENT if primary else CARD_HI
        hover = ACCENT_H if primary else BORDER
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=TEXT,
                      activebackground=hover, activeforeground=TEXT,
                      font=(FONT, 11, "bold" if primary else "normal"),
                      relief="flat", padx=22, pady=8, cursor="hand2",
                      disabledforeground=MUTED)
        b.bind("<Enter>", lambda e: b.config(bg=hover)
               if str(b["state"]) != "disabled" else None)
        b.bind("<Leave>", lambda e: b.config(bg=bg))
        return b

    def _label(self, parent, text, size=11, color=TEXT, bold=False,
               wrap=700, pady=4):
        lbl = tk.Label(parent, text=text, bg=BG, fg=color,
                       font=(FONT, size, "bold" if bold else "normal"),
                       wraplength=wrap, justify="left")
        lbl.pack(anchor="w", pady=pady)
        return lbl

    def _card(self, parent):
        card = tk.Frame(parent, bg=CARD, highlightbackground=BORDER,
                        highlightthickness=1)
        card.pack(fill="x", pady=8)
        inner = tk.Frame(card, bg=CARD)
        inner.pack(fill="both", padx=16, pady=12)
        return inner

    def _check(self, parent, text, var):
        cb = tk.Checkbutton(
            parent, text=text, variable=var, bg=CARD, fg=TEXT,
            activebackground=CARD, activeforeground=TEXT,
            selectcolor=ACCENT, font=(FONT, 11), anchor="w",
            wraplength=640, justify="left", cursor="hand2")
        cb.pack(anchor="w", pady=6)
        return cb

    # -- pages -------------------------------------------------------
    def show_page(self, page):
        self.page = page
        for child in self.body.winfo_children():
            child.destroy()
        idx = self.PAGES.index(page)
        self.step_label.config(
            text=f"Step {idx + 1} of {len(self.PAGES)}")
        self.back_btn.config(
            state="normal" if page in ("location", "options")
            else "disabled")
        self.cancel_btn.config(
            text="Close" if page == "finish" else "Cancel",
            state="disabled" if self.installing else "normal")
        self.next_btn.config(state="normal")
        getattr(self, f"page_{page}")()

    def page_welcome(self):
        if self._logo:
            tk.Label(self.body, image=self._logo, bg=BG).pack(
                anchor="w", pady=(6, 10))
        self._label(self.body, "Welcome to TeleDrive", 20, bold=True)
        self._label(self.body, "by CKraft", 12, ACCENT_H)
        self._label(
            self.body,
            "TeleDrive turns your own private Telegram channel into a "
            "Windows disk drive (T:) in File Explorer. Files are split "
            "automatically, so even files bigger than 2 GB upload fine. "
            "No third-party storage service is used.", 11, MUTED)
        card = self._card(self.body)
        for text in [
                "This installer will:",
                "•  Ask where to save TeleDrive system files "
                "(app, logs, config, cache)",
                "•  Install Python 3.11 and the WinFsp driver if missing",
                "•  Build and install TeleDrive there",
                "•  Create shortcuts, run-on-start and an uninstaller, as you choose"]:
            tk.Label(card, text=text, bg=CARD, fg=TEXT,
                     font=(FONT, 11), wraplength=640,
                     justify="left").pack(anchor="w", pady=2)
        self.next_btn.config(text="Next")

    def page_location(self):
        self._label(self.body, "Where should TeleDrive be installed?",
                    16, bold=True)
        self._label(
            self.body,
            "All TeleDrive system files will be saved in this folder: "
            "the app, logs, config, file index and cache.", 11, MUTED)
        card = self._card(self.body)
        tk.Label(card, text="Install folder", bg=CARD, fg=MUTED,
                 font=(FONT, 10)).pack(anchor="w")
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", pady=(4, 2))
        entry = tk.Entry(row, textvariable=self.dest_var, bg="#000000",
                         fg=TEXT, insertbackground=TEXT,
                         font=(FONT, 11), relief="flat")
        entry.pack(side="left", fill="x", expand=True, ipady=7)
        browse = tk.Button(row, text="Browse…", command=self.on_browse,
                           bg=CARD_HI, fg=TEXT, activebackground=BORDER,
                           activeforeground=TEXT, font=(FONT, 11),
                           relief="flat", padx=16, pady=6,
                           cursor="hand2")
        browse.pack(side="left", padx=(10, 0))
        self.space_label = tk.Label(card, text="", bg=CARD, fg=MUTED,
                                    font=(FONT, 10))
        self.space_label.pack(anchor="w", pady=(6, 0))
        self.dest_var.trace_add("write", lambda *a: self._update_space())
        self._update_space()
        self._label(
            self.body,
            "Tip: the default folder inside your user folder needs no "
            "admin rights and always works. Existing config, index, "
            "cache and logs in the chosen folder are kept on reinstall.",
            10, MUTED)
        self.next_btn.config(text="Next")

    def _update_space(self):
        try:
            p = Path(self.dest_var.get()).expanduser()
            probe = p
            while not probe.exists() and probe.parent != probe:
                probe = probe.parent
            free_gb = shutil.disk_usage(probe).free / (1024 ** 3)
            self.space_label.config(
                text=f"Free space on that drive: {free_gb:.1f} GB")
        except (OSError, ValueError):
            self.space_label.config(text="")

    def on_browse(self):
        chosen = filedialog.askdirectory(
            title="Choose TeleDrive install folder",
            initialdir=str(Path(self.dest_var.get()).expanduser().parent))
        if chosen:
            p = Path(chosen)
            if p.name.lower() != "teledrive":
                p = p / "TeleDrive"
            self.dest_var.set(str(p))

    def page_options(self):
        self._label(self.body, "Choose your options", 16, bold=True)
        self._label(self.body, "Tick what you want. You can change "
                    "run-on-start later inside the app.", 11, MUTED)
        card = self._card(self.body)
        self._check(card, DESKTOP_LABEL, self.opt_vars["desktop"])
        self._check(card, STARTUP_LABEL, self.opt_vars["startup"])
        self._check(card, STARTMENU_LABEL, self.opt_vars["startmenu"])
        self._check(card, LAUNCH_LABEL, self.opt_vars["launch"])
        self._label(
            self.body,
            f"Install folder: {self.dest_var.get()}", 10, MUTED)
        self.next_btn.config(text="Install")

    def page_installing(self):
        self._label(self.body, "Installing TeleDrive…", 16, bold=True)
        self.progress_label = self._label(self.body, "Starting…",
                                          11, MUTED)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Accent.Horizontal.TProgressbar",
                        troughcolor=CARD_HI, background=ACCENT,
                        bordercolor=CARD_HI, lightcolor=ACCENT,
                        darkcolor=ACCENT)
        self.progress = ttk.Progressbar(
            self.body, style="Accent.Horizontal.TProgressbar",
            mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=8)
        self.log_text = tk.Text(
            self.body, bg="#000000", fg=MUTED, font=("Consolas", 9),
            relief="flat", height=14, wrap="word", state="disabled")
        self.log_text.pack(fill="both", expand=True)
        self.next_btn.config(text="Installing…", state="disabled")
        self.back_btn.config(state="disabled")
        self.cancel_btn.config(state="disabled")

    def page_finish(self):
        self._label(self.body, "TeleDrive is installed 🎉", 18, bold=True)
        dest = self.installed_dest or Path(self.dest_var.get())
        card = self._card(self.body)
        lines = [f"Installed in:  {dest}",
                 f"App:  {dest / EXE_NAME}",
                 f"Logs, config, index and cache:  {dest}"]
        if self.opt_vars["startup"].get():
            lines.append("Run on start: ON — TeleDrive will open and "
                         "mount your drive every time you turn on the PC.")
        else:
            lines.append("Run on start: OFF — open TeleDrive from the "
                         "shortcut whenever you need the drive.")
        for text in lines:
            tk.Label(card, text=text, bg=CARD, fg=TEXT,
                     font=(FONT, 11), wraplength=640,
                     justify="left").pack(anchor="w", pady=3)
        self._label(
            self.body,
            "First time in the app: paste your Bot Token + Chat ID, "
            "click Save Config, then Mount Drive. Your drive appears "
            "as T: in File Explorer.", 11, MUTED)
        self.next_btn.config(text="Launch TeleDrive"
                             if self.opt_vars["launch"].get()
                             else "Finish")

    # -- navigation --------------------------------------------------
    def on_back(self):
        order = ["welcome", "location", "options"]
        if self.page in order and order.index(self.page) > 0:
            self.show_page(order[order.index(self.page) - 1])

    def on_cancel(self):
        if self.installing:
            return
        self.destroy()

    def on_next(self):
        if self.page == "welcome":
            self.show_page("location")
        elif self.page == "location":
            try:
                dest = validate_install_dir(self.dest_var.get())
            except InstallError as e:
                self.show_error(e, retry=lambda: self.show_page(
                    "location"))
                return
            self.dest_var.set(str(dest))
            self.show_page("options")
        elif self.page == "options":
            self.start_install()
        elif self.page == "finish":
            if self.opt_vars["launch"].get() and self.installed_dest:
                try:
                    launch_app(self.installed_dest)
                except OSError:
                    messagebox.showerror(
                        "TeleDrive could not be opened",
                        "TeleDrive installed, but opening it failed.\n\n"
                        "What to do: open it from the Desktop shortcut, "
                        f"or from:\n{self.installed_dest / EXE_NAME}")
            self.destroy()

    # -- install thread ----------------------------------------------
    def start_install(self):
        self.installing = True
        self.last_error = None
        self.show_page("installing")
        dest = Path(self.dest_var.get()).expanduser()
        options = {k: v.get() for k, v in self.opt_vars.items()}

        def progress(step, total, label):
            self._queue.put(("progress", (step, total, label)))

        def worker():
            try:
                installed = run_install(dest, options, self.log,
                                        progress)
                self._queue.put(("done", installed))
            except InstallError as e:
                self.log.log(f"ERROR {e.code} at {e.step}: {e.what}")
                self._queue.put(("error", e))
            except Exception:
                self.log.log_traceback()
                self._queue.put(("error", InstallError(
                    "TD-UNKNOWN-01", "Installing TeleDrive",
                    "Something unexpected happened",
                    "TeleDrive Setup hit an unexpected problem.",
                    "The exact cause was written to the log file.",
                    "Click Retry. If it happens again, restart the "
                    "PC and run Setup once more; send the log file "
                    "if you ask for help.")))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self):
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "log" and hasattr(self, "log_text"):
                    try:
                        self.log_text.config(state="normal")
                        self.log_text.insert("end", payload + "\n")
                        self.log_text.see("end")
                        self.log_text.config(state="disabled")
                    except tk.TclError:
                        pass
                elif kind == "progress" and hasattr(self, "progress"):
                    step, total, label = payload
                    self.progress.config(value=step * 100 / total)
                    self.progress_label.config(
                        text=f"Step {step} of {total}: {label}")
                elif kind == "done":
                    self.installing = False
                    self.installed_dest = payload
                    self.show_page("finish")
                elif kind == "error":
                    self.installing = False
                    self.last_error = payload
                    self.show_error(payload, retry=self.start_install)
        except queue.Empty:
            pass
        try:
            if self.winfo_exists():
                self.after(100, self._poll)
        except tk.TclError:
            pass

    # -- friendly error dialog ---------------------------------------
    def show_error(self, error, retry=None):
        log_path = self.log.path or (
            Path(self.dest_var.get()).expanduser() / LOG_NAME)
        win = tk.Toplevel(self)
        win.title(error.title)
        win.configure(bg=BG)
        win.geometry("560x440")
        win.minsize(560, 440)
        win.maxsize(560, 440)
        win.resizable(False, False)
        win.transient(self)
        self.update_idletasks()
        x = self.winfo_rootx() + (self.WIDTH - 560) // 2
        y = self.winfo_rooty() + (self.HEIGHT - 440) // 2
        win.geometry(f"560x440+{max(0, x)}+{max(0, y)}")
        win.grab_set()
        btns = tk.Frame(win, bg=BG)
        btns.pack(side="bottom", fill="x", padx=24, pady=20)
        tk.Label(win, text="⚠  " + error.title, bg=BG, fg=AMBER,
                 font=(FONT, 15, "bold"), wraplength=500,
                 justify="left").pack(anchor="w", padx=24, pady=(20, 8))
        tk.Label(win, text=error.friendly_text(log_path), bg=BG,
                 fg=TEXT, font=(FONT, 11), wraplength=500,
                 justify="left").pack(anchor="w", padx=24)

        def do_retry():
            win.destroy()
            if retry:
                retry()
            else:
                self.show_page("options")

        def do_close():
            win.destroy()
            self.show_page("options")

        close_btn = self._button(btns, "Close", do_close, primary=False)
        close_btn.pack(side="right")
        if error.retryable:
            retry_btn = self._button(btns, "Retry", do_retry,
                                     primary=True)
            retry_btn.pack(side="right", padx=(0, 10))
        win.protocol("WM_DELETE_WINDOW", do_close)


def self_test():
    """Headless logic checks (no GUI, no installs)."""
    assert STARTUP_LABEL == ("Run on start (select for running it all "
                             "the time you turn on the PC)"), STARTUP_LABEL
    assert DESKTOP_LABEL == "Create a desktop shortcut"
    assert all(DEFAULT_OPTIONS.values()), DEFAULT_OPTIONS
    assert default_install_dir().name == "TeleDrive"
    assert parse_python_version("Python 3.11.9") == (3, 11)
    assert parse_python_version("Python 3.14.0") == (3, 14)
    assert parse_python_version("nope") is None
    for make in (err_no_internet,):
        e = make("Test step")
        assert e.code and e.step and e.title and e.what and e.why \
            and e.next_step
        assert "Traceback" not in e.friendly_text("x/install.log")
    for e in (err_python(), err_winfsp_declined(), err_winfsp_restart(),
              err_winfsp_download(), err_pip(), err_build(),
              err_folder_not_writable("C:/x"), err_disk_full("C:/x"),
              err_copy("C:/x"), err_shortcut(), err_startup(),
              err_already_running()):
        text = e.friendly_text("C:/TeleDrive/install.log")
        assert e.code in text and "What to do:" in text
        assert "install.log" in text and "Traceback" not in text
    with tempfile.TemporaryDirectory() as td:
        dest = validate_install_dir(Path(td) / "TeleDrive")
        log = InstallLog()
        log.set_path(dest / LOG_NAME)
        sync_config_startup(dest, True, log)
        cfg = json.loads((dest / CONFIG_NAME).read_text())
        assert cfg["startup"] is True and cfg["letter"] == "T"
        cfg["token"] = "keep-me"
        (dest / CONFIG_NAME).write_text(json.dumps(cfg))
        sync_config_startup(dest, False, log)
        cfg = json.loads((dest / CONFIG_NAME).read_text())
        assert cfg["startup"] is False and cfg["token"] == "keep-me"
        # install_system_files preserves config/index
        payload = Path(td) / "payload"; payload.mkdir()
        (payload / "logo.ico").write_bytes(b"ico")
        built = Path(td) / EXE_NAME; built.write_bytes(b"exe")
        (dest / INDEX_NAME).write_text('{"keep": 1}')
        install_system_files(built, payload, dest, log)
        assert (dest / EXE_NAME).read_bytes() == b"exe"
        assert json.loads((dest / INDEX_NAME).read_text()) == {"keep": 1}
        assert json.loads((dest / CONFIG_NAME).read_text())["token"] \
            == "keep-me"
    print("INSTALLER_SELF_TEST_OK")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--self-test" in argv:
        self_test()
        return 0
    page = "welcome"
    for a in argv:
        if a.startswith("--page="):
            page = a.split("=", 1)[1]
    if is_windows():
        try:
            import ctypes
            try:
                ctypes.windll.user32.SetProcessDpiAwarenessContext(
                    ctypes.c_void_p(-4))
            except Exception:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
    app = InstallerWizard(start_page=page)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
