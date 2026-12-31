# TeleDrive — User Manual


> **Version 1.1.0** — now on **Windows, macOS and Linux**. Windows mounts as T: (WinFsp); macOS/Linux mount as the `~/TeleDrive` folder (macFUSE / fuse3). Same channel, same files, per-OS in-app updates. (v1.0.1 added the flicker fix, FHD/HiDPI UI, uninstaller and updater; v1.0.0 users install once manually, then updates arrive in-app.)
**by CKraft**

![CKraft logo](logo.png)

---


## What is TeleDrive?

TeleDrive by CKraft turns your own private Telegram channel into a Windows disk drive. After setup, a new drive (for example T:) appears in File Explorer. You copy files in and out like any other disk. Behind the scenes, TeleDrive uploads your files to your private Telegram channel using only the official Telegram Bot API. No third-party storage service is used.

Your files stay in your channel, under your bot. Only you should have access to the channel and the bot token.


## Single-file installer (recommended)

TeleDrive is installed from one single file, like normal Windows apps. You do not need the zip, Python, or any build step.

- Download **TeleDrive-Setup.exe** from the Releases page: https://github.com/ckraftindia/TeleDrive/releases
- Double-click TeleDrive-Setup.exe. If Windows SmartScreen warns because the app is unsigned, click "More info", then "Run anyway".
- The wizard shows Welcome, then asks where to save TeleDrive system files (app, logs, config, file index, cache). The default folder is AppData\Local\TeleDrive; use Browse to choose another folder.
- Tick your options: Create a desktop shortcut; Run on start (select for running it all the time you turn on the PC); Create a Start Menu shortcut; Launch TeleDrive when finished.
- Click Install. Progress and a log are shown while Python 3.11 / WinFsp are installed if missing, the app is set up, and system files are copied to your chosen folder. Existing config, index, cache and logs are kept.
- Finish shows the installed location. Launch TeleDrive, paste Bot Token + Chat ID, Save Config, Mount Drive.

If anything fails, you get a friendly message: what failed, likely cause, what to do next, an error code, and the install.log path in your install folder, with Retry and Close buttons.

## Easy install with INSTALL.bat (alternative)

You do not need to install anything by hand:

- Unzip telegram-drive-app.zip to a folder.
- Double-click INSTALL.bat.
- It checks for Python 3.11 and the WinFsp driver and installs whichever is missing. If Windows asks for admin approval for the WinFsp driver, click Yes. That approval is only for the driver.
- It builds TeleDrive, installs it to your user folder (AppData\Local\TeleDrive), and creates Desktop and Start Menu shortcuts. Your existing config, file index and cache are never overwritten.
- It asks: run TeleDrive automatically when Windows starts? Press ENTER for Yes (recommended - your drive appears after every restart), or type N for No. You can change this later with the checkbox inside the app.
- TeleDrive opens by itself. Continue with "Create your bot" below, paste the token and Chat ID into the app, click Save Config, then Mount Drive.

If anything fails, the installer tells you why and writes install.log next to INSTALL.bat.

To uninstall later, double-click UNINSTALL.bat. It removes the app, shortcuts and startup entry, asks whether to keep your config/index/cache, and never deletes your files in Telegram. Python and WinFsp stay installed.

The sections "Before you start" and "Build the app" below are the manual fallback method. Skip them if the single-file installer or INSTALL.bat worked.


## Before you start (manual method only)

You need a Windows PC and these two free installs:

- WinFsp — the small filesystem driver that lets Windows show a drive letter. Download from winfsp.dev and install it (one time).
- Python 3.11 (64-bit) — from python.org. During install, tick "Add python.exe to PATH".
> **Note:** Python 3.12, 3.13 or 3.14 will NOT work for the drive feature. The drive library (winfspy) only provides ready files up to Python 3.11. You can install 3.11 alongside a newer Python; both can stay on your PC.


## Build the app

