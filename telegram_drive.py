#!/usr/bin/env python3
"""
telegram_drive.py - Your own Telegram-as-drive, using ONLY the official
Telegram Bot API directly. No third-party app, service, or library.
Python 3 standard library only - nothing to pip install.

Config (environment variables, never hardcode):
    TELEGRAM_BOT_TOKEN   token from @BotFather
    TELEGRAM_CHAT_ID     your private channel id (e.g. -1001234567890)

Commands:
    python telegram_drive.py upload <file-or-folder>
    python telegram_drive.py list
    python telegram_drive.py download <name> [outdir]
    python telegram_drive.py watch <folder> [--interval SECONDS]

Why 19 MB chunks?
    Bot API upload limit is 50 MB, but bot download (getFile) limit is
    20 MB. Chunking at 19 MB means every chunk can be both uploaded AND
    downloaded through the Bot API, so files of any size round-trip.
"""
import argparse
import hashlib
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

CHUNK_SIZE = 19 * 1024 * 1024          # 19 MiB - under the 20 MB getFile limit
INDEX_NAME = "telegram_drive_index.json"
API_BASE = "https://api.telegram.org"
MAX_RETRIES = 4


# ---------------------------------------------------------------- config
def get_config():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    missing = []
    if not token:
        missing.append("TELEGRAM_BOT_TOKEN")
    if not chat_id:
        missing.append("TELEGRAM_CHAT_ID")
    if missing:
        sys.exit(
            "ERROR: missing environment variable(s): " + ", ".join(missing) +
            "\nSee README.md for setup. Never paste your token into chat or code."
        )
    return token, chat_id


def index_path():
    # Index lives next to this script so it is found from any folder.
    return Path(__file__).resolve().parent / INDEX_NAME


def load_index():
    p = index_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            sys.exit(f"ERROR: {p} is corrupted. Fix or delete it and re-upload.")
    return {"files": {}}


def save_index(index):
    p = index_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(index, indent=2), encoding="utf-8")
    tmp.replace(p)  # atomic


# ---------------------------------------------------------------- helpers
def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def format_duration(seconds):
    seconds = max(0.0, float(seconds))
    if seconds < 60:
        return f"{seconds:.1f}s"
    m, sec = divmod(int(round(seconds)), 60)
    if m < 60:
        return f"{m}m {sec:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m {sec:02d}s"


def upload_finished_line(name, size, seconds):
    """Clear one-line completion message (log + notification body)."""
    speed = f", {human(size / seconds)}/s" if seconds > 0.05 and size else ""
    return (f"✅ Upload finished: {name} ({human(size)}) "
            f"in {format_duration(seconds)}{speed}")


def _safe_notify(notify, title, message):
    """Notification callbacks must never break an upload."""
    if notify is None:
        return
    try:
        notify(title, message)
    except Exception:
        pass


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024


