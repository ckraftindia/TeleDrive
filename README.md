# TeleDrive by CKraft — your own Telegram drive, no third-party app


> **Version 1.1.0** — now on **Windows, macOS and Linux**. Windows mounts as T: (WinFsp); macOS/Linux mount as the `~/TeleDrive` folder (macFUSE / fuse3). Same channel, same files, per-OS in-app updates. (v1.0.1 added the flicker fix, FHD/HiDPI UI, uninstaller and updater; v1.0.0 users install once manually, then updates arrive in-app.)
![CKraft](ckraft-wordmark.png)

Store files in your own private Telegram channel using **only the official
Telegram Bot API**, with a Python script you control. No third-party app,
service, or library. Python 3 standard library only — nothing to install
except Python itself.

Files of any size work: they are split into **19 MB chunks**, uploaded as
documents to your private channel, and reassembled on download with
SHA-256 verification.

> **Why 19 MB chunks?** The Bot API allows uploads up to 50 MB, but bot
> *downloads* (`getFile`) are limited to 20 MB. Chunking at 19 MB means
> every chunk can be both uploaded and downloaded through the Bot API.
> Trade-off: more messages for very large files (a 1 GB file = ~54 chunks),
> but everything round-trips. There is no honest way around the 20 MB
> download limit with a bot.

---

📖 **New here? Read the [User Manual](USER_MANUAL.md)** (also included as `USER_MANUAL.pdf`) — clean step-by-step setup, daily use, and troubleshooting.

## Single-file installer (TeleDrive-Setup.exe)

One installer file, like normal Windows apps:

1. **Build it once on a Windows PC:** unzip, double-click
   `build_installer.bat`. It creates **`dist\TeleDrive-Setup.exe`** —
   a single file with the whole TeleDrive app bundled inside.
   (PyInstaller cannot cross-build, so this one build must happen
   on Windows; after that the Setup file works on any Windows PC.)
2. **Run `TeleDrive-Setup.exe`** anywhere. The wizard asks:
   - **Welcome** — TeleDrive by CKraft
   - **Install folder** — where all system files are saved
     (app, logs, config, file index, cache). Default:
     `%LOCALAPPDATA%\TeleDrive`. Browse to change it.
   - **Options (checkboxes):**
     - [x] Create a desktop shortcut
     - [x] Run on start (select for running it all the time you turn on the PC)
     - [x] Create a Start Menu shortcut
     - [x] Launch TeleDrive when finished
   - **Install** — progress + log while it installs Python 3.11 /
     WinFsp if missing, builds the app, copies system files to your
     chosen folder (existing config/index/cache/logs are kept),
     creates shortcuts and sets run-on-start.
   - **Finish** — shows the installed location, Launch / Close.

If anything fails, the wizard shows a friendly error: what failed,
likely cause, what to do next, error code, and the `install.log`
path in your install folder — with **Retry** / **Close** buttons.
No raw tracebacks are shown; they are written to the log only.

## Easy install (INSTALL.bat, Windows)

1. Unzip `telegram-drive-app.zip`.
2. **Double-click `INSTALL.bat`** — that's it. It automatically:
   - finds Python 3.11, or installs it (winget / python.org),
   - finds the WinFsp driver, or downloads and installs it
     (Windows asks for admin approval for the driver — click Yes),
   - installs the build libraries and builds the app,
   - installs TeleDrive to `%LOCALAPPDATA%\TeleDrive`
     (existing config / file index / cache are never overwritten),
   - creates **Desktop + Start Menu shortcuts**,
   - asks **"Run on Windows startup?"** — press Enter for Yes
     (drive auto-mounts after every restart/login) or type `N`,
   - launches TeleDrive.
3. First launch: paste your Bot Token + Chat ID (steps below),
   click **Save Config**, then **Mount Drive**.

Full log is written to `install.log`. To remove TeleDrive later,
double-click `UNINSTALL.bat` (in the zip, and copied into the
install folder) — it asks whether to keep your config/index/cache
and never deletes your files in Telegram. Python and WinFsp are
left installed.

> `TeleDrive.iss` is an alternative Inno Setup script with the same
> wizard choices (folder, desktop shortcut, run on start, Start Menu,
> launch) for after the app exe has been built once.

The manual method (`build_exe.bat` + installing Python 3.11 and
WinFsp yourself) still works as a fallback — see the User Manual.

## Setup (one time, ~5 minutes)

