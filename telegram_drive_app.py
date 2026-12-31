#!/usr/bin/env python3
"""
telegram_drive_app.py - TeleDrive by CKraft, GUI (Windows/macOS/Linux).

Tkinter GUI. Reuses telegram_drive.py logic
(official Telegram Bot API only, 19 MB chunks, SHA-256 verified downloads).

Config: telegram_drive_config.json next to the .exe on Windows,
~/.config/teledrive on Linux, ~/Library/Application Support/TeleDrive
on macOS. The bot token is typed into the masked field in this window
only - never paste it into chat.

Permanent mount: closing the window (X) hides to the system tray/menu
bar and the drive stays mounted (T: on Windows, ~/TeleDrive folder on
Linux/macOS). Tray menu -> Exit truly unmounts and quits. With
"Start on login + auto-mount" on (default), the app launches at login
and mounts automatically if config is saved.
"""
import contextlib
import json
import os
import queue
import re
import sys
import threading
import time
import traceback
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import telegram_drive as td
import telegram_drive_mount as tdm

CONFIG_NAME = "telegram_drive_config.json"

# --- CKraft logo palette -------------------------------------------------
# Extracted from the supplied CKraft logo: purple, black, white.
BG       = "#050508"   # window background (CKraft black)
BLACK    = "#000000"
CARD     = "#0A0A0F"   # card sections (near-black surface)
CARD_HI  = "#12121A"   # hover / raised surface
ENTRY_BG = "#000000"
BORDER   = "#262633"
TEXT     = "#FFFFFF"
MUTED    = "#A7A7B8"
ACCENT   = "#8220FF"   # CKraft purple (primary)
ACCENT_H = "#9D4DFF"   # lighter purple (hover)
GREEN    = "#31C453"   # success status dot only
RED      = "#E5534B"   # error status dot only
FONT     = ("Segoe UI" if sys.platform == "win32" else
            "Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans")


def app_dir():
    """Folder containing the .exe when frozen, else this script."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_NAME = "TeleDrive"
APP_BYLINE = "by CKraft"
APP_VERSION = "1.1.0"  # single source of truth for version
UPDATE_API = ("https://api.github.com/repos/ckraftindia/TeleDrive"
              "/releases/latest")
UPDATE_ASSETS = {"win32": "TeleDrive-Setup.exe",
                 "darwin": "TeleDrive-macOS.dmg",
                 "linux": "TeleDrive-Linux.AppImage"}
UPDATE_ASSET = UPDATE_ASSETS.get(
    sys.platform, UPDATE_ASSETS["linux"] if sys.platform.startswith("linux")
    else "TeleDrive-Setup.exe")
IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
OS_NAME = "Windows" if IS_WINDOWS else "macOS" if IS_MAC else "Linux"
MOUNT_LABEL = "T:" if IS_WINDOWS else "~/TeleDrive"


def _version_tuple(v):
    parts = []
    for chunk in str(v).lstrip("vV").split("."):
        num = "".join(c for c in chunk if c.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts) or (0,)


def is_newer_version(latest, current=APP_VERSION):
    a, b = _version_tuple(latest), _version_tuple(current)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def fetch_latest_release(timeout=8):
    """(version, setup_url) from GitHub, or raise. No token needed."""
    req = urllib.request.Request(
        UPDATE_API, headers={"Accept": "application/vnd.github+json",
                             "User-Agent": f"TeleDrive/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    version = str(data.get("tag_name", "")).lstrip("vV")
    url = None
    for asset in data.get("assets", []):
        if asset.get("name") == UPDATE_ASSET:
            url = asset.get("browser_download_url")
    if url is None:  # tolerate renamed assets for this OS
        suffix = {"win32": ".exe", "darwin": ".dmg"}.get(
            sys.platform, ".AppImage")
        for asset in data.get("assets", []):
            if str(asset.get("name", "")).endswith(suffix):
                url = asset.get("browser_download_url")
    return version, url


def enable_dpi_awareness():
    """Windows HiDPI: render at native resolution instead of letting
    Windows bitmap-scale (blurry/ghosting) the Tk window. Must run
    before the Tk root is created. No-op elsewhere."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        try:
            # Per-monitor DPI aware v2 (Windows 10 1703+)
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


def resource_path(name):
    """Bundled resource (PyInstaller _MEIPASS) or next to the app."""
    bundled = Path(getattr(sys, "_MEIPASS", "")) / name
    if bundled.exists():
        return bundled
    return app_dir() / name


