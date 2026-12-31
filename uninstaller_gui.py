#!/usr/bin/env python3
"""
uninstaller_gui.py - TeleDrive by CKraft uninstaller.

Windows: built by the installer into TeleDrive-Uninstall.exe inside
the install folder (UNINSTALL.bat fallback); also Start Menu >
"Uninstall TeleDrive" and Windows Settings > Apps.
Linux: removes autostart .desktop + app files; data in
~/.config/teledrive. macOS: removes LaunchAgent; data in
~/Library/Application Support/TeleDrive (drag TeleDrive.app to
Trash to remove the app itself).

Removes: app, shortcuts, run-on-start entry. Asks whether to keep
config/index/cache (default: keep, so a later reinstall restores
the setup). NEVER deletes files in Telegram. Python and the
filesystem driver (WinFsp/macFUSE/fuse3) are left installed.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

APP_NAME = "TeleDrive"
APP_VERSION = "1.1.0"
EXE_NAME = "TelegramDrive.exe"
UNINSTALL_EXE = "TeleDrive-Uninstall.exe"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "TelegramDrive"
UNINSTALL_KEY = (r"Software\Microsoft\Windows\CurrentVersion"
                 r"\Uninstall\TeleDrive")
# Program files removed always. Data files are kept unless the user
# unticks "Keep my TeleDrive data".
PROGRAM_FILES = [EXE_NAME, UNINSTALL_EXE, "UNINSTALL.bat",
                 "TeleDrive", "TeleDrive-Linux.AppImage",
                 "uninstall.sh", "logo.ico",
                 "logo.png", "ckraft-mark.png", "ckraft-wordmark.png",
                 "USER_MANUAL.pdf", "USER_MANUAL.md",
                 "TeleDrive-Setup-Guide.pdf", "version_info.txt"]
DATA_FILES = ["telegram_drive_config.json",
              "telegram_drive_index.json",
              "telegram_drive_config.json.bak"]
DATA_DIRS = ["telegram_drive_cache"]
BG, CARD, BORDER = "#050508", "#0A0A0F", "#262633"
TEXT, MUTED, ACCENT, ACCENT_H = "#FFFFFF", "#A7A7B8", "#8220FF", "#9D4DFF"
RED, GREEN = "#E5534B", "#31C453"
FONT = ("Segoe UI" if sys.platform == "win32" else
        "Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans")
IS_MAC = sys.platform == "darwin"


def enable_dpi_awareness():
    if sys.platform != "win32":
        return
    try:
        import ctypes
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(
                ctypes.c_void_p(-4))
            return
        except Exception:
            pass
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            return
        except Exception:
            pass
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def is_windows():
    return sys.platform == "win32"


def registry_install_dir():
    if not is_windows():
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            UNINSTALL_KEY) as k:
            val, _ = winreg.QueryValueEx(k, "InstallLocation")
        return Path(val) if val else None
    except OSError:
        return None


def posix_data_dir():
    if IS_MAC:
        return (Path.home() / "Library" / "Application Support"
                / "TeleDrive")
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    return (Path(xdg) if xdg else Path.home() / ".config") / "teledrive"


def find_install_dir(argv):
    for a in argv:
        if a.startswith("--install-dir="):
            return Path(a.split("=", 1)[1])
    here = (Path(sys.executable).resolve().parent
            if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent)
    if (here / EXE_NAME).exists() or (here / DATA_FILES[0]).exists():
        return here
    reg = registry_install_dir()
    if reg:
        return reg
    if not is_windows():
        return posix_data_dir()
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / "TeleDrive" if local else Path.home() / "TeleDrive"


def maybe_relocate(argv, install_dir):
    """If running from inside the install folder, copy self to TEMP
    and relaunch there so program files (incl. this exe) can be
    deleted. Returns True if relaunched (caller should exit)."""
    if "--from-temp" in argv:
        return False
    me = (Path(sys.executable).resolve()
          if getattr(sys, "frozen", False)
          else Path(__file__).resolve())
    try:
        if me.parent.resolve() != install_dir.resolve():
            return False
    except OSError:
        return False
    try:
        tmp = Path(tempfile.mkdtemp(prefix="teledrive-uninstall-"))
        if getattr(sys, "frozen", False):
            copy = tmp / UNINSTALL_EXE
            shutil.copy2(me, copy)
            cmd = [str(copy)]
        else:
            copy = tmp / "uninstaller_gui.py"
            shutil.copy2(me, copy)
            cmd = [sys.executable, str(copy)]
        cmd += ["--from-temp", f"--install-dir={install_dir}"]
        subprocess.Popen(cmd, cwd=str(tmp), close_fds=True)
        return True
    except OSError:
        return False  # stay; locked-file path will explain itself


def _ps(script, env_extra=None):
    env = dict(os.environ, **(env_extra or {}))
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-Command", script], capture_output=True, text=True, env=env)


def remove_shortcuts(log):
    if not is_windows():
        # Linux: autostart + app-menu .desktop. macOS: LaunchAgent.
        targets = []
        if IS_MAC:
            targets = [Path.home() / "Library" / "LaunchAgents"
                       / "com.ckraft.teledrive.plist"]
        else:
            xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
            cfg = Path(xdg) if xdg else Path.home() / ".config"
            targets = [cfg / "autostart" / "teledrive.desktop",
                       Path.home() / ".local" / "share" / "applications"
                       / "teledrive.desktop"]
        for t in targets:
            try:
                t.unlink(missing_ok=True)
                log(f"Removed {t.name}")
            except OSError:
                pass
        return
    _ps("$d=[Environment]::GetFolderPath('Desktop'); "
        "Remove-Item \"$d\\TeleDrive.lnk\" -Force "
        "-ErrorAction SilentlyContinue; "
        "$m=[Environment]::GetFolderPath('Programs'); "
        "Remove-Item \"$m\\TeleDrive.lnk\" -Force "
        "-ErrorAction SilentlyContinue; "
        "Remove-Item \"$m\\Uninstall TeleDrive.lnk\" -Force "
        "-ErrorAction SilentlyContinue")
    log("Desktop + Start Menu shortcuts removed.")


def remove_registry(log):
    if not is_windows():
        log("Start-on-login entry removed (see above).")
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as k:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except FileNotFoundError:
                pass
    except OSError:
        pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except OSError:
        pass
    log("Run-on-start + Settings > Apps entries removed.")


def stop_app(log):
    """Stop TeleDrive so the drive unmounts and files unlock."""
    if not is_windows():
        mp = str(Path.home() / "TeleDrive")
        for cmd in (["umount", mp] if IS_MAC else
                    ["fusermount3", "-u", mp], ["fusermount", "-u", mp]):
            try:
                subprocess.run(cmd, capture_output=True, timeout=15)
            except (OSError, subprocess.TimeoutExpired):
                pass
        log("TeleDrive folder unmounted (quit the app if still open).")
        return
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}"],
                         capture_output=True, text=True)
    if EXE_NAME.lower() in (out.stdout or "").lower():
        log("Closing TeleDrive (drive will unmount)...")
        subprocess.run(["taskkill", "/IM", EXE_NAME, "/F"],
                       capture_output=True)
        time.sleep(2)
    log("TeleDrive closed.")


def run_uninstall(install_dir, keep_data, log):
    """Core removal. Returns (ok, friendly_message)."""
    install_dir = Path(install_dir)
    problems = []
    try:
        stop_app(log)
    except Exception as e:  # never crash the uninstaller
        problems.append(f"closing TeleDrive ({e})")
    try:
        remove_shortcuts(log)
    except Exception as e:
        problems.append(f"shortcuts ({e})")
    try:
        remove_registry(log)
    except Exception as e:
        problems.append(f"registry entries ({e})")
    for name in PROGRAM_FILES:
        p = install_dir / name
        try:
            if p.exists():
                p.unlink()
                log(f"Removed {name}")
        except OSError:
            problems.append(f"{name} was locked")
    if not keep_data:
        for name in DATA_FILES + ["install.log", "telegram_drive.log"]:
            try:
                (install_dir / name).unlink(missing_ok=True)
            except OSError:
                problems.append(f"{name} was locked")
        for name in DATA_DIRS:
            shutil.rmtree(install_dir / name, ignore_errors=True)
        log("Config, index, cache and logs removed.")
        # Remove folder itself if now empty.
        try:
            install_dir.rmdir()
        except OSError:
            pass
    else:
        log("Kept your data (config, file index, cache) in "
            f"{install_dir} — reinstalling later restores your setup.")
    if problems:
        return False, (
            "TeleDrive was mostly removed, but some parts could not "
            "be deleted: " + "; ".join(problems) + ".\n\n"
            "Likely cause: a file was still open or locked.\n\n"
            "What to do: restart the computer, then delete the TeleDrive "
            f"folder ({install_dir}) manually if it remains. "
            "Your files in Telegram are untouched either way.\n\n"
            "Error code: TD-UNINSTALL-01")
    return True, (
        "TeleDrive has been removed from this computer.\n\n"
        + ("Your config, file index and cache were kept in:\n"
           f"{install_dir}\nReinstalling later restores your setup.\n\n"
           if keep_data else
           "Local config, index and cache were also removed. "
           "Without the index file, TeleDrive cannot list your "
           "Telegram files after a reinstall.\n\n")
        + "Your files in Telegram were NOT deleted.\n"
          "Python and the filesystem driver (WinFsp/macFUSE/fuse3) "
          "were left installed (other apps may use them)."
          + ("\nDrag TeleDrive.app from Applications to the Trash "
             "to remove the app itself." if IS_MAC else ""))


class Uninstaller(tk.Tk):
    def __init__(self, install_dir):
        super().__init__()
        self.install_dir = Path(install_dir)
        self.title("Uninstall TeleDrive • by CKraft")
        self.configure(bg=BG)
        self.resizable(False, False)
        w, h = 560, 470
        x = max(0, (self.winfo_screenwidth() - w) // 2)
        y = max(0, (self.winfo_screenheight() - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")
        tk.Frame(self, bg=ACCENT, height=4).pack(fill="x")
        tk.Label(self, text="Uninstall TeleDrive", bg=BG, fg=TEXT,
                 font=(FONT, 20, "bold")).pack(anchor="w", padx=28,
                                                pady=(22, 2))
        tk.Label(self, text="by CKraft", bg=BG, fg=ACCENT_H,
                 font=(FONT, 10, "bold")).pack(anchor="w", padx=28)
        tk.Label(
            self, bg=BG, fg=MUTED, font=(FONT, 10), justify="left",
            wraplength=500,
            text=("This removes TeleDrive, its shortcuts and "
                  "run-on-start entry. The drive will unmount.\n\n"
                  "Your files in Telegram will NOT be deleted.\n\n"
                  f"Folder: {self.install_dir}"),
        ).pack(anchor="w", padx=28, pady=(14, 10))
        self.keep_var = tk.BooleanVar(value=True)
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("Dark.TCheckbutton", background=BG,
                     foreground=TEXT, font=(FONT, 10))
        st.map("Dark.TCheckbutton", background=[("active", BG)])
        ttk.Checkbutton(
            self, variable=self.keep_var, style="Dark.TCheckbutton",
            text="Keep my TeleDrive data (config, file index, cache) "
                 "— recommended").pack(anchor="w", padx=28, pady=4)
        self.log_text = tk.Text(self, height=6, state="disabled",
                                wrap="word", bg="#000000", fg=TEXT,
                                relief="flat", padx=10, pady=8,
                                font=("Consolas", 9),
                                highlightbackground=BORDER,
                                highlightthickness=1)
        self.log_text.pack(fill="x", padx=28, pady=(12, 0))
        btns = tk.Frame(self, bg=BG)
        btns.pack(side="bottom", fill="x", padx=28, pady=20)
        self.cancel_btn = tk.Button(
            btns, text="Cancel", command=self.destroy, bg=CARD,
            fg=TEXT, activebackground="#262633",
            activeforeground=TEXT, relief="flat", bd=0, cursor="hand2",
            font=(FONT, 10), padx=18, pady=9)
        self.cancel_btn.pack(side="left")
        self.go_btn = tk.Button(
            btns, text="Uninstall", command=self._confirm, bg=ACCENT,
            fg="white", activebackground=ACCENT_H,
            activeforeground="white", relief="flat", bd=0,
            cursor="hand2", font=(FONT, 10, "bold"), padx=22, pady=9)
        self.go_btn.pack(side="right")

    def log(self, msg):
        def _add():
            self.log_text.config(state="normal")
            self.log_text.insert("end", msg + "\n")
            self.log_text.see("end")
            self.log_text.config(state="disabled")
        self.after(0, _add)

    def _confirm(self):
        if not messagebox.askyesno(
                "Uninstall TeleDrive",
                "Remove TeleDrive from this computer?\n\n"
                "The drive will unmount. Your files in Telegram "
                "stay untouched."):
            return
        self.go_btn.config(state="disabled", text="Uninstalling...")
        self.cancel_btn.config(state="disabled")

        def work():
            ok, msg = run_uninstall(self.install_dir,
                                    self.keep_var.get(), self.log)
            def done():
                if ok:
                    messagebox.showinfo("TeleDrive uninstalled", msg)
                else:
                    messagebox.showwarning("Almost done", msg)
                self.destroy()
            self.after(0, done)
        threading.Thread(target=work, daemon=True).start()


def self_test():
    import tempfile as tf
    with tf.TemporaryDirectory() as td:
        d = Path(td)
        for name in PROGRAM_FILES + DATA_FILES:
            (d / name).write_text("x")
        (d / "telegram_drive_cache").mkdir()
        (d / "telegram_drive_cache" / "c.bin").write_text("x")
        logs = []
        ok, msg = run_uninstall(d, keep_data=True, log=logs.append)
        assert ok, msg
        assert not (d / EXE_NAME).exists()
        assert not (d / UNINSTALL_EXE).exists()
        assert (d / DATA_FILES[0]).exists()       # config kept
        assert (d / "telegram_drive_cache").exists()
        ok, msg = run_uninstall(d, keep_data=False, log=logs.append)
        assert ok and not (d / DATA_FILES[0]).exists()
        assert "NOT deleted" in msg
    print("UNINSTALLER_SELF_TEST_OK")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--self-test" in argv:
        self_test()
        return 0
    install_dir = find_install_dir(argv)
    if maybe_relocate(argv, install_dir):
        return 0
    enable_dpi_awareness()
    app = Uninstaller(install_dir)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