### 1. Create your bot
1. In Telegram, open **@BotFather**.
2. Send `/newbot`, choose a name and a username ending in `bot`.
3. BotFather gives you a **token** like `123456789:AAE...`.
   **Keep it secret** — anyone with it controls your bot.
   Never paste it into chat, code, or GitHub.

### 2. Create a private channel and add the bot
1. Telegram → New Channel → name it e.g. `My Drive` → set it **Private**.
2. Open channel → Administrators → Add Administrator → add your bot.
   (It needs permission to post messages.)

### 3. Get the channel's chat ID
1. Post any message in the channel (e.g. `hello`).
2. Forward that message to **@userinfobot**, or open this URL in a browser
   (replace `<TOKEN>` with your token — do this only on your own device):

   ```
   https://api.telegram.org/bot<TOKEN>/getUpdates
   ```

   Find `"chat":{"id":-1001234567890,...}` — that number (starting with
   `-100`) is your `TELEGRAM_CHAT_ID`.

   If `getUpdates` is empty, post another message in the channel and retry
   (bots only see new posts after being added as admin).

### 4. Set environment variables

**Windows — PowerShell (current session):**
```powershell
$env:TELEGRAM_BOT_TOKEN = "123456789:AAE..."
$env:TELEGRAM_CHAT_ID   = "-1001234567890"
```
**Windows — PowerShell (permanent, for your user):**
```powershell
[Environment]::SetEnvironmentVariable("TELEGRAM_BOT_TOKEN", "123456789:AAE...", "User")
[Environment]::SetEnvironmentVariable("TELEGRAM_CHAT_ID", "-1001234567890", "User")
# then open a NEW PowerShell window
```
**Windows — CMD:**
```cmd
set TELEGRAM_BOT_TOKEN=123456789:AAE...
set TELEGRAM_CHAT_ID=-1001234567890
```
**Mac / Linux:**
```bash
export TELEGRAM_BOT_TOKEN="123456789:AAE..."
export TELEGRAM_CHAT_ID="-1001234567890"
# add those two lines to ~/.zshrc or ~/.bashrc to make them permanent
```

---

## Usage

```bash
# Upload a file (any size - auto-split into 19 MB chunks)
python telegram_drive.py upload "D:\Videos\ride.mp4"

# Upload a whole folder (recursive, skips unchanged files)
python telegram_drive.py upload "D:\MyFiles"

# See what is stored
python telegram_drive.py list

# Download (reassembles chunks, verifies SHA-256)
python telegram_drive.py download ride.mp4
python telegram_drive.py download ride.mp4 "D:\Downloads"

# Watch a folder - new/changed files upload automatically
python telegram_drive.py watch "D:\DriveFolder"
```

Notes:
- The index of your files is `telegram_drive_index.json`, created next to
  the app/script. **Back it up** — it is the sole directory listing and
  maps filenames to Telegram file IDs. Uploads post only the file parts
  (short `[tg-drive] name part x/y` caption) — **no JSON manifest text
  message** in the channel by default.
- Optional recovery manifest: tick **"Post recovery manifest to channel"**
  in the app (default OFF), or pass `--manifest` to the CLI upload/watch/
  mount commands, if you want a visible JSON manifest message per upload
  for manual recovery. Old manifest messages already in your channel can
  simply be deleted manually — they are not needed by the app.
- Re-uploading an unchanged file is skipped (SHA-256 compared).
- Uploading a changed file with the same name replaces its index entry
  (old chunks stay in the channel; delete them manually if you want).

## Limits — honest version
- Chunk size 19 MB (see why above). Uploads/downloads go at your
  connection speed; Telegram rate-limits bots, so huge batches can be slow.
- The CLI/GUI upload/download is not streaming. The optional mounted
  drive (below) looks like a disk in Explorer, but reads/writes still
  move 19 MB chunks over your internet connection.
- Telegram storage is not a backup guarantee. Keep another copy of
  anything irreplaceable.

## Privacy & security
- Files go only to **your private channel** via **your bot**. No third
  party sees them. But Telegram itself stores them (not end-to-end
  encrypted like Secret Chats) — don't store highly sensitive documents
  unencrypted. For sensitive files, zip them with a password first.
- Your bot token = full control of the bot. If it leaks, revoke it in
  @BotFather (`/revoke`) and set the new token.
- Anyone you add to the channel can see/download the files. Keep it private.

## Terms
Telegram's terms don't forbid storing your own files, but abusing it as
unlimited bulk storage (terabytes, automated mass uploads) can get a bot
or account limited. Personal use at reasonable scale is the intent here.

