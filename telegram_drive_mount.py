#!/usr/bin/env python3
"""
telegram_drive_mount.py - mount TeleDrive as a disk.

Windows: WinFsp (https://winfsp.dev) via `winfspy`, drive letter T:.
Linux:   FUSE via `fusepy`, folder ~/TeleDrive (needs fusermount).
macOS:   macFUSE via `fusepy`, folder ~/TeleDrive (needs macFUSE).
The DriveStore core below is shared by all three.

How it works
------------
* The directory listing comes from telegram_drive_index.json (the same
  index the CLI/GUI use). Folders are virtual: they live in the index
  under "folders", and file keys may contain "/" (e.g. "Photos/cat.jpg").
* Reading a file downloads only the 19 MB chunks that cover the bytes
  being read, into a local cache folder (telegram_drive_cache/ next to
  the app). Later reads of the same bytes come from cache.
* Writing/copying a file in Explorer buffers it to a local staging file.
  On close (or flush) it is split into 19 MB chunks and uploaded to your
  private Telegram channel through the official Bot API - exactly like
  the Upload button. Editing an existing file re-uploads it on close.
* Delete removes the index entry and best-effort deletes the chunk
  messages from the channel (Bot API deleteMessage).
* Rename moves the index entry; no re-upload.

Config: telegram_drive_config.json next to the app (written by the GUI),
or TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID environment variables.
The token is never hardcoded and never leaves your machine except to
api.telegram.org.

Requirements:
  Windows: WinFsp runtime (https://winfsp.dev) + winfspy (Python 3.11
     x64 for building; the built .exe then needs no Python).
  Linux:   fuse3 (fusermount3) or fuse (fusermount) + fusepy.
  macOS:   macFUSE (https://macfuse.github.io) + fusepy; approve the
     system extension in System Settings > Privacy & Security.
  A filesystem driver is unavoidable for a real disk; it is NOT a
  storage service, your files still go only to your Telegram channel.

Config/index/cache/log live next to the app on Windows; on Linux in
~/.config/teledrive, on macOS in ~/Library/Application Support/TeleDrive
(or next to the app if a config already exists there).
This module imports cleanly everywhere; mount_drive() says clearly
what is missing if the platform driver is not installed.
"""
import errno
import functools
import hashlib
import json
import os
import shutil
import stat as statmod
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import telegram_drive as td

CONFIG_NAME = "telegram_drive_config.json"
LOG_NAME = "telegram_drive.log"
CACHE_DIR_NAME = "telegram_drive_cache"
VOLUME_LABEL = "TeleDrive"
# Fake but huge capacity so Explorer shows a roomy drive. Telegram has no
# quota API for bots; this is display only, not a promise.
VOLUME_TOTAL = 16 * 1024 ** 4          # 16 TiB shown in Explorer
SECTOR = 4096

# WinFsp cleanup flags (FspCleanupDelete etc.)
FSP_CLEANUP_DELETE = 0x01
FSP_CLEANUP_SET_ALLOCATION_SIZE = 0x02
FSP_CLEANUP_SET_ARCHIVE_BIT = 0x10
FSP_CLEANUP_SET_LAST_ACCESS_TIME = 0x20
FSP_CLEANUP_SET_LAST_WRITE_TIME = 0x40
FSP_CLEANUP_SET_CHANGE_TIME = 0x80

# FILE_ATTRIBUTE values (used even without winfspy, e.g. in tests)
ATTR_DIRECTORY = 0x10
ATTR_ARCHIVE = 0x20
ATTR_NORMAL = 0x80


class MountUnavailable(RuntimeError):
    """Raised when mounting is impossible here, with a human explanation."""


def app_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def data_dir():
    """Where config/index/cache/log live.
    Windows: next to the app (unchanged). Linux: ~/.config/teledrive
    (XDG_CONFIG_HOME honoured). macOS: ~/Library/Application Support/
    TeleDrive. A config already sitting next to the app wins on
    Linux/macOS too, so portable installs keep working."""
    if sys.platform == "win32":
        return app_dir()
    if (app_dir() / CONFIG_NAME).exists():
        return app_dir()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "TeleDrive"
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    return (Path(xdg) if xdg else Path.home() / ".config") / "teledrive"


def default_mountpoint():
    """'T:' on Windows, '~/TeleDrive' folder on Linux/macOS."""
    if sys.platform == "win32":
        return "T:"
    return str(Path.home() / "TeleDrive")


def load_config(base=None):
    """Token/chat_id from telegram_drive_config.json, else environment."""
    base = Path(base) if base else data_dir()
    token = chat_id = ""
    p = base / CONFIG_NAME
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            token = str(data.get("token", "")).strip()
            chat_id = str(data.get("chat_id", "")).strip()
        except (json.JSONDecodeError, OSError):
            pass
    token = token or os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    return token, chat_id


def load_post_manifest(base=None):
    """Recovery-manifest opt-in from config (default OFF).

    Uploads post NO visible JSON text message unless the user ticked
    "Post recovery manifest to channel" in the GUI (config flag
    post_manifest) or set TELEGRAM_DRIVE_MANIFEST=1.
    """
    if td.manifest_enabled_from_env():
        return True
    base = Path(base) if base else data_dir()
    p = base / CONFIG_NAME
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return bool(data.get("post_manifest", False))
        except (json.JSONDecodeError, OSError):
            pass
    return False


def normalize_path(file_name):
    """WinFsp path ('\\Photos\\cat.jpg') -> index key ('Photos/cat.jpg').
    Root is ''. Raises ValueError on traversal / alternate data streams."""
    name = str(file_name).replace("\\", "/").strip("/")
    if not name:
        return ""
    parts = []
    for part in name.split("/"):
        if part in ("", "."):
            continue
        if part == ".." or ":" in part:
            raise ValueError(f"bad path: {file_name!r}")
        parts.append(part)
    return "/".join(parts)


def _filetime(epoch_seconds):
    """Unix epoch -> Windows FILETIME (100ns ticks since 1601)."""
    return int((epoch_seconds + 11644473600) * 10_000_000)