- Unzip telegram-drive-app.zip to a folder, for example Downloads\telegram-drive-app.
- Double-click build_exe.bat. It installs the needed libraries and builds the app. This takes a few minutes the first time.
- When it finishes, open dist\TelegramDrive.exe.
> **Note:** Windows SmartScreen may warn because the app is unsigned. Click "More info", then "Run anyway". You built this app yourself from the files in the zip.


## Create your bot

- In Telegram, search @BotFather and open the verified BotFather (blue tick). Other similar names are fakes.
- Send /newbot.
- Give your bot a name, for example: My files.
- Give it a username ending in bot, for example: shahinsha_files_bot. If it is taken, add numbers.
- BotFather replies with a token. Copy it. You will paste it into the TeleDrive app only.
> **Note:** WARNING: Never share your token. Never paste it in chat. Never screenshot it. Anyone with the token can control your bot and read files your bot can access. If your token was ever shown in a screenshot or message, send /revoke to BotFather, choose your bot, and use the new token it gives you. The old token stops working.


## Create a private channel

- In Telegram, create a new channel. Name it anything, for example: Files.
- Set the channel to Private.
- Open channel settings, go to Administrators, and add your bot as an administrator. The bot needs permission to post messages.
- Post any message in the channel, for example: hi.

## Get the Chat ID

The Chat ID is the channel's number ID. It starts with -100, for example -1006084761326. The minus sign is part of the ID. Do not remove it.

Easy way:

- Open @userinfobot in Telegram and press Start.
- Forward the "hi" message from your channel to @userinfobot.
- It replies with the channel ID. Copy the full number, including the minus sign.
Other way: open this address in your browser on your own PC, replacing TOKEN with your bot token:

```
https://api.telegram.org/botTOKEN/getUpdates
```

Find "chat":{"id":-100...} in the page. That number is the Chat ID. If the result is empty ("result":[]), make sure the bot is an admin, post a new message in the channel after adding the bot, then refresh the page.


## First setup in the app

- Open TelegramDrive.exe.
- Paste your Bot Token in the Bot Token box. It stays hidden as dots.
- Paste the Chat ID, including the minus sign.
- Keep "Start with Windows + auto-mount" ticked if you want the drive to appear automatically after login.
- Click Save Config. Your settings are saved in telegram_drive_config.json next to the app.
> **Note:** Keep the token only in the app. Do not send it to anyone.


## Mount the drive

- Choose a drive letter. T: is the default. Pick a letter that is not already used.
- Click Mount Drive.
- Open File Explorer, go to This PC. You should see the TeleDrive disk, for example T:.
If mounting fails, read the Troubleshooting section at the end of this manual.


## Use it like a Windows disk

- Copy files into T: with copy-paste or drag and drop.
- Create folders inside T: and organise files normally.
- Open files directly from T:. The first open downloads the file; after that it is cached on your PC, so it opens faster.
- Save files from apps into T:. When the file closes, TeleDrive uploads it.
- Rename and delete files and folders in Explorer as usual. Deleting removes the file from the drive list and tries to delete its parts from the channel.
> **Note:** Explorer's copy bar finishes when the file is staged on your PC. The upload to Telegram may still be running. Wait for the "Upload finished" notification before unmounting, exiting, or shutting down.


## Upload finished notification

When an upload truly finishes, Windows shows a notification: "Upload finished: filename (size)". The app log and Recent activity also show the time and speed. If an upload fails, you get an "Upload failed" notification. Check the app log for details.


## Big files (over 2 GB)

Yes, files bigger than Telegram's normal 2 GB limit can be uploaded. TeleDrive splits every file into 19 MB parts and uploads the parts one by one to your channel. A 5 GB file becomes about 270 parts. In Explorer it still shows as one single 5 GB file, and opening it joins the parts back together automatically.

Why 19 MB? Telegram bots can upload up to 50 MB, but bot downloads are limited to 20 MB. Parts of 19 MB can always be both uploaded and downloaded, so every file can come back.

> **Note:** Big files take time. Upload speed depends on your internet connection. Do not exit the app in the middle of a big upload.


## Permanent mount

You do not need to open the app every day.