---

## Windows app (.exe) — TeleDrive GUI

`telegram_drive_app.py` is **TeleDrive by CKraft**: sidebar with logo and
status pills, a hero drive-status card (drive letter, Mount/Unmount),
files/total-stored stats, transfer progress, recent activity, Bot Token
(masked) + Chat ID fields, Upload File / Upload Folder, file list,
Download Selected, Watch Folder toggle and a collapsible status log.
Branding uses the supplied CKraft artwork (white + purple on black):
`ckraft-mark.png` (CK monogram, transparent) in the header/sidebar,
`ckraft-wordmark.png` (full wordmark, transparent) in the sidebar
footer, and `logo.png` / `logo.ico` (monogram on a black rounded
square) as the exe icon, tray icon and window icon. `make_logo.py`
re-processes the source artwork if present. UI uses the exact CKraft logo palette: purple `#8220FF`
(hover `#9D4DFF`), black `#050508`/`#000000`, white `#FFFFFF`,
near-black surfaces `#0A0A0F`/`#12121A`, borders `#262633`,
muted text `#A7A7B8` — no Telegram blue.
Exe Properties > Details shows ProductName **TeleDrive**, CompanyName
**CKraft** (the exe file keeps the name `TelegramDrive.exe` so the
Windows-startup entry keeps working). Config is saved to
`telegram_drive_config.json` next to the app — you type the token into the
app only, never into chat.

### Make the .exe (on your Windows laptop, one time, ~2 minutes)
1. Install **Python 3.11 x64** from python.org if needed — tick
   **"Add python.exe to PATH"** during install. (3.11 specifically:
   the `winfspy` drive-letter library publishes ready wheels only up to
   CPython 3.11; newer Pythons would need to compile it against the
   WinFsp SDK. The finished .exe needs no Python.)
2. Unzip `telegram-drive-app.zip`, then **double-click `build_exe.bat`**.
   It installs PyInstaller + winfspy + pystray + Pillow (tray icon) and creates
   **`dist\TelegramDrive.exe`**.
3. Copy `TelegramDrive.exe` anywhere, double-click it, paste your Bot Token
   + Chat ID, click **Save Config**. Done — no Python needed after that.

Notes:
- The .exe must be built on Windows (PyInstaller cannot cross-build a
  Windows .exe from Linux/Mac), which is why you get the build script
  instead of a ready .exe.
- Windows SmartScreen may warn on first run because the .exe is unsigned:
  **More info → Run anyway**. You built it yourself from the included source.
- Keep `telegram_drive_config.json` and `telegram_drive_index.json`
  (created next to the .exe) backed up and private — the config holds
  your bot token, the index maps filenames to Telegram file IDs.
- Prefer no build? With Python installed you can just run the GUI directly:
  `python telegram_drive_app.py`

---

## Mount as a disk drive (T: in File Explorer) — Windows