def api_call(token, method, data=None, files=None, timeout=120):
    """POST to Bot API with retries. files: {field: (filename, bytes)}"""
    url = f"{API_BASE}/bot{token}/{method}"
    last_err = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            if files:
                boundary = "----tgdrive" + uuid.uuid4().hex
                body = b""
                for key, value in (data or {}).items():
                    body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                             f'name="{key}"\r\n\r\n{value}\r\n').encode()
                for key, (filename, content) in files.items():
                    ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
                    body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                             f'name="{key}"; filename="{filename}"\r\n'
                             f"Content-Type: {ctype}\r\n\r\n").encode()
                    body += content + b"\r\n"
                body += f"--{boundary}--\r\n".encode()
                req = urllib.request.Request(
                    url, data=body, method="POST",
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
            else:
                body = json.dumps(data or {}).encode()
                req = urllib.request.Request(
                    url, data=body, method="POST",
                    headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                result = json.loads(resp.read().decode())
            if not result.get("ok"):
                raise RuntimeError(f"Telegram API error: {result.get('description')}")
            return result["result"]
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            last_err = RuntimeError(f"HTTP {e.code}: {detail}")
            if e.code in (400, 401, 403, 404):
                break  # config/auth errors will not fix themselves
        except (urllib.error.URLError, TimeoutError, RuntimeError) as e:
            last_err = e
        if attempt < MAX_RETRIES:
            wait = 2 ** attempt
            print(f"  retry {attempt}/{MAX_RETRIES - 1} in {wait}s ({last_err})")
            time.sleep(wait)
    raise SystemExit(f"ERROR calling {method}: {last_err}")


# ---------------------------------------------------------------- upload
def split_file(path, chunk_size=CHUNK_SIZE):
    """Yield (index, bytes) chunks of a file. Used by upload and tests."""
    with open(path, "rb") as f:
        i = 0
        while True:
            data = f.read(chunk_size)
            if not data:
                break
            yield i, data
            i += 1


def manifest_enabled_from_env():
    """Recovery manifests are OFF unless explicitly opted in."""
    return os.environ.get("TELEGRAM_DRIVE_MANIFEST", "").strip().lower() \
        in ("1", "true", "yes", "on")


def post_manifest_message(token, chat_id, entry):
    """Post the JSON recovery manifest as a visible channel message.
    Opt-in only - by default uploads post NO text message, just the
    file parts with a short caption. Returns True if posted."""
    manifest = json.dumps({"tg_drive_manifest": entry}, indent=2)
    if len(manifest) > 4000:
        return False
    api_call(token, "sendMessage",
             data={"chat_id": chat_id, "text": manifest})
    return True


def upload_file(token, chat_id, path, index, post_manifest=False,
                notify=None):
    """Upload one file. Returns True if uploaded, False if skipped
    (unchanged). notify(title, message), if given, is called once on
    finish and once on failure - never per chunk."""
    path = Path(path)
    size = path.stat().st_size
    digest = sha256_of(path)
    existing = index["files"].get(path.name)
    if existing and existing.get("sha256") == digest:
        print(f"skip (already uploaded, unchanged): {path.name}")
        return False
    n_chunks = max(1, (size + CHUNK_SIZE - 1) // CHUNK_SIZE)
    print(f"uploading {path.name} ({human(size)}, {n_chunks} chunk(s))")
    started = time.monotonic()
    chunks = []
    try:
        if size == 0:
            # Telegram rejects empty documents; store a 1-byte placeholder.
            msg = api_call(token, "sendDocument",
                           data={"chat_id": chat_id,
                                 "caption": f"[tg-drive] {path.name} part 1/1 (empty file)"},
                           files={"document": (f"{path.name}.part001", b"\0")})
            chunks.append({"part": 1, "message_id": msg["message_id"],
                           "file_id": msg["document"]["file_id"], "size": 0})
        else:
            for i, data in split_file(path):
                part = i + 1
                print(f"  part {part}/{n_chunks} ({human(len(data))}) ...", end="", flush=True)
                msg = api_call(
                    token, "sendDocument",
                    data={"chat_id": chat_id,
                          "caption": f"[tg-drive] {path.name} part {part}/{n_chunks}"},
                    files={"document": (f"{path.name}.part{part:03d}", data)})
                chunks.append({"part": part, "message_id": msg["message_id"],
                               "file_id": msg["document"]["file_id"], "size": len(data)})
                print(" done")
    except BaseException:
        print(f"❌ Upload failed: {path.name} — see log")
        _safe_notify(notify, "TeleDrive — upload failed",
                     f"Upload failed: {path.name} — see log")
        raise
    entry = {"name": path.name, "size": size, "sha256": digest,
             "uploaded_at": time.strftime("%Y-%m-%d %H:%M:%S"), "chunks": chunks}
    index["files"][path.name] = entry
    save_index(index)
    # No manifest text message by default - the local index JSON next
    # to the app is the directory listing. Only post the visible JSON
    # recovery manifest if the user explicitly opted in.
    if post_manifest:
        try:
            post_manifest_message(token, chat_id, entry)
        except SystemExit:
            pass  # manifest is a nicety, not the upload itself
    seconds = time.monotonic() - started
    print(upload_finished_line(path.name, size, seconds))
    _safe_notify(notify, "TeleDrive — upload finished",
                 f"Upload finished: {path.name} ({human(size)})")
    return True

def cmd_upload(args):
    token, chat_id = get_config()
    index = load_index()
    target = Path(args.path)
    if not target.exists():
        sys.exit(f"ERROR: not found: {target}")
    files = [target] if target.is_file() else sorted(
        p for p in target.rglob("*") if p.is_file())
    if not files:
        sys.exit("ERROR: no files to upload.")
    started = time.monotonic()
    done = skipped = failed = 0
    total = 0
    for f in files:
        try:
            if upload_file(token, chat_id, f, index,
                           post_manifest=getattr(args, "manifest", False)
                           or manifest_enabled_from_env()):
                done += 1
                total += f.stat().st_size
            else:
                skipped += 1
        except SystemExit as e:
            failed += 1
            print(e)
    if len(files) > 1 or failed:
        print(f"✅ Upload finished: {done} file(s) ({human(total)}) "
              f"in {format_duration(time.monotonic() - started)}"
              + (f", {skipped} skipped" if skipped else "")
              + (f", {failed} failed — see log" if failed else ""))
    if failed and not done:
        sys.exit(1)


# ---------------------------------------------------------------- list
def cmd_list(args):
    index = load_index()
    files = index["files"]
    if not files:
        print("No files indexed yet. Upload something first.")
        return
    print(f"{'NAME':<45} {'SIZE':>10}  PARTS  UPLOADED")
    for name in sorted(files):
        e = files[name]
        print(f"{name:<45} {human(e['size']):>10}  {len(e['chunks']):<6} {e.get('uploaded_at','')}")
    print(f"\n{len(files)} file(s), {human(sum(e['size'] for e in files.values()))} total")


# ---------------------------------------------------------------- download
def download_chunk(token, file_id):
    info = api_call(token, "getFile", data={"file_id": file_id})
    url = f"{API_BASE}/file/bot{token}/{info['file_path']}"
    last_err = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with urllib.request.urlopen(url, timeout=180) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
            if attempt < MAX_RETRIES:
                time.sleep(2 ** attempt)
    raise SystemExit(f"ERROR downloading chunk: {last_err}")


def reassemble(chunks_bytes, out_path):
    """Write chunk bytes in order to out_path. Used by download and tests."""
    with open(out_path, "wb") as out:
        for data in chunks_bytes:
            out.write(data)


def cmd_download(args):
    token, _ = get_config()
    index = load_index()
    entry = index["files"].get(args.name)
    if not entry:
        sys.exit(f"ERROR: '{args.name}' not in index. Run: list")
    outdir = Path(args.outdir or ".")
    outdir.mkdir(parents=True, exist_ok=True)
    out_path = outdir / entry["name"]
    parts = sorted(entry["chunks"], key=lambda c: c["part"])
    print(f"downloading {entry['name']} ({human(entry['size'])}, {len(parts)} part(s))")
    with open(out_path, "wb") as out:
        for c in parts:
            print(f"  part {c['part']}/{len(parts)} ...", end="", flush=True)
            data = download_chunk(token, c["file_id"])
            if entry["size"] == 0:
                data = b""  # placeholder byte for empty files
            out.write(data)
            print(" done")
    digest = sha256_of(out_path)
    if digest != entry["sha256"]:
        sys.exit(f"ERROR: sha256 mismatch!\n  expected {entry['sha256']}\n  got      {digest}")
    print(f"verified sha256 OK -> {out_path}")


# ---------------------------------------------------------------- watch
def cmd_watch(args):
    token, chat_id = get_config()
    folder = Path(args.folder)
    if not folder.is_dir():
        sys.exit(f"ERROR: not a folder: {folder}")
    index = load_index()
    seen = {}  # path -> (mtime, size)
    print(f"watching {folder} every {args.interval}s - Ctrl+C to stop")
    try:
        while True:
            for p in sorted(folder.rglob("*")):
                if not p.is_file() or p.name == INDEX_NAME:
                    continue
                stat = p.stat()
                key = str(p)
                state = (stat.st_mtime, stat.st_size)
                if seen.get(key) != state:
                    # Wait until the file stops changing (copy finished).
                    time.sleep(2)
                    if p.stat().st_size != stat.st_size:
                        continue
                    try:
                        upload_file(token, chat_id, p, index,
                                    post_manifest=getattr(args, "manifest", False)
                                    or manifest_enabled_from_env())
                    except SystemExit as e:
                        print(e)
                    seen[key] = (p.stat().st_mtime, p.stat().st_size)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nstopped.")


# ---------------------------------------------------------------- main
def main():
    parser = argparse.ArgumentParser(
        description="Telegram-as-drive via the official Bot API only.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("upload", help="upload a file or folder")
    p.add_argument("path")
    p.add_argument("--manifest", action="store_true",
                   help="also post a visible JSON recovery manifest "
                        "message to the channel (default: off)")
    p.set_defaults(func=cmd_upload)

    p = sub.add_parser("list", help="list indexed files")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("download", help="download a file by name")
    p.add_argument("name")
    p.add_argument("outdir", nargs="?", default=".")
    p.set_defaults(func=cmd_download)

    p = sub.add_parser("watch", help="auto-upload new/changed files in a folder")
    p.add_argument("folder")
    p.add_argument("--interval", type=int, default=10)
    p.add_argument("--manifest", action="store_true",
                   help="also post a visible JSON recovery manifest "
                        "message per upload (default: off)")
    p.set_defaults(func=cmd_watch)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
