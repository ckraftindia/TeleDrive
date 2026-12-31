#!/usr/bin/env bash
# TeleDrive by CKraft - build macOS .app + .dmg (run on a Mac).
# Unsigned: first launch right-click TeleDrive.app > Open.
# Runtime needs macFUSE: https://macfuse.github.io (approve in
# System Settings > Privacy & Security, restart if asked).
set -euo pipefail
cd "$(dirname "$0")"
python3 -m pip install --upgrade pyinstaller fusepy pystray Pillow
# .icns from logo.png if iconutil is available
ICON_ARGS=()
if command -v iconutil >/dev/null 2>&1; then
  rm -rf dist/TeleDrive.iconset && mkdir -p dist/TeleDrive.iconset
  python3 - <<'PY'
from PIL import Image
img = Image.open("logo.png").convert("RGBA")
for size in (16, 32, 64, 128, 256, 512):
    img.resize((size, size), Image.LANCZOS).save(
        f"dist/TeleDrive.iconset/icon_{size}x{size}.png")
    img.resize((size * 2, size * 2), Image.LANCZOS).save(
        f"dist/TeleDrive.iconset/icon_{size}x{size}@2x.png")
PY
  iconutil -c icns dist/TeleDrive.iconset -o dist/TeleDrive.icns
  ICON_ARGS=(--icon dist/TeleDrive.icns)
fi
python3 -m PyInstaller --windowed --name TeleDrive \
  --osx-bundle-identifier com.ckraft.teledrive \
  "${ICON_ARGS[@]}" \
  --add-data "logo.png:." --add-data "ckraft-mark.png:." \
  --add-data "ckraft-wordmark.png:." \
  --hidden-import fuse telegram_drive_app.py
# dmg with Applications shortcut for drag-install
rm -rf dist/dmg && mkdir -p dist/dmg
cp -R dist/TeleDrive.app dist/dmg/
ln -s /Applications dist/dmg/Applications
hdiutil create -volname "TeleDrive" -srcfolder dist/dmg -ov \
  -format UDZO dist/TeleDrive-macOS.dmg
echo "Built dist/TeleDrive-macOS.dmg (unsigned)"
echo "First launch: right-click TeleDrive.app > Open."
echo "Install macFUSE first: https://macfuse.github.io"