- Closing the window (X) does not stop the drive. The app goes to the system tray, near the clock, and T: stays mounted.
- With "Start with Windows + auto-mount" ticked, Windows starts TeleDrive in the background when you log in, and the drive mounts by itself.
- Right-click the tray icon to Open the app, Mount/Unmount, or Exit.
- Exit is the only action that fully unmounts the drive and quits. Use Exit only when you really want the disk gone.
Honest note: the app must be running in the background for the disk to exist. This is the same for OneDrive and Google Drive. You just never need to open it manually.


## Saving code files

- Saving code projects in TeleDrive: yes, good for backup.
- Running small scripts from T:: usually fine.
- Avoid node_modules, virtual environments (venv), and .git folders inside T:. They contain thousands of small files that change constantly, which makes uploads very slow.
- Avoid compiling, games, and databases on T:. They need a fast local disk.
Best setup: keep your working copy on C:, and copy the project folder to T: as a backup.


## Backup warning — read this

> **Note:** The file telegram_drive_index.json, next to the app, is the list of everything in your drive: names, sizes, and which Telegram parts belong to each file. If you lose this file, the parts are still in your channel, but the drive will look empty. Back up telegram_drive_index.json (and your config) somewhere safe from time to time, for example by emailing it to yourself or copying it to another disk.

Also keep the local cache folder in mind: downloaded files are cached on your PC for speed. The cache can grow over time. You may delete the cache folder while the drive is unmounted; files will download again when opened.


## Troubleshooting

### The app terminates when I open the drive

Update to the latest zip and rebuild: exit the old app from the tray, replace the files (keep dist\telegram_drive_config.json and the index), double-click build_exe.bat, open the new app, Save Config, Mount. If it still crashes, open telegram_drive.log next to the app (the app Status shows its path) and send its contents for help. The log does not contain your token.

### Error: No module named '_cffi_backend'

The exe was built with an old build script that missed a library. Download the latest zip and rebuild with the new build_exe.bat.

### Python 3.14 (or 3.12/3.13) is installed

That version is too new for the drive library. Install Python 3.11 (64-bit) from python.org alongside it, tick "Add python.exe to PATH", then run build_exe.bat again. The script picks Python 3.11 automatically.

### Chat ID is not accepted / files do not upload

Check the minus sign. The Chat ID must start with -100, for example -1006084761326. Also check the bot is an administrator of the private channel.

### getUpdates shows an empty result

The bot has not seen a channel post yet. Add the bot as admin first, then post a new message in the channel, then refresh. Or forward a channel message to @userinfobot to get the ID.

### SmartScreen warning

The app is unsigned because you built it yourself. Click "More info", then "Run anyway".

### Drive letter does not appear

Make sure WinFsp is installed, the app is running (check the tray), and the letter you picked is not already used by another disk. Try a different letter.


## FAQ

### Is my storage unlimited?

No honest app can promise that. Telegram does not publish a simple per-channel limit for this use, and the drive shows a large placeholder capacity. Treat TeleDrive as personal backup storage, not as a place to abuse. Very heavy use can hit Telegram rate limits or account restrictions.

### Can I use it on two PCs?

Use one PC at a time with one index file. If both PCs upload at the same time, their file lists will not match. Copy the index file to the second PC before using it there, and do not use both at once.

### What happens if I edit a file on T:?

The whole file uploads again as new parts. Old parts stay in the channel. This uses extra space in the channel over time.

### Why is the first open of a file slow?

The file parts download from Telegram first. After that, the file is cached on your PC and opens fast.

### Can other people see my files?

Only if they are in your private channel or get your bot token. Keep the channel private and the token secret.


## Limits, honestly

- Speed depends on your internet connection and Telegram. It is not as fast as a local disk or SSD.
- Not suitable for running programs, games, databases, or virtual machines.
- The index file is the drive's file list. Back it up.
- Editing a file re-uploads the whole file; old parts remain in the channel.
- One PC at a time per index file.
- Telegram's terms apply. Do not use TeleDrive for bulk abuse or illegal content.
TeleDrive by CKraft — Crafting Digital Possibilities.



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

