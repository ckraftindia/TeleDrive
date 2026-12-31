# Installing TeleDrive on Linux

1. Download `TeleDrive-Linux.AppImage` from the latest GitHub Release.
2. Open a terminal in your Downloads folder.
3. Make the AppImage executable:

   ```bash
   chmod +x TeleDrive-Linux.AppImage
   ```

4. Run it:

   ```bash
   ./TeleDrive-Linux.AppImage
   ```

5. Follow the setup wizard: create a bot with @BotFather, create a **private** Telegram channel, add the bot as an admin, and enter the bot token and channel details in TeleDrive.

## If it does not start
- Install FUSE: `sudo apt install libfuse2` on Ubuntu/Debian (Ubuntu 24.04+ may use `libfuse2t64`).
- Run from a terminal to see the exact error.
- Re-download the AppImage if the file is incomplete.
- Never share your bot token in bug reports or screenshots.