def load_logo_image(size):
    """TeleDrive logo as a Tk image at size x size, or None."""
    path = resource_path("logo.png")
    if not path.exists():
        return None
    try:
        from PIL import Image, ImageTk
        img = Image.open(path).convert("RGBA").resize(
            (size, size), Image.LANCZOS)
        return ImageTk.PhotoImage(img)
    except Exception:
        pass
    try:
        img = tk.PhotoImage(file=str(path))
        factor = max(1, img.width() // size)
        return img.subsample(factor, factor)
    except Exception:
        return None


def load_image_width(name, width):
    """Bundled image as a Tk image scaled to width, aspect kept."""
    path = resource_path(name)
    if not path.exists():
        return None
    try:
        from PIL import Image, ImageTk
        img = Image.open(path).convert("RGBA")
        h = max(1, int(img.height * width / img.width))
        return ImageTk.PhotoImage(
            img.resize((width, h), Image.LANCZOS))
    except Exception:
        return None


# Keep the file index next to the exe too (PyInstaller onefile extracts
# __file__ to a temp folder, so telegram_drive's default would be lost).
td.index_path = lambda: tdm.data_dir() / td.INDEX_NAME


def _install_crash_logging():
    """Send unhandled exceptions to telegram_drive.log instead of
    vanishing (windowed .exe has no console to print to)."""
    def hook(exc_type, exc, tb):
        tdm.file_log(tdm.data_dir(), "UNHANDLED:\n" + "".join(
            traceback.format_exception(exc_type, exc, tb)))
    sys.excepthook = hook
    if hasattr(threading, "excepthook"):
        threading.excepthook = lambda a: hook(
            a.exc_type, a.exc_value, a.exc_traceback)


_install_crash_logging()


def config_path():
    tdm.data_dir().mkdir(parents=True, exist_ok=True)
    return tdm.data_dir() / CONFIG_NAME


def load_config():
    cfg = {"token": "", "chat_id": "", "startup": True, "letter": "T",
           "post_manifest": False, "last_update_check": 0}
    p = config_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            cfg["token"] = str(data.get("token", ""))
            cfg["chat_id"] = str(data.get("chat_id", ""))
            cfg["startup"] = bool(data.get("startup", True))
            cfg["post_manifest"] = bool(data.get("post_manifest", False))
            cfg["last_update_check"] = float(
                data.get("last_update_check", 0) or 0)
            letter = str(data.get("letter", "T")).strip().upper()[:1]
            if letter.isalpha():
                cfg["letter"] = letter
        except (json.JSONDecodeError, OSError):
            pass
    # Environment variables (CLI setup) fill any blanks.
    cfg["token"] = cfg["token"] or os.environ.get("TELEGRAM_BOT_TOKEN", "")
    cfg["chat_id"] = cfg["chat_id"] or os.environ.get("TELEGRAM_CHAT_ID", "")
    return cfg


def save_config(token, chat_id, startup=None, letter=None,
                post_manifest=None):
    cfg = load_config()
    cfg["token"] = token
    cfg["chat_id"] = chat_id
    if startup is not None:
        cfg["startup"] = bool(startup)
    if letter:
        cfg["letter"] = str(letter).strip().upper()[:1] or "T"
    if post_manifest is not None:
        cfg["post_manifest"] = bool(post_manifest)
    config_path().write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


# ------------------------------------------------------- start on login
# Windows: HKCU Run key. Linux: ~/.config/autostart/teledrive.desktop.
# macOS: ~/Library/LaunchAgents/com.ckraft.teledrive.plist.
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "TelegramDrive"
MAC_LABEL = "com.ckraft.teledrive"


def _launch_argv():
    """Argv that relaunches this app (frozen exe/app, or python+script)."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        if IS_MAC and ".app/Contents/MacOS/" in str(exe):
            return ["/usr/bin/open", "-a",
                    str(exe).split(".app/Contents/MacOS/")[0] + ".app"]
        return [str(exe)]
    if IS_WINDOWS:
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        exe = pythonw if pythonw.exists() else Path(sys.executable)
        return [str(exe), str(Path(__file__).resolve())]
    return [sys.executable, str(Path(__file__).resolve())]


def startup_command():
    """Quoted command line for Windows Run / .desktop Exec."""
    return " ".join(f'"{a}"' for a in _launch_argv())


def _linux_autostart_path():
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "autostart" / "teledrive.desktop"


def _mac_launchagent_path():
    return (Path.home() / "Library" / "LaunchAgents"
            / f"{MAC_LABEL}.plist")


def apply_startup(enabled):
    """Add/remove start-on-login for this OS. Returns a status string."""
    try:
        if IS_WINDOWS:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as key:
                if enabled:
                    winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ,
                                      startup_command())
                    return "Will start with Windows and auto-mount at login."
                try:
                    winreg.DeleteValue(key, RUN_NAME)
                except FileNotFoundError:
                    pass
                return "Removed from Windows startup."
        if IS_MAC:
            path = _mac_launchagent_path()
            if not enabled:
                path.unlink(missing_ok=True)
                return "Removed from macOS login items."
            import plistlib
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "wb") as f:
                plistlib.dump(
                    {"Label": MAC_LABEL,
                     "ProgramArguments": _launch_argv(),
                     "RunAtLoad": True}, f)
            return "Will start at macOS login and auto-mount ~/TeleDrive."
        path = _linux_autostart_path()  # Linux
        if not enabled:
            path.unlink(missing_ok=True)
            return "Removed from Linux autostart."
        path.parent.mkdir(parents=True, exist_ok=True)
        icon = resource_path("logo.png")
        path.write_text(
            "[Desktop Entry]\nType=Application\nName=TeleDrive\n"
            "Comment=TeleDrive by CKraft - Telegram channel as a disk\n"
            f"Exec={startup_command()}\n"
            f"Icon={icon}\nTerminal=false\n"
            "X-GNOME-Autostart-enabled=true\n", encoding="utf-8")
        return "Will start at Linux login and auto-mount ~/TeleDrive."
    except OSError as e:
        return f"Could not update start-on-login: {e}"


def startup_enabled():
    try:
        if IS_WINDOWS:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.QueryValueEx(key, RUN_NAME)
            return True
        if IS_MAC:
            return _mac_launchagent_path().exists()
        return _linux_autostart_path().exists()
    except OSError:
        return False


# ------------------------------------------------------- single instance
_mutex_handle = None


def acquire_single_instance():
    """True if we are the only copy. Windows named mutex; lock file else."""
    global _mutex_handle
    if sys.platform == "win32":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            _mutex_handle = kernel32.CreateMutexW(
                None, False, "TelegramDriveSingleInstance")
            return kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS
        except Exception:
            return True
    try:
        import fcntl
        tdm.data_dir().mkdir(parents=True, exist_ok=True)
        _mutex_handle = open(tdm.data_dir() / ".telegram_drive.lock", "w")
        fcntl.flock(_mutex_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except (OSError, ImportError):
        return False


# ------------------------------------------------------- tray icon image
def make_tray_image():
    """Tray icon from logo.png (same artwork as exe/header).
    Falls back to a drawn CKraft-purple circle + paper plane if no logo/Pillow."""
    path = resource_path("logo.png")
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    if path.exists():
        try:
            return Image.open(path).convert("RGBA").resize(
                (64, 64), Image.LANCZOS)
        except Exception:
            pass
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([2, 2, 62, 62], fill=(130, 32, 255, 255))  # #8220FF
    d.polygon([(14, 32), (50, 16), (38, 50), (30, 38)],
              fill=(255, 255, 255, 255))
    d.polygon([(30, 38), (38, 50), (34, 34)], fill=(157, 77, 255, 255))  # #9D4DFF
    return img


class QueueWriter:
    """File-like object that sends print() output to the GUI log queue."""

    def __init__(self, q):
        self.q = q
        self.buf = ""

    def write(self, text):
        self.buf += text
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.q.put(("log", line.rstrip()))
        return len(text)

    def flush(self):
        if self.buf.strip():
            self.q.put(("log", self.buf.rstrip()))
        self.buf = ""


PART_RE = re.compile(r"part (\d+)/(\d+)")


class TelegramDriveApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"TeleDrive {APP_VERSION} • by CKraft")
        self.configure(bg=BG)
        # FHD-first responsive layout: roomy 1280x880 on 1920x1080,
        # still fits 1366x768 laptops. Sidebar fixed, main expands.
        self.minsize(960, 640)
        self.update_idletasks()
        # Tk font scaling from real DPI (96dpi = 1.0) so text stays
        # crisp and correctly sized on scaled FHD displays.
        try:
            dpi = self.winfo_fpixels("1i")
            if dpi > 0:
                self.tk.call("tk", "scaling", max(1.0, dpi / 72.0))
        except tk.TclError:
            pass
        w = min(1280, max(960, self.winfo_screenwidth() - 64))
        h = min(880, max(640, self.winfo_screenheight() - 96))
        x = max(0, (self.winfo_screenwidth() - w) // 2)
        y = max(0, (self.winfo_screenheight() - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")

        self.q = queue.Queue()
        self.busy = False
        self.watch_stop = threading.Event()
        self.watch_thread = None
        self.mount = None
        self.tray = None
        self._tray_notified = False
        self._exiting = False
        self._logo_refs = []
        self.activity_items = []
        self._activity_wrap = 250
        # --- flicker guards: last-applied UI values -----------------
        # Widgets are only reconfigured when a value actually
        # changes; idle poll cycles touch nothing on screen.
        self._ui_cache = {}
        self._sync_cache = None
        self._conn_cache = None
        self._list_sig = None
        self._activity_sig = None
        self._activity_rows = []
        self._hero_size = None
        self._hero_after = None
        self._hero_grad_img = None
        self._hero_grad_item = None
        self._activity_after = None
        self._progress_cache = None

        cfg = load_config()
        self._build_ui(cfg)
        _icon = load_logo_image(64)
        if _icon is not None:
            self._logo_refs.append(_icon)
            try:
                self.iconphoto(True, _icon)
            except tk.TclError:
                pass
        self.refresh_list()
        self.log(f"Debug log: {tdm.log_file_path(tdm.data_dir())} "
                 "(send this file if the drive crashes)")
        self.after(500, self._poll_queue)
        self.after(5000, self._mount_watchdog)
        if cfg["token"] and cfg["chat_id"]:
            self.log("Config loaded. Ready.")
        else:
            self.log("First time? Paste your Bot Token and Chat ID above, "
                     "click Save Config. See README.md for setup.")
        self._start_tray()
        # Silent update check at most once a day (offline = no-op).
        if time.time() - float(cfg.get("last_update_check", 0)) > 86400:
            self.after(3000, lambda: self.check_for_updates())
        # Auto-mount on start (login launch) if config saved.
        if (cfg["token"] and cfg["chat_id"]
                and cfg.get("startup", True)
                and not os.environ.get("TELEGRAM_DRIVE_NO_AUTOMOUNT")):
            self.log("Auto-mounting drive...")
            self.after(600, self.on_toggle_mount)

    # ------------------------------------------------------------ UI
    def _styles(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("TCombobox", fieldbackground=ENTRY_BG, background=CARD_HI,
                     foreground=TEXT, arrowcolor=ACCENT, bordercolor=BORDER,
                     lightcolor=BORDER, darkcolor=BORDER, padding=4,
                     font=(FONT, 10))
        st.map("TCombobox",
               fieldbackground=[("readonly", ENTRY_BG), ("disabled", CARD)],
               foreground=[("readonly", TEXT), ("disabled", MUTED)])
        st.configure("Treeview", background=CARD, fieldbackground=CARD,
                     foreground=TEXT, borderwidth=0, rowheight=27,
                     font=(FONT, 10))
        st.configure("Treeview.Heading", background=CARD_HI, foreground=MUTED,
                     borderwidth=0, font=(FONT, 9, "bold"), padding=(8, 6))
        st.map("Treeview", background=[("selected", ACCENT)],
               foreground=[("selected", "white")])
        st.map("Treeview.Heading", background=[("active", CARD_HI)])
        st.configure("Accent.Horizontal.TProgressbar", troughcolor=ENTRY_BG,
                     background=ACCENT, borderwidth=0, thickness=10)
        st.configure("Dark.Vertical.TScrollbar", background=CARD_HI,
                     troughcolor=CARD, borderwidth=0, arrowcolor=MUTED)
        st.configure("Dark.TCheckbutton", background=CARD, foreground=MUTED,
                     font=(FONT, 9))
        st.map("Dark.TCheckbutton", background=[("active", CARD)],
               foreground=[("active", TEXT)])

    def _card(self, parent, title=None, accent=False):
        outer = tk.Frame(parent, bg=CARD, highlightbackground=BORDER,
                         highlightthickness=1)
        if accent:
            tk.Frame(outer, bg=ACCENT, height=3).pack(fill="x")
        if title:
            tk.Label(outer, text=title.upper(), bg=CARD, fg=MUTED,
                     font=(FONT, 8, "bold")).pack(
                         anchor="w", padx=14, pady=(10, 2))
        body = tk.Frame(outer, bg=CARD)
        body.pack(fill="both", expand=True, padx=14,
                  pady=(2, 12) if title else 12)
        outer.body = body
        return body

    def _button(self, parent, text, command, primary=False, big=False,
                sidebar=False):
        bg = ACCENT if primary else ("#12121A" if sidebar else CARD_HI)
        hover = ACCENT_H if primary else "#262633"
        b = tk.Button(parent, text=text, command=command, bg=bg, fg="white",
                      activebackground=hover, activeforeground="white",
                      disabledforeground=MUTED, relief="flat", bd=0,
                      cursor="hand2", anchor="w" if sidebar else "center",
                      font=(FONT, 11 if big else 10,
                            "bold" if primary else "normal"),
                      padx=22 if big else 14, pady=10 if big else 7)
        b.bind("<Enter>", lambda e: b.config(bg=hover)
               if str(b["state"]) != "disabled" else None)
        b.bind("<Leave>", lambda e: b.config(bg=bg))
        return b

    def _entry(self, parent, var, show=""):
        return tk.Entry(parent, textvariable=var, show=show, bg=ENTRY_BG,
                        fg=TEXT, insertbackground=ACCENT, relief="flat",
                        highlightbackground=BORDER, highlightcolor=ACCENT,
                        highlightthickness=1, font=(FONT, 10), width=30)

    def _pill(self, parent, text, bg=ACCENT, fg=TEXT):
        return tk.Label(parent, text=text, bg=bg, fg=fg,
                        font=(FONT, 8, "bold"), padx=10, pady=3)

    def _gradient(self, canvas, w, h, c1, c2):
        """Hero gradient as ONE cached image item.

        v1.0.0 deleted and recreated ~w/4 rectangle items on every
        <Configure> event; Windows sends those constantly while
        resizing/scaling, which made the whole window flicker and
        ghost. Now: render once per size, reuse the image item."""
        if w < 2 or h < 2 or self._hero_size == (w, h):
            return
        self._hero_size = (w, h)
        img = None
        try:
            from PIL import Image, ImageTk
            def rgb(c):
                return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
            a, b = rgb(c1), rgb(c2)
            strip = Image.new("RGB", (256, 1))
            strip.putdata([tuple(int(a[j] + (b[j] - a[j]) * i / 255)
                                 for j in range(3))
                           for i in range(256)])
            img = ImageTk.PhotoImage(strip.resize((w, h)))
        except Exception:
            img = None
        if img is not None:
            self._hero_grad_img = img  # keep reference alive
            if canvas.type(self._hero_grad_item) != "image":
                canvas.delete(self._hero_grad_item)
                self._hero_grad_item = canvas.create_image(
                    0, 0, anchor="nw", image=img, tags="grad")
                # Raise every other item above the gradient image.
                for item in canvas.find_all():
                    if item != self._hero_grad_item:
                        canvas.tag_raise(item)
            else:
                canvas.itemconfig(self._hero_grad_item, image=img)
            return
        # Pillow missing: coarse 32-band fallback, still once per size.
        canvas.delete("grad")
        def rgb2(c):
            return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
        a, b = rgb2(c1), rgb2(c2)
        steps = 32
        for i in range(steps):
            t = i / (steps - 1)
            col = "#%02x%02x%02x" % tuple(
                int(a[j] + (b[j] - a[j]) * t) for j in range(3))
            canvas.create_rectangle(int(i * w / steps), 0,
                                    int((i + 1) * w / steps) + 1, h,
                                    fill=col, outline="", tags="grad")
        canvas.lower("grad")

    def _set(self, widget, **kw):
        """config() only for options whose value actually changed."""
        changed = {}
        for k, v in kw.items():
            key = (id(widget), k)
            if self._ui_cache.get(key) != v:
                self._ui_cache[key] = v
                changed[k] = v
        if changed:
            widget.config(**changed)
        return bool(changed)

    def _build_ui(self, cfg):
        self._styles()
        self.buttons = []
        self.activity_items = []

        root = tk.Frame(self, bg=BG)
        root.pack(fill="both", expand=True)

        # ---------- sidebar ----------
        side = tk.Frame(root, bg="#050508", width=240)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(side, bg=ACCENT, width=3).pack(side="right", fill="y")
        logo = load_image_width("ckraft-mark.png", 150)
        if logo is not None:
            self._logo_refs.append(logo)
            tk.Label(side, image=logo, bg="#050508").pack(pady=(24, 10))
        else:
            tk.Label(side, text="CK", bg=ACCENT, fg="white",
                     font=(FONT, 26, "bold"), width=3).pack(pady=(22, 8))
        tk.Label(side, text="TeleDrive", bg="#050508", fg="white",
                 font=(FONT, 22, "bold")).pack()
        tk.Label(side, text="by CKraft", bg="#050508", fg="#9D4DFF",
                 font=(FONT, 9, "bold")).pack(pady=(1, 4))
        tk.Label(side, text=f"Your Telegram channel\nas a {OS_NAME} disk",
                 bg="#050508", fg=MUTED, font=(FONT, 9),
                 justify="center").pack(pady=(0, 16))
        self.side_mount_pill = self._pill(side, "○  NOT MOUNTED")
        self.side_mount_pill.pack(pady=(0, 6))
        self.side_conn_pill = self._pill(side, "○  NOT CONFIGURED")
        self.side_conn_pill.pack(pady=(0, 18))
        for text, cmd in [("⬆   Upload File", self.on_upload_file),
                          ("🗂   Upload Folder", self.on_upload_folder),
                          ("👁   Watch Folder", self.on_toggle_watch),
                          ("↻   Refresh Files", lambda: self.refresh_list(force=True))]:
            b = self._button(side, text, cmd, sidebar=True)
            b.pack(fill="x", padx=16, pady=3)
            if "Watch" not in text:
                self.buttons.append(b)
            else:
                self.side_watch_btn = b
        upd = self._button(side, "⬇   Check for updates",
                           lambda: self.check_for_updates(manual=True),
                           sidebar=True)
        upd.pack(fill="x", padx=16, pady=3)
        tk.Label(side, text=f"Version {APP_VERSION}",
                 bg="#050508", fg=MUTED, font=(FONT, 8)).pack(pady=(8, 0))
        tk.Label(side, text="Official Bot API only\nNo third-party storage",
                 bg="#050508", fg="#A7A7B8", font=(FONT, 8),
                 justify="center").pack(side="bottom", pady=(0, 10))
        wordmark = load_image_width("ckraft-wordmark.png", 176)
        if wordmark is not None:
            self._logo_refs.append(wordmark)
            tk.Label(side, image=wordmark, bg="#050508").pack(
                side="bottom", pady=(16, 4))
        else:
            tk.Label(side, text="TeleDrive • by CKraft",
                     bg="#050508", fg=MUTED, font=(FONT, 8, "bold")
                     ).pack(side="bottom", pady=(14, 2))

        # ---------- main column ----------
        main = tk.Frame(root, bg=BG)
        main.pack(side="left", fill="both", expand=True, padx=20, pady=16)

        # Hero: gradient drive status
        hero = tk.Canvas(main, height=108, bg="#000000",
                         highlightthickness=0)
        hero.pack(fill="x", pady=(0, 10))
        self.hero = hero
        # Gradient placeholder FIRST so logo/text/button layer above it
        # (canvas.lower() does not reliably sink an image below window
        # items; creation order does).
        self._hero_grad_item = hero.create_rectangle(
            0, 0, 1, 1, fill=ACCENT, outline="", tags="grad")
        hero_logo = load_logo_image(72)
        if hero_logo is not None:
            self._logo_refs.append(hero_logo)
            hero.create_image(52, 58, image=hero_logo)
        self.hero_title = hero.create_text(
            104, 36, anchor="w", fill="white",
            font=(FONT, 24, "bold"),
            text=(f"{cfg.get('letter', 'T')}:  TeleDrive" if IS_WINDOWS
                  else "TeleDrive"))
        self.hero_sub = hero.create_text(
            106, 68, anchor="w", fill="#FFFFFF", font=(FONT, 10),
            text=("Not mounted — click Mount Drive to add it to Explorer"
                  if IS_WINDOWS else
                  "Not mounted — click Mount Drive to add ~/TeleDrive"))
        hero.create_text(106, 92, anchor="w", fill="#FFFFFF",
                         font=(FONT, 8, "bold"),
                         text="BY CKRAFT")
        self.mount_btn = self._button(hero, "▶  Mount Drive",
                                      self.on_toggle_mount,
                                      primary=True, big=True)
        self._hero_btn_win = hero.create_window(
            700, 38, anchor="e", window=self.mount_btn)
        self.letter_var = tk.StringVar(value=cfg.get("letter", "T"))
        self.letter_box = ttk.Combobox(
            hero, textvariable=self.letter_var, width=4,
            values=[chr(c) for c in range(ord("D"), ord("Z") + 1)],
            state="readonly")
        self._hero_letter_win = hero.create_window(
            700, 84, anchor="e", window=self.letter_box)
        self._hero_letter_lbl = hero.create_text(
            648, 84, anchor="e", fill="#FFFFFF", font=(FONT, 9),
            text="Drive letter")
        if not IS_WINDOWS:
            hero.delete(self._hero_letter_win)
            hero.delete(self._hero_letter_lbl)
            self._hero_letter_win = self._hero_letter_lbl = None
            hero.create_text(700, 84, anchor="e", fill="#FFFFFF",
                             font=(FONT, 9), text="~/TeleDrive",
                             tags="mountpath")
        hero.bind("<Configure>", self._hero_resize)
        # hidden compat widgets (status text/dot used by mount code)
        self.mount_dot = tk.Label(main, text="●", bg=BG, fg=MUTED)
        self.mount_status = tk.Label(main, text="Not mounted", bg=BG,
                                     fg=MUTED)
        self.letter_var.trace_add("write", lambda *a: self._sync_status())

        # Update banner (hidden unless a newer release exists)
        self.update_banner = tk.Frame(main, bg=ACCENT)
        self.update_label = tk.Label(
            self.update_banner, bg=ACCENT, fg="white",
            font=(FONT, 10, "bold"), anchor="w")
        self.update_label.pack(side="left", padx=14, pady=8,
                               fill="x", expand=True)
        self.update_btn = tk.Button(
            self.update_banner, text="Update now",
            command=self.on_update_now, bg="white", fg=ACCENT,
            activebackground="#EDE4FF", activeforeground=ACCENT,
            relief="flat", bd=0, cursor="hand2",
            font=(FONT, 10, "bold"), padx=16, pady=6)
        self.update_btn.pack(side="right", padx=(0, 8), pady=6)
        tk.Button(self.update_banner, text="✕", bg=ACCENT, fg="white",
                  activebackground=ACCENT_H, activeforeground="white",
                  relief="flat", bd=0, cursor="hand2",
                  command=lambda: self.update_banner.pack_forget()
                  ).pack(side="right", padx=(0, 10))
        self._update_info = None  # (version, url)

        # Stats row
        stats = tk.Frame(main, bg=BG)
        self._stats_frame = stats
        stats.pack(fill="x", pady=(0, 10))
        self.stat_labels = {}
        for i, (key, icon, label) in enumerate([
                ("files", "🗂", "FILES STORED"),
                ("size", "☁", "TOTAL STORED"),
                ("watch", "👁", "WATCH FOLDER")]):
            card = tk.Frame(stats, bg=CARD, highlightbackground=BORDER,
                            highlightthickness=1)
            card.pack(side="left", fill="x", expand=True,
                      padx=(0, 10) if i < 2 else 0)
            tk.Frame(card, bg=ACCENT, height=3).pack(fill="x")
            tk.Label(card, text=f"{icon}  {label}", bg=CARD, fg=MUTED,
                     font=(FONT, 8, "bold")).pack(anchor="w", padx=12,
                                                   pady=(8, 0))
            val = tk.Label(card, text="—", bg=CARD, fg=TEXT,
                           font=(FONT, 15, "bold"))
            val.pack(anchor="w", padx=12, pady=(0, 8))
            self.stat_labels[key] = val
        self.stat_labels["watch"].config(text="Off", font=(FONT, 13, "bold"))

        # Middle: connection/actions | activity/progress
        mid = tk.Frame(main, bg=BG)
        mid.pack(fill="x", pady=(0, 10))
        mid.columnconfigure(0, weight=5)
        mid.columnconfigure(1, weight=3)
        left = tk.Frame(mid, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        right = tk.Frame(mid, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")

        conn = self._card(left, "🔐  Connection", accent=True)
        conn.master.pack(fill="x", pady=(0, 10))
        conn.columnconfigure(1, weight=1)
        tk.Label(conn, text="Bot Token", bg=CARD, fg=MUTED,
                 font=(FONT, 10)).grid(row=0, column=0, sticky="w", pady=3)
        self.token_var = tk.StringVar(value=cfg["token"])
        self.token_entry = self._entry(conn, self.token_var, show="•")
        self.token_entry.grid(row=0, column=1, sticky="ew", padx=10,
                              pady=3, ipady=5)
        self.show_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(conn, text="Show", variable=self.show_var,
                        style="Dark.TCheckbutton",
                        command=self._toggle_show).grid(row=0, column=2)
        tk.Label(conn, text="Chat ID", bg=CARD, fg=MUTED,
                 font=(FONT, 10)).grid(row=1, column=0, sticky="w", pady=3)
        self.chat_var = tk.StringVar(value=cfg["chat_id"])
        self._entry(conn, self.chat_var).grid(
            row=1, column=1, sticky="ew", padx=10, pady=3, ipady=5)
        self._button(conn, "Save Config", self.on_save_config,
                     primary=True).grid(row=1, column=2)
        status_row = tk.Frame(conn, bg=CARD)
        status_row.grid(row=2, column=0, columnspan=3, sticky="w",
                        pady=(5, 0))
        self.conn_dot = tk.Label(status_row, text="●", bg=CARD, fg=MUTED,
                                 font=(FONT, 10))
        self.conn_dot.pack(side="left")
        self.conn_status = tk.Label(status_row, text="", bg=CARD, fg=MUTED,
                                    font=(FONT, 9))
        self.conn_status.pack(side="left", padx=4)

        opts = self._card(left, "⚙  Options")
        opts.master.pack(fill="x")
        self.startup_var = tk.BooleanVar(value=cfg.get("startup", True))
        ttk.Checkbutton(
            opts, text=f"Start with {OS_NAME} + auto-mount (close = tray)",
            variable=self.startup_var, style="Dark.TCheckbutton",
            command=self._on_startup_toggle).pack(anchor="w", pady=2)
        self.manifest_var = tk.BooleanVar(
            value=cfg.get("post_manifest", False))
        ttk.Checkbutton(
            opts, text="Post recovery manifest (off = clean channel)",
            variable=self.manifest_var, style="Dark.TCheckbutton",
            command=self._on_manifest_toggle).pack(anchor="w", pady=2)
        actions = tk.Frame(opts, bg=CARD)
        actions.pack(fill="x", pady=(8, 0))
        for text, cmd in [("⬇  Download", self.on_download)]:
            b = self._button(actions, text, cmd)
            b.pack(side="left", padx=(0, 8))
            self.buttons.append(b)
        self.watch_btn = self._button(actions, "👁  Watch: OFF",
                                      self.on_toggle_watch)
        self.watch_btn.pack(side="left")

        prog = self._card(right, "⬆  Transfer", accent=True)
        prog.master.pack(fill="x", pady=(0, 10))
        self.progress_label = tk.Label(
            prog, text="No transfer running", bg=CARD, fg=MUTED,
            font=(FONT, 9), anchor="w", wraplength=300,
            justify="left")
        self.progress_label.pack(fill="x", pady=(2, 6))
        self.progress = ttk.Progressbar(
            prog, mode="determinate", maximum=100,
            style="Accent.Horizontal.TProgressbar")
        self.progress.pack(fill="x")

        act = self._card(right, "🕘  Recent activity")
        act.master.pack(fill="both", expand=True)
        self.activity_frame = tk.Frame(act, bg=CARD)
        self.activity_frame.pack(fill="both", expand=True)
        self._activity_wrap = 250
        act.master.bind(
            "<Configure>",
            lambda e: self._on_activity_resize(e.width))
        self._render_activity()

        # Files table
        files_outer = tk.Frame(main, bg=CARD, highlightbackground=BORDER,
                               highlightthickness=1)
        files_outer.pack(fill="both", expand=True, pady=(0, 10))
        tk.Frame(files_outer, bg=ACCENT, height=3).pack(fill="x")
        tk.Label(files_outer, text="🗂  FILES IN YOUR TELEDRIVE", bg=CARD,
                 fg=MUTED, font=(FONT, 8, "bold")).pack(
                     anchor="w", padx=14, pady=(9, 4))
        table = tk.Frame(files_outer, bg=CARD)
        table.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.tree = ttk.Treeview(
            table, columns=("size", "parts", "uploaded"),
            show="tree headings", selectmode="browse", height=5)
        self.tree.heading("#0", text="Name")
        self.tree.heading("size", text="Size")
        self.tree.heading("parts", text="Parts")
        self.tree.heading("uploaded", text="Uploaded")
        self.tree.column("#0", width=380, minwidth=220, stretch=True)
        self.tree.column("size", width=110, anchor="e", stretch=False)
        self.tree.column("parts", width=70, anchor="center", stretch=False)
        self.tree.column("uploaded", width=170, stretch=False)
        self.tree.tag_configure("odd", background=CARD)
        self.tree.tag_configure("even", background="#12121A")
        scroll = ttk.Scrollbar(table, orient="vertical",
                               style="Dark.Vertical.TScrollbar",
                               command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        # Collapsible log
        log_head = tk.Frame(main, bg=BG)
        log_head.pack(fill="x")
        self.log_toggle_btn = self._button(
            log_head, "▾  Status log", self._toggle_log)
        self.log_toggle_btn.pack(side="left")
        tk.Label(log_head, text="TeleDrive • by CKraft", bg=BG,
                 fg="#A7A7B8", font=(FONT, 8)).pack(side="right")
        self.log_outer = tk.Frame(main, bg=CARD,
                                  highlightbackground=BORDER,
                                  highlightthickness=1)
        self.log_outer.pack(fill="x", pady=(6, 0))
        self.log_text = tk.Text(self.log_outer, height=4, state="disabled",
                                wrap="word", bg=ENTRY_BG, fg="#FFFFFF",
                                relief="flat", padx=10, pady=8,
                                font=("Consolas", 9))
        self.log_text.pack(fill="x", padx=8, pady=8)
        self.log_outer.pack_forget()  # collapsed by default
        self._log_visible = False

        self.token_var.trace_add("write",
                                 lambda *a: self._update_conn_status())
        self.chat_var.trace_add("write",
                                lambda *a: self._update_conn_status())
        self._update_conn_status()
        self._sync_status()

    def _hero_resize(self, event):
        # Debounce: redraw once, 200ms after resizing stops, and
        # only if the size really changed (gradient itself is cached).
        w, h = event.width, event.height
        if (w, h) == self._hero_size:
            return
        if self._hero_size is None:
            self._apply_hero_size(w, h)  # first draw: immediate
            return
        if self._hero_after is not None:
            self.after_cancel(self._hero_after)
        self._hero_after = self.after(
            200, lambda: self._apply_hero_size(w, h))

    def _apply_hero_size(self, w, h):
        self._hero_after = None
        if (w, h) == self._hero_size:
            return
        self._gradient(self.hero, w, h, ACCENT, BLACK)
        self.hero.coords(self._hero_btn_win, w - 24, 40)
        if self._hero_letter_win is not None:
            self.hero.coords(self._hero_letter_win, w - 24, 88)
            self.hero.coords(self._hero_letter_lbl, w - 80, 88)
        else:
            for item in self.hero.find_withtag("mountpath"):
                self.hero.coords(item, w - 24, 88)

    def _toggle_log(self):
        if self._log_visible:
            self.log_outer.pack_forget()
            self.log_toggle_btn.config(text="▸  Status log")
        else:
            self.log_outer.pack(fill="x", pady=(6, 0))
            self.log_toggle_btn.config(text="▾  Status log")
        self._log_visible = not self._log_visible

    def _on_activity_resize(self, width):
        wrap = max(180, width - 110)
        if abs(wrap - getattr(self, "_activity_wrap", 250)) <= 24:
            return
        if self._activity_after is not None:
            self.after_cancel(self._activity_after)
        self._activity_after = self.after(
            200, lambda: self._apply_activity_wrap(wrap))

    def _apply_activity_wrap(self, wrap):
        self._activity_after = None
        if wrap == self._activity_wrap:
            return
        self._activity_wrap = wrap
        if hasattr(self, "progress_label"):
            self._set(self.progress_label, wraplength=wrap + 40)
        self._activity_sig = None  # wrap changed: relabel pooled rows
        self._render_activity()

    def _render_activity(self):
        """Pooled rows: labels are created once and relabelled only
        when content/wrap changes. v1.0.0 destroyed+recreated every
        row on resize, feeding a Configure->render->Configure loop."""
        if not hasattr(self, "activity_frame"):
            return
        items = tuple(self.activity_items[:6])
        sig = (items, self._activity_wrap)
        if sig == self._activity_sig:
            return
        self._activity_sig = sig
        rows = self._activity_rows
        # Grow pool once (max 6 rows + empty label handled as row 0).
        while len(rows) < 6:
            row = tk.Frame(self.activity_frame, bg=CARD)
            icon = tk.Label(row, bg=CARD, font=(FONT, 10))
            icon.pack(side="left")
            text = tk.Label(row, bg=CARD, fg=TEXT, font=(FONT, 9),
                            anchor="w", justify="left")
            text.pack(side="left", padx=6, fill="x", expand=True)
            when = tk.Label(row, bg=CARD, fg=MUTED, font=(FONT, 8))
            when.pack(side="right")
            rows.append((row, icon, text, when))
        if not items:
            row, icon, text, when = rows[0]
            self._set(icon, text="")
            self._set(text, text="Nothing yet — uploads and\n"
                                 "mount events appear here.",
                      fg=MUTED, wraplength=self._activity_wrap)
            self._set(when, text="")
            if not row.winfo_ismapped():
                row.pack(fill="x", pady=4)
            for extra in rows[1:]:
                extra[0].pack_forget()
            return
        for i, (row, icon, text, when) in enumerate(rows):
            if i < len(items):
                w_, ic, tx = items[i]
                self._set(icon, text=ic)
                self._set(text, text=tx, fg=TEXT,
                          wraplength=self._activity_wrap)
                self._set(when, text=w_)
                if not row.winfo_ismapped():
                    row.pack(fill="x", pady=2)
            else:
                row.pack_forget()

    def add_activity(self, icon, text):
        when = time.strftime("%H:%M")
        self.activity_items.insert(0, (when, icon, text))
        self.activity_items = self.activity_items[:12]
        self._render_activity()

    def _sync_status(self):
        """Hero + sidebar pills + stats from current state."""
        if not hasattr(self, "hero"):
            return
        mounted = self.mount is not None and self.mount.mounted
        letter = (self.mount.mountpoint if mounted
                  else (self.letter_var.get().strip().upper() or "T") + ":"
                  if IS_WINDOWS else "~/TeleDrive")
        configured0 = bool(getattr(self, "token_var", None)
                           and self.token_var.get().strip()
                           and self.chat_var.get().strip())
        watching0 = bool(self.watch_thread
                         and self.watch_thread.is_alive())
        sig = (mounted, letter, configured0, watching0)
        if sig == self._sync_cache:
            return
        self._sync_cache = sig
        self.hero.itemconfig(
            self.hero_title,
            text=f"{letter}  TeleDrive" if IS_WINDOWS else "TeleDrive")
        if IS_WINDOWS:
            sub = (f"Mounted — open {letter}\\ in File Explorer, "
                   "copy files like a normal disk" if mounted else
                   "Not mounted — click Mount Drive to add it to Explorer")
        else:
            where = "Finder" if IS_MAC else "your file manager"
            sub = (f"Mounted at {letter} — open it in {where}, "
                   "copy files like a normal disk" if mounted else
                   "Not mounted — click Mount Drive to add ~/TeleDrive")
        self.hero.itemconfig(self.hero_sub, text=sub)
        self._set(self.side_mount_pill,
                  text=(f"●  {letter} MOUNTED" if IS_WINDOWS else "●  MOUNTED")
                  if mounted else "○  NOT MOUNTED",
                  bg=ACCENT if mounted else CARD_HI,
                  fg=TEXT if mounted else MUTED)
        configured = bool(getattr(self, "token_var", None)
                          and self.token_var.get().strip()
                          and self.chat_var.get().strip())
        self._set(self.side_conn_pill,
                  text="●  CONNECTED" if configured else "○  NOT CONFIGURED",
                  bg=ACCENT if configured else CARD_HI,
                  fg=TEXT if configured else MUTED)
        watching = bool(self.watch_thread
                        and self.watch_thread.is_alive())
        if hasattr(self, "stat_labels"):
            self._set(self.stat_labels["watch"],
                      text="On 👁" if watching else "Off")

    def _update_conn_status(self):
        if not hasattr(self, "conn_dot"):
            return
        ok = bool(self.token_var.get().strip()
                  and self.chat_var.get().strip())
        if ok != self._conn_cache:
            self._conn_cache = ok
            self._set(self.conn_dot, fg=GREEN if ok else RED)
            self._set(self.conn_status, text=(
                ("Config present — saved next to the app" if IS_WINDOWS else
                 f"Config present — saved in {tdm.data_dir()}") if ok else
                "Not configured — paste Bot Token + Chat ID, then Save"))
        self._sync_status()


    def _toggle_show(self):
        self.token_entry.config(show="" if self.show_var.get() else "•")

    # ------------------------------------------------------------ helpers
    def log(self, msg):
        self.log_text.config(state="normal")
        self.log_text.insert("end", msg + "\n")
        if int(self.log_text.index("end-1c").split(".")[0]) > 500:
            self.log_text.delete("1.0", "200.0")
        self.log_text.see("end")
        self.log_text.config(state="disabled")
        # Mirror key events into Recent activity + transfer label.
        if msg.startswith("✅"):
            self.add_activity("✅", msg[2:].strip())
            self._set(self.progress_label, text=msg, fg=GREEN)
            self._set_progress(100)
            self.refresh_list()
        elif msg.startswith("❌"):
            self.add_activity("❌", msg[2:].strip())
            self._set(self.progress_label, text=msg, fg=RED)
        elif msg.startswith("uploading "):
            self._set(self.progress_label, text="⬆  " + msg, fg=TEXT)
            self._set_progress(0)
        elif "mounted as" in msg or msg.startswith("Unmounted"):
            self.add_activity("💽", msg)
            self._sync_status()

    def friendly_error(self, title, what, why, next_step, code):
        """Friendly error dialog text: what/why/next/code/log path.
        Raw tracebacks stay in telegram_drive.log, never shown."""
        return (f"{what}\n\nLikely cause: {why}\n\n"
                f"What to do: {next_step}\n\n"
                f"Error code: {code}\n"
                f"Log file: {tdm.log_file_path(tdm.data_dir())}")

    def get_credentials(self):
        token = self.token_var.get().strip()
        chat_id = self.chat_var.get().strip()
        if not token or not chat_id:
            messagebox.showerror(
                "Bot Token / Chat ID missing",
                self.friendly_error(
                    "Bot Token / Chat ID missing",
                    "TeleDrive cannot connect because the Bot Token "
                    "or Chat ID is empty.",
                    "First-time setup is not finished yet.",
                    "Paste your Bot Token and Chat ID (Chat ID starts "
                    "with -100), click Save Config, then try again. "
                    "See USER_MANUAL.pdf, 'Create your bot'.",
                    "TD-CFG-01"))
            return None
        if not re.fullmatch(r"-?\d+", chat_id):
            messagebox.showerror(
                "Chat ID looks wrong",
                self.friendly_error(
                    "Chat ID looks wrong",
                    f"The Chat ID '{chat_id}' is not a number.",
                    "Channel Chat IDs are numbers starting with -100, "
                    "for example -1006084761326.",
                    "Forward a message from your private channel to "
                    "@userinfobot to get the correct ID, paste it "
                    "with the minus sign, Save Config, retry.",
                    "TD-CFG-02"))
            return None
        return token, chat_id

    def friendly_mount_error(self, payload):
        """Classify a mount failure into friendly what/why/next text."""
        low = str(payload).lower()
        if "macfuse" in low or "fusermount" in low or "fusepy" in low \
                or "fuse is not installed" in low:
            # Payload already carries the exact install fix.
            return self.friendly_error(
                "Could not mount drive",
                str(payload),
                f"{OS_NAME} needs a FUSE driver for TeleDrive to "
                "appear as a folder.",
                "Install it as shown above, then click Mount Drive "
                "again. Your files still go only to your Telegram "
                "channel.",
                "TD-MOUNT-06")
        if "winfsp" in low or "_cffi_backend" in low \
                or "binding" in low:
            return self.friendly_error(
                "Could not mount drive",
                "The drive could not be mounted because the WinFsp "
                "driver part is missing or broken.",
                "WinFsp is not installed, or the app was built "
                "without its drive library.",
                "Run TeleDrive Setup again (it installs WinFsp), "
                "approve the Windows admin prompt, restart if asked, "
                "then click Mount Drive again.",
                "TD-MOUNT-01")
        if "already" in low or "in use" in low or "exists" in low:
            return self.friendly_error(
                "Could not mount drive",
                "That drive letter is already in use."
                if IS_WINDOWS else
                "The ~/TeleDrive folder cannot be used for mounting.",
                "Another disk, USB drive or app is using the letter."
                if IS_WINDOWS else
                "It may already contain files, or another mount is "
                "using it.",
                "Pick a different drive letter in TeleDrive "
                "(for example U:), then click Mount Drive again."
                if IS_WINDOWS else
                "Move any files out of ~/TeleDrive, unmount any "
                "stale mount, then click Mount Drive again.",
                "TD-MOUNT-02")
        if "unauthorized" in low or "401" in low or "token" in low \
                or "chat not found" in low or "400" in low:
            return self.friendly_error(
                "Could not mount drive",
                "Telegram rejected the Bot Token or Chat ID.",
                "The token may have been revoked, or the Chat ID is "
                "wrong, or the bot is not admin of the channel.",
                "Check the bot is admin of your private channel, "
                "re-paste the current token and Chat ID (-100...), "
                "Save Config, then Mount again. Never share the token.",
                "TD-MOUNT-03")
        if "network" in low or "timed out" in low or "timeout" in low \
                or "connection" in low or "urlopen" in low:
            return self.friendly_error(
                "Could not mount drive",
                "TeleDrive could not reach Telegram.",
                "No internet connection, or a firewall/VPN blocked it.",
                "Check your internet, then click Mount Drive again.",
                "TD-MOUNT-04")
        return self.friendly_error(
            "Could not mount drive",
            "The drive could not be mounted.",
            f"{OS_NAME} or the filesystem driver reported a problem "
            "(exact details are in the log file).",
            "Click Mount Drive again. If it keeps failing, restart "
            "the computer, reinstall TeleDrive once more, and check "
            "the log file below.",
            "TD-MOUNT-05")

    def _set_progress(self, value):
        value = int(value)
        if value != self._progress_cache:
            self._progress_cache = value
            self.progress.config(value=value)

    def set_busy(self, busy):
        if busy == self.busy and hasattr(self, "buttons"):
            return
        self.busy = busy
        state = "disabled" if busy else "normal"
        for b in self.buttons:
            self._set(b, state=state)
        if not busy:
            self._set_progress(0)

    def run_worker(self, fn):
        """Run fn() in a thread, capturing its print() output to the log."""
        if self.busy:
            self.log("Busy - wait for the current task to finish.")
            return
        self.set_busy(True)

        def target():
            writer = QueueWriter(self.q)
            try:
                with contextlib.redirect_stdout(writer):
                    fn()
            except SystemExit as e:
                self.q.put(("log", str(e)))
            except Exception:  # keep GUI alive; traceback to log only
                tdm.file_log(tdm.data_dir(), "WORKER ERROR:\n"
                             + traceback.format_exc())
                self.q.put(("log",
                            "❌ Something went wrong. Check your "
                            "internet, Bot Token and Chat ID, then "
                            "try again. Details: telegram_drive.log "
                            "(TD-APP-01)"))
            finally:
                writer.flush()
                self.q.put(("done", None))

        threading.Thread(target=target, daemon=True).start()

    def notify_user(self, title, message, allow_popup=True):
        """Windows toast via tray icon if available; else queue a
        GUI status/activity entry (+ popup if window visible).
        Safe to call from worker/mount threads. Once per file."""
        if self.tray is not None:
            try:
                self.tray.notify(message, title)
                self.q.put(("activity", message))
                return
            except Exception:
                pass
        self.q.put(("notify", (title, message, allow_popup)))

    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self.log(payload)
                    m = PART_RE.search(payload)
                    if m:
                        part, total = int(m.group(1)), int(m.group(2))
                        self._set_progress(part * 100 / max(total, 1))
                        self._set(self.progress_label,
                                  text=f"⬆  Uploading part {part}/{total}…",
                                  fg=TEXT)
                elif kind == "done":
                    self.set_busy(False)
                    self.refresh_list()
                    self._sync_status()
                elif kind == "activity":
                    icon = "❌" if "failed" in payload else "✅"
                    self.add_activity(icon, payload)
                    self.refresh_list()
                elif kind == "notify":
                    title, message, allow_popup = payload
                    self.log(message)
                    if allow_popup and self.winfo_viewable() \
                            and self.state() == "normal":
                        if "failed" in title:
                            messagebox.showerror(title, message)
                        else:
                            messagebox.showinfo(title, message)
                elif kind == "update_available":
                    version, url = payload
                    self._update_info = (version, url)
                    self._set(self.update_label, text=(
                        f"⬇  TeleDrive update available v{version} "
                        f"(you have v{APP_VERSION})"))
                    if not self.update_banner.winfo_ismapped():
                        self.update_banner.pack(fill="x", pady=(0, 12),
                                                before=self._stats_frame)
                    self.notify_user(
                        "TeleDrive update available",
                        f"TeleDrive v{version} is available. "
                        "Open TeleDrive and click Update now.",
                        allow_popup=False)
                elif kind == "update_none":
                    if payload:
                        messagebox.showinfo(
                            "TeleDrive is up to date",
                            f"You have the latest version "
                            f"(v{APP_VERSION}).")
                elif kind == "update_error":
                    messagebox.showerror(
                        "Could not check for updates",
                        self.friendly_error(
                            "Could not check for updates",
                            "TeleDrive could not reach GitHub to "
                            "check for updates.",
                            "No internet connection, or GitHub is "
                            "temporarily unavailable.",
                            "Check your internet and try again later. "
                            "You can also download the latest "
                            f"{UPDATE_ASSET} from "
                            "github.com/ckraftindia/TeleDrive/releases",
                            "TD-UPDATE-01"))
                elif kind == "update_progress":
                    done, total = payload
                    if total:
                        self._set_progress(done * 100 / total)
                        self._set(self.progress_label, fg=TEXT, text=(
                            f"⬇  Downloading update… "
                            f"{td.human(done)} / {td.human(total)}"))
                elif kind == "update_reset":
                    self.update_btn.config(state="normal",
                                           text="Update now")
                elif kind == "update_downloaded":
                    self._launch_setup(payload)
                elif kind == "watch_done":
                    self.watch_btn.config(text="👁  Watch: OFF")
                    self._sync_status()
                elif kind == "tray_open":
                    self.show_window()
                elif kind == "tray_toggle_mount":
                    self.on_toggle_mount()
                elif kind == "tray_exit":
                    self.exit_app()
                elif kind == "mounted":
                    self.mount = payload
                    self.mount_btn.config(state="normal",
                                          text="■  Unmount Drive")
                    self.mount_dot.config(fg=GREEN)
                    where = ("File Explorer" if IS_WINDOWS else
                             "Finder" if IS_MAC else "your file manager")
                    self.mount_status.config(
                        fg=TEXT,
                        text=f"Mounted at {payload.mountpoint} "
                             f"({tdm.VOLUME_LABEL}) - open {where}")
                    self.letter_box.config(state="disabled")
                    self._sync_status()
                    self.log(f"TeleDrive is now "
                             f"{payload.mountpoint} in {where}. "
                             "Copy files in/out like a normal disk. "
                             "Closing this window keeps it mounted "
                             "in the system tray.")
                elif kind == "mount_error":
                    self.mount = None
                    self.mount_btn.config(state="normal",
                                          text="▶  Mount Drive")
                    self.mount_dot.config(fg=MUTED)
                    self.mount_status.config(text="Not mounted", fg=MUTED)
                    self._sync_status()
                    self.log(payload)
                    messagebox.showerror(
                        "Could not mount drive",
                        self.friendly_mount_error(payload))
        except queue.Empty:
            pass
        # 500ms poll: queue drain only; idle cycles redraw nothing.
        self.after(500, self._poll_queue)

    # ------------------------------------------------------------ actions
    def _persist_config(self, token, chat_id):
        save_config(token, chat_id, startup=self.startup_var.get(),
                    letter=self.letter_var.get(),
                    post_manifest=self.manifest_var.get())

    def _on_manifest_toggle(self):
        enabled = self.manifest_var.get()
        # Apply live to a mounted drive too, no remount needed.
        if self.mount is not None:
            self.mount.store.post_manifest = enabled
        cfg = load_config()
        if cfg["token"] and cfg["chat_id"]:
            self._persist_config(cfg["token"], cfg["chat_id"])
        self.log("Recovery manifest messages: "
                 + ("ON - a JSON text message will post per upload."
                    if enabled else
                    "OFF - uploads post only the file parts, "
                    "no JSON text message."))

    def _on_startup_toggle(self):
        # Apply immediately too, so the checkbox alone does what it says.
        self.log(apply_startup(self.startup_var.get()))
        cfg = load_config()
        if cfg["token"] and cfg["chat_id"]:
            self._persist_config(cfg["token"], cfg["chat_id"])

    # ------------------------------------------------------------ updates
    def check_for_updates(self, manual=False):
        """Background GitHub release check. Silent unless manual or
        an update exists. Records last-check time (once/day auto)."""
        def work():
            try:
                version, url = fetch_latest_release()
            except Exception:
                if manual:
                    self.q.put(("update_error", None))
                return
            try:
                cfg = load_config()
                cfg["last_update_check"] = time.time()
                config_path().write_text(json.dumps(cfg, indent=2),
                                         encoding="utf-8")
            except OSError:
                pass
            if version and url and is_newer_version(version):
                self.q.put(("update_available", (version, url)))
            elif manual:
                self.q.put(("update_none", True))
        threading.Thread(target=work, daemon=True).start()
        if manual:
            self.log("Checking for updates...")

    def on_update_now(self):
        if not self._update_info:
            self.check_for_updates(manual=True)
            return
        version, url = self._update_info
        self.update_btn.config(state="disabled", text="Downloading...")
        self.log(f"Downloading TeleDrive v{version} update...")

        def work():
            try:
                import tempfile
                dest = Path(tempfile.gettempdir()) / UPDATE_ASSET
                req = urllib.request.Request(
                    url, headers={"User-Agent": f"TeleDrive/{APP_VERSION}"})
                with urllib.request.urlopen(req, timeout=60) as r, \
                        open(dest, "wb") as out:
                    total = int(r.headers.get("Content-Length") or 0)
                    done = 0
                    while True:
                        chunk = r.read(256 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        self.q.put(("update_progress", (done, total)))
                if total and done < total:
                    raise OSError("download incomplete")
                self.q.put(("update_downloaded", str(dest)))
            except Exception:
                tdm.file_log(tdm.data_dir(), "UPDATE DOWNLOAD:\n"
                             + traceback.format_exc())
                self.q.put(("log",
                            "❌ Update download failed. Check your "
                            "internet and click Update now again, or "
                            f"download {UPDATE_ASSET} from "
                            "github.com/ckraftindia/TeleDrive/releases "
                            "(TD-UPDATE-02)"))
                self.q.put(("update_reset", None))
        threading.Thread(target=work, daemon=True).start()

    def _launch_setup(self, setup_path):
        """Run/open the downloaded update for this OS. Config/index
        are preserved (Windows Setup, macOS .app replace, Linux
        AppImage swap all keep the data folder). Unmount first."""
        self.log("Update downloaded. Starting TeleDrive update...")
        self._set(self.progress_label,
                  text="⬇  Update downloaded — installer is starting…",
                  fg=GREEN)
        try:
            if self.mount is not None and self.mount.mounted:
                self.mount.stop()
                self.mount = None
        except Exception:
            pass  # installer also stops the app before updating
        try:
            import subprocess
            if IS_WINDOWS:
                subprocess.Popen([setup_path], close_fds=True)
            elif IS_MAC:
                # Opens the .dmg; user drags TeleDrive.app to
                # Applications (right-click > Open first time,
                # unsigned). Config in Application Support is kept.
                subprocess.Popen(["open", setup_path], close_fds=True)
                messagebox.showinfo(
                    "TeleDrive update",
                    "The update disk image is opening. Drag "
                    "TeleDrive.app into Applications to replace the "
                    "old version, then reopen TeleDrive.\n\n"
                    "First launch of the new version: right-click "
                    "TeleDrive.app > Open (unsigned app). Your "
                    "config and files are kept.")
            else:  # Linux AppImage: make executable and run it;
                # it is the new TeleDrive. Replace the old AppImage
                # file with this download to keep the update.
                os.chmod(setup_path, 0o755)
                subprocess.Popen([setup_path], close_fds=True)
                messagebox.showinfo(
                    "TeleDrive update",
                    "The new TeleDrive is starting. To keep it, "
                    f"replace your old AppImage with {setup_path}. "
                    "Your config in ~/.config/teledrive is kept.")
        except OSError:
            hint = ("Run it manually (More info > Run anyway if "
                    "SmartScreen asks)" if IS_WINDOWS else
                    "Open it manually from your Downloads/temp folder"
                    if IS_MAC else
                    f"Run: chmod +x {setup_path} && {setup_path}")
            messagebox.showerror(
                "Could not start update",
                self.friendly_error(
                    "Could not start update",
                    "The update downloaded but would not start.",
                    "Antivirus/security settings may have blocked it, "
                    "or the download was incomplete.",
                    f"{hint}, or download {UPDATE_ASSET} from "
                    "github.com/ckraftindia/TeleDrive/releases",
                    "TD-UPDATE-03"))
            self.update_btn.config(state="normal", text="Update now")
            return
        # Installer/new version replaces this app; exit to unlock.
        self.after(800, self.exit_app)

    def on_save_config(self):
        creds = self.get_credentials()
        if not creds:
            return
        self._persist_config(*creds)
        self._update_conn_status()
        self.log(f"Config saved to {config_path()}")
        self.log(apply_startup(self.startup_var.get()))

    def refresh_list(self, force=False):
        """Rebuild the table only when the index actually changed.
        Selection and scroll position survive a refresh."""
        try:
            files = td.load_index()["files"]
        except SystemExit as e:
            self.log(str(e))
            return
        sig = tuple(sorted(
            (name, e["size"], len(e["chunks"]), e.get("uploaded_at", ""))
            for name, e in files.items()))
        if not force and sig == self._list_sig:
            return
        self._list_sig = sig
        selected = self.tree.selection()
        scroll = self.tree.yview()
        for item in self.tree.get_children():
            self.tree.delete(item)
        for i, name in enumerate(sorted(files)):
            e = files[name]
            self.tree.insert("", "end", iid=name, text=name,
                             tags=("even" if i % 2 else "odd",), values=(
                td.human(e["size"]), len(e["chunks"]),
                e.get("uploaded_at", "")))
        keep = [iid for iid in selected if self.tree.exists(iid)]
        if keep:
            self.tree.selection_set(keep)
        self.tree.yview_moveto(scroll[0])
        if hasattr(self, "stat_labels"):
            self._set(self.stat_labels["files"], text=str(len(files)))
            self._set(self.stat_labels["size"], text=td.human(
                sum(e["size"] for e in files.values())))
        if files and not self.activity_items:
            recent = sorted(files.values(),
                            key=lambda e: e.get("uploaded_at", ""),
                            reverse=True)[:5]
            self.activity_items = [
                (e.get("uploaded_at", "")[11:16] or "--:--", "🗂",
                 f"{e['name']} ({td.human(e['size'])})")
                for e in recent]
            self._render_activity()

    def _upload_paths(self, paths):
        creds = self.get_credentials()
        if not creds:
            return
        token, chat_id = creds
        self._persist_config(token, chat_id)
        post_manifest = self.manifest_var.get()
        paths = [Path(p) for p in paths]

        def work():
            index = td.load_index()
            started = time.monotonic()
            done = skipped = failed = 0
            total = 0
            for p in paths:
                try:
                    if td.upload_file(
                            token, chat_id, p, index,
                            post_manifest=post_manifest,
                            notify=lambda t, m: self.notify_user(
                                t, m, allow_popup=False)):
                        done += 1
                        total += p.stat().st_size
                    else:
                        skipped += 1
                except (SystemExit, Exception) as e:
                    failed += 1
                    print(f"upload error ({p.name}): {e}")
            seconds = time.monotonic() - started
            summary = (f"Upload finished: {done} file(s) "
                       f"({td.human(total)}) in "
                       f"{td.format_duration(seconds)}"
                       + (f", {skipped} skipped" if skipped else "")
                       + (f", {failed} failed — see log" if failed else ""))
            print(("❌ " if failed and not done else "✅ ") + summary)
            # Batch summary toast; single file already toasted above.
            if len(paths) > 1 or failed:
                self.notify_user(
                    "TeleDrive — upload failed" if failed and not done
                    else "TeleDrive — upload finished", summary)

        self.run_worker(work)

    def on_upload_file(self):
        paths = filedialog.askopenfilenames(title="Choose file(s) to upload")
        if paths:
            self._upload_paths(list(paths))

    def on_upload_folder(self):
        folder = filedialog.askdirectory(title="Choose folder to upload")
        if not folder:
            return
        files = sorted(p for p in Path(folder).rglob("*") if p.is_file())
        if not files:
            messagebox.showinfo("Empty folder", "No files found in that folder.")
            return
        self._upload_paths(files)

    def on_download(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Nothing selected",
                                "Select a file in the list first.")
            return
        name = sel[0]
        outdir = filedialog.askdirectory(title="Download to folder")
        if not outdir:
            return
        creds = self.get_credentials()
        if not creds:
            return
        token, _chat_id = creds

        def work():
            index = td.load_index()
            entry = index["files"].get(name)
            if not entry:
                print(f"ERROR: '{name}' not in index. Refresh the list.")
                return
            out_path = Path(outdir) / entry["name"]
            parts = sorted(entry["chunks"], key=lambda c: c["part"])
            print(f"downloading {entry['name']} "
                  f"({td.human(entry['size'])}, {len(parts)} part(s))")
            with open(out_path, "wb") as out:
                for c in parts:
                    data = td.download_chunk(token, c["file_id"])
                    if entry["size"] == 0:
                        data = b""
                    out.write(data)
                    print(f"  part {c['part']}/{len(parts)} done")
            digest = td.sha256_of(out_path)
            if digest != entry["sha256"]:
                print("ERROR: sha256 mismatch - file may be corrupted.")
                return
            print(f"verified sha256 OK -> {out_path}")

        self.run_worker(work)

    def _mount_watchdog(self):
        """If the mount dies underneath us, say so in the GUI instead
        of silently leaving a dead drive letter / vanished app."""
        try:
            if self.mount is not None and not self.mount.mounted:
                letter = self.mount.mountpoint
                self.mount = None
                self.mount_btn.config(state="normal",
                                      text="▶  Mount Drive")
                self.mount_dot.config(fg=RED)
                self.mount_status.config(
                    text=f"{letter} mount stopped - see log", fg=RED)
                self.letter_box.config(state="readonly")
                msg = (f"Mount {letter} stopped unexpectedly. "
                       f"Details in {tdm.log_file_path(tdm.data_dir())} - "
                       "send that file for debugging, then click "
                       "Mount Drive to retry.")
                self.log(msg)
                tdm.file_log(tdm.data_dir(), msg)
        except Exception:
            tdm.file_log(tdm.data_dir(), "watchdog error:\n"
                         + traceback.format_exc())
        self.after(5000, self._mount_watchdog)

    def on_toggle_mount(self):
        if self.mount is not None and self.mount.mounted:
            letter = self.mount.mountpoint
            try:
                self.mount.stop()
            except Exception as e:
                self.log(f"Unmount error: {e}")
            self.mount = None
            self.mount_btn.config(text="▶  Mount Drive")
            self.mount_dot.config(fg=MUTED)
            self.mount_status.config(text="Not mounted", fg=MUTED)
            self.letter_box.config(state="readonly")
            self.log(f"Unmounted {letter}")
            self._sync_status()
            self.refresh_list()
            return
        creds = self.get_credentials()
        if not creds:
            return
        token, chat_id = creds
        self._persist_config(token, chat_id)
        letter = self.letter_var.get().strip().upper() or "T"
        self.mount_btn.config(state="disabled")
        self.mount_dot.config(fg=ACCENT)
        self.mount_status.config(
            text=f"Mounting {letter + ':' if IS_WINDOWS else '~/TeleDrive'}"
                 " ...", fg=TEXT)

        def work():
            try:
                mount = tdm.mount_drive(
                    token, chat_id, letter=letter, base=tdm.data_dir(),
                    log=lambda msg: self.q.put(("log", msg)),
                    post_manifest=self.manifest_var.get(),
                    notify=lambda t, m: self.notify_user(t, m))
            except tdm.MountUnavailable as e:
                self.q.put(("mount_error", str(e)))
                return
            except Exception as e:
                self.q.put(("mount_error", f"Mount failed: {e}"))
                return
            self.q.put(("mounted", mount))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------- tray / lifecycle
    def _start_tray(self):
        """System tray / menu-bar icon. Graceful fallback: no tray
        (common on Linux without an AppIndicator; window minimizes)."""
        try:
            import pystray
        except ImportError:
            self.log("pystray not installed - closing the window will "
                     "minimize instead of going to the tray.")
            return
        image = make_tray_image()
        if image is None:
            self.log("Pillow not installed - no tray icon.")
            return

        def mount_label(item):
            return ("Unmount Drive" if self.mount is not None
                    and self.mount.mounted else "Mount Drive")

        menu = pystray.Menu(
            pystray.MenuItem("Open TeleDrive",
                             lambda icon, item: self.q.put(("tray_open", None)),
                             default=True),
            pystray.MenuItem(mount_label,
                             lambda icon, item: self.q.put(
                                 ("tray_toggle_mount", None))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit (unmount)",
                             lambda icon, item: self.q.put(("tray_exit", None))),
        )
        self.tray = pystray.Icon("TeleDrive", image,
                                 "TeleDrive • by CKraft", menu)
        threading.Thread(target=self.tray.run, daemon=True).start()

    def show_window(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def on_close_window(self):
        """X button: hide to tray, mount stays alive."""
        if self.tray is not None:
            self.withdraw()
            if not self._tray_notified:
                self._tray_notified = True
                try:
                    self.tray.notify(
                        "TeleDrive is still mounted. "
                        "Right-click the tray icon to open or exit.",
                        "TeleDrive • by CKraft")
                except Exception:
                    pass
            self.log("Window closed to tray - drive stays mounted.")
        else:
            self.iconify()
            self.log("Minimized - drive stays mounted. "
                     "Use Unmount Drive to remove it.")

    def exit_app(self):
        """Tray Exit: truly unmount and quit."""
        if self._exiting:
            return
        self._exiting = True
        self.watch_stop.set()
        if self.mount is not None and self.mount.mounted:
            try:
                self.mount.stop()
            except Exception:
                pass
            self.mount = None
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:
                pass
            self.tray = None
        self.destroy()

    def on_toggle_watch(self):
        if self.watch_thread and self.watch_thread.is_alive():
            self.watch_stop.set()
            self.log("Stopping watch...")
            return
        creds = self.get_credentials()
        if not creds:
            return
        folder = filedialog.askdirectory(title="Folder to watch")
        if not folder:
            return
        token, chat_id = creds
        self._persist_config(token, chat_id)
        self.watch_stop.clear()
        self.watch_btn.config(text="👁  Watching… (click to stop)")
        self.after(200, self._sync_status)
        self.watch_thread = threading.Thread(
            target=self._watch_loop,
            args=(token, chat_id, Path(folder),
                  self.manifest_var.get()),
            daemon=True)
        self.watch_thread.start()

    def _watch_loop(self, token, chat_id, folder, post_manifest=False):
        writer = QueueWriter(self.q)
        seen = {}
        with contextlib.redirect_stdout(writer):
            print(f"watching {folder} - new/changed files upload automatically")
            index = td.load_index()
            while not self.watch_stop.is_set():
                for p in sorted(folder.rglob("*")):
                    if self.watch_stop.is_set():
                        break
                    if not p.is_file() or p.name == td.INDEX_NAME:
                        continue
                    try:
                        stat = p.stat()
                        state = (stat.st_mtime, stat.st_size)
                        if seen.get(str(p)) != state:
                            time.sleep(2)  # let any copy finish
                            if p.stat().st_size != stat.st_size:
                                continue
                            td.upload_file(
                                token, chat_id, p, index,
                                post_manifest=post_manifest,
                                notify=lambda t, m: self.notify_user(t, m))
                            seen[str(p)] = (p.stat().st_mtime,
                                            p.stat().st_size)
                    except (OSError, SystemExit) as e:
                        print(f"watch error: {e}")
                        # Don't retry (and re-notify) every 10 s;
                        # retry when the file changes again.
                        try:
                            st = p.stat()
                            seen[str(p)] = (st.st_mtime, st.st_size)
                        except OSError:
                            pass
                self.watch_stop.wait(10)
            print("watch stopped.")
        writer.flush()
        self.q.put(("watch_done", None))
        self.q.put(("done", None))


def main():
    enable_dpi_awareness()
    if not acquire_single_instance():
        # Already running (probably in the tray) - don't double-mount.
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo(
                "TeleDrive • by CKraft",
                "TeleDrive is already running - check the system "
                "tray / menu bar.")
            root.destroy()
        except tk.TclError:
            pass
        return
    app = TelegramDriveApp()
    app.protocol("WM_DELETE_WINDOW", app.on_close_window)
    app.mainloop()


if __name__ == "__main__":
    main()