def _entry_epoch(entry):
    try:
        return time.mktime(time.strptime(entry.get("uploaded_at", ""),
                                         "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return time.time()


_log_lock = threading.Lock()


def log_file_path(base=None):
    return (Path(base) if base else data_dir()) / LOG_NAME


def file_log(base, msg):
    """Append one line to telegram_drive.log next to the app, flushed
    immediately. Never raises - logging must not kill the drive.
    (In the windowed .exe there is no console, so this file is the
    only place crash tracebacks can go.)"""
    try:
        path = log_file_path(base)
        with _log_lock:
            try:
                if path.exists() and path.stat().st_size > 5 * 1024 * 1024:
                    path.write_text("", encoding="utf-8")  # crude rotation
            except OSError:
                pass
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            with open(path, "a", encoding="utf-8", errors="replace") as f:
                f.write(f"[{stamp}] {msg}\n")
                f.flush()
                os.fsync(f.fileno())
    except Exception:
        pass


class DriveStore:
    """Platform-independent core: index, chunk cache, staging, upload.

    All Telegram access goes through telegram_drive.api_call /
    download_chunk, so tests can monkeypatch those two functions.
    """

    def __init__(self, token, chat_id, base=None, log=None,
                 post_manifest=False, notify=None):
        self.token = token
        self.chat_id = chat_id
        # Visible JSON manifest per upload: opt-in only, default off.
        self.post_manifest = bool(post_manifest)
        # notify(title, message): once per finished/failed file commit,
        # never per chunk. Set by the GUI (tray toast); None in CLI/tests.
        self.notify = notify
        self._fail_notified_at = {}  # key -> monotonic time (debounce)
        self.base = Path(base) if base else data_dir()
        self.index_file = self.base / td.INDEX_NAME
        self.cache_dir = self.base / CACHE_DIR_NAME
        self.base.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._gui_log = log
        self.log_file = log_file_path(self.base)

        def _log(msg):
            file_log(self.base, msg)
            if self._gui_log is not None:
                try:
                    self._gui_log(msg)
                except Exception:
                    pass
            else:
                try:
                    print(msg, flush=True)
                except Exception:
                    pass  # windowed exe: no stdout

        self.log = _log
        self.lock = threading.RLock()
        self.index = self._load_index()
        # key -> {"path": staging Path, "dirty": bool, "deleted": bool}
        self.pending = {}

    # ------------------------------------------------------------ index
    def _load_index(self):
        if self.index_file.exists():
            try:
                idx = json.loads(self.index_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                raise MountUnavailable(
                    f"{self.index_file} is corrupted. Fix or delete it.")
            idx.setdefault("files", {})
            idx.setdefault("folders", [])
            return idx
        return {"files": {}, "folders": []}

    def reload_index(self):
        with self.lock:
            fresh = self._load_index()
            # Keep in-memory pending files; disk index wins for the rest.
            self.index = fresh

    def save_index(self):
        with self.lock:
            tmp = self.index_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.index, indent=2),
                           encoding="utf-8")
            tmp.replace(self.index_file)

    # ------------------------------------------------------------ lookup
    def is_dir(self, key):
        if key == "":
            return True
        if key in self.index.get("folders", []):
            return True
        prefix = key + "/"
        return any(k.startswith(prefix) for k in self.index["files"])

    def canonical(self, key):
        """Resolve a key case-insensitively (Windows semantics):
        'cat.JPG' -> the stored 'Cat.jpg'. Returns key unchanged if
        no match. Root stays ''."""
        if not key or self.exists(key):
            return key
        low = key.lower()
        for cand in list(self.index["files"]) + list(self.pending) \
                + list(self.index.get("folders", [])):
            if cand.lower() == low:
                return cand
        # implicit folder (prefix of a file key)
        for cand in self.index["files"]:
            parts = cand.split("/")
            for i in range(1, len(parts)):
                folder = "/".join(parts[:i])
                if folder.lower() == low:
                    return folder
        return key

    def exists(self, key):
        return (key == "" or key in self.index["files"]
                or key in self.pending or self.is_dir(key))

    def file_size(self, key):
        if key in self.pending and self.pending[key]["path"].exists():
            return self.pending[key]["path"].stat().st_size
        entry = self.index["files"].get(key)
        return entry["size"] if entry else 0

    def list_children(self, dir_key):
        """[(name, is_dir, size, epoch)] for one directory level."""
        prefix = (dir_key + "/") if dir_key else ""
        out = {}
        for folder in self.index.get("folders", []):
            if folder.startswith(prefix) and folder != dir_key:
                rest = folder[len(prefix):]
                if rest and "/" not in rest:
                    out[rest] = (rest, True, 0, time.time())
        keys = list(self.index["files"]) + list(self.pending)
        for key in keys:
            if not key.startswith(prefix) or key == dir_key:
                continue
            rest = key[len(prefix):]
            if not rest:
                continue
            if "/" in rest:  # implicit subfolder
                name = rest.split("/", 1)[0]
                out.setdefault(name, (name, True, 0, time.time()))
            else:
                entry = self.index["files"].get(key, {})
                out[rest] = (rest, False, self.file_size(key),
                             _entry_epoch(entry))
        return [out[k] for k in sorted(out, key=str.lower)]

    def file_info(self, key):
        """WinFsp file-info dict for a key (root, folder, or file)."""
        now = _filetime(time.time())
        if self.is_dir(key) and key not in self.index["files"] \
                and key not in self.pending:
            return {"file_attributes": ATTR_DIRECTORY,
                    "allocation_size": 0, "file_size": 0,
                    "creation_time": now, "last_access_time": now,
                    "last_write_time": now, "change_time": now,
                    "index_number": 0}
        size = self.file_size(key)
        entry = self.index["files"].get(key, {})
        t = _filetime(_entry_epoch(entry)) if entry else now
        return {"file_attributes": ATTR_ARCHIVE,
                "allocation_size": ((size + SECTOR - 1) // SECTOR) * SECTOR,
                "file_size": size,
                "creation_time": t, "last_access_time": t,
                "last_write_time": t, "change_time": t,
                "index_number": 0}

    # ------------------------------------------------------------ cache
    def _chunk_cache_path(self, entry, part):
        d = self.cache_dir / entry["sha256"][:16]
        d.mkdir(parents=True, exist_ok=True)
        return d / f"part{part:03d}"

    def _ensure_chunk(self, entry, chunk):
        """Download one chunk into cache if missing; return its path."""
        path = self._chunk_cache_path(entry, chunk["part"])
        if path.exists() and path.stat().st_size == chunk["size"]:
            return path
        self.log(f"downloading {entry['name']} "
                 f"part {chunk['part']}/{len(entry['chunks'])} ...")
        data = td.download_chunk(self.token, chunk["file_id"])
        if entry["size"] == 0:
            data = b""
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        return path

    def read_range(self, key, offset, length):
        """Bytes [offset, offset+length) of a file; downloads only the
        chunks covering that range. Raises EOFError past end of file."""
        with self.lock:
            if key in self.pending and self.pending[key]["path"].exists():
                p = self.pending[key]["path"]
                with open(p, "rb") as f:
                    f.seek(offset)
                    data = f.read(length)
                if not data and length:
                    raise EOFError(key)
                return data
            entry = self.index["files"].get(key)
            if entry is None:
                raise FileNotFoundError(key)
            if offset >= entry["size"]:
                raise EOFError(key)
            end = min(entry["size"], offset + length)
            out = bytearray()
            pos = 0
            for chunk in sorted(entry["chunks"], key=lambda c: c["part"]):
                c_start, c_end = pos, pos + chunk["size"]
                pos = c_end
                if c_end <= offset or c_start >= end:
                    continue
                data = self._ensure_chunk(entry, chunk).read_bytes()
                lo = max(offset, c_start) - c_start
                hi = min(end, c_end) - c_start
                out += data[lo:hi]
            return bytes(out)

    def ensure_local_copy(self, key):
        """Full local file for editing: assemble from chunk cache."""
        entry = self.index["files"][key]
        dest_dir = self.cache_dir / "staging"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / (hashlib.sha256(key.encode()).hexdigest()[:12]
                           + "_" + Path(key).name)
        with open(dest, "wb") as out:
            for chunk in sorted(entry["chunks"], key=lambda c: c["part"]):
                out.write(self._ensure_chunk(entry, chunk).read_bytes())
        if td.sha256_of(dest) != entry["sha256"]:
            raise IOError(f"sha256 mismatch assembling {key}")
        return dest

    # ------------------------------------------------------------ write
    def begin_write(self, key, truncate=False):
        """Start (or resume) a staging file for key; return its path.
        Existing files are downloaded first unless truncating."""
        with self.lock:
            if key in self.pending:
                p = self.pending[key]["path"]
                if not p.exists():  # cache/staging was cleaned externally
                    if key in self.index["files"] and not truncate:
                        p = self.ensure_local_copy(key)
                    else:
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_bytes(b"")
                    self.pending[key]["path"] = p
                if truncate:
                    p.write_bytes(b"")
                    self.pending[key]["dirty"] = True
                return p
            if key in self.index["files"] and not truncate:
                path = self.ensure_local_copy(key)
            else:
                dest_dir = self.cache_dir / "staging"
                dest_dir.mkdir(parents=True, exist_ok=True)
                path = dest_dir / (
                    hashlib.sha256(key.encode()).hexdigest()[:12]
                    + "_" + Path(key).name)
                path.write_bytes(b"")
            self.pending[key] = {"path": path, "dirty": truncate,
                                 "deleted": False}
            return path

    def write_range(self, key, buffer, offset, write_to_eof=False):
        with self.lock:
            path = self.begin_write(key)
            with open(path, "r+b") as f:
                f.seek(0, os.SEEK_END) if write_to_eof else f.seek(offset)
                f.write(buffer)
            self.pending[key]["dirty"] = True
            return len(buffer)

    def set_size(self, key, new_size):
        with self.lock:
            path = self.begin_write(key)
            with open(path, "r+b") as f:
                f.truncate(new_size)
            self.pending[key]["dirty"] = True

    def _upload_chunks(self, key, path, size, n_chunks):
        """Upload staging file in 19 MB chunks; returns chunk list."""
        chunks = []
        if size == 0:
            msg = td.api_call(
                self.token, "sendDocument",
                data={"chat_id": self.chat_id,
                      "caption": f"[tg-drive] {key} part 1/1 "
                                 f"(empty file)"},
                files={"document": (f"{Path(key).name}.part001", b"\0")})
            chunks.append({"part": 1, "message_id": msg["message_id"],
                           "file_id": msg["document"]["file_id"],
                           "size": 0})
        else:
            for i, data in td.split_file(path):
                part = i + 1
                msg = td.api_call(
                    self.token, "sendDocument",
                    data={"chat_id": self.chat_id,
                          "caption": f"[tg-drive] {key} "
                                     f"part {part}/{n_chunks}"},
                    files={"document": (f"{Path(key).name}"
                                        f".part{part:03d}", data)})
                chunks.append({"part": part,
                               "message_id": msg["message_id"],
                               "file_id": msg["document"]["file_id"],
                               "size": len(data)})
                self.log(f"  part {part}/{n_chunks} done")
        return chunks

    def commit_write(self, key):
        """Upload the staging file for key (19 MB chunks), update index.
        No-op if nothing changed. Returns True if an upload happened."""
        with self.lock:
            pend = self.pending.get(key)
            if not pend or not pend["dirty"]:
                return False
            path = pend["path"]
            size = path.stat().st_size if path.exists() else 0
            digest = td.sha256_of(path) if path.exists() \
                else hashlib.sha256(b"").hexdigest()
            existing = self.index["files"].get(key)
            if existing and existing.get("sha256") == digest:
                pend["dirty"] = False
                return False
            n_chunks = max(1, (size + td.CHUNK_SIZE - 1) // td.CHUNK_SIZE)
            self.log(f"uploading {key} ({td.human(size)}, "
                     f"{n_chunks} chunk(s)) ...")
            started = time.monotonic()
            chunks = []
            try:
                chunks = self._upload_chunks(key, path, size, n_chunks)
            except BaseException:
                self.log(f"❌ Upload failed: {key} — see log")
                # Explorer may retry flush/close repeatedly; notify at
                # most once per file per 30 s so toasts don't spam.
                now = time.monotonic()
                if now - self._fail_notified_at.get(key, -60) >= 30:
                    self._fail_notified_at[key] = now
                    td._safe_notify(
                        self.notify, "TeleDrive — upload failed",
                        f"Upload failed: {Path(key).name} — see log")
                raise
            entry = {"name": key, "size": size, "sha256": digest,
                     "uploaded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "chunks": chunks}
            self.index["files"][key] = entry
            self.save_index()
            # No manifest text message by default - local index JSON
            # is the directory listing. Opt-in recovery manifest only.
            if self.post_manifest:
                try:
                    td.post_manifest_message(self.token, self.chat_id,
                                             entry)
                except (SystemExit, Exception):
                    pass  # manifest is a nicety, not the upload itself
            # Seed chunk cache from the staging file we already have.
            if size:
                for i, data in td.split_file(path):
                    cp = self._chunk_cache_path(entry, i + 1)
                    if not cp.exists():
                        cp.write_bytes(data)
            pend["dirty"] = False
            self._fail_notified_at.pop(key, None)
            seconds = time.monotonic() - started
            self.log(td.upload_finished_line(
                Path(key).name, size, seconds))
            td._safe_notify(
                self.notify, "TeleDrive — upload finished",
                f"Upload finished: {Path(key).name} ({td.human(size)})")
            return True

    def finish_write(self, key):
        """Commit if dirty, then drop the pending entry."""
        with self.lock:
            try:
                self.commit_write(key)
            finally:
                self.pending.pop(key, None)

    # ------------------------------------------------------------ mutate
    def create_folder(self, key):
        with self.lock:
            folders = self.index.setdefault("folders", [])
            if key and key not in folders:
                folders.append(key)
                self.save_index()

    def delete(self, key):
        """Remove file/folder from index; best-effort delete chunk
        messages from the channel. Returns True if something was removed."""
        with self.lock:
            if key and key not in self.index["files"] \
                    and key not in self.pending and self.is_dir(key) \
                    and self.list_children(key):
                raise OSError(f"folder not empty: {key}")
            removed = False
            entry = self.index["files"].pop(key, None)
            if entry:
                removed = True
                for chunk in entry.get("chunks", []):
                    mid = chunk.get("message_id")
                    if mid:
                        try:
                            td.api_call(self.token, "deleteMessage",
                                        data={"chat_id": self.chat_id,
                                              "message_id": mid})
                        except SystemExit as e:
                            self.log(f"note: could not delete chunk "
                                     f"message for {key}: {e}")
                shutil.rmtree(self.cache_dir / entry["sha256"][:16],
                              ignore_errors=True)
            if key in self.pending:
                pend = self.pending.pop(key)
                try:
                    pend["path"].unlink(missing_ok=True)
                except OSError:
                    pass
                removed = True
            folders = self.index.get("folders", [])
            if key in folders:
                # Only empty folders can be deleted (Explorer enforces
                # this too, but double-check the index).
                if self.list_children(key):
                    raise OSError(f"folder not empty: {key}")
                folders.remove(key)
                removed = True
            if removed:
                self.save_index()
                self.log(f"deleted: {key}")
            return removed

    def rename(self, old_key, new_key, replace=False):
        with self.lock:
            if old_key == new_key:
                return
            if self.exists(new_key) and not replace:
                raise FileExistsError(new_key)
            if replace and self.exists(new_key):
                self.delete(new_key)
            if old_key in self.index["files"]:
                entry = self.index["files"].pop(old_key)
                entry["name"] = new_key
                self.index["files"][new_key] = entry
            elif old_key in self.pending:
                self.pending[new_key] = self.pending.pop(old_key)
            elif old_key in self.index.get("folders", []):
                folders = self.index["folders"]
                folders[folders.index(old_key)] = new_key
                # Move everything under the folder too.
                prefix = old_key + "/"
                for key in list(self.index["files"]):
                    if key.startswith(prefix):
                        entry = self.index["files"].pop(key)
                        nk = new_key + "/" + key[len(prefix):]
                        entry["name"] = nk
                        self.index["files"][nk] = entry
                self.index["folders"] = [
                    new_key + "/" + f[len(prefix):]
                    if f.startswith(prefix) else f for f in folders]
            else:
                raise FileNotFoundError(old_key)
            # Parent folder of the target must exist virtually.
            parent = new_key.rsplit("/", 1)[0] if "/" in new_key else ""
            if parent:
                self.create_folder(parent)
            self.save_index()
            self.log(f"renamed: {old_key} -> {new_key}")


# ------------------------------------------------------------------ WinFsp
def _load_winfspy():
    if sys.platform != "win32":
        raise MountUnavailable(
            "Mounting a drive letter works on Windows only "
            f"(this is {sys.platform}). The Upload/Download/List "
            "features still work here.")
    try:
        import winfspy
        from winfspy.plumbing.security_descriptor import SecurityDescriptor
    except ImportError:
        raise MountUnavailable(
            "The 'winfspy' package is not available in this build.\n"
            "Rebuild with build_exe.bat using Python 3.11 x64 "
            "(winfspy publishes wheels up to CPython 3.11), and install "
            "the WinFsp runtime from https://winfsp.dev first.")
    return winfspy, SecurityDescriptor


def _make_operations_class(winfspy, SecurityDescriptor):
    FILE_ATTRIBUTE = winfspy.FILE_ATTRIBUTE
    CREATE_OPTIONS = winfspy.CREATE_FILE_CREATE_OPTIONS
    NTNotFound = winfspy.NTStatusObjectNameNotFound
    NTExists = winfspy.NTStatusObjectNameCollision
    NTNotDir = winfspy.NTStatusNotADirectory
    NTAccess = winfspy.NTStatusAccessDenied
    NTEOF = winfspy.NTStatusEndOfFile
    NTNotEmpty = winfspy.NTStatusDirectoryNotEmpty
    # NTStatusFileIsADirectory does not exist in winfspy; AccessDenied
    # is the safe equivalent Explorer understands.
    NTIsDir = NTAccess

    # Full access for System, Administrators and Everyone - this is your
    # own drive on your own PC; the real protection is your Windows login
    # plus the private Telegram channel.
    SD = SecurityDescriptor.from_string(
        "O:BAG:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;WD)")

    class Context:
        def __init__(self, key, is_dir):
            self.key = key
            self.is_dir = is_dir
            self.delete_on_close = False

        def __repr__(self):
            return f"Context({self.key!r}, dir={self.is_dir})"

    def guarded(fn):
        """Every WinFsp callback goes through here.

        Why: an exception escaping into winfspy's C callback in a
        windowed PyInstaller exe has nowhere to print and can take the
        whole process down (the drive "terminates" when opened).
        So: log op + path, serialize ops, convert ANY unexpected
        exception to a plain NTSTATUS error Explorer can display.
        NTStatusError subclasses pass through untouched (they are how
        we deliberately report NotFound / Collision / EOF / ...).
        """
        @functools.wraps(fn)
        def wrapper(self, *args, **kwargs):
            desc = ""
            try:
                if args:
                    a0 = args[0]
                    desc = a0.key if isinstance(a0, Context) else str(a0)
            except Exception:
                desc = "?"
            file_log(self.store.base, f"op {fn.__name__} {desc!r}")
            with self._lock:
                try:
                    return fn(self, *args, **kwargs)
                except Exception as e:
                    # Deliberate NTSTATUS errors: re-raise as-is.
                    if e.__class__.__name__.startswith("NTStatus"):
                        raise
                    file_log(self.store.base,
                             f"ERROR in {fn.__name__} {desc!r}:\n"
                             + traceback.format_exc())
                    if fn.__name__ in ("cleanup", "close"):
                        return None  # never fail cleanup/close
                    raise NTAccess()
                except BaseException:
                    # SystemExit etc. from telegram_drive.api_call must
                    # not kill the process either.
                    file_log(self.store.base,
                             f"FATAL-CLASS error in {fn.__name__} "
                             f"{desc!r}:\n" + traceback.format_exc())
                    if fn.__name__ in ("cleanup", "close"):
                        return None
                    raise NTAccess()
        return wrapper

    class Operations(winfspy.BaseFileSystemOperations):
        def __init__(self, store):
            super().__init__()
            self.store = store
            self.volume_label = VOLUME_LABEL
            self._lock = threading.RLock()

        # -- helpers -------------------------------------------------
        def _key(self, file_name):
            try:
                return normalize_path(file_name)
            except ValueError:
                raise NTNotFound()

        def _resolve(self, file_name):
            """Path -> canonical (case-insensitive) index key."""
            return self.store.canonical(self._key(file_name))

        # -- volume --------------------------------------------------
        @guarded
        def get_volume_info(self):
            used = sum(e.get("size", 0) for e in
                       self.store.index["files"].values())
            return {"total_size": VOLUME_TOTAL,
                    "free_size": max(0, VOLUME_TOTAL - used),
                    "volume_label": self.volume_label}

        @guarded
        def set_volume_label(self, volume_label):
            # winfspy ll_set_volume_label ignores the return value and
            # re-reads get_volume_info itself.
            label = str(volume_label).strip("\x00")[:31]
            self.volume_label = label or VOLUME_LABEL
            return None

        # -- security ------------------------------------------------
        @guarded
        def get_security_by_name(self, file_name):
            key = self._resolve(file_name)
            # Hide Windows probe files instead of erroring noisily.
            if Path(key).name.lower() in (
                    "desktop.ini", "thumbs.db", "$recycle.bin",
                    "system volume information", "autorun.inf"):
                raise NTNotFound()
            if not self.store.exists(key):
                raise NTNotFound()
            attrs = self.store.file_info(key)["file_attributes"]
            return int(attrs), SD.handle, int(SD.size)

        @guarded
        def get_security(self, file_context):
            # winfspy unpacks (descriptor, size) - return both plainly.
            return SD.handle, int(SD.size)

        @guarded
        def set_security(self, file_context, security_information,
                         modification_descriptor):
            return None  # accept and ignore; single-user drive

        # -- create / open -------------------------------------------
        @guarded
        def create(self, file_name, create_options, granted_access,
                   file_attributes, security_descriptor, allocation_size):
            key = self._key(file_name)
            if not key:
                raise NTExists()
            is_dir = bool(create_options &
                          CREATE_OPTIONS.FILE_DIRECTORY_FILE) or \
                bool(file_attributes &
                     FILE_ATTRIBUTE.FILE_ATTRIBUTE_DIRECTORY)
            if self.store.exists(self.store.canonical(key)):
                raise NTExists()
            parent = key.rsplit("/", 1)[0] if "/" in key else ""
            if parent and not self.store.is_dir(
                    self.store.canonical(parent)):
                raise NTNotFound()
            if is_dir:
                self.store.create_folder(key)
            else:
                self.store.begin_write(key, truncate=True)
                if allocation_size:
                    self.store.set_size(key, int(allocation_size))
            return Context(key, is_dir)

        @guarded
        def open(self, file_name, create_options, granted_access):
            key = self._resolve(file_name)
            if not self.store.exists(key):
                raise NTNotFound()
            is_dir = (self.store.is_dir(key)
                      and key not in self.store.index["files"]
                      and key not in self.store.pending)
            return Context(key, is_dir)

        @guarded
        def overwrite(self, file_context, file_attributes,
                      replace_file_attributes, allocation_size):
            if file_context.is_dir:
                raise NTIsDir()
            self.store.begin_write(file_context.key, truncate=True)
            if allocation_size:
                self.store.set_size(file_context.key,
                                    int(allocation_size))
            return None  # ll_overwrite re-reads get_file_info

        @guarded
        def cleanup(self, file_context, file_name, flags):
            key = file_context.key
            if flags & FSP_CLEANUP_DELETE:
                file_context.delete_on_close = True
            elif not file_context.is_dir:
                # Upload on close-of-handle; commit_write is a no-op
                # when nothing changed.
                self.store.commit_write(key)
            return None

        @guarded
        def close(self, file_context):
            key = file_context.key
            if file_context.delete_on_close:
                self.store.delete(key)
            elif not file_context.is_dir:
                self.store.finish_write(key)
            return None

        # -- read / write --------------------------------------------
        @guarded
        def read(self, file_context, offset, length):
            if file_context.is_dir:
                raise NTIsDir()
            try:
                data = self.store.read_range(file_context.key,
                                             int(offset), int(length))
            except EOFError:
                raise NTEOF()
            except FileNotFoundError:
                raise NTNotFound()
            # ll_read memmoves len(data) into a `length` buffer -
            # never return more than asked for.
            return bytes(data[:int(length)])

        @guarded
        def write(self, file_context, buffer, offset,
                  write_to_end_of_file, constrained_io=False):
            # NOTE: winfspy ll_write passes constrained_io as a 5th
            # argument; omitting it made every write raise TypeError.
            if file_context.is_dir:
                raise NTIsDir()
            data = bytes(buffer)
            if constrained_io:
                size = self.store.file_size(file_context.key)
                if offset >= size:
                    return 0
                data = data[:max(0, size - int(offset))]
                if not data:
                    return 0
            return self.store.write_range(file_context.key, data,
                                          int(offset),
                                          bool(write_to_end_of_file))

        @guarded
        def flush(self, file_context=None):
            # Volume flush passes no context (winfspy may hand us None
            # or fail earlier); handle both, never raise here.
            if file_context is not None and not file_context.is_dir:
                self.store.commit_write(file_context.key)
            return None  # ll_flush re-reads get_file_info

        # -- info ------------------------------------------------------
        @guarded
        def get_file_info(self, file_context):
            return self.store.file_info(file_context.key)

        @guarded
        def set_basic_info(self, file_context, file_attributes,
                           creation_time, last_access_time,
                           last_write_time, change_time, file_info=None):
            # NOTE: winfspy ll_set_basic_info passes a 7th file_info
            # argument; omitting it made Explorer's timestamp/attribute
            # updates raise TypeError. Accept and ignore the values.
            return self.store.file_info(file_context.key)

        @guarded
        def set_file_size(self, file_context, new_size,
                          set_allocation_size):
            if file_context.is_dir:
                raise NTIsDir()
            if not set_allocation_size:
                self.store.set_size(file_context.key, int(new_size))
            return None  # ll_set_file_size re-reads get_file_info

        @guarded
        def can_delete(self, file_context, file_name):
            key = file_context.key
            if not key:
                raise NTAccess()
            if file_context.is_dir and self.store.list_children(key):
                raise NTNotEmpty()
            return None

        @guarded
        def rename(self, file_context, file_name, new_file_name,
                   replace_if_exists):
            new_key = self._key(new_file_name)
            try:
                self.store.rename(file_context.key, new_key,
                                  replace=bool(replace_if_exists))
            except FileExistsError:
                raise NTExists()
            except FileNotFoundError:
                raise NTNotFound()
            file_context.key = new_key
            return None

        @guarded
        def read_directory(self, file_context, marker):
            key = file_context.key
            if not self.store.is_dir(key):
                raise NTNotDir()
            entries = []
            if key:  # . and .. for subfolders only
                entries.append((".", True, 0, time.time()))
                entries.append(("..", True, 0, time.time()))
            entries += self.store.list_children(key)
            # winfspy expects FLAT dicts: file_name + file_info fields
            # at top level (configure_file_info(**entry)). Nesting them
            # under "file_info" silently zeroed size/attributes.
            out = []
            for name, is_dir, size, epoch in entries:
                t = _filetime(epoch)
                out.append({
                    "file_name": name,
                    "file_attributes": ATTR_DIRECTORY if is_dir
                    else ATTR_ARCHIVE,
                    "allocation_size": ((size + SECTOR - 1)
                                        // SECTOR) * SECTOR,
                    "file_size": int(size),
                    "creation_time": t, "last_access_time": t,
                    "last_write_time": t, "change_time": t,
                    "index_number": 0,
                })
            if marker:
                # Marker = last name Explorer already received; return
                # everything after it in OUR (case-insensitive) order.
                names = [e["file_name"] for e in out]
                if marker in names:
                    out = out[names.index(marker) + 1:]
                else:
                    out = [e for e in out
                           if e["file_name"].lower() > marker.lower()]
            return out

        @guarded
        def get_dir_info_by_name(self, file_context, file_name):
            # file_name is the child name within file_context's folder.
            child = str(file_name).replace("\\", "/").strip("/")
            key = (file_context.key + "/" + child
                   if file_context.key else child)
            key = self.store.canonical(key)
            if not self.store.exists(key):
                raise NTNotFound()
            info = self.store.file_info(key)
            return {"file_name": Path(key).name, **info}

    return Operations


# ------------------------------------------------------------------ FUSE
# Linux (fuse3/fuse + fusepy) and macOS (macFUSE + fusepy). Same
# DriveStore core as Windows; only the OS adapter differs. Mounts as
# a folder, ~/TeleDrive by default - no drive letter.
def _linux_fuse_install_hint():
    """Install command for fusermount, matched to the distro."""
    distro = ""
    try:
        for line in Path("/etc/os-release").read_text(
                encoding="utf-8", errors="replace").splitlines():
            if line.startswith("ID=") or line.startswith("ID_LIKE="):
                distro += " " + line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    d = distro.lower()
    if any(x in d for x in ("debian", "ubuntu", "mint", "pop")):
        cmd = "sudo apt install fuse3"
    elif any(x in d for x in ("fedora", "rhel", "centos", "rocky", "alma")):
        cmd = "sudo dnf install fuse3"
    elif "arch" in d or "manjaro" in d:
        cmd = "sudo pacman -S fuse3"
    elif any(x in d for x in ("suse", "sles")):
        cmd = "sudo zypper install fuse3"
    elif "alpine" in d:
        cmd = "sudo apk add fuse3"
    else:
        cmd = ("install fuse3 with your package manager "
               "(apt/dnf/pacman/zypper: fuse3)")
    return cmd


def fuse_unavailable_reason():
    """None if FUSE mounting looks possible here, else a friendly
    explanation with the exact fix. Never raises."""
    if sys.platform == "win32":
        return None
    try:
        import fuse  # noqa: F401  (fusepy)
    except ImportError:
        return ("The 'fusepy' package is not available in this build.\n"
                "Reinstall TeleDrive, or for a source run: "
                "pip install fusepy")
    if sys.platform == "darwin":
        if not (Path("/Library/Filesystems/macfuse.fs").exists()
                or Path("/usr/local/lib/libfuse.dylib").exists()
                or shutil.which("mount_macfuse")):
            return ("macFUSE is not installed. TeleDrive needs it to "
                    "appear as a folder in Finder.\n"
                    "1. Install macFUSE from https://macfuse.github.io\n"
                    "2. Approve it in System Settings > Privacy & "
                    "Security (restart if asked)\n"
                    "3. Click Mount Drive again.")
        return None
    # Linux
    if not (shutil.which("fusermount3") or shutil.which("fusermount")):
        return ("FUSE is not installed (fusermount not found). "
                "TeleDrive needs it to appear as a folder.\n"
                f"Install it with:\n    {_linux_fuse_install_hint()}\n"
                "then click Mount Drive again.")
    return None


def _load_fusepy():
    reason = fuse_unavailable_reason()
    if reason:
        raise MountUnavailable(reason)
    import fuse
    return fuse


def _make_fuse_operations_class(fuse):
    """fusepy Operations adapter over DriveStore. Every op is guarded:
    an exception escaping into libfuse can kill the mount, so errors
    become errno values and tracebacks go to telegram_drive.log."""
    FuseOSError = fuse.FuseOSError

    def guarded(fn):
        @functools.wraps(fn)
        def wrapper(self, *args, **kwargs):
            try:
                return fn(self, *args, **kwargs)
            except FuseOSError:
                raise
            except FileNotFoundError:
                raise FuseOSError(errno.ENOENT)
            except FileExistsError:
                raise FuseOSError(errno.EEXIST)
            except EOFError:
                return b"" if fn.__name__ == "read" else 0
            except OSError as e:
                raise FuseOSError(e.errno or errno.EIO)
            except BaseException:
                file_log(self.store.base,
                         f"FUSE op {fn.__name__} failed:\n"
                         + traceback.format_exc())
                raise FuseOSError(errno.EIO)
        return wrapper

    class FuseOperations(fuse.Operations):
        def __init__(self, store):
            self.store = store
            self._handles = {}      # fh -> key
            self._next_fh = 1
            self._lock = threading.Lock()

        # -- helpers ------------------------------------------------
        def _key(self, path):
            try:
                key = normalize_path(path)
            except ValueError:
                raise FuseOSError(errno.EINVAL)
            return self.store.canonical(key)

        def _alloc(self, key):
            with self._lock:
                fh = self._next_fh
                self._next_fh += 1
                self._handles[fh] = key
                return fh

        def _handle_key(self, fh):
            key = self._handles.get(fh)
            if key is None:
                raise FuseOSError(errno.EBADF)
            return key

        # -- metadata -----------------------------------------------
        @guarded
        def getattr(self, path, fh=None):
            key = self._key(path)
            store = self.store
            with store.lock:
                if not store.exists(key):
                    raise FuseOSError(errno.ENOENT)
                is_dir = store.is_dir(key) \
                    and key not in store.index["files"] \
                    and key not in store.pending
                now = time.time()
                entry = store.index["files"].get(key, {})
                mtime = _entry_epoch(entry) if entry else now
                if is_dir:
                    return {"st_mode": statmod.S_IFDIR | 0o755,
                            "st_nlink": 2, "st_size": 0,
                            "st_uid": os.getuid(), "st_gid": os.getgid(),
                            "st_atime": now, "st_mtime": mtime,
                            "st_ctime": mtime}
                size = store.file_size(key)
                return {"st_mode": statmod.S_IFREG | 0o644,
                        "st_nlink": 1, "st_size": size,
                        "st_uid": os.getuid(), "st_gid": os.getgid(),
                        "st_atime": mtime, "st_mtime": mtime,
                        "st_ctime": mtime}

        @guarded
        def readdir(self, path, fh):
            key = self._key(path)
            with self.store.lock:
                if not self.store.is_dir(key):
                    raise FuseOSError(errno.ENOTDIR)
                names = [name for name, _d, _s, _e
                         in self.store.list_children(key)]
            return [".", ".."] + names

        @guarded
        def statfs(self, path):
            total_blocks = VOLUME_TOTAL // SECTOR
            used = sum(e.get("size", 0) for e in
                       self.store.index["files"].values())
            free_blocks = max(0, total_blocks - used // SECTOR)
            return {"f_bsize": SECTOR, "f_frsize": SECTOR,
                    "f_blocks": total_blocks, "f_bfree": free_blocks,
                    "f_bavail": free_blocks, "f_files": 1_000_000,
                    "f_ffree": 999_000, "f_namemax": 255}

        # -- file io --------------------------------------------------
        @guarded
        def open(self, path, flags):
            key = self._key(path)
            with self.store.lock:
                if not self.store.exists(key):
                    raise FuseOSError(errno.ENOENT)
                if self.store.is_dir(key) \
                        and key not in self.store.index["files"]:
                    raise FuseOSError(errno.EISDIR)
                if flags & os.O_TRUNC:
                    self.store.begin_write(key, truncate=True)
            return self._alloc(key)

        @guarded
        def create(self, path, mode, fi=None):
            key = self._key(path)
            with self.store.lock:
                if self.store.exists(key) \
                        and key not in self.store.index["files"] \
                        and key not in self.store.pending:
                    raise FuseOSError(errno.EISDIR)
                self.store.begin_write(
                    key, truncate=key in self.store.index["files"])
                # A brand-new empty file must appear immediately.
                self.store.pending[key]["dirty"] = True
            return self._alloc(key)

        @guarded
        def read(self, path, length, offset, fh):
            key = self._handle_key(fh) if fh else self._key(path)
            return self.store.read_range(key, offset, length)

        @guarded
        def write(self, path, data, offset, fh):
            key = self._handle_key(fh) if fh else self._key(path)
            return self.store.write_range(key, data, offset)

        @guarded
        def truncate(self, path, length, fh=None):
            key = self._handle_key(fh) if fh else self._key(path)
            self.store.set_size(key, length)
            return 0

        @guarded
        def flush(self, path, fh):
            # Upload on flush (close/fsync from apps) like Windows
            # flush; commit_write is a no-op when nothing changed.
            key = self._handle_key(fh)
            self.store.commit_write(key)
            return 0

        @guarded
        def fsync(self, path, datasync, fh):
            return self.flush(path, fh)

        @guarded
        def release(self, path, fh):
            key = self._handles.pop(fh, None)
            if key is not None:
                # Last close commits + drops pending (upload-finished
                # notification fires from commit_write, once per file).
                still_open = key in self._handles.values()
                if still_open:
                    self.store.commit_write(key)
                else:
                    self.store.finish_write(key)
            return 0

        # -- mutate ---------------------------------------------------
        @guarded
        def unlink(self, path):
            key = self._key(path)
            if not self.store.delete(key):
                raise FuseOSError(errno.ENOENT)
            return 0

        @guarded
        def mkdir(self, path, mode):
            key = self._key(path)
            if self.store.exists(key):
                raise FuseOSError(errno.EEXIST)
            self.store.create_folder(key)
            return 0

        @guarded
        def rmdir(self, path):
            key = self._key(path)
            if self.store.list_children(key):
                raise FuseOSError(errno.ENOTEMPTY)
            if not self.store.delete(key):
                raise FuseOSError(errno.ENOENT)
            return 0

        @guarded
        def rename(self, old, new):
            self.store.rename(self._key(old), self._key(new),
                              replace=True)
            return 0

        # -- accepted no-ops (metadata TeleDrive does not store) -----
        @guarded
        def chmod(self, path, mode):
            return 0

        @guarded
        def chown(self, path, uid, gid):
            return 0

        @guarded
        def utimens(self, path, times=None):
            return 0

        @guarded
        def access(self, path, mode):
            if not self.store.exists(self._key(path)):
                raise FuseOSError(errno.ENOENT)
            return 0

    return FuseOperations


class FuseMount:
    """Linux/macOS handle: .start() / .stop(), .mountpoint folder.
    fusepy runs in a daemon thread (foreground=False is not used;
    FUSE() blocks, so it gets its own thread and stop() unmounts
    via fusermount/umount, which makes FUSE() return)."""

    def __init__(self, token, chat_id, mountpoint=None, base=None,
                 log=None, post_manifest=False, notify=None):
        self.mountpoint = str(
            Path(mountpoint).expanduser() if mountpoint
            else Path.home() / "TeleDrive")
        self.letter = self.mountpoint  # GUI compat
        self.store = DriveStore(token, chat_id, base=base, log=log,
                                post_manifest=post_manifest,
                                notify=notify)
        self._thread = None
        self._ops = None
        self._mounted = False
        self._error = None

    @property
    def mounted(self):
        return self._mounted and self._thread is not None \
            and self._thread.is_alive()

    def start(self):
        if self.mounted:
            return self.mountpoint
        fuse = _load_fusepy()
        if not self.store.token or not self.store.chat_id:
            raise MountUnavailable(
                "Enter your Bot Token and Chat ID and Save Config first.")
        mp = Path(self.mountpoint)
        if mp.exists() and not mp.is_dir():
            raise MountUnavailable(
                f"{mp} exists and is not a folder. Move it away, "
                "then click Mount Drive again.")
        if mp.is_dir() and any(mp.iterdir()) \
                and not os.path.ismount(mp):
            raise MountUnavailable(
                f"{mp} already contains files. TeleDrive mounts on "
                "an empty folder - move those files elsewhere first.")
        mp.mkdir(parents=True, exist_ok=True)
        ops_cls = _make_fuse_operations_class(fuse)
        self._ops = ops_cls(self.store)
        file_log(self.store.base, f"mounting {mp} (FUSE)")

        def run():
            try:
                kwargs = {"foreground": True, "nothreads": False,
                          "fsname": "teledrive"}
                if sys.platform == "darwin":
                    kwargs["volname"] = VOLUME_LABEL
                fuse.FUSE(self._ops, str(mp), **kwargs)
            except BaseException as e:  # noqa: BLE001 - reported below
                self._error = e
                file_log(self.store.base,
                         "FUSE mount ended:\n" + traceback.format_exc())
            finally:
                self._mounted = False

        self._error = None
        self._thread = threading.Thread(target=run, daemon=True,
                                        name="teledrive-fuse")
        self._thread.start()
        # Wait briefly for the mount to appear (or fail fast).
        for _ in range(50):
            if os.path.ismount(mp):
                break
            if not self._thread.is_alive():
                break
            time.sleep(0.1)
        if not os.path.ismount(mp):
            err = self._error
            self._thread = None
            if sys.platform == "darwin":
                hint = ("Check macFUSE is installed and approved in "
                        "System Settings > Privacy & Security, then "
                        "try again.")
            else:
                hint = (f"Check FUSE is installed "
                        f"({_linux_fuse_install_hint()}), then try again.")
            raise MountUnavailable(
                f"Could not mount {mp}: {err or 'mount did not appear'}"
                f"\n{hint}")
        self._mounted = True
        self.store.log(f"TeleDrive mounted at {mp} ({VOLUME_LABEL})")
        return self.mountpoint

    def stop(self):
        if self._thread is None:
            return
        mp = self.mountpoint
        cmds = ([["umount", mp]] if sys.platform == "darwin" else
                [["fusermount3", "-u", mp], ["fusermount", "-u", mp],
                 ["umount", mp]])
        for cmd in cmds:
            if not shutil.which(cmd[0]):
                continue
            try:
                subprocess.run(cmd, timeout=15, capture_output=True)
            except (OSError, subprocess.TimeoutExpired):
                pass
            if not os.path.ismount(mp):
                break
        self._thread.join(timeout=10)
        self._thread = None
        self._mounted = False
        self.store.log(f"Unmounted {mp}")



class DriveMount:
    """Handle for a mounted drive: .start() / .stop(), .letter."""

    def __init__(self, token, chat_id, letter="T", base=None, log=None,
                 post_manifest=False, notify=None):
        letter = str(letter).strip().rstrip(":").upper()
        if len(letter) != 1 or not letter.isalpha():
            raise MountUnavailable(f"Bad drive letter: {letter!r} "
                                   "(pick one letter, e.g. T)")
        self.letter = letter
        self.store = DriveStore(token, chat_id, base=base, log=log,
                                post_manifest=post_manifest,
                                notify=notify)
        self._fs = None
        self._ops = None  # keep alive: WinFsp callbacks use it

    @property
    def mountpoint(self):
        return f"{self.letter}:"

    @property
    def mounted(self):
        return self._fs is not None

    def start(self):
        if self._fs is not None:
            return self.mountpoint
        winfspy, SecurityDescriptor = _load_winfspy()
        if not self.store.token or not self.store.chat_id:
            raise MountUnavailable(
                "Enter your Bot Token and Chat ID and Save Config first.")
        # Refuse to shadow an existing drive.
        if os.path.exists(self.mountpoint + "\\"):
            raise MountUnavailable(
                f"{self.mountpoint} is already in use. "
                "Pick another drive letter.")
        ops_cls = _make_operations_class(winfspy, SecurityDescriptor)
        self._ops = ops_cls(self.store)
        file_log(self.store.base,
                 f"mounting {self.mountpoint} (log: "
                 f"{self.store.log_file})")
        try:
            # Volume params matter: all-zero defaults (sector_size=0,
            # max_component_length=0, ...) are not a sane disk and
            # Explorer/WinFsp can misbehave. These mirror winfspy's
            # own reference memfs.
            fs = winfspy.FileSystem(
                self.mountpoint, self._ops,
                sector_size=512,
                sectors_per_allocation_unit=1,
                max_component_length=255,
                volume_creation_time=_filetime(time.time()),
                volume_serial_number=0x54474C44,  # "TGLD"
                file_info_timeout=1000,
                case_sensitive_search=0,
                case_preserved_names=1,
                unicode_on_disk=1,
                persistent_acls=1,
                post_cleanup_when_modified_only=1,
                um_file_context_is_user_context2=1,
                file_system_name="TelegramDrive",
            )
            fs.start()
        except MountUnavailable:
            raise
        except Exception as e:
            file_log(self.store.base,
                     "mount failed:\n" + traceback.format_exc())
            raise MountUnavailable(
                f"Could not mount {self.mountpoint}: {e}\n"
                "Check that the WinFsp runtime is installed "
                "(https://winfsp.dev) and the letter is free.")
        self._fs = fs
        self.store.log(f"TeleDrive mounted as {self.mountpoint}\\ "
                       f"({VOLUME_LABEL})")
        return self.mountpoint

    def stop(self):
        if self._fs is not None:
            try:
                self._fs.stop()
            finally:
                self._fs = None
                self.store.log(f"Unmounted {self.mountpoint}")


def mount_drive(token, chat_id, letter="T", base=None, log=None,
                post_manifest=False, notify=None, mountpoint=None):
    """Create + start a mount; returns the handle (call .stop()).
    Windows: DriveMount on a drive letter. Linux/macOS: FuseMount
    on ~/TeleDrive (or mountpoint if given; a path-like letter is
    also accepted as the folder for convenience)."""
    if sys.platform == "win32":
        mount = DriveMount(token, chat_id, letter=letter, base=base,
                           log=log, post_manifest=post_manifest,
                           notify=notify)
    else:
        folder = mountpoint or (letter if letter and
                                ("/" in str(letter) or "~" in str(letter))
                                else None)
        mount = FuseMount(token, chat_id, mountpoint=folder, base=base,
                          log=log, post_manifest=post_manifest,
                          notify=notify)
    mount.start()
    return mount


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(
        description="Mount TeleDrive as a disk (T: on Windows, "
                    "~/TeleDrive folder on Linux/macOS).")
    parser.add_argument("letter", nargs="?",
                        default="T" if sys.platform == "win32" else None,
                        help="drive letter on Windows (default T), "
                             "or mount folder on Linux/macOS "
                             "(default ~/TeleDrive)")
    parser.add_argument("--manifest", action="store_true",
                        help="post a visible JSON recovery manifest "
                             "message per upload (default: off)")
    args = parser.parse_args(argv)
    token, chat_id = load_config()
    if not token or not chat_id:
        sys.exit("ERROR: no Bot Token / Chat ID. Run the GUI once and "
                 "Save Config, or set TELEGRAM_BOT_TOKEN / "
                 "TELEGRAM_CHAT_ID. See README.md.")
    try:
        mount = mount_drive(
            token, chat_id, letter=args.letter,
            post_manifest=args.manifest or load_post_manifest())
    except MountUnavailable as e:
        sys.exit(f"ERROR: {e}")
    print(f"Mounted {mount.mountpoint} - press Ctrl+C to unmount.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        mount.stop()


if __name__ == "__main__":
    main()
