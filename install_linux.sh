#!/usr/bin/env bash
# TeleDrive by CKraft - Linux install (AppImage + menu entry).
# Usage: ./install_linux.sh [path-to-TeleDrive-Linux.AppImage]
set -euo pipefail
APPIMAGE="${1:-./TeleDrive-Linux.AppImage}"
if [ ! -f "$APPIMAGE" ]; then
  echo "Not found: $APPIMAGE"
  echo "Download TeleDrive-Linux.AppImage from"
  echo "github.com/ckraftindia/TeleDrive/releases first."
  exit 1
fi
if ! command -v fusermount3 >/dev/null 2>&1 && \
   ! command -v fusermount >/dev/null 2>&1; then
  echo "FUSE is missing. Install it, then run this again:"
  echo "  Debian/Ubuntu: sudo apt install fuse3"
  echo "  Fedora:        sudo dnf install fuse3"
  echo "  Arch:          sudo pacman -S fuse3"
  echo "  openSUSE:      sudo zypper install fuse3"
  exit 1
fi
DEST="$HOME/.local/bin"
mkdir -p "$DEST" "$HOME/.local/share/applications" \
         "$HOME/.local/share/icons"
cp "$APPIMAGE" "$DEST/TeleDrive-Linux.AppImage"
chmod +x "$DEST/TeleDrive-Linux.AppImage"
[ -f logo.png ] && cp logo.png "$HOME/.local/share/icons/teledrive.png"
cat > "$HOME/.local/share/applications/teledrive.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=TeleDrive
Comment=TeleDrive by CKraft - your Telegram channel as a disk (~/TeleDrive)
Exec=$DEST/TeleDrive-Linux.AppImage
Icon=$HOME/.local/share/icons/teledrive.png
Terminal=false
Categories=Utility;Network;FileTools;
EOF
echo "Installed. Launch TeleDrive from your app menu,"
echo "paste Bot Token + Chat ID, Save Config, Mount Drive."
echo "Your drive folder: ~/TeleDrive"
echo "Config/index/cache: ~/.config/teledrive"