After setup you get a new disk in File Explorer, e.g. **T: (Telegram
Drive)**. Copy files in and they upload to your private channel; open a
file and its chunks download on demand into a local cache
(`telegram_drive_cache\` next to the app). Delete and rename work from
Explorer too.

### Setup order
1. **Install the WinFsp runtime** from https://winfsp.dev (one time).
   WinFsp is a filesystem *driver* — Windows cannot show a real drive
   letter without one, so this install is unavoidable. It is **not** a
   storage service and sees no account of yours: your files still go
   only to your own Telegram channel through your own bot.
2. **Build the .exe** with `build_exe.bat` (Python 3.11 x64, see above),
   or run `python telegram_drive_app.py` with winfspy installed.
3. Open the app, paste **Bot Token + Chat ID**, click **Save Config**
   (bot + private channel setup is at the top of this README).
4. Pick a free **drive letter** (T: by default), click **Mount Drive**.
   Open File Explorer → This PC: **Telegram Drive (T:)** is there.

### Permanent mount — tray + start with Windows
- **Closing the window (X) does not unmount.** The app hides to the
  **system tray** (bottom-right, near the clock; click the ^ arrow if
  hidden) and the disk stays in Explorer.
- Tray icon menu: **Open Telegram Drive**, **Mount/Unmount Drive**,
  **Exit (unmount)** — Exit is the only close that removes the disk
  and quits the app. Double-clicking the tray icon reopens the window.
- **"Start with Windows + auto-mount"** (checkbox in Options,
  on by default) adds the app to your Windows login startup
  (`HKCU\...\Run`) when you click **Save Config**. After a restart,
  the app launches by itself and mounts the drive automatically if
  your token + chat ID are saved. Uncheck it (then Save Config) to
  remove the startup entry and stop auto-mount.
- Launching the app twice does nothing harmful: the second copy
  detects the first (single-instance guard) and exits — check the tray.
- Note: if you move `TelegramDrive.exe` to a new folder, open it once
  and click **Save Config** again so the startup entry points at the
  new location (config/index files live next to the exe — move those too).

Command-line alternative (no GUI):
```bat
python telegram_drive_mount.py T
```

### How it behaves
- The listing comes from `telegram_drive_index.json` — files you uploaded
  with the CLI/GUI appear on the disk, and vice versa. Folders you create
  in Explorer are virtual folders stored in the index.
- **Reading** downloads only the 19 MB chunks covering the bytes read,
  then caches them locally. First open of a big file = download wait;
  second open = fast.
- **Writing/copying in** buffers to a local staging file, then uploads
  in 19 MB chunks when the file is closed. Explorer's copy bar finishes
  when the local copy finishes — watch for the **"Upload finished"** notification (below)
  before unmounting or shutting down.
- **Editing** a file on the disk downloads it first (if not cached),
  then re-uploads it on close. Old chunks stay in the channel.
- **Delete** removes the index entry and deletes the chunk messages
  from the channel (best effort). **Rename** just moves the index entry.
- The capacity Explorer shows (16 TB) is a display placeholder — bots
  have no quota API. It is not a promise of unlimited storage.

### Limitations — honest version
- **Speed = your internet + chunk round-trips.** Fine for documents,
  photos, videos you copy in/out. **Not** for running programs,
  databases, games, or anything needing fast random access or file
  locking — keep those on a real disk.
- Files are cached/staged **locally** next to the app
  (`telegram_drive_cache\`). That folder can grow; delete it anytime
  while unmounted (files re-download when next opened). Don't delete it
  mid-copy.
- `telegram_drive_index.json` **is** the sole directory listing. Back it
  up: without it, the chunks in your channel are unnamed parts. (The
  optional "Post recovery manifest to channel" checkbox, off by default,
  posts a JSON manifest per upload to help manual recovery — at the cost
  of a visible text message in the channel for every file.)
- One PC at a time: mounting the same index on two machines and writing
  from both will clash. The index is a local file, not synced.
- Telegram's terms don't forbid storing your own files, but abusing it
  as unlimited bulk storage (terabytes, automated mass uploads) can get
  a bot or account limited/banned. Personal use at reasonable scale.
- Not tested on every Windows/WinFsp version combination. If Mount
  fails, the app shows why (letter in use, WinFsp missing, winfspy
  missing) — fix that first, then retry.

## Upload-finished notifications

Every completed upload shows a Windows notification (system-tray toast)
so you know when an Explorer copy is really done uploading, not just
copied locally:

- **Mount write / Watch Folder / GUI upload:** `Upload finished:
  <filename> (<size>)` once per file — never per 19 MB chunk.
- **GUI folder / multi-file batch:** per-file toasts plus a summary,
  `Upload finished: N files (<total>) in <time>`.
- **Failure:** `Upload failed: <filename> — see log` (mount failures
  are debounced so Explorer retries don't spam toasts).
- The status log and Recent activity also get a clear line:
  `✅ Upload finished: <name> (<size>) in 12.3s, 4.2 MB/s`.
- No tray icon (e.g. pystray missing)? The message goes to the status
  log / recent activity, with a popup if the window is visible.

## Troubleshooting — drive terminates / disappears when opened

Fixed in the current build: several WinFsp callbacks had wrong
signatures for winfspy 0.8.4 (`write` missing `constrained_io`,
`set_basic_info` missing `file_info`, nested `read_directory` info,
all-zero volume params), and any exception escaping into the C
callback could kill the windowed .exe silently. Now every operation
is wrapped: errors are logged and returned to Explorer as a normal
error instead of terminating the app.

If it still crashes:

1. Rebuild: replace the files, double-click `build_exe.bat` again,
   open the new `dist\TelegramDrive.exe`.
2. Mount, then open T: in Explorer.
3. If anything goes wrong, find **`telegram_drive.log`** next to the
   .exe (the app's Status box shows the full path). It records every
   drive operation and full tracebacks.
4. Send the contents of `telegram_drive.log` (or a screenshot of its
   last lines) for debugging. It never contains your bot token.

---

**TeleDrive • by CKraft**


## Uninstall

Use **Windows Settings > Apps > TeleDrive > Uninstall**, or Start Menu > **Uninstall TeleDrive**, or `TeleDrive-Uninstall.exe` in the install folder. It asks whether to keep your config/file index/cache (default: keep, recommended) and never deletes files in Telegram.

## Updates

TeleDrive checks GitHub (ckraftindia/TeleDrive) for a newer release once a day, silently if offline. If one exists, a banner offers **Update now** — it downloads the installer for your OS (TeleDrive-Setup.exe / TeleDrive-macOS.dmg / TeleDrive-Linux.AppImage) and runs/opens it; your config and file index are preserved. You can also click **Check for updates** in the sidebar any time.

## macOS and Linux (v1.1.0)

Same TeleDrive, same private channel, same 19 MB chunks — the disk
appears as a folder **`~/TeleDrive`** instead of a drive letter.

### macOS

1. Install **macFUSE** from <https://macfuse.github.io> and approve it
   in **System Settings > Privacy & Security** (restart if asked).
   Without macFUSE, TeleDrive cannot appear in Finder — the app says
   so with these steps if it is missing.
2. Download **`TeleDrive-macOS.dmg`** from
   [GitHub Releases](https://github.com/ckraftindia/TeleDrive/releases),
   open it, drag **TeleDrive.app** into **Applications**.
3. First launch: **right-click TeleDrive.app > Open** (the app is
   unsigned, so double-click may be blocked by Gatekeeper; right-click
   > Open once is enough).
4. Paste Bot Token + Chat ID, **Save Config**, **Mount Drive**.
   Your disk is the **`~/TeleDrive`** folder in Finder.
5. Config/index/cache: `~/Library/Application Support/TeleDrive`.
   Start-on-login uses a LaunchAgent; closing the window hides to
   the menu bar and the mount stays.
6. Uninstall: `./uninstall.sh`, then drag TeleDrive.app to Trash.
   It asks before deleting config/index/cache (default keep) and
   never deletes files in Telegram.

Build it yourself on a Mac: `./build_macos.sh` → `dist/TeleDrive-macOS.dmg`.

### Linux

1. Install FUSE: `sudo apt install fuse3` (Debian/Ubuntu),
   `sudo dnf install fuse3` (Fedora), `sudo pacman -S fuse3` (Arch),
   `sudo zypper install fuse3` (openSUSE). If missing, TeleDrive
   shows the command for your distro.
2. Download **`TeleDrive-Linux.AppImage`** from
   [GitHub Releases](https://github.com/ckraftindia/TeleDrive/releases),
   then `chmod +x TeleDrive-Linux.AppImage && ./TeleDrive-Linux.AppImage`.
   Or run `./install_linux.sh` for an app-menu entry.
3. Paste Bot Token + Chat ID, **Save Config**, **Mount Drive**.
   Your disk is the **`~/TeleDrive`** folder in your file manager.
4. Config/index/cache: `~/.config/teledrive`. Start-on-login uses
   `~/.config/autostart/teledrive.desktop`; closing the window hides
   to the tray where supported (otherwise it minimizes) and the
   mount stays.
5. Uninstall: `./uninstall.sh` — removes app/menu/autostart, asks
   before deleting config/index/cache (default keep), never deletes
   files in Telegram.

Build it yourself on Linux: `./build_linux.sh` →
`dist/TeleDrive-Linux.AppImage` (tar.gz fallback without appimagetool).

### Updates on macOS/Linux

In-app updates download the asset for your OS
(`TeleDrive-macOS.dmg` / `TeleDrive-Linux.AppImage`). macOS: drag the
new app into Applications. Linux: the new AppImage starts; replace
your old AppImage file with it. Config/index are preserved either way.



## Troubleshooting

- **Sign-in or bot prompt keeps reappearing:** check that your bot token and chat ID in the TeleDrive config are correct, and that the bot is an administrator of your private channel.
- **Drive does not mount (Windows):** make sure WinFsp is installed, then restart TeleDrive. On Linux, make sure FUSE is available and that you can run the AppImage (`chmod +x TeleDrive-Linux.AppImage`).
- **Uploads or downloads stall:** check your internet connection and Telegram status, then retry — files are split into 19 MB chunks and verified with SHA-256, so a retry resumes safely.
- **Still stuck?** Open an issue in this repository with your operating system, TeleDrive version, and any error message shown in the app.
