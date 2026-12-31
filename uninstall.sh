#!/usr/bin/env bash
# TeleDrive by CKraft - Linux/macOS uninstall.
# Removes app + start-on-login. Asks about config/index/cache
# (default keep). NEVER deletes files in Telegram.
set -euo pipefail
if [ "$(uname)" = "Darwin" ]; then
  DATA="$HOME/Library/Application Support/TeleDrive"
  rm -f "$HOME/Library/LaunchAgents/com.ckraft.teledrive.plist"
  umount "$HOME/TeleDrive" 2>/dev/null || true
  echo "Start-on-login removed, ~/TeleDrive unmounted."
  echo "Drag TeleDrive.app from Applications to the Trash"
  echo "to remove the app itself."
else
  DATA="${XDG_CONFIG_HOME:-$HOME/.config}/teledrive"
  rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/teledrive.desktop" \
        "$HOME/.local/share/applications/teledrive.desktop" \
        "$HOME/.local/bin/TeleDrive-Linux.AppImage"
  fusermount3 -u "$HOME/TeleDrive" 2>/dev/null || \
    fusermount -u "$HOME/TeleDrive" 2>/dev/null || true
  echo "App, menu entry and autostart removed, ~/TeleDrive unmounted."
fi
printf "Also delete config/index/cache in %s? [y/N] " "$DATA"
read -r ans
case "$ans" in
  y|Y) rm -rf "$DATA"; echo "Local data deleted." ;;
  *) echo "Kept $DATA - reinstalling later restores your setup." ;;
esac
echo "Your files in Telegram were NOT deleted."
echo "fuse3/macFUSE left installed (other apps may use it)."
