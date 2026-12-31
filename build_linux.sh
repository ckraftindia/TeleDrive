#!/usr/bin/env bash
# TeleDrive by CKraft - build Linux AppImage (run on Linux).
# Needs: python3 + pip, fuse3 at runtime (sudo apt install fuse3).
set -euo pipefail
cd "$(dirname "$0")"
python3 -m pip install --upgrade pyinstaller fusepy pystray Pillow
# fusepy dlopen()s libfuse.so.2 at runtime; bundle it so the
# AppImage works on fuse3-only systems (fusermount3 still needed).
LIBFUSE="$(ldconfig -p | awk '/libfuse\.so\.2/{print $NF; exit}')"
EXTRA=()
[ -n "$LIBFUSE" ] && EXTRA=(--add-binary "$LIBFUSE:.")
python3 -m PyInstaller --onefile --windowed --name TeleDrive \
  --add-data "logo.png:." --add-data "ckraft-mark.png:." \
  --add-data "ckraft-wordmark.png:." "${EXTRA[@]}" \
  --hidden-import fuse telegram_drive_app.py
mkdir -p dist/AppDir/usr/bin
cp dist/TeleDrive dist/AppDir/usr/bin/TeleDrive
cp teledrive.desktop dist/AppDir/teledrive.desktop
cp logo.png dist/AppDir/teledrive.png
cat > dist/AppDir/AppRun <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/TeleDrive" "$@"
EOF
chmod +x dist/AppDir/AppRun dist/AppDir/usr/bin/TeleDrive
if command -v appimagetool >/dev/null 2>&1; then
  ARCH=x86_64 appimagetool dist/AppDir dist/TeleDrive-Linux.AppImage
  chmod +x dist/TeleDrive-Linux.AppImage
  echo "Built dist/TeleDrive-Linux.AppImage"
else
  echo "appimagetool not found - making tar.gz instead."
  echo "Get appimagetool: https://github.com/AppImage/appimagetool/releases"
  tar -czf dist/TeleDrive-Linux.tar.gz -C dist TeleDrive
  cp dist/TeleDrive dist/TeleDrive-Linux
  echo "Built dist/TeleDrive-Linux.tar.gz (+ dist/TeleDrive-Linux binary)"
fi
echo "Runtime needs FUSE: sudo apt install fuse3  (dnf/pacman/zypper: fuse3)"
