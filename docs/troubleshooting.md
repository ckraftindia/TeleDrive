# Troubleshooting TeleDrive

## The app does not start
- Windows: re-download `TeleDrive-Setup.exe` from the official release and reinstall.
- Linux: run `chmod +x TeleDrive-Linux.AppImage`, then `./TeleDrive-Linux.AppImage` from a terminal to see errors. Install FUSE (`libfuse2`, or `libfuse2t64` on Ubuntu 24.04+) if needed.

## Uploads fail
- Confirm the bot is still an admin of the private channel.
- Confirm the bot token in TeleDrive is current; regenerate it in @BotFather if unsure and update TeleDrive.
- Check your internet connection and try a small test file.

## Files do not appear
Wait for the upload to finish, then check the private Telegram channel directly. Do not delete channel messages that TeleDrive uses for stored files.

## Reporting a problem
Open an Issue with your OS, TeleDrive version, steps to reproduce, and error text. Remove bot tokens and private file names first. See `SUPPORT.md`.
